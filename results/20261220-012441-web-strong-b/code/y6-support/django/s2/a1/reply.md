```python
import hashlib, json, os, re, secrets, sys, traceback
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
from django.urls import path, register_converter

# --- models

class User(models.Model):
    username = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=200)
    role = models.CharField(max_length=10)               # customer | agent

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, models.CASCADE)

class Ticket(models.Model):
    subject = models.CharField(max_length=120)
    priority = models.CharField(max_length=6)
    status = models.CharField(max_length=10, default="open")
    customer = models.ForeignKey(User, models.CASCADE, related_name="customer_tickets")
    agent = models.ForeignKey(User, models.SET_NULL, null=True, related_name="agent_tickets")

class Message(models.Model):
    ticket = models.ForeignKey(Ticket, models.CASCADE, related_name="messages")
    author = models.ForeignKey(User, models.SET_NULL, null=True)   # account may be deleted; the name stays
    author_name = models.CharField(max_length=30)
    text = models.TextField()
    internal = models.BooleanField(default=False)

class Rating(models.Model):
    ticket = models.OneToOneField(Ticket, models.CASCADE)
    stars = models.IntegerField()
    comment = models.CharField(max_length=500)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

class IdConverter:
    regex = "[0-9]{1,18}"
    def to_python(self, value): return int(value)
    def to_url(self, value): return str(value)

register_converter(IdConverter, "id")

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
def any_text(v): return isinstance(v, str)
def one_of(values): return lambda v: isinstance(v, str) and v in values

def number(value, lo, hi):
    if not re.fullmatch("[0-9]+", value) or not lo <= int(value) <= hi: raise Error(400, "invalid number")
    return int(value)

def rounded(x): return None if x is None else round(x, 2)

def require(request, role):
    if request.user.role != role: raise Error(403, f"only {role}s can do this")

def admin(request):
    key = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("X-Admin-Key", "")
    if not key or not secrets.compare_digest(given.encode(), key.encode()): raise Error(403, "admin key required")

STATUSES = ("open", "waiting", "solved", "closed")
PRIORITIES = ("low", "normal", "high")

def visible(viewer, messages):
    """Customers never see internal notes."""
    return messages if viewer.role == "agent" else messages.filter(internal=False)

def message_count(viewer, ticket): return visible(viewer, ticket.messages.all()).count()

def message_counts(viewer, ids):
    rows = visible(viewer, Message.objects.filter(ticket__in=ids)).values("ticket").annotate(n=Count("id")).order_by()
    return {row["ticket"]: row["n"] for row in rows}

def summary(t, count):
    return {"id": t.id, "subject": t.subject, "priority": t.priority, "status": t.status,
            "customer": t.customer.username, "agent": t.agent.username if t.agent else None,
            "message_count": count}

def message_json(m): return {"id": m.id, "author": m.author_name, "text": m.text, "internal": m.internal}

def find_ticket(user, id):
    """Customers only see their own tickets; for others this is a 404."""
    tickets = Ticket.objects.select_related("customer", "agent")
    if user.role == "customer": tickets = tickets.filter(customer=user)
    return tickets.get(id=id)

# --- endpoints

CREDENTIALS = {"username": text(3, 30, "[A-Za-z0-9_-]+"), "password": text(8, 100)}
NOBODY = make_password("nobody")

def account(user): return {"id": user.id, "username": user.username, "role": user.role}

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "register", user=False, atomic=False)      # slow hashing: no lock
def register(request):
    d = read(request, **CREDENTIALS)
    try: user = User.objects.create(username=d["username"], password=make_password(d["password"]), role="customer")
    except IntegrityError: raise Error(409, "username is taken")
    return 201, account(user)

@route("POST", "agents", user=False, atomic=False)
def create_agent(request):
    admin(request)
    d = read(request, **CREDENTIALS)
    try: user = User.objects.create(username=d["username"], password=make_password(d["password"]), role="agent")
    except IntegrityError: raise Error(409, "username is taken")
    return 201, account(user)

@route("DELETE", "agents/<id:id>", user=False)
def delete_agent(request, id):
    admin(request)
    User.objects.get(id=id, role="agent").delete()     # tokens cascade, tickets are unclaimed, messages stay
    return 204, None

@route("POST", "login", user=False, atomic=False)
def login(request):
    d = read(request, username=any_text, password=any_text)
    user = User.objects.filter(username=d["username"]).first()
    ok = check_password(d["password"], user.password if user else NOBODY)
    if not user or not ok: raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token}

@route("POST", "logout")
def logout(request):
    request.token.delete()
    return 204, None

@route("POST", "tickets")
def create_ticket(request):
    require(request, "customer")
    d = read(request, subject=text(1, 120), text=text(1, 5000), priority=(one_of(PRIORITIES), "normal"))
    ticket = Ticket.objects.create(subject=d["subject"], priority=d["priority"], status="open", customer=request.user)
    Message.objects.create(ticket=ticket, author=request.user, author_name=request.user.username, text=d["text"])
    return 201, summary(ticket, 1)

@route("GET", "tickets")
def list_tickets(request):
    p = request.GET
    status, priority, agent, q = p.get("status"), p.get("priority"), p.get("agent"), p.get("q", "")
    if status is not None and status not in STATUSES: raise Error(400, "invalid status")
    if priority is not None and priority not in PRIORITIES: raise Error(400, "invalid priority")
    rank = Case(When(priority="high", then=Value(0)), When(priority="normal", then=Value(1)),
                default=Value(2), output_field=IntegerField())
    order = {"newest": ("-id",), "priority": ("rank", "id")}.get(p.get("sort", "newest"))
    if order is None: raise Error(400, "invalid sort")
    limit = number(p.get("limit", "20"), 1, 100)
    offset = number(p.get("offset", "0"), 0, 2**53)
    viewer = request.user
    tickets = Ticket.objects.all()
    if viewer.role == "customer": tickets = tickets.filter(customer=viewer)
    if status is not None: tickets = tickets.filter(status=status)
    if priority is not None: tickets = tickets.filter(priority=priority)
    if agent is not None: tickets = tickets.filter(agent__username=agent)
    if q:
        pattern = re.escape(q)
        hits = Message.objects.filter(text__iregex=pattern)
        if viewer.role == "customer": hits = hits.filter(internal=False)
        tickets = tickets.filter(Q(subject__iregex=pattern) | Q(id__in=hits.values("ticket")))
    total = tickets.count()
    rows = list(tickets.select_related("customer", "agent").annotate(rank=rank).order_by(*order)[offset:offset + limit])
    counts = message_counts(viewer, [t.id for t in rows])
    return 200, {"total": total, "tickets": [summary(t, counts.get(t.id, 0)) for t in rows]}

@route("GET", "tickets/<id:id>")
def get_ticket(request, id):
    ticket = find_ticket(request.user, id)
    messages = list(visible(request.user, ticket.messages.order_by("id")))
    return 200, {**summary(ticket, len(messages)), "messages": [message_json(m) for m in messages]}

@route("POST", "tickets/<id:id>/messages")
def post_message(request, id):
    ticket = find_ticket(request.user, id)
    d = read(request, text=text(1, 5000), internal=(boolean, False))
    agent = request.user.role == "agent"
    if d["internal"] and not agent: raise Error(403, "customers cannot write internal notes")
    if ticket.status == "closed": raise Error(409, "ticket is closed")
    msg = Message.objects.create(ticket=ticket, author=request.user, author_name=request.user.username,
                                 text=d["text"], internal=d["internal"])
    if not d["internal"]:
        ticket.status = "waiting" if agent else "open"
        ticket.save(update_fields=["status"])
    return 201, message_json(msg)

@route("POST", "tickets/<id:id>/claim")
def claim(request, id):
    require(request, "agent")
    ticket = find_ticket(request.user, id)
    if ticket.agent_id is not None or ticket.status in ("solved", "closed"):
        raise Error(409, "ticket is not available")
    if Ticket.objects.filter(agent=request.user, status__in=("open", "waiting")).count() >= 5:
        raise Error(409, "you already have 5 open tickets")
    ticket.agent = request.user
    ticket.save(update_fields=["agent"])
    return 200, summary(ticket, message_count(request.user, ticket))

@route("POST", "tickets/<id:id>/solve")
def solve(request, id):
    require(request, "agent")
    ticket = find_ticket(request.user, id)
    if ticket.status not in ("open", "waiting"): raise Error(409, "only open or waiting tickets can be solved")
    ticket.status = "solved"
    ticket.save(update_fields=["status"])
    return 200, summary(ticket, message_count(request.user, ticket))

@route("POST", "tickets/<id:id>/close")
def close(request, id):
    ticket = find_ticket(request.user, id)
    if ticket.status == "closed": raise Error(409, "ticket is already closed")
    ticket.status = "closed"
    ticket.save(update_fields=["status"])
    return 200, summary(ticket, message_count(request.user, ticket))

@route("POST", "tickets/<id:id>/rating")
def rate(request, id):
    require(request, "customer")
    ticket = find_ticket(request.user, id)
    d = read(request, stars=integer(1, 5), comment=(text(0, 500), ""))
    if ticket.status not in ("solved", "closed"): raise Error(409, "ticket is not solved or closed")
    if Rating.objects.filter(ticket=ticket).exists(): raise Error(409, "ticket is already rated")
    Rating.objects.create(ticket=ticket, stars=d["stars"], comment=d["comment"])
    return 201, {"stars": d["stars"], "comment": d["comment"]}

@route("GET", "report")
def report(request):
    require(request, "agent")
    counts = dict.fromkeys(STATUSES, 0)
    for row in Ticket.objects.values("status").annotate(n=Count("id")).order_by():
        counts[row["status"]] = row["n"]
    average = Rating.objects.aggregate(avg=Avg("stars"))["avg"]
    per_agent = {row["agent"]: row for row in
                 Ticket.objects.filter(agent__isnull=False).values("agent")
                 .annotate(n=Count("id"), avg=Avg("rating__stars")).order_by()}
    agents = []
    for user in User.objects.filter(role="agent").order_by("username"):
        row = per_agent.get(user.id, {})
        agents.append({"agent": user.username, "tickets": row.get("n", 0), "average_stars": rounded(row.get("avg"))})
    return 200, {**counts, "average_stars": rounded(average), "agents": agents}

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```