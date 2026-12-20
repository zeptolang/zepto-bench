```python
import hashlib, hmac, json, os, re, secrets, sys, traceback
from contextlib import nullcontext
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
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
from django.urls import path

# --- models

class User(models.Model):
    name = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=200)
    role = models.CharField(max_length=10)
    deleted = models.BooleanField(default=False)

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
    author = models.ForeignKey(User, models.CASCADE, related_name="written_messages")
    text = models.TextField()
    internal = models.BooleanField(default=False)

class Rating(models.Model):
    ticket = models.OneToOneField(Ticket, models.CASCADE, related_name="rating")
    stars = models.IntegerField()
    comment = models.CharField(max_length=500)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

ROUTES, urlpatterns = {}, []

def route(method, url, auth="any", atomic=None):
    """auth: 'public', 'any', 'agent' or 'customer'. The view returns (status, data) or an HttpResponse.
    Methods other than GET run in one transaction unless atomic=False."""
    def add(view):
        if url not in ROUTES:
            urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        use_tx = (method != "GET") if atomic is None else atomic
        ROUTES.setdefault(url, {})[method] = view, auth, use_tx
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, auth, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        if auth != "public":
            request.token_hash = sha(request.headers.get("Authorization", "").removeprefix("Bearer "))
            token = Token.objects.select_related("user").filter(hash=request.token_hash, user__deleted=False).first()
            if not token: raise Error(401, "log in first")
            if auth in ("agent", "customer") and token.user.role != auth: raise Error(403, "not allowed for your role")
            request.user = token.user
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
        if name in data:
            if not check(data[name]): raise Error(400, f"missing or invalid: {name}")
            out[name] = data[name]
        elif default is REQUIRED: raise Error(400, f"missing or invalid: {name}")
        else: out[name] = default
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi
def boolean(v): return isinstance(v, bool)
def one_of(options): return lambda v: isinstance(v, str) and v in options

def number(params, name, default, lo, hi):
    raw = params.get(name, str(default))
    if not re.fullmatch(r"[0-9]{1,15}", raw) or not lo <= int(raw) <= hi: raise Error(400, f"invalid {name}")
    return int(raw)

def check_admin(request):
    given = request.headers.get("X-Admin-Key", "")
    if not ADMIN_KEY or not hmac.compare_digest(given.encode(), ADMIN_KEY.encode()):
        raise Error(403, "admin key required")

PRIORITIES = ("low", "normal", "high")
STATUSES = ("open", "waiting", "solved", "closed")
USERNAME = text(3, 30, "[A-Za-z0-9_-]+")
CREDENTIALS = {"username": USERNAME, "password": text(8, 100)}
NOBODY = make_password("nobody")

# --- accounts

def account(user): return {"id": user.id, "username": user.name, "role": user.role}

def new_account(d, role):
    try: return User.objects.create(name=d["username"], password=make_password(d["password"]), role=role)
    except IntegrityError: raise Error(409, "username is taken")

@route("GET", "health", auth="public")
def health(request): return 200, {"ok": True}

@route("POST", "register", auth="public", atomic=False)
def register(request):
    return 201, account(new_account(read(request, **CREDENTIALS), "customer"))

@route("POST", "agents", auth="public", atomic=False)
def create_agent(request):
    check_admin(request)
    return 201, account(new_account(read(request, **CREDENTIALS), "agent"))

@route("DELETE", "agents/<int:id>", auth="public")
def delete_agent(request, id):
    check_admin(request)
    agent = User.objects.get(id=id, role="agent", deleted=False)
    Token.objects.filter(user=agent).delete()
    Ticket.objects.filter(agent=agent).update(agent=None)
    agent.deleted = True
    agent.save(update_fields=["deleted"])
    return 204, None

@route("POST", "login", auth="public", atomic=False)
def login(request):
    d = read(request, **CREDENTIALS)
    user = User.objects.filter(name=d["username"], deleted=False).first()
    ok = check_password(d["password"], user.password if user else NOBODY)
    if not ok or user is None: raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token}

@route("POST", "logout")
def logout(request):
    Token.objects.filter(hash=request.token_hash).delete()
    return 204, None

# --- tickets

def visible(request, id):
    tickets = Ticket.objects.select_related("customer", "agent")
    if request.user.role == "customer": tickets = tickets.filter(customer=request.user)
    return tickets.get(id=id)

def public_messages(user, ticket):
    msgs = ticket.messages.select_related("author").order_by("id")
    return msgs if user.role == "agent" else msgs.filter(internal=False)

def ticket_json(t, count):
    return {"id": t.id, "subject": t.subject, "priority": t.priority, "status": t.status,
            "customer": t.customer.name, "agent": t.agent.name if t.agent else None, "message_count": count}

def message_json(m):
    return {"id": m.id, "author": m.author.name, "text": m.text, "internal": m.internal}

@route("POST", "tickets", auth="customer")
def create_ticket(request):
    d = read(request, subject=text(1, 120), text=text(1, 5000), priority=(one_of(PRIORITIES), "normal"))
    ticket = Ticket.objects.create(subject=d["subject"], priority=d["priority"], status="open", customer=request.user)
    Message.objects.create(ticket=ticket, author=request.user, text=d["text"])
    return 201, ticket_json(ticket, 1)

@route("GET", "tickets")
def list_tickets(request):
    q = request.GET
    agent_view = request.user.role == "agent"
    tickets = Ticket.objects.select_related("customer", "agent")
    if not agent_view: tickets = tickets.filter(customer=request.user)
    if "status" in q:
        if q["status"] not in STATUSES: raise Error(400, "invalid status")
        tickets = tickets.filter(status=q["status"])
    if "priority" in q:
        if q["priority"] not in PRIORITIES: raise Error(400, "invalid priority")
        tickets = tickets.filter(priority=q["priority"])
    if "agent" in q:
        if not USERNAME(q["agent"]): raise Error(400, "invalid agent")
        tickets = tickets.filter(agent__name=q["agent"])
    if "q" in q:
        pattern = re.escape(q["q"])
        hits = Message.objects.filter(text__iregex=pattern)
        if not agent_view: hits = hits.filter(internal=False)
        tickets = tickets.filter(models.Q(subject__iregex=pattern) | models.Q(id__in=hits.values("ticket_id")))
    sort = q.get("sort", "newest")
    if sort == "newest": order = ("-id",)
    elif sort == "priority":
        tickets = tickets.annotate(prio_rank=models.Case(
            models.When(priority="high", then=models.Value(0)),
            models.When(priority="normal", then=models.Value(1)),
            default=models.Value(2), output_field=models.IntegerField()))
        order = ("prio_rank", "id")
    else: raise Error(400, "invalid sort")
    limit = number(q, "limit", 20, 1, 100)
    offset = number(q, "offset", 0, 0, 10**15)
    total = tickets.count()
    page = list(tickets.order_by(*order)[offset:offset + limit])
    tally = dict(Message.objects.filter(ticket__in=[t.id for t in page])
                 .filter(**({} if agent_view else {"internal": False}))
                 .values("ticket_id").annotate(n=models.Count("id")).values_list("ticket_id", "n"))
    return 200, {"total": total, "tickets": [ticket_json(t, tally.get(t.id, 0)) for t in page]}

@route("GET", "tickets/<int:id>")
def get_ticket(request, id):
    t = visible(request, id)
    msgs = list(public_messages(request.user, t))
    return 200, {**ticket_json(t, len(msgs)), "messages": [message_json(m) for m in msgs]}

@route("POST", "tickets/<int:id>/messages")
def post_message(request, id):
    t = visible(request, id)
    d = read(request, text=text(1, 5000), internal=(boolean, False))
    agent = request.user.role == "agent"
    if d["internal"] and not agent: raise Error(403, "only agents write internal notes")
    if t.status == "closed": raise Error(409, "ticket is closed")
    m = Message.objects.create(ticket=t, author=request.user, text=d["text"], internal=d["internal"])
    if not d["internal"]:
        t.status = "waiting" if agent else "open"
        t.save(update_fields=["status"])
    return 201, message_json(m)

@route("POST", "tickets/<int:id>/claim", auth="agent")
def claim(request, id):
    t = Ticket.objects.select_related("customer", "agent").get(id=id)
    if t.agent_id is not None or t.status in ("solved", "closed"): raise Error(409, "ticket cannot be claimed")
    if Ticket.objects.filter(agent=request.user, status__in=("open", "waiting")).count() >= 5:
        raise Error(409, "you already have 5 open tickets")
    t.agent = request.user
    t.save(update_fields=["agent"])
    return 200, ticket_json(t, public_messages(request.user, t).count())

@route("POST", "tickets/<int:id>/solve", auth="agent")
def solve(request, id):
    t = Ticket.objects.select_related("customer", "agent").get(id=id)
    if t.status not in ("open", "waiting"): raise Error(409, "ticket cannot be solved")
    t.status = "solved"
    t.save(update_fields=["status"])
    return 200, ticket_json(t, public_messages(request.user, t).count())

@route("POST", "tickets/<int:id>/close")
def close(request, id):
    t = visible(request, id)
    if t.status == "closed": raise Error(409, "ticket is already closed")
    t.status = "closed"
    t.save(update_fields=["status"])
    return 200, ticket_json(t, public_messages(request.user, t).count())

@route("POST", "tickets/<int:id>/rating", auth="customer")
def rate(request, id):
    t = visible(request, id)
    d = read(request, stars=integer(1, 5), comment=(text(0, 500), ""))
    if t.status not in ("solved", "closed"): raise Error(409, "ticket is not solved")
    if Rating.objects.filter(ticket=t).exists(): raise Error(409, "already rated")
    Rating.objects.create(ticket=t, stars=d["stars"], comment=d["comment"])
    return 201, {"stars": d["stars"], "comment": d["comment"]}

def average(value): return None if value is None else round(value, 2)

@route("GET", "report", auth="agent")
def report(request):
    per = dict(Ticket.objects.values("status").annotate(n=models.Count("id")).values_list("status", "n"))
    overall = Rating.objects.aggregate(a=models.Avg("stars"))["a"]
    tally = dict(Ticket.objects.filter(agent__isnull=False).values("agent")
                 .annotate(n=models.Count("id")).values_list("agent", "n"))
    stars = dict(Rating.objects.filter(ticket__agent__isnull=False).values("ticket__agent")
                 .annotate(a=models.Avg("stars")).values_list("ticket__agent", "a"))
    agents = [{"agent": u.name, "tickets": tally.get(u.id, 0), "average_stars": average(stars.get(u.id))}
              for u in User.objects.filter(role="agent", deleted=False).order_by("name")]
    return 200, {"open": per.get("open", 0), "waiting": per.get("waiting", 0),
                 "solved": per.get("solved", 0), "closed": per.get("closed", 0),
                 "average_stars": average(overall), "agents": agents}

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```