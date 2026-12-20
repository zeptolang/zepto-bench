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
from django.urls import path, register_converter
from django.utils import timezone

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
    quiz = models.ForeignKey(Quiz, models.CASCADE)
    text = models.CharField(max_length=300)
    options = models.JSONField()
    correct = models.IntegerField()
    points = models.IntegerField(default=1)

class Game(models.Model):
    quiz = models.ForeignKey(Quiz, models.CASCADE)
    player = models.ForeignKey(User, models.CASCADE)
    answered = models.IntegerField(default=0)
    streak = models.IntegerField(default=0)
    score = models.IntegerField(default=0)
    finished_at = models.DateTimeField(null=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["quiz", "player"], name="one_game")]
    @property
    def finished(self): return self.finished_at is not None

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

class Ident:
    regex = "[0-9]{1,18}"
    def to_python(self, value): return int(value)
    def to_url(self, value): return str(value)
register_converter(Ident, "ident")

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
            request.user = token.user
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

def read(request, partial=False, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name in data or (default is REQUIRED and not partial):
            if name not in data or not check(data[name]): raise Error(400, f"missing or invalid: {name}")
            out[name] = data[name]
        elif not partial: out[name] = default
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))
def distinct(check): return lambda v: check(v) and len(set(v)) == len(v)

CATEGORIES = ("history", "science", "sport", "music", "other")
def category_ok(v): return v in CATEGORIES

# --- endpoints

USERNAME = text(3, 30, "[A-Za-z0-9_-]+")
PASSWORD = text(8, 100)
NOBODY = make_password("nobody")

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "register", user=False, atomic=False)      # slow hashing: no lock
def register(request):
    d = read(request, username=USERNAME, password=PASSWORD)
    try: user = User.objects.create(name=d["username"], password=make_password(d["password"]))
    except IntegrityError: raise Error(409, "username is taken")
    return 201, {"id": user.id, "username": user.name}

@route("POST", "login", user=False, atomic=False)
def login(request):
    d = read(request, username=USERNAME, password=PASSWORD)
    user = User.objects.filter(name=d["username"]).first()
    ok = check_password(d["password"], user.password if user else NOBODY)
    if user is None or not ok: raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token}

