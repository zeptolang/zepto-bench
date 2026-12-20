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
from django.http import HttpResponse, JsonResponse
from django.urls import path

# --- models

SKILLS = ("bar", "kitchen", "till")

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
    start = models.BigIntegerField()          # minutes since 1970-01-01, naive
    end = models.BigIntegerField()
    skill = models.CharField(max_length=10)
    places = models.IntegerField()
    published = models.BooleanField(default=False)

class Assignment(models.Model):
    shift = models.ForeignKey(Shift, models.CASCADE)
    user = models.ForeignKey(Person, models.CASCADE)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["shift", "user"], name="one_place_each")]

class Offer(models.Model):
    shift = models.ForeignKey(Shift, models.CASCADE)
    maker = models.ForeignKey(Person, models.CASCADE, related_name="made_offers")
    target = models.ForeignKey(Person, models.CASCADE, null=True, related_name="received_offers")
    status = models.CharField(max_length=10)  # open / accepted

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

ROUTES, urlpatterns = {}, []

def route(method, url, who="any", atomic=True):
    """who: public, any, manager or employee. The view returns (status, data) or an HttpResponse.
    Non-GET views run in one transaction; atomic=False is for slow work such as hashing."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, who, atomic and method != "GET"
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, who, atomic = methods[request.method]
        request.body                                  # read it before the transaction takes the write lock
        if who != "public":
            token = Token.objects.select_related("user").filter(
                hash=sha(request.headers.get("Authorization", "").removeprefix("Bearer ")), user__active=True).first()
            if not token: raise Error(401, "log in first")
            if who in ("manager", "employee") and token.user.role != who: raise Error(403, "not allowed")
            request.user, request.token = token.user, token
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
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
        if name not in data:
            if default is REQUIRED: raise Error(400, f"missing: {name}")
            out[name] = default
        elif not check(data[name]): raise Error(400, f"invalid: {name}")
        else: out[name] = data[name]
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi      # a bool is no int
def boolean(v): return isinstance(v, bool)
def nullable(check): return lambda v: v is None or check(v)
def one_of(*options): return lambda v: isinstance(v, str) and v in options
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(check(x) for x in v)

def flag(q, name):
    value = q.get(name, "false")
    if value not in ("true", "false"): raise Error(400, f"invalid {name}")
    return value == "true"

EPOCH = datetime(1970, 1, 1)
DAY, WEEK, REST = 1440, 10080, 480                  # minutes; REST is 8 hours

def minutes_of(dt): return (dt - EPOCH) // timedelta(minutes=1)

def stamp(m):
    d = EPOCH + timedelta(minutes=m)
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}T{d.hour:02d}:{d.minute:02d}"

STAMP = text(16, 16, "[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")

def parse_stamp(s):
    try: return minutes_of(datetime.strptime(s, "%Y-%m-%dT%H:%M"))
    except ValueError: raise Error(400, "invalid time")

def parse_day(s):
    if not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s): raise Error(400, "invalid day")
    try: return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError: raise Error(400, "invalid day")

def day_start(d): return minutes_of(datetime.combine(d, time()))

def week_of(m):
    """Minute of Monday 00:00 of the week that contains minute m."""
    day = (EPOCH + timedelta(minutes=m)).date()
    return day_start(day - timedelta(days=day.weekday()))

def person_json(p):
    return {"id": p.id, "username": p.username, "role": p.role, "skills": p.skills, "active": p.active}

def show(shifts):
    people = {}
    rows = Assignment.objects.filter(shift_id__in=[s.id for s in shifts]).values_list("shift_id", "user__username")
    for sid, name in rows: people.setdefault(sid, []).append(name)
    return [{"id": s.id, "start": stamp(s.start), "end": stamp(s.end), "skill": s.skill, "places": s.places,
             "published": s.published, "people": sorted(people.get(s.id, []))} for s in shifts]

def offer_json(o):
    return {"id": o.id, "shift_id": o.shift_id, "from": o.maker.username,
            "to": o.target.username if o.target else None, "status": o.status}

def visible_shift(request, id):
    shifts = Shift.objects.all() if request.user.role == "manager" else Shift.objects.filter(published=True)
    return shifts.get(id=id)

def visible_offer(request, id):
    o = Offer.objects.select_related("maker", "target").get(id=id)
    if o.maker_id != request.user.id and o.target_id not in (None, request.user.id): raise Error(404, "not found")
    return o

def seat(user, shift):
    """Puts user into the shift under the rules for taking a shift."""
    if shift.skill not in user.skills: raise Error(403, "you lack the skill for this shift")
    if Assignment.objects.filter(shift=shift, user=user).exists(): raise Error(409, "you are already in this shift")
    if Assignment.objects.filter(shift=shift).count() >= shift.places: raise Error(409, "no free place")
    others = list(Assignment.objects.filter(user=user).values_list("shift__start", "shift__end"))
    for s, e in others:
        if shift.start < e + REST and s < shift.end + REST: raise Error(409, "less than 8 hours between shifts")
    week = week_of(shift.start)
    worked = sum(e - s for s, e in others if week <= s < week + WEEK)
    if worked + shift.end - shift.start > 40 * 60: raise Error(409, "more than 40 hours in a week")
    Assignment.objects.create(shift=shift, user=user)

# --- endpoints

NOBODY = make_password("nobody")
USERNAME = text(3, 30, "[A-Za-z0-9]+")

@route("GET", "health", who="public")
def health(request): return 200, {"ok": True}

@route("POST", "login", who="public", atomic=False)
def login(request):
    d = read(request, username=text(0, 1000), password=text(0, 1000))
    user = Person.objects.filter(username=d["username"], active=True).first()
    if not check_password(d["password"], user.password if user else NOBODY):
        raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    Token.objects.create(hash=sha(token), user=user)
    return 200, {"token": token, "role": user.role}

@route("POST", "logout")
def logout(request):
    request.token.delete()
    return 204, None

@route("POST", "people", who="manager", atomic=False)
def create_person(request):
    d = read(request, username=USERNAME, password=text(8, 100),
             role=one_of("manager", "employee"), skills=(items(one_of(*SKILLS), 0, 100), []))
    hashed = make_password(d["password"])                  # slow: outside the write lock
    try:
        with transaction.atomic():
            p = Person.objects.create(username=d["username"], password=hashed, role=d["role"],
                                      skills=sorted(set(d["skills"])))
    except IntegrityError: raise Error(409, "username is taken")
    return 201, person_json(p)

@route("GET", "people", who="manager")
def list_people(request):
    return 200, [person_json(p) for p in Person.objects.order_by("username")]

@route("PATCH", "people/<int:id>", who="manager")
def patch_person(request, id):
    p = Person.objects.get(id=id)
    d = read(request, active=boolean)
    if d["active"] and not p.active: p.active = True
    elif not d["active"] and p.active:
        if p.role == "manager" and not Person.objects.filter(role="manager", active=True).exclude(id=p.id).exists():
            raise Error(409, "the last active manager cannot be deactivated")
        p.active = False
        Token.objects.filter(user=p).delete()
        Assignment.objects.filter(user=p).delete()
        Offer.objects.filter(status="open").filter(models.Q(maker=p) | models.Q(target=p)).delete()
    p.save()
    return 200, person_json(p)

@route("POST", "shifts", who="manager")
def create_shift(request):
    d = read(request, start=STAMP, end=STAMP, skill=one_of(*SKILLS), places=integer(1, 20))
    start, end = parse_stamp(d["start"]), parse_stamp(d["end"])
    if start % 15 or end % 15 or not 60 <= end - start <= 720:
        raise Error(400, "start and end must be quarter hours, the shift lasts 1 to 12 hours")
    shift = Shift.objects.create(start=start, end=end, skill=d["skill"], places=d["places"])
    return 201, show([shift])[0]

@route("GET", "shifts")
def list_shifts(request):
    q = request.GET
    sort = q.get("sort", "start")
    if sort not in ("start", "-start"): raise Error(400, "invalid sort")
    shifts = Shift.objects.all()
    if request.user.role != "manager": shifts = shifts.filter(published=True)
    if "from" in q: shifts = shifts.filter(start__gte=day_start(parse_day(q["from"])))
    if "to" in q: shifts = shifts.filter(start__lt=day_start(parse_day(q["to"])) + DAY)
    if "skill" in q:
        if q["skill"] not in SKILLS: raise Error(400, "invalid skill")
        shifts = shifts.filter(skill=q["skill"])
    free, mine = flag(q, "free"), flag(q, "mine")
    if mine: shifts = shifts.filter(assignment__user=request.user)
    shifts = shifts.order_by(*(("-start", "-id") if sort == "-start" else ("start", "id")))
    out = show(list(shifts))
    if free: out = [s for s in out if len(s["people"]) < s["places"]]
    return 200, out

@route("GET", "shifts/<int:id>")
def get_shift(request, id):
    return 200, show([visible_shift(request, id)])[0]

@route("POST", "shifts/<int:id>/publish", who="manager")
def publish_shift(request, id):
    shift = Shift.objects.get(id=id)
    shift.published = True
    shift.save()
    return 200, show([shift])[0]

@route("DELETE", "shifts/<int:id>", who="manager")
def delete_shift(request, id):
    Shift.objects.get(id=id).delete()
    return 204, None

@route("POST", "shifts/<int:id>/take", who="employee")
def take_shift(request, id):
    shift = visible_shift(request, id)
    seat(request.user, shift)
    return 200, show([shift])[0]

@route("GET", "hours", who="manager")
def hours(request):
    if "week" not in request.GET: raise Error(400, "week is required")
    start = week_of(day_start(parse_day(request.GET["week"])))
    totals = {}
    rows = Assignment.objects.filter(shift__start__gte=start, shift__start__lt=start + WEEK).values_list(
        "user__username", "shift__start", "shift__end")
    for name, s, e in rows:
        n, m = totals.get(name, (0, 0))
        totals[name] = (n + 1, m + e - s)
    people = Person.objects.filter(role="employee", active=True).order_by("username")
    return 200, [{"username": p.username, "shifts": totals.get(p.username, (0, 0))[0],
                  "hours": totals.get(p.username, (0, 0))[1] / 60} for p in people]

@route("POST", "shifts/<int:id>/offer", who="employee")
def make_offer(request, id):
    shift = visible_shift(request, id)
    d = read(request, to=(nullable(text(1, 30, "[A-Za-z0-9]+")), None))
    target = None
    if d["to"] is not None:
        target = Person.objects.filter(username=d["to"], role="employee", active=True).exclude(
            id=request.user.id).first()
        if target is None: raise Error(400, "no such colleague")
    if not Assignment.objects.filter(shift=shift, user=request.user).exists():
        raise Error(409, "you are not in this shift")
    if Offer.objects.filter(shift=shift, maker=request.user, status="open").exists():
        raise Error(409, "you already have an open offer for this shift")
    o = Offer.objects.create(shift=shift, maker=request.user, target=target, status="open")
    return 201, offer_json(o)

@route("GET", "offers", who="employee")
def list_offers(request):
    me = request.user
    offers = Offer.objects.select_related("maker", "target").filter(status="open").filter(
        models.Q(maker=me) | models.Q(target=me) | models.Q(target__isnull=True)).order_by("id")
    return 200, [offer_json(o) for o in offers]

@route("POST", "offers/<int:id>/accept", who="employee")
def accept_offer(request, id):
    o = visible_offer(request, id)
    if o.maker_id == request.user.id: raise Error(409, "that is your own offer")
    if o.status != "open": raise Error(409, "offer is not open")
    shift = o.shift
    if not Assignment.objects.filter(shift=shift, user_id=o.maker_id).delete()[0]:
        raise Error(409, "the maker is no longer in the shift")
    seat(request.user, shift)
    o.status = "accepted"
    o.save()
    return 200, offer_json(o)

@route("DELETE", "offers/<int:id>", who="employee")
def withdraw_offer(request, id):
    o = visible_offer(request, id)
    if o.maker_id != request.user.id: raise Error(403, "not your offer")
    if o.status != "open": raise Error(409, "offer is not open")
    o.delete()
    return 204, None

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    if not Person.objects.filter(username="admin").exists():
        Person.objects.create(username="admin", role="manager",
                              password=make_password(os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(16)))
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```