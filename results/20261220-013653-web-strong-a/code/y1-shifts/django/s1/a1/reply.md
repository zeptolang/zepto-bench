```python
import hashlib, json, os, re, secrets, sys, traceback
from collections import defaultdict
from contextlib import nullcontext
from datetime import datetime, time, timedelta
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=False,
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
from django.db.models import Count, F, Q
from django.http import HttpResponse, JsonResponse
from django.urls import path, register_converter


class Num:
    regex = "[0-9]{1,18}"
    def to_python(self, value): return int(value)
    def to_url(self, value): return str(value)
register_converter(Num, "num")

# --- models

class User(models.Model):
    username = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=200)
    role = models.CharField(max_length=10)
    skills = models.JSONField(default=list)
    active = models.BooleanField(default=True)

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(User, models.CASCADE)

class Shift(models.Model):
    start = models.DateTimeField()
    end = models.DateTimeField()
    skill = models.CharField(max_length=10)
    places = models.IntegerField()
    published = models.BooleanField(default=False)

class Assignment(models.Model):
    shift = models.ForeignKey(Shift, models.CASCADE, related_name="assignments")
    user = models.ForeignKey(User, models.CASCADE, related_name="assignments")
    class Meta:
        constraints = [models.UniqueConstraint(fields=["shift", "user"], name="one_place_each")]

class Offer(models.Model):
    shift = models.ForeignKey(Shift, models.CASCADE)
    sender = models.ForeignKey(User, models.CASCADE, related_name="sent_offers")
    target = models.ForeignKey(User, models.CASCADE, null=True, related_name="received_offers")
    status = models.CharField(max_length=10, default="open")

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
        with transaction.atomic() if atomic else nullcontext():
            if user:                                   # checked inside the transaction, so deactivation cannot race
                token = Token.objects.select_related("user").filter(
                    hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer "))).first()
                if token is None or not token.user.active: raise Error(401, "log in first")
                request.user = token.user
            result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except ObjectDoesNotExist: return error(404, "not found")
    except RequestDataTooBig: return error(413, "body over 1 MB")
    except UnicodeEncodeError: return error(400, "invalid text")
    except IntegrityError: return error(409, "conflict")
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
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def boolean(v): return isinstance(v, bool)
def nullable(check): return lambda v: v is None or check(v)
def one_of(options): return lambda v: isinstance(v, str) and v in options
def skill_list(v): return isinstance(v, list) and all(one_of(SKILLS)(s) for s in v)

DT_RE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}"
DAY_RE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"

def parse_dt(v):
    """Naive datetime for 'YYYY-MM-DDTHH:MM', or None."""
    if not isinstance(v, str) or not re.fullmatch(DT_RE, v): return None
    try: return datetime.strptime(v, "%Y-%m-%dT%H:%M")
    except ValueError: return None

def parse_day(v):
    if not isinstance(v, str) or not re.fullmatch(DAY_RE, v): return None
    try: return datetime.strptime(v, "%Y-%m-%d").date()
    except ValueError: return None

def fmt_dt(d): return d.strftime("%Y-%m-%dT%H:%M")
def quarter(v):
    d = parse_dt(v)
    return d is not None and d.minute % 15 == 0
def week_start(day): return day - timedelta(days=day.weekday())
def mins_between(a, b): return int((b - a).total_seconds() // 60)
def hours_value(mins): return mins // 60 if mins % 60 == 0 else mins / 60

def flag(q, name):
    if name not in q: return False
    if q[name] == "true": return True
    if q[name] == "false": return False
    raise Error(400, f"invalid {name}")

def need(request, role):
    if request.user.role != role: raise Error(403, "not allowed")

ROLES = ("manager", "employee")
SKILLS = ("bar", "kitchen", "till")
REST = timedelta(hours=8)
WEEK_MINUTES = 40 * 60

def show_person(u):
    return {"id": u.id, "username": u.username, "role": u.role, "skills": sorted(set(u.skills)), "active": u.active}

def show_shifts(shifts):
    shifts = list(shifts)
    names = defaultdict(list)
    for sid, name in Assignment.objects.filter(shift__in=shifts).values_list("shift_id", "user__username"):
        names[sid].append(name)
    return [{"id": s.id, "start": fmt_dt(s.start), "end": fmt_dt(s.end), "skill": s.skill, "places": s.places,
             "published": s.published, "people": sorted(names[s.id])} for s in shifts]

def show_offer(o):
    return {"id": o.id, "shift_id": o.shift_id, "from": o.sender.username,
            "to": o.target.username if o.target_id else None, "status": o.status}

def visible_shifts(user):
    found = Shift.objects.all()
    return found if user.role == "manager" else found.filter(published=True)

def join(user, shift):
    """Puts the employee into the shift, or raises the Error that says why not."""
    if shift.skill not in user.skills: raise Error(403, "you lack the skill for this shift")
    if Assignment.objects.filter(shift=shift, user=user).exists(): raise Error(409, "you are already in this shift")
    if Assignment.objects.filter(shift=shift).count() >= shift.places: raise Error(409, "no free place")
    others = list(Shift.objects.filter(assignments__user=user).exclude(id=shift.id))
    for other in others:
        if not (shift.start >= other.end + REST or other.start >= shift.end + REST):
            raise Error(409, "less than 8 hours between shifts")
    monday = datetime.combine(week_start(shift.start.date()), time.min)
    worked = sum(mins_between(s.start, s.end) for s in others if monday <= s.start < monday + timedelta(days=7))
    if worked + mins_between(shift.start, shift.end) > WEEK_MINUTES:
        raise Error(409, "more than 40 hours in a week")

# --- endpoints

CREDENTIALS_USERNAME = text(3, 30, "[A-Za-z0-9]+")
NOBODY = make_password("nobody")

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "login", user=False, atomic=False)      # slow hashing: no lock
def login(request):
    d = read(request, username=text(1, 100), password=text(1, 200))
    user = User.objects.filter(username=d["username"]).first()
    ok = check_password(d["password"], user.password if user else NOBODY)
    if not ok or user is None or not user.active: raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token, "role": user.role}

@route("POST", "logout")
def logout(request):
    Token.objects.filter(hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer "))).delete()
    return 204, None

@route("POST", "people", atomic=False)                 # slow hashing: no lock
def create_person(request):
    need(request, "manager")
    d = read(request, username=CREDENTIALS_USERNAME, password=text(8, 100), role=one_of(ROLES),
             skills=(skill_list, []))
    try:
        user = User.objects.create(username=d["username"], password=make_password(d["password"]),
                                   role=d["role"], skills=sorted(set(d["skills"])), active=True)
    except IntegrityError: raise Error(409, "username is taken")
    return 201, show_person(user)

@route("GET", "people")
def list_people(request):
    need(request, "manager")
    return 200, [show_person(u) for u in User.objects.order_by("username")]

@route("PATCH", "people/<num:id>")
def patch_person(request, id):
    need(request, "manager")
    person = User.objects.get(id=id)
    d = read(request, active=boolean)
    if not d["active"] and person.active:
        if person.role == "manager" and not User.objects.filter(
                role="manager", active=True).exclude(id=person.id).exists():
            raise Error(409, "the last active manager cannot be deactivated")
        Token.objects.filter(user=person).delete()
        Assignment.objects.filter(user=person).delete()
        Offer.objects.filter(Q(sender=person) | Q(target=person), status="open").delete()
    person.active = d["active"]
    person.save()
    return 200, show_person(person)

@route("POST", "shifts")
def create_shift(request):
    need(request, "manager")
    d = read(request, start=quarter, end=quarter, skill=one_of(SKILLS), places=integer(1, 20))
    start, end = parse_dt(d["start"]), parse_dt(d["end"])
    if not 60 <= mins_between(start, end) <= 720: raise Error(400, "a shift lasts 1 to 12 hours")
    shift = Shift.objects.create(start=start, end=end, skill=d["skill"], places=d["places"])
    return 201, show_shifts([shift])[0]

@route("GET", "shifts")
def list_shifts(request):
    q = request.GET
    order = {"start": ("start", "id"), "-start": ("-start", "-id")}.get(q.get("sort", "start"))
    if order is None: raise Error(400, "invalid sort")
    found = visible_shifts(request.user)
    if "from" in q:
        day = parse_day(q["from"])
        if day is None: raise Error(400, "invalid from")
        found = found.filter(start__date__gte=day)
    if "to" in q:
        day = parse_day(q["to"])
        if day is None: raise Error(400, "invalid to")
        found = found.filter(start__date__lte=day)
    if "skill" in q:
        if q["skill"] not in SKILLS: raise Error(400, "invalid skill")
        found = found.filter(skill=q["skill"])
    if flag(q, "mine"):
        found = found.filter(id__in=Assignment.objects.filter(user=request.user).values("shift_id"))
    if flag(q, "free"):
        found = found.annotate(taken=Count("assignments")).filter(taken__lt=F("places"))
    return 200, show_shifts(found.order_by(*order))

@route("GET", "shifts/<num:id>")
def get_shift(request, id):
    return 200, show_shifts([visible_shifts(request.user).get(id=id)])[0]

@route("POST", "shifts/<num:id>/publish")
def publish_shift(request, id):
    need(request, "manager")
    shift = Shift.objects.get(id=id)
    shift.published = True
    shift.save()
    return 200, show_shifts([shift])[0]

@route("DELETE", "shifts/<num:id>")
def delete_shift(request, id):
    need(request, "manager")
    Shift.objects.get(id=id).delete()
    return 204, None

@route("POST", "shifts/<num:id>/take")
def take_shift(request, id):
    need(request, "employee")
    shift = visible_shifts(request.user).get(id=id)
    join(request.user, shift)
    Assignment.objects.create(shift=shift, user=request.user)
    return 200, show_shifts([shift])[0]

@route("GET", "hours")
def hours(request):
    need(request, "manager")
    day = parse_day(request.GET.get("week", ""))
    if day is None: raise Error(400, "week is required")
    start = datetime.combine(week_start(day), time.min)
    end = start + timedelta(days=7)
    totals = defaultdict(lambda: [0, 0])
    for uid, s, e in Assignment.objects.filter(shift__start__gte=start, shift__start__lt=end).values_list(
            "user_id", "shift__start", "shift__end"):
        totals[uid][0] += 1
        totals[uid][1] += mins_between(s, e)
    rows = []
    for u in User.objects.filter(role="employee", active=True).order_by("username"):
        count, mins = totals.get(u.id, [0, 0])
        rows.append({"username": u.username, "shifts": count, "hours": hours_value(mins)})
    return 200, rows

@route("POST", "shifts/<num:id>/offer")
def offer_shift(request, id):
    need(request, "employee")
    shift = visible_shifts(request.user).get(id=id)
    d = read(request, to=(nullable(text(1, 100)), None))
    target = None
    if d["to"] is not None:
        target = User.objects.filter(username=d["to"], role="employee", active=True).exclude(
            id=request.user.id).first()
        if target is None: raise Error(400, "no such employee")
    if not Assignment.objects.filter(shift=shift, user=request.user).exists():
        raise Error(409, "you are not in this shift")
    if Offer.objects.filter(shift=shift, sender=request.user, status="open").exists():
        raise Error(409, "you already offered this shift")
    o = Offer.objects.create(shift=shift, sender=request.user, target=target)
    return 201, show_offer(o)

@route("GET", "offers")
def list_offers(request):
    need(request, "employee")
    me = request.user
    found = Offer.objects.select_related("sender", "target").filter(status="open").filter(
        Q(sender=me) | Q(target=me) | Q(target=None)).order_by("id")
    return 200, [show_offer(o) for o in found]

@route("POST", "offers/<num:id>/accept")
def accept_offer(request, id):
    need(request, "employee")
    me = request.user
    o = Offer.objects.select_related("shift", "sender", "target").get(id=id)
    if not (o.sender_id == me.id or o.target_id in (None, me.id)): raise Error(404, "not found")
    if o.sender_id == me.id or o.status != "open": raise Error(409, "offer cannot be accepted")
    shift = o.shift
    maker = Assignment.objects.filter(shift=shift, user_id=o.sender_id)
    if not maker.exists(): raise Error(409, "the offer is no longer valid")
    maker.delete()
    join(me, shift)
    Assignment.objects.create(shift=shift, user=me)
    o.status = "accepted"
    o.save()
    Offer.objects.filter(shift=shift, sender_id=o.sender_id, status="open").exclude(id=o.id).delete()
    return 200, show_offer(o)

@route("DELETE", "offers/<num:id>")
def delete_offer(request, id):
    need(request, "employee")
    me = request.user
    o = Offer.objects.select_related("sender", "target").get(id=id)
    if not (o.sender_id == me.id or o.target_id in (None, me.id)): raise Error(404, "not found")
    if o.sender_id != me.id: raise Error(403, "not your offer")
    if o.status != "open": raise Error(409, "offer is not open")
    o.delete()
    return 204, None

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    if not User.objects.filter(username="admin").exists():
        User.objects.create(username="admin", role="manager", skills=[], active=True,
                            password=make_password(os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(24)))
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```