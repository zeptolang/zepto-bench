```python
import hashlib, json, os, re, secrets, sys, traceback
from contextlib import nullcontext
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=1 << 20, PASSWORD_HASHERS=["django.contrib.auth.hashers.ScryptPasswordHasher"],
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import IntegrityError, connection, models, transaction
from django.http import HttpResponse, JsonResponse
from django.template import Context, Engine
from django.urls import path, register_converter

# --- models

class User(models.Model):
    name = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=200)

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, models.CASCADE)

class Quiz(models.Model):
    author = models.ForeignKey(User, models.CASCADE)
    title = models.CharField(max_length=80)
    category = models.CharField(max_length=10)
    published = models.BooleanField(default=False)

class Question(models.Model):
    quiz = models.ForeignKey(Quiz, models.CASCADE, related_name="questions")
    text = models.CharField(max_length=300)
    options = models.JSONField()
    correct = models.IntegerField()
    points = models.IntegerField()

class Game(models.Model):
    quiz = models.ForeignKey(Quiz, models.CASCADE, related_name="games")
    player = models.ForeignKey(User, models.CASCADE)
    status = models.CharField(max_length=10, default="playing")
    score = models.IntegerField(default=0)
    streak = models.IntegerField(default=0)
    answered = models.IntegerField(default=0)
    finished_seq = models.IntegerField(null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["quiz", "player"], name="one_game")]

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

class Num:
    regex = "[0-9]{1,18}"
    def to_python(self, value): return int(value)
    def to_url(self, value): return str(value)
register_converter(Num, "num")

ROUTES, urlpatterns = {}, []

def route(method, url, user=True, atomic=True):
    """The view returns (status, data) or an HttpResponse. It runs in one transaction, unless it only reads."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, user, atomic and method != "GET"
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, user, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        if user:
            scheme, _, raw = request.headers.get("Authorization", "").partition(" ")
            token = None
            if scheme == "Bearer" and raw:
                token = Token.objects.select_related("user").filter(hash=sha(raw)).first()
            if not token: raise Error(401, "log in first")
            request.user, request.token = token.user, token
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except ObjectDoesNotExist: return error(404, "not found")
    except RequestDataTooBig: return error(413, "body over 1 MB")
    except UnicodeEncodeError: return error(400, "invalid text")
    except Exception:
        traceback.print_exc()
        return error(500, "internal error")
    if isinstance(result, HttpResponse): return result
    status, data = result
    return HttpResponse(status=204) if status == 204 else JsonResponse(data, status=status, safe=False)

REQUIRED = object()

def read(request, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name not in data:
            if default is REQUIRED: raise Error(400, f"missing or invalid: {name}")
            out[name] = default
        elif not check(data[name]): raise Error(400, f"missing or invalid: {name}")
        else: out[name] = data[name]
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int

CATEGORIES = ("history", "science", "sport", "music", "other")
CREDENTIALS = {"username": text(3, 30, "[A-Za-z0-9_-]+"), "password": text(8, 100)}
NOBODY = make_password("nobody")

def options_ok(v):
    return isinstance(v, list) and 2 <= len(v) <= 6 and all(text(1, 100)(o) for o in v) and len(set(v)) == len(v)

def quizzes():
    return Quiz.objects.select_related("author").annotate(
        n_questions=models.Count("questions", distinct=True),
        n_plays=models.Count("games", filter=models.Q(games__status="finished"), distinct=True))

def quiz_json(q):
    return {"id": q.id, "title": q.title, "category": q.category,
            "status": "published" if q.published else "draft", "author": q.author.name,
            "questions": q.n_questions, "plays": q.n_plays}

def question_json(q):
    return {"id": q.id, "text": q.text, "options": q.options, "correct": q.correct, "points": q.points}

def visible(id, user):
    """A draft is invisible to everybody but its author: 404."""
    quiz = quizzes().get(id=id)
    if not quiz.published and (user is None or quiz.author_id != user.id): raise Error(404, "not found")
    return quiz

def own(request, id):
    quiz = visible(id, request.user)
    if quiz.author_id != request.user.id: raise Error(403, "not your quiz")
    return quiz

def game_json(game, questions):
    """questions: the quiz's questions, oldest first"""
    current = None
    if game.status == "playing" and game.answered < len(questions): current = questions[game.answered]
    return {"id": game.id, "quiz_id": game.quiz_id, "status": game.status, "score": game.score,
            "question": None if current is None else
            {"id": current.id, "text": current.text, "options": current.options, "points": current.points}}

def game_of(request, id):
    game = Game.objects.get(id=id)
    if game.player_id != request.user.id: raise Error(403, "not your game")
    return game

def ranking(quiz):
    games = Game.objects.filter(quiz=quiz, status="finished").select_related("player").order_by("-score", "finished_seq")
    rows, rank, prev = [], 0, None
    for i, g in enumerate(games, 1):
        if g.score != prev: rank, prev = i, g.score
        rows.append({"rank": rank, "player": g.player.name, "score": g.score})
    return rows

# --- endpoints

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "register", user=False, atomic=False)      # slow hashing: no lock
def register(request):
    d = read(request, **CREDENTIALS)
    try: user = User.objects.create(name=d["username"], password=make_password(d["password"]))
    except IntegrityError: raise Error(409, "username is taken")
    return 201, {"id": user.id, "username": user.name}

@route("POST", "login", user=False, atomic=False)
def login(request):
    d = read(request, **CREDENTIALS)
    user = User.objects.filter(name=d["username"]).first()
    if not check_password(d["password"], user.password if user else NOBODY): raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token}

@route("POST", "logout")
def logout(request):
    request.token.delete()
    return 204, None

@route("POST", "quizzes")
def create_quiz(request):
    d = read(request, title=text(1, 80), category=lambda v: isinstance(v, str) and v in CATEGORIES)
    quiz = Quiz.objects.create(author=request.user, **d)
    return 201, quiz_json(quizzes().get(id=quiz.id))

@route("GET", "quizzes")
def list_quizzes(request):
    category = request.GET.get("category")
    order = {"title": ("title", "id"), "plays": ("-n_plays", "title", "id")}.get(request.GET.get("sort", "title"))
    if order is None or (category is not None and category not in CATEGORIES):
        raise Error(400, "invalid sort or category")
    found = quizzes().filter(published=True)
    if category is not None: found = found.filter(category=category)
    q = request.GET.get("q")
    if q: found = found.filter(title__iregex=re.escape(q))
    return 200, [quiz_json(x) for x in found.order_by(*order)]

@route("GET", "quizzes/mine")
def my_quizzes(request):
    return 200, [quiz_json(x) for x in quizzes().filter(author=request.user).order_by("id")]

@route("POST", "quizzes/<num:id>/questions")
def add_question(request, id):
    quiz = own(request, id)
    d = read(request, text=text(1, 300), options=options_ok, correct=integer(0, 5), points=(integer(1, 10), 1))
    if d["correct"] >= len(d["options"]): raise Error(400, "correct is not an option")
    if quiz.published: raise Error(409, "quiz is published")
    return 201, question_json(Question.objects.create(quiz=quiz, **d))

@route("GET", "quizzes/<num:id>/questions")
def list_questions(request, id):
    quiz = own(request, id)
    return 200, [question_json(q) for q in quiz.questions.order_by("id")]

@route("DELETE", "quizzes/<num:id>/questions/<num:qid>")
def delete_question(request, id, qid):
    quiz = own(request, id)
    question = Question.objects.get(id=qid, quiz=quiz)
    if quiz.published: raise Error(409, "quiz is published")
    question.delete()
    return 204, None

@route("POST", "quizzes/<num:id>/publish")
def publish(request, id):
    quiz = own(request, id)
    if quiz.published: raise Error(409, "already published")
    if not quiz.questions.exists(): raise Error(409, "no questions")
    quiz.published = True
    quiz.save(update_fields=["published"])
    return 200, quiz_json(quizzes().get(id=id))

@route("DELETE", "quizzes/<num:id>")
def delete_quiz(request, id):
    own(request, id).delete()
    return 204, None

@route("POST", "quizzes/<num:id>/games")
def start_game(request, id):
    quiz = visible(id, request.user)
    if quiz.author_id == request.user.id: raise Error(409, "you cannot play your own quiz")
    if not quiz.published: raise Error(409, "quiz is not published")
    if Game.objects.filter(quiz=quiz, player=request.user).exists():
        raise Error(409, "you have played this quiz before")
    game = Game.objects.create(quiz=quiz, player=request.user)
    return 201, game_json(game, list(quiz.questions.order_by("id")))

@route("POST", "games/<num:id>/answers")
def give_answer(request, id):
    game = game_of(request, id)
    d = read(request, question_id=integer(1, 2**63 - 1), answer=integer(0, 2**31))
    if game.status != "playing": raise Error(409, "game is finished")
    questions = list(Question.objects.filter(quiz_id=game.quiz_id).order_by("id"))
    current = questions[game.answered]
    if d["question_id"] != current.id: raise Error(409, "not the question to answer now")
    if d["answer"] >= len(current.options): raise Error(400, "no such option")
    correct = d["answer"] == current.correct
    if correct:
        game.streak += 1
        game.score += current.points + (1 if game.streak >= 3 else 0)
    else:
        game.streak = 0
    game.answered += 1
    if game.answered == len(questions):
        game.status = "finished"
        game.finished_seq = (Game.objects.aggregate(m=models.Max("finished_seq"))["m"] or 0) + 1
    game.save()
    return 200, {"correct": correct, "game": game_json(game, questions)}

@route("GET", "games/<num:id>")
def get_game(request, id):
    game = game_of(request, id)
    return 200, game_json(game, list(Question.objects.filter(quiz_id=game.quiz_id).order_by("id")))

@route("GET", "games")
def my_games(request):
    games = list(Game.objects.filter(player=request.user).order_by("-id"))
    questions = {}
    for q in Question.objects.filter(quiz_id__in={g.quiz_id for g in games}).order_by("id"):
        questions.setdefault(q.quiz_id, []).append(q)
    return 200, [game_json(g, questions.get(g.quiz_id, [])) for g in games]

@route("GET", "quizzes/<num:id>/ranking")
def get_ranking(request, id):
    return 200, ranking(visible(id, request.user))

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ title }}</title>
<h1>{{ title }}</h1>
<p>Category: {{ category }}</p>
<p>Author: {{ author }}</p>
<ol>{% for player, score in rows %}<li>{{ player }}: {{ score }}</li>{% endfor %}</ol>""")

@route("GET", "quizzes/<num:id>/page", user=False)
def page(request, id):
    quiz = visible(id, None)
    rows = [(r["player"], r["score"]) for r in ranking(quiz)[:10]]
    html = PAGE.render(Context({"title": quiz.title, "category": quiz.category,
                                "author": quiz.author.name, "rows": rows}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```