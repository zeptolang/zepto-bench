# Django in one file

`python3 main.py PORT DATADIR`. Django brings models, queries, password hashing, escaped templates and a threaded server. A complete service (register, login, polls, votes, HTML page):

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
    name = models.CharField(max_length=20, unique=True)
    password = models.CharField(max_length=200)

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, models.CASCADE)

class Poll(models.Model):
    owner = models.ForeignKey(User, models.CASCADE)
    question = models.CharField(max_length=200)
    options = models.JSONField()
    open = models.BooleanField(default=True)

class Vote(models.Model):
    poll = models.ForeignKey(Poll, models.CASCADE)
    user = models.ForeignKey(User, models.CASCADE)
    option = models.IntegerField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=["poll", "user"], name="one_vote")]

# --- helpers: copy them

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

# --- endpoints

CREDENTIALS = {"username": text(3, 20, "[a-z0-9]+"), "password": text(8, 100)}
NOBODY = make_password("nobody")

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "register", user=False, atomic=False)      # slow hashing: no lock
def register(request):
    d = read(request, **CREDENTIALS)
    try: user = User.objects.create(name=d["username"], password=make_password(d["password"]))
    except IntegrityError: raise Error(409, "username is taken")
    return 201, {"id": user.id}

@route("POST", "login", user=False, atomic=False)
def login(request):
    d = read(request, **CREDENTIALS)
    user = User.objects.filter(name=d["username"]).first()
    if not check_password(d["password"], user.password if user else NOBODY): raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token}

def show(polls):
    votes = {(p, o): n for p, o, n in
             Vote.objects.filter(poll__in=polls).values_list("poll", "option").annotate(n=models.Count("*"))}
    return [{"id": p.id, "question": p.question, "options": p.options, "open": p.open,
             "votes": [votes.get((p.id, i), 0) for i in range(len(p.options))]} for p in polls]

@route("POST", "polls")
def create_poll(request):
    d = read(request, question=text(1, 200), options=items(text(1, 80), 2, 10))
    return 201, show([Poll.objects.create(owner=request.user, **d)])[0]

@route("GET", "polls", user=False)
def list_polls(request):
    order = {"new": "-id", "question": "question"}.get(request.GET.get("sort", "new"))
    limit = request.GET.get("limit", "20")
    if not order or limit not in map(str, range(1, 101)): raise Error(400, "invalid sort or limit")
    found = Poll.objects.filter(question__iregex=re.escape(request.GET.get("q", "")))
    return 200, show(list(found.order_by(order, "id")[:int(limit)]))

@route("POST", "polls/<int:id>/votes")
def vote(request, id):
    poll = Poll.objects.get(id=id)
    d = read(request, option=integer(0, len(poll.options) - 1))
    if poll.vote_set.filter(user=request.user).exists(): raise Error(409, "you have voted before")
    poll.vote_set.create(user=request.user, **d)
    return 204, None

@route("DELETE", "polls/<int:id>")
def delete_poll(request, id):
    poll = Poll.objects.get(id=id)
    if poll.owner != request.user: raise Error(403, "not your poll")
    poll.delete()
    return 204, None

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>{{ question }}</title>
<h1>{{ question }}</h1>
<ul>{% for option, votes in rows %}<li>{{ option }}: {{ votes }}</li>{% endfor %}</ul>""")

@route("GET", "polls/<int:id>/page", user=False)
def page(request, id):
    poll = show([Poll.objects.get(id=id)])[0]
    html = PAGE.render(Context({"question": poll["question"], "rows": zip(poll["options"], poll["votes"])}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```

## For the next service

Copy everything up to "endpoints"; then a service is models plus one short view per endpoint.

- `settings.configure` and `django.setup()` must come before the model classes. `INSTALLED_APPS=[__name__]` makes this file the app, so no `app_label` is needed, and cascades work.
- A view with a method other than GET runs in one `BEGIN IMMEDIATE` transaction: what it checks is still true when it writes (last owner, stock, one-time code), and `raise Error` rolls back. `atomic=False` is only for slow work such as password hashing. Keep a `UniqueConstraint` as well.
- `Model.objects.get(...)` without a row gives 404 by itself. Put the permission into the query: `Task.objects.get(id=id, team=team)`.
- Optional fields, `null`, PATCH: one table of fields serves POST and PATCH.

```python
def boolean(v): return isinstance(v, bool)
def nullable(check): return lambda v: v is None or check(v)

TASK = {"title": text(1, 200), "note": (text(0, 2000), ""), "done": (boolean, False),
        "link": (nullable(text(1, 500, r"https?://\S+")), None), "assignee_id": (nullable(integer(1, 2**63 - 1)), None)}

@route("PATCH", "teams/<int:team_id>/tasks/<int:id>")
def patch_task(request, team_id, id):
    role(request, team_id, "owner", "editor")
    task = Task.objects.get(id=id, team=team_id)
    for name, value in read(request, partial=True, **TASK).items(): setattr(task, name, value)
    task.save()
    return 200, show_task(task)

def role(request, team_id, *allowed):
    member = Member.objects.get(team=team_id, user=request.user)      # 404 for strangers
    if allowed and member.role not in allowed: raise Error(403, "not allowed")
    return member.role
```

- POST with the same table: `Task.objects.create(team_id=team_id, **read(request, **TASK))`. Check that a referenced id (`assignee_id`) exists and belongs to the same team, otherwise the foreign key fails with 500.
- Optional relation: `models.ForeignKey(User, models.SET_NULL, null=True)`. Two keys to the same model need `related_name`.
- Filters: start with a queryset and add `.filter()` per parameter. Take sort and flag values from a dict, as `order` above, never from the request.
- `icontains` ignores case only for ASCII on SQLite; `iregex=re.escape(q)` is right for all letters.
- Lists: `select_related` or one grouped query as in `show`, never a query per row.
- HTML: only through templates, attributes in double quotes (`title="{{ t.note }}"`), never `|safe` or `mark_safe`. Escaping does not stop `javascript:` links, so check `https?://` on input.
- Compare with `type(v) is int`: `True` is an `int`. Use `fullmatch`, since `$` accepts a final newline.
- Secrets (tokens, codes) come from `secrets`; store only hashes of login tokens and never return passwords.