@route("POST", "logout")
def logout(request):
    Token.objects.filter(hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer "))).delete()
    return 204, None

# quizzes

def annotated():
    return Quiz.objects.select_related("author").annotate(
        qcount=models.Count("question", distinct=True),
        plays=models.Count("game", filter=models.Q(game__finished_at__isnull=False), distinct=True))

def quiz_json(q):
    return {"id": q.id, "title": q.title, "category": q.category,
            "status": "published" if q.published else "draft",
            "author": q.author.name, "questions": q.qcount, "plays": q.plays}

def show_quiz(id): return quiz_json(annotated().get(id=id))

def find(request, id, owner=False):
    """A draft is invisible to everybody but its author; other people get 404 for it."""
    quiz = Quiz.objects.get(id=id)
    if quiz.author_id != request.user.id:
        if not quiz.published: raise Error(404, "not found")
        if owner: raise Error(403, "not your quiz")
    return quiz

def question_json(q):
    return {"id": q.id, "text": q.text, "options": q.options, "correct": q.correct, "points": q.points}

@route("POST", "quizzes")
def create_quiz(request):
    d = read(request, title=text(1, 80), category=category_ok)
    quiz = Quiz.objects.create(author=request.user, **d)
    return 201, show_quiz(quiz.id)

@route("GET", "quizzes")
def list_quizzes(request):
    order = {"title": ("title", "id"), "plays": ("-plays", "title", "id")}.get(request.GET.get("sort", "title"))
    category = request.GET.get("category")
    if order is None or (category is not None and category not in CATEGORIES):
        raise Error(400, "invalid sort or category")
    found = annotated().filter(published=True)
    if category is not None: found = found.filter(category=category)
    if "q" in request.GET: found = found.filter(title__iregex=re.escape(request.GET["q"]))
    return 200, [quiz_json(q) for q in found.order_by(*order)]

@route("GET", "quizzes/mine")
def my_quizzes(request):
    return 200, [quiz_json(q) for q in annotated().filter(author=request.user).order_by("id")]

@route("POST", "quizzes/<ident:id>/questions")
def add_question(request, id):
    quiz = find(request, id, owner=True)
    d = read(request, text=text(1, 300), options=distinct(items(text(1, 100), 2, 6)),
             correct=integer(0, 5), points=(integer(1, 10), 1))
    if d["correct"] >= len(d["options"]): raise Error(400, "correct is not an option")
    if quiz.published: raise Error(409, "quiz is published")
    question = Question.objects.create(quiz=quiz, **d)
    return 201, question_json(question)

@route("GET", "quizzes/<ident:id>/questions")
def list_questions(request, id):
    quiz = find(request, id, owner=True)
    return 200, [question_json(q) for q in quiz.question_set.order_by("id")]

@route("DELETE", "quizzes/<ident:id>/questions/<ident:qid>")
def delete_question(request, id, qid):
    quiz = find(request, id, owner=True)
    question = Question.objects.get(id=qid, quiz=quiz)
    if quiz.published: raise Error(409, "quiz is published")
    question.delete()
    return 204, None

@route("POST", "quizzes/<ident:id>/publish")
def publish(request, id):
    quiz = find(request, id, owner=True)
    if quiz.published: raise Error(409, "already published")
    if not quiz.question_set.exists(): raise Error(409, "no questions")
    quiz.published = True
    quiz.save(update_fields=["published"])
    return 200, show_quiz(id)

@route("DELETE", "quizzes/<ident:id>")
def delete_quiz(request, id):
    find(request, id, owner=True).delete()
    return 204, None

# games

def game_json(game, questions):
    """questions: the quiz's questions, oldest first (only needed while the game is playing)."""
    current = None if game.finished else questions[game.answered]
    return {"id": game.id, "quiz_id": game.quiz_id, "status": "finished" if game.finished else "playing",
            "score": game.score,
            "question": None if current is None else
            {"id": current.id, "text": current.text, "options": current.options, "points": current.points}}

def games_json(games):
    games = list(games)
    ids = {g.quiz_id for g in games if not g.finished}
    by_quiz = {}
    for q in Question.objects.filter(quiz_id__in=ids).order_by("id"):
        by_quiz.setdefault(q.quiz_id, []).append(q)
    return [game_json(g, by_quiz.get(g.quiz_id, [])) for g in games]

def own_game(request, id):
    game = Game.objects.get(id=id)
    if game.player_id != request.user.id: raise Error(403, "not your game")
    return game

@route("POST", "quizzes/<ident:id>/games")
def create_game(request, id):
    quiz = find(request, id)
    if quiz.author_id == request.user.id: raise Error(409, "you cannot play your own quiz")
    if not quiz.published: raise Error(404, "not found")
    if Game.objects.filter(quiz=quiz, player=request.user).exists():
        raise Error(409, "you have played this quiz before")
    game = Game.objects.create(quiz=quiz, player=request.user)
    return 201, game_json(game, list(quiz.question_set.order_by("id")))

@route("POST", "games/<ident:id>/answers")
def answer_question(request, id):
    game = own_game(request, id)
    d = read(request, question_id=integer(1, 2 ** 63 - 1), answer=integer(0, 5))
    if game.finished: raise Error(409, "game is finished")
    questions = list(Question.objects.filter(quiz_id=game.quiz_id).order_by("id"))
    current = questions[game.answered]
    if d["question_id"] != current.id: raise Error(409, "not the question to answer now")
    if d["answer"] >= len(current.options): raise Error(400, "no such option")
    correct = d["answer"] == current.correct
    game.answered += 1
    if correct:
        game.streak += 1
        game.score += current.points + (1 if game.streak >= 3 else 0)
    else:
        game.streak = 0
    if game.answered == len(questions): game.finished_at = timezone.now()
    game.save()
    return 200, {"correct": correct, "game": game_json(game, questions)}

@route("GET", "games/<ident:id>")
def get_game(request, id):
    game = own_game(request, id)
    questions = [] if game.finished else list(Question.objects.filter(quiz_id=game.quiz_id).order_by("id"))
    return 200, game_json(game, questions)

@route("GET", "games")
def list_games(request):
    return 200, games_json(Game.objects.filter(player=request.user).order_by("-id"))

# ranking

def ranking_rows(quiz_id, limit=None):
    games = Game.objects.filter(quiz_id=quiz_id, finished_at__isnull=False).select_related("player") \
        .order_by("-score", "finished_at", "id")
    if limit is not None: games = games[:limit]
    rows, rank, prev = [], 0, None
    for i, g in enumerate(games, 1):
        if g.score != prev: rank, prev = i, g.score
        rows.append({"rank": rank, "player": g.player.name, "score": g.score})
    return rows

@route("GET", "quizzes/<ident:id>/ranking")
def ranking(request, id):
    find(request, id)
    return 200, ranking_rows(id)

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ title }}</title>
<h1>{{ title }}</h1>
<p>Category: {{ category }}</p>
<p>Author: {{ author }}</p>
<ol>{% for row in rows %}<li>{{ row.rank }}. {{ row.player }}: {{ row.score }}</li>{% endfor %}</ol>""")

@route("GET", "quizzes/<ident:id>/page", user=False)
def page(request, id):
    quiz = Quiz.objects.select_related("author").get(id=id)
    if not quiz.published: raise Error(404, "not found")
    html = PAGE.render(Context({"title": quiz.title, "category": quiz.category, "author": quiz.author.name,
                                "rows": ranking_rows(id, 10)}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```