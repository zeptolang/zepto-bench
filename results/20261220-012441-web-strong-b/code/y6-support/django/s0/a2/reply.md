The bug is in `Message.author`. It is a foreign key with `SET_NULL`, so deleting the agent cleared the author of every message. The fix stores the author's username on the message itself, so it survives the account. The `author` foreign key is removed, and deleting an agent no longer touches messages.

One deployment note: the schema change adds a column, and the startup code creates only missing tables. An existing `DATADIR` from the old version has to be deleted or migrated. A fresh start is fine.

```python
import hashlib, hmac, json, os, re, secrets, sys, traceback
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
from django.db.models import Avg, Case, Count, IntegerField, Q, Value, When
from django.http import HttpResponse, JsonResponse
from django.urls import path

# --- models

class User(models.Model):
    username = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=255)
    role = models.CharField(max_length=10, default="customer")

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, models.CASCADE)

class Ticket(models.Model):
    subject = models.CharField(max_length=120)
    priority = models.CharField(max_length=10)
    status = models.CharField(max_length=10)
    customer = models.ForeignKey(User, models.CASCADE, related_name="customer_tickets")
    agent = models.ForeignKey(User, models.SET_NULL, null=True, related_name="agent_tickets")

class Message(models.Model):
    ticket = models.ForeignKey(Ticket, models.CASCADE, related_name="messages")
    author_name = models.CharField(max_length=30)     # snapshot: the message outlives its author's account
    text = models.TextField()
    internal = models.BooleanField(default=False)

class Rating(models.Model):
    ticket = models.OneToOneField(Ticket, models.CASCADE, related_name="rating")
    stars = models.IntegerField()
    comment = models.TextField(default="")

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
        _ = request.body                               # read it before the transaction takes the write lock
        if user:
            token = Token.objects.select_related("user").filter(
                hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer "))).first()
            if not token: raise Error(401, "log in first")
            request.user, request.token = token.user, token
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except (ObjectDoesNotExist, OverflowError): return error(404, "not found")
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
def boolean(v): return isinstance(v, bool)
def choice(options): return lambda v: isinstance(v, str) and v in options

def number(value, lo, hi):
    if not re.fullmatch(r"[0-9]{1,18}", value) or not lo <= int(value) <= hi: raise Error(400, "invalid query value")
    return int(value)

def rnd(x): return None if x is None else round(x, 2)

STATUSES = ("open", "waiting", "solved", "closed")
PRIORITIES = ("low", "normal", "high")

def is_agent(request): return request.user.role == "agent"

def need(request, role):
    if request.user.role != role: raise Error(403, "not allowed")

def check_admin(request):
    key = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("X-Admin-Key", "")
    if not key or not hmac.compare_digest(given.encode(), key.encode()): raise Error(403, "admin key required")

def find_ticket(request, id):
    found = Ticket.objects.select_related("customer", "agent")
    if not is_agent(request): found = found.filter(customer=request.user)
    return found.get(id=id)

def visible(messages, request):
    return messages if is_agent(request) else messages.filter(internal=False)

def ticket_json(t, count):
    return {"id": t.id, "subject": t.subject, "priority": t.priority, "status": t.status,
            "customer": t.customer.username, "agent": t.agent.username if t.agent else None,
            "message_count": count}

def view_ticket(request, t):
    return ticket_json(t, visible(Message.objects.filter(ticket=t), request).count())

def message_json(m):
    return {"id": m.id, "author": m.author_name, "text": m.text, "internal": m.internal}

# --- accounts

ACCOUNT = {"username": text(3, 30, "[A-Za-z0-9_-]+"), "password": text(8, 100)}
LOGIN = {"username": text(0, 1000), "password": text(0, 1000)}
NOBODY = make_password("nobody")

def make_user(d, role):
    try:
        return User.objects.create(username=d["username"], password=make_password(d["password"]), role=role)
    except IntegrityError: raise Error(409, "username is taken")

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "register", user=False, atomic=False)      # slow hashing: no lock
def register(request):
    d = read(request, **ACCOUNT)
    user = make_user(d, "customer")
    return 201, {"id": user.id, "username": user.username, "role": user.role}

@route("POST", "agents", user=False, atomic=False)
def create_agent(request):
    check_admin(request)
    d = read(request, **ACCOUNT)
    user = make_user(d, "agent")
    return 201, {"id": user.id, "username": user.username, "role": user.role}

@route("DELETE", "agents/<int:id>", user=False)
def delete_agent(request, id):
    check_admin(request)
    User.objects.get(id=id, role="agent").delete()     # tokens go, tickets are unclaimed, messages stay
    return 204, None

@route("POST", "login", user=False, atomic=False)
def login(request):
    d = read(request, **LOGIN)
    user = User.objects.filter(username=d["username"]).first()
    if not check_password(d["password"], user.password if user else NOBODY):
        raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token}

@route("POST", "logout")
def logout(request):
    request.token.delete()
    return 204, None

# --- tickets

@route("POST", "tickets")
def create_ticket(request):
    need(request, "customer")
    d = read(request, subject=text(1, 120), text=text(1, 5000), priority=(choice(PRIORITIES), "normal"))
    t = Ticket.objects.create(subject=d["subject"], priority=d["priority"], status="open", customer=request.user)
    Message.objects.create(ticket=t, author_name=request.user.username, text=d["text"], internal=False)
    return 201, ticket_json(t, 1)

@route("GET", "tickets")
def list_tickets(request):
    qs = request.GET
    status, priority, agent_name = qs.get("status"), qs.get("priority"), qs.get("agent")
    if status is not None and status not in STATUSES: raise Error(400, "invalid status")
    if priority is not None and priority not in PRIORITIES: raise Error(400, "invalid priority")
    sort = qs.get("sort", "newest")
    if sort not in ("newest", "priority"): raise Error(400, "invalid sort")
    limit = number(qs.get("limit", "20"), 1, 100)
    offset = number(qs.get("offset", "0"), 0, 10 ** 12)

    found = Ticket.objects.select_related("customer", "agent")
    if not is_agent(request): found = found.filter(customer=request.user)
    if status is not None: found = found.filter(status=status)
    if priority is not None: found = found.filter(priority=priority)
    if agent_name is not None: found = found.filter(agent__username=agent_name)
    q = qs.get("q", "")
    if q:
        pattern = re.escape(q)
        hits = visible(Message.objects.filter(text__iregex=pattern), request)
        found = found.filter(Q(subject__iregex=pattern) | Q(id__in=hits.values("ticket_id")))

    if sort == "priority":
        found = found.annotate(prio=Case(When(priority="high", then=Value(0)),
                                         When(priority="normal", then=Value(1)),
                                         default=Value(2), output_field=IntegerField())).order_by("prio", "id")
    else:
        found = found.order_by("-id")
    total = found.count()
    page = list(found[offset:offset + limit])
    counts = dict(visible(Message.objects.filter(ticket_id__in=[t.id for t in page]), request)
                  .values_list("ticket_id").annotate(n=Count("id")))
    return 200, {"total": total, "tickets": [ticket_json(t, counts.get(t.id, 0)) for t in page]}

@route("GET", "tickets/<int:id>")
def get_ticket(request, id):
    t = find_ticket(request, id)
    msgs = list(visible(Message.objects.filter(ticket=t), request).order_by("id"))
    return 200, {**ticket_json(t, len(msgs)), "messages": [message_json(m) for m in msgs]}

@route("POST", "tickets/<int:id>/messages")
def post_message(request, id):
    t = find_ticket(request, id)
    d = read(request, text=text(1, 5000), internal=(boolean, False))
    agent = is_agent(request)
    if d["internal"] and not agent: raise Error(403, "internal notes are for agents only")
    if t.status == "closed": raise Error(409, "ticket is closed")
    m = Message.objects.create(ticket=t, author_name=request.user.username, text=d["text"], internal=d["internal"])
    if not d["internal"]:
        t.status = "waiting" if agent else "open"
        t.save(update_fields=["status"])
    return 201, message_json(m)

@route("POST", "tickets/<int:id>/claim")
def claim(request, id):
    need(request, "agent")
    t = find_ticket(request, id)
    if t.agent_id is not None or t.status in ("solved", "closed"): raise Error(409, "ticket cannot be claimed")
    if Ticket.objects.filter(agent=request.user, status__in=["open", "waiting"]).count() >= 5:
        raise Error(409, "you already have 5 open tickets")
    t.agent = request.user
    t.save(update_fields=["agent"])
    return 200, view_ticket(request, t)

@route("POST", "tickets/<int:id>/solve")
def solve(request, id):
    need(request, "agent")
    t = find_ticket(request, id)
    if t.status not in ("open", "waiting"): raise Error(409, "ticket is not open")
    t.status = "solved"
    t.save(update_fields=["status"])
    return 200, view_ticket(request, t)

@route("POST", "tickets/<int:id>/close")
def close(request, id):
    t = find_ticket(request, id)
    if t.status == "closed": raise Error(409, "ticket is already closed")
    t.status = "closed"
    t.save(update_fields=["status"])
    return 200, view_ticket(request, t)

@route("POST", "tickets/<int:id>/rating")
def rate(request, id):
    need(request, "customer")
    t = find_ticket(request, id)
    d = read(request, stars=integer(1, 5), comment=(text(0, 500), ""))
    if t.status not in ("solved", "closed"): raise Error(409, "ticket is not solved")
    if Rating.objects.filter(ticket=t).exists(): raise Error(409, "already rated")
    Rating.objects.create(ticket=t, stars=d["stars"], comment=d["comment"])
    return 201, {"stars": d["stars"], "comment": d["comment"]}

# --- report

@route("GET", "report")
def report(request):
    need(request, "agent")
    by_status = dict(Ticket.objects.values_list("status").annotate(n=Count("id")))
    overall = Rating.objects.aggregate(a=Avg("stars"))["a"]
    per_agent = {a: (n, avg) for a, n, avg in
                 Ticket.objects.filter(agent__isnull=False).values_list("agent")
                 .annotate(n=Count("id"), avg=Avg("rating__stars"))}
    rows = []
    for a in User.objects.filter(role="agent").order_by("username"):
        n, avg = per_agent.get(a.id, (0, None))
        rows.append({"agent": a.username, "tickets": n, "average_stars": rnd(avg)})
    return 200, {"open": by_status.get("open", 0), "waiting": by_status.get("waiting", 0),
                 "solved": by_status.get("solved", 0), "closed": by_status.get("closed", 0),
                 "average_stars": rnd(overall), "agents": rows}

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```