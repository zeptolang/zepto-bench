```python
import hashlib, json, re, secrets, sys, traceback
from contextlib import nullcontext
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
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
from django.urls import path

# --- models

class User(models.Model):
    username = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=200)

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, models.CASCADE)

class Quiz(models.Model):
    author = models.ForeignKey(User, models.CASCADE)
    title = models.CharField(max_length=80)
    category = models.CharField(max_length=10)
    status = models.CharField(max_length=10, default="draft")
    plays = models.IntegerField(default=0)

class Question(models.Model):
    quiz = models.ForeignKey(Quiz, models.CASCADE)
    text = models.CharField(max_length=300)
    options = models.JSONField()
    correct = models.IntegerField()
    points = models.IntegerField(default=1)

class Game(models.Model):
    quiz = models.ForeignKey(Quiz, models.CASCADE)
    player = models.ForeignKey(User, models.CASCADE)
    status = models.CharField(max_length=10, default="playing")
    score = models.IntegerField(default=0)
    streak = models.IntegerField(default=0)
    answered = models.IntegerField(default=0)
    finished_seq = models.IntegerField(null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["quiz", "player"], name="one_game_per_player")]

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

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
            token = Token.objects.select_related("user").filter(
                hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer "))).first()
            if not token: raise Error(401, "log in first")
            request.user, request.token = token.user, token
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except ObjectDoesNotExist: return error(404, "not found")
    except RequestDataTooBig: return error(413, "body over 1 MB")
    except UnicodeEncodeError: return error(400, "invalid text")      # "\ud800" in JSON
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
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

# --- endpoints

CREDENTIALS = {"username": text(3, 30, "[A-Za-z0-9_-]+"), "password": text(8, 100)}
NOBODY = make_password("nobody")
CATEGORIES = ("history", "science", "sport", "music", "other")

def quizzes():
    return Quiz.objects.select_related("author").annotate(questions=models.Count("question"))

def show_quiz(q):
    return {"id": q.id, "title": q.title, "category": q.category, "status": q.status,
            "author": q.author.username, "questions": q.questions, "plays": q.plays}

def visible_quiz(request, id, author_only=False):
    quiz = quizzes().filter(id=id).first()
    if quiz is None: raise Error(404, "not found")
    if quiz.author_id != request.user.id:
        if quiz.status == "draft": raise Error(404, "not found")       # a draft does not exist for others
        if author_only: raise Error(403, "not your quiz")
    return quiz

def show_question(q):
    return {"id": q.id, "text": q.text, "options": q.options, "correct": q.correct, "points": q.points}

def questions_of(quiz_id):
    return list(Question.objects.filter(quiz_id=quiz_id).order_by("id"))

def game_json(game, questions):
    question = None
    if game.status == "playing":
        q = questions[game.answered]
        question = {"id": q.id, "text": q.text, "options": q.options, "points": q.points}
    return {"id": game.id, "quiz_id": game.quiz_id, "status": game.status, "score": game.score, "question": question}

def show_games(games):
    quiz_ids = {g.quiz_id for g in games if g.status == "playing"}
    by_quiz = {}
    for q in Question.objects.filter(quiz_id__in=quiz_ids).order_by("id"):
        by_quiz.setdefault(q.quiz_id, []).append(q)
    return [game_json(g, by_quiz.get(g.quiz_id, [])) for g in games]

def ranking(quiz_id):
    games = (Game.objects.filter(quiz_id=quiz_id, status="finished").select_related("player")
             .order_by("-score", "finished_seq"))
    rows, rank, previous = [], 0, None
    for position, game in enumerate(games, 1):
        if game.score != previous: rank, previous = position, game.score
        rows.append({"rank": rank, "player": game.player.username, "score": game.score})
    return rows

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "register", user=False, atomic=False)      # slow hashing: no lock
def register(request):
    d = read(request, **CREDENTIALS)
    try: user = User.objects.create(username=d["username"], password=make_password(d["password"]))
    except IntegrityError: raise Error(409, "username is taken")
    return 201, {"id": user.id, "username": user.username}

@route("POST", "login", user=False, atomic=False)
def login(request):
    d = read(request, **CREDENTIALS)
    user = User.objects.filter(username=d["username"]).first()
    valid = check_password(d["password"], user.password if user else NOBODY)
    if user is None or not valid: raise Error(401, "wrong username or password")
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
    quiz.questions = 0
    return 201, show_quiz(quiz)

@route("GET", "quizzes")
def list_quizzes(request):
    sort = {"title": ("title", "id"), "plays": ("-plays", "title", "id")}.get(request.GET.get("sort", "title"))
    category = request.GET.get("category")
    if not sort or (category is not None and category not in CATEGORIES):
        raise Error(400, "invalid sort or category")
    found = quizzes().filter(status="published")
    if category is not None: found = found.filter(category=category)
    if "q" in request.GET: found = found.filter(title__iregex=re.escape(request.GET["q"]))
    return 200, [show_quiz(q) for q in found.order_by(*sort)]

@route("GET", "quizzes/mine")
def my_quizzes(request):
    return 200, [show_quiz(q) for q in quizzes().filter(author=request.user).order_by("id")]

@route("POST", "quizzes/<int:id>/questions")
def add_question(request, id):
    quiz = visible_quiz(request, id, author_only=True)
    d = read(request, text=text(1, 300), options=items(text(1, 100), 2, 6),
             correct=integer(0, 5), points=(integer(1, 10), 1))
    if len(set(d["options"])) != len(d["options"]) or d["correct"] >= len(d["options"]):
        raise Error(400, "invalid options or correct")
    if quiz.status != "draft": raise Error(409, "quiz is published")
    question = Question.objects.create(quiz=quiz, **d)
    return 201, show_question(question)

@route("GET", "quizzes/<int:id>/questions")
def list_questions(request, id):
    quiz = visible_quiz(request, id, author_only=True)
    return 200, [show_question(q) for q in questions_of(quiz.id)]

@route("DELETE", "quizzes/<int:id>/questions/<int:question_id>")
def delete_question(request, id, question_id):
    quiz = visible_quiz(request, id, author_only=True)
    question = Question.objects.get(id=question_id, quiz=quiz)
    if quiz.status != "draft": raise Error(409, "quiz is published")
    question.delete()
    return 204, None

@route("POST", "quizzes/<int:id>/publish")
def publish(request, id):
    quiz = visible_quiz(request, id, author_only=True)
    if quiz.status != "draft": raise Error(409, "already published")
    if quiz.questions == 0: raise Error(409, "quiz has no questions")
    quiz.status = "published"
    quiz.save(update_fields=["status"])
    return 200, show_quiz(quiz)

@route("DELETE", "quizzes/<int:id>")
def delete_quiz(request, id):
    quiz = visible_quiz(request, id, author_only=True)
    quiz.delete()
    return 204, None

@route("POST", "quizzes/<int:id>/games")
def start_game(request, id):
    quiz = visible_quiz(request, id)
    if quiz.author_id == request.user.id: raise Error(409, "you cannot play your own quiz")
    if Game.objects.filter(quiz=quiz, player=request.user).exists():
        raise Error(409, "you have played this quiz before")
    game = Game.objects.create(quiz=quiz, player=request.user)
    return 201, show_games([game])[0]

@route("POST", "games/<int:id>/answers")
def answer(request, id):
    game = Game.objects.get(id=id)
    if game.player_id != request.user.id: raise Error(403, "not your game")
    d = read(request, question_id=integer(-(1 << 63), (1 << 63) - 1), answer=integer(0, 10 ** 6))
    if game.status == "finished": raise Error(409, "game is finished")
    questions = questions_of(game.quiz_id)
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
        Quiz.objects.filter(id=game.quiz_id).update(plays=models.F("plays") + 1)
    game.save()
    return 200, {"correct": correct, "game": game_json(game, questions)}

@route("GET", "games/<int:id>")
def get_game(request, id):
    game = Game.objects.get(id=id)
    if game.player_id != request.user.id: raise Error(403, "not your game")
    return 200, show_games([game])[0]

@route("GET", "games")
def my_games(request):
    return 200, show_games(list(Game.objects.filter(player=request.user).order_by("-id")))

@route("GET", "quizzes/<int:id>/ranking")
def get_ranking(request, id):
    quiz = visible_quiz(request, id)
    return 200, ranking(quiz.id)

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ title }}</title>
<h1>{{ title }}</h1>
<p>Category: {{ category }}</p>
<p>Author: {{ author }}</p>
<ol>{% for r in rows %}<li>{{ r.player }}: {{ r.score }}</li>{% endfor %}</ol>""")

@route("GET", "quizzes/<int:id>/page", user=False)
def page(request, id):
    quiz = quizzes().filter(id=id, status="published").first()
    if quiz is None: raise Error(404, "not found")
    html = PAGE.render(Context({"title": quiz.title, "category": quiz.category,
                                "author": quiz.author.username, "rows": ranking(quiz.id)[:10]}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```