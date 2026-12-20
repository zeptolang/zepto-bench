```python
import hashlib, json, os, re, secrets, sys, traceback
from contextlib import nullcontext
from datetime import datetime, time, timedelta
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)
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
from django.urls import path

# --- models

SKILLS = ("bar", "kitchen", "till")
ROLES = ("manager", "employee")

class Person(models.Model):
    username = models.CharField(max_length=30, unique=True)
    password = models.CharField(max_length=200)
    role = models.CharField(max_length=10)
    skills = models.JSONField(default=list)
    active = models.BooleanField(default=True)

class Token(models.Model):
    hash = models.CharField(max_length=64, primary_key=True)
    user = models.ForeignKey(Person, models.CASCADE)

class Shift(models.Model):
    start = models.DateTimeField()
    end = models.DateTimeField()
    skill = models.CharField(max_length=10)
    places = models.IntegerField()
    published = models.BooleanField(default=False)

class Assignment(models.Model):
    shift = models.ForeignKey(Shift, models.CASCADE)
    user = models.ForeignKey(Person, models.CASCADE)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["shift", "user"], name="one_place_per_person")]

class Offer(models.Model):
    shift = models.ForeignKey(Shift, models.CASCADE)
    maker = models.ForeignKey(Person, models.CASCADE, related_name="offers_made")
    target = models.ForeignKey(Person, models.CASCADE, null=True, related_name="offers_received")
    status = models.CharField(max_length=10)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

ROUTES, urlpatterns = {}, []

def route(method, url, role=None, auth=True, atomic=True):
    """The view returns (status, data) or an HttpResponse. Writes run in one transaction."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, auth, role, atomic and method != "GET"
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, auth, role, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        if auth:
            token = Token.objects.select_related("user").filter(
                hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer "))).first()
            if not token or not token.user.active: raise Error(401, "log in first")
            request.user, request.token_hash = token.user, token.hash
        if role and request.user.role != role: raise Error(403, "not allowed")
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

def read(request, partial=False, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body) if request.body.strip() else {}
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
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))
def boolean(v): return isinstance(v, bool)
def nullable(check): return lambda v: v is None or check(v)

def parse_day(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v): return None
    try: return datetime.strptime(v, "%Y-%m-%d")
    except ValueError: return None

def parse_time(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", v): return None
    try: t = datetime.strptime(v, "%Y-%m-%dT%H:%M")
    except ValueError: return None
    return t if t.minute % 15 == 0 else None

def time_ok(v): return parse_time(v) is not None
def skill_ok(v): return v in SKILLS

def day_arg(request, name):
    v = request.GET.get(name)
    if v is None: return None
    d = parse_day(v)
    if d is None: raise Error(400, f"invalid {name}")
    return d

def flag_arg(request, name):
    v = request.GET.get(name, "false")
    if v not in ("true", "false"): raise Error(400, f"invalid {name}")
    return v == "true"

def fmt(t): return t.strftime("%Y-%m-%dT%H:%M")
def minutes(start, end): return (end - start) // timedelta(minutes=1)
def week_start(dt): return (dt - timedelta(days=dt.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
REST = timedelta(hours=8)

def show_person(p):
    return {"id": p.id, "username": p.username, "role": p.role, "skills": p.skills, "active": p.active}

def show(shifts):
    shifts = list(shifts)
    people = {}
    for sid, name in Assignment.objects.filter(shift_id__in=[s.id for s in shifts]).values_list(
            "shift_id", "user__username"):
        people.setdefault(sid, []).append(name)
    return [{"id": s.id, "start": fmt(s.start), "end": fmt(s.end), "skill": s.skill, "places": s.places,
             "published": s.published, "people": sorted(people.get(s.id, []))} for s in shifts]

def show_offer(o):
    return {"id": o.id, "shift_id": o.shift_id, "from": o.maker.username,
            "to": o.target.username if o.target else None, "status": o.status}

def visible(request):
    return Shift.objects.all() if request.user.role == "manager" else Shift.objects.filter(published=True)

def offers_for(user):
    return Offer.objects.select_related("maker", "target", "shift").filter(
        Q(maker=user) | Q(target=user) | Q(target__isnull=True))

def join_checks(user, shift):
    if shift.skill not in user.skills: raise Error(403, "you lack the skill for this shift")
    held = [a.shift for a in Assignment.objects.filter(user=user).select_related("shift")]
    if any(s.id == shift.id for s in held): raise Error(409, "you are already in this shift")
    if Assignment.objects.filter(shift=shift).count() >= shift.places: raise Error(409, "no free place")
    for s in held:
        if shift.start < s.end + REST and s.start < shift.end + REST:
            raise Error(409, "less than 8 hours between shifts")
    monday = week_start(shift.start)
    nxt = monday + timedelta(days=7)
    week = [minutes(shift.start, shift.end)] + [
        minutes(s.start, s.end) for s in held if monday <= s.start < nxt]
    if sum(week) > 40 * 60: raise Error(409, "more than 40 hours in a week")

def deactivate(person):
    if person.role == "manager" and not Person.objects.filter(
            role="manager", active=True).exclude(id=person.id).exists():
        raise Error(409, "the last active manager cannot be deactivated")
    person.active = False
    person.save(update_fields=["active"])
    Token.objects.filter(user=person).delete()
    Assignment.objects.filter(user=person).delete()
    Offer.objects.filter(Q(maker=person) | Q(target=person)).delete()

# --- endpoints

CREDENTIALS = {"username": text(3, 30, "[A-Za-z0-9]+"), "password": text(8, 100)}
NOBODY = make_password("nobody")

@route("GET", "health", auth=False)
def health(request): return 200, {"ok": True}

@route("POST", "login", auth=False, atomic=False)
def login(request):
    d = read(request, **CREDENTIALS)
    user = Person.objects.filter(username=d["username"]).first()
    ok = check_password(d["password"], user.password if user else NOBODY)
    if not (user and user.active and ok): raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token, "role": user.role}

@route("POST", "logout")
def logout(request):
    Token.objects.filter(hash=request.token_hash).delete()
    return 204, None

@route("POST", "people", role="manager", atomic=False)
def create_person(request):
    d = read(request, username=CREDENTIALS["username"], password=CREDENTIALS["password"],
             role=lambda v: v in ROLES, skills=(items(skill_ok, 0, 20), []))
    try:
        p = Person.objects.create(username=d["username"], password=make_password(d["password"]),
                                  role=d["role"], skills=sorted(set(d["skills"])))
    except IntegrityError: raise Error(409, "username is taken")
    return 201, show_person(p)

@route("GET", "people", role="manager")
def list_people(request):
    return 200, [show_person(p) for p in Person.objects.order_by("username")]

@route("PATCH", "people/<int:id>", role="manager")
def patch_person(request, id):
    person = Person.objects.get(id=id)
    d = read(request, partial=True, active=boolean)
    if "active" in d and d["active"] != person.active:
        if d["active"]:
            person.active = True
            person.save(update_fields=["active"])
        else:
            deactivate(person)
    return 200, show_person(person)

@route("POST", "shifts", role="manager")
def create_shift(request):
    d = read(request, start=time_ok, end=time_ok, skill=skill_ok, places=integer(1, 20))
    start, end = parse_time(d["start"]), parse_time(d["end"])
    if not 60 <= minutes(start, end) <= 720: raise Error(400, "a shift lasts 1 to 12 hours")
    shift = Shift.objects.create(start=start, end=end, skill=d["skill"], places=d["places"])
    return 201, show([shift])[0]

@route("GET", "shifts", role=None)
def list_shifts(request):
    qs = visible(request)
    frm, to = day_arg(request, "from"), day_arg(request, "to")
    if frm: qs = qs.filter(start__gte=frm)
    if to: qs = qs.filter(start__lt=to + timedelta(days=1))
    skill = request.GET.get("skill")
    if skill is not None:
        if not skill_ok(skill): raise Error(400, "invalid skill")
        qs = qs.filter(skill=skill)
    if flag_arg(request, "mine"):
        qs = qs.filter(id__in=Assignment.objects.filter(user=request.user).values("shift_id"))
    if flag_arg(request, "free"):
        qs = qs.annotate(taken=Count("assignment")).filter(taken__lt=F("places"))
    sort = request.GET.get("sort", "start")
    if sort not in ("start", "-start"): raise Error(400, "invalid sort")
    qs = qs.order_by("start", "id") if sort == "start" else qs.order_by("-start", "-id")
    return 200, show(qs)

@route("GET", "shifts/<int:id>", role=None)
def get_shift(request, id):
    return 200, show([visible(request).get(id=id)])[0]

@route("POST", "shifts/<int:id>/publish", role="manager")
def publish_shift(request, id):
    shift = Shift.objects.get(id=id)
    shift.published = True
    shift.save(update_fields=["published"])
    return 200, show([shift])[0]

@route("DELETE", "shifts/<int:id>", role="manager")
def delete_shift(request, id):
    Shift.objects.get(id=id).delete()
    return 204, None

@route("POST", "shifts/<int:id>/take", role="employee")
def take_shift(request, id):
    shift = visible(request).get(id=id)
    join_checks(request.user, shift)
    Assignment.objects.create(shift=shift, user=request.user)
    return 200, show([shift])[0]

@route("GET", "hours", role="manager")
def hours(request):
    day = day_arg(request, "week")
    if day is None: raise Error(400, "week is required")
    monday = week_start(day)
    nxt = monday + timedelta(days=7)
    totals = {}
    for uid, s, e in Assignment.objects.filter(shift__start__gte=monday, shift__start__lt=nxt).values_list(
            "user_id", "shift__start", "shift__end"):
        count, mins = totals.get(uid, (0, 0))
        totals[uid] = (count + 1, mins + minutes(s, e))
    rows = []
    for p in Person.objects.filter(role="employee", active=True).order_by("username"):
        count, mins = totals.get(p.id, (0, 0))
        rows.append({"username": p.username, "shifts": count, "hours": mins / 60})
    return 200, rows

@route("POST", "shifts/<int:id>/offer", role="employee")
def create_offer(request, id):
    shift = visible(request).get(id=id)
    d = read(request, to=(nullable(lambda v: isinstance(v, str)), None))
    target = None
    if d["to"] is not None:
        target = Person.objects.filter(username=d["to"], role="employee", active=True).first()
        if not target or target.id == request.user.id: raise Error(400, "invalid to")
    if not Assignment.objects.filter(shift=shift, user=request.user).exists():
        raise Error(409, "you are not in this shift")
    if Offer.objects.filter(shift=shift, maker=request.user, status="open").exists():
        raise Error(409, "you already have an open offer for this shift")
    offer = Offer.objects.create(shift=shift, maker=request.user, target=target, status="open")
    offer = Offer.objects.select_related("maker", "target").get(id=offer.id)
    return 201, show_offer(offer)

@route("GET", "offers", role="employee")
def list_offers(request):
    found = offers_for(request.user).filter(status="open").order_by("id")
    return 200, [show_offer(o) for o in found]

@route("POST", "offers/<int:id>/accept", role="employee")
def accept_offer(request, id):
    offer = offers_for(request.user).get(id=id)
    if offer.maker_id == request.user.id or offer.status != "open":
        raise Error(409, "this offer cannot be accepted by you")
    shift = offer.shift
    if not Assignment.objects.filter(shift=shift, user=offer.maker).delete()[0]:
        raise Error(409, "the maker is no longer in this shift")
    join_checks(request.user, shift)
    Assignment.objects.create(shift=shift, user=request.user)
    offer.status = "accepted"
    offer.save(update_fields=["status"])
    return 200, show_offer(offer)

@route("DELETE", "offers/<int:id>", role="employee")
def delete_offer(request, id):
    offer = offers_for(request.user).get(id=id)
    if offer.maker_id != request.user.id: raise Error(403, "not your offer")
    if offer.status != "open": raise Error(409, "offer is not open")
    offer.delete()
    return 204, None

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    if not Person.objects.filter(username="admin").exists():
        Person.objects.create(username="admin",
                              password=make_password(os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(16)),
                              role="manager", skills=[], active=True)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```