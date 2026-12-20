```python
import csv, datetime, hashlib, io, json, os, re, secrets, sys, traceback
from contextlib import nullcontext
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
os.makedirs(DATADIR, exist_ok=True)
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=1 << 20,
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}},
)
django.setup()

from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import connection, models, transaction
from django.http import HttpResponse, JsonResponse
from django.urls import path, register_converter

# --- models

class Employee(models.Model):
    name = models.CharField(max_length=80)
    email = models.CharField(max_length=100, unique=True)
    manager = models.ForeignKey("self", models.SET_NULL, null=True, related_name="reports")
    days = models.IntegerField()
    key_hash = models.CharField(max_length=64, unique=True)

class Holiday(models.Model):
    date = models.DateField(primary_key=True)

class Leave(models.Model):
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="leaves")
    type = models.CharField(max_length=10)
    from_date = models.DateField()
    to_date = models.DateField()
    days = models.IntegerField()
    comment = models.CharField(max_length=500, default="")
    status = models.CharField(max_length=10)
    decided_by = models.CharField(max_length=80, null=True)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

class Num:
    """Ids: digits only. Other text reaches the view as a string and gives 400; huge numbers give 404."""
    regex = "[^/]+"
    def to_python(self, value):
        if not re.fullmatch("[0-9]+", value): return value
        digits = value.lstrip("0") or "0"
        return int(digits) if len(digits) <= 18 else 0
    def to_url(self, value): return str(value)
register_converter(Num, "num")

ROUTES, urlpatterns = {}, []

def route(method, url, auth=None, atomic=True):
    """auth: None (public), 'hr' (X-Admin-Key), 'employee' (X-Api-Key), 'either' (HR or employee).
    The view returns (status, data) or an HttpResponse. Writes run in one transaction."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, auth, atomic and method != "GET"
        return view
    return add

def is_admin(request):
    return bool(ADMIN_KEY) and secrets.compare_digest(sha(request.headers.get("X-Admin-Key", "")), sha(ADMIN_KEY))

def employee_by_key(request):
    return Employee.objects.filter(key_hash=sha(request.headers.get("X-Api-Key", ""))).first()

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        if not isinstance(kw.get("id", 0), int): raise Error(400, "invalid id")
        view, auth, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        request.is_hr = auth in ("hr", "either") and is_admin(request)
        request.employee = None
        if auth == "hr" and not request.is_hr: raise Error(403, "HR key required")
        if auth in ("employee", "either") and not request.is_hr:
            request.employee = employee_by_key(request)
            if request.employee is None: raise Error(401, "valid API key required")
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
    return JsonResponse(data, status=status, safe=False)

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
def nullable(check): return lambda v: v is None or check(v)

def parse_date(v):
    if not isinstance(v, str) or not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", v): return None
    try: return datetime.date.fromisoformat(v)
    except ValueError: return None

def is_date(v): return parse_date(v) is not None

def year_param(request):
    v = request.GET.get("year", "")
    if not re.fullmatch("[0-9]{4}", v) or int(v) < 1: raise Error(400, "year is required, e.g. 2031")
    return int(v)

def business_days(first, last, holidays):
    total, day = 0, first
    while day <= last:
        if day.weekday() < 5 and day not in holidays: total += 1
        day += datetime.timedelta(days=1)
    return total

ACTIVE = ("pending", "approved")
STATUSES = ("pending", "approved", "rejected", "cancelled")
TYPES = ("vacation", "unpaid", "sick")
MAX_ID = 2**63 - 1

def employee_json(e):
    return {"id": e.id, "name": e.name, "email": e.email, "manager_id": e.manager_id, "days": e.days}

def show_request(leave, as_manager=False):
    hidden = as_manager and leave.type == "sick"          # why somebody is sick is private
    return {"id": leave.id, "employee": leave.employee.name, "type": leave.type,
            "from": leave.from_date.isoformat(), "to": leave.to_date.isoformat(), "days": leave.days,
            "comment": None if hidden else leave.comment, "status": leave.status, "decided_by": leave.decided_by}

def list_requests(request, qs, as_manager=False):
    status, kind = request.GET.get("status"), request.GET.get("type")
    if status is not None:
        if status not in STATUSES: raise Error(400, "invalid status")
        qs = qs.filter(status=status)
    if kind is not None:
        if kind not in TYPES: raise Error(400, "invalid type")
        qs = qs.filter(type=kind)
    return [show_request(r, as_manager) for r in qs.select_related("employee").order_by("from_date", "id")]

def usage(year, employee=None):
    """{employee_id: (taken, pending)} in vacation days of the year."""
    qs = Leave.objects.filter(type="vacation", status__in=ACTIVE, from_date__year=year)
    if employee is not None: qs = qs.filter(employee=employee)
    out = {}
    for emp_id, status, total in qs.values_list("employee_id", "status").annotate(total=models.Sum("days")):
        taken, pending = out.get(emp_id, (0, 0))
        if status == "approved": taken = total
        else: pending = total
        out[emp_id] = (taken, pending)
    return out

def cell(v):
    """Excel would run a text starting with = + - @ as a formula, so such text gets a quote in front."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v

# --- employees

@route("POST", "employees", auth="hr")
def create_employee(request):
    d = read(request, name=text(1, 80), email=text(3, 100, "(?s).*@.*"),
             manager_id=(nullable(integer(1, MAX_ID)), None), days=integer(0, 60))
    if d["manager_id"] is not None and not Employee.objects.filter(id=d["manager_id"]).exists():
        raise Error(400, "unknown manager")
    if Employee.objects.filter(email=d["email"]).exists(): raise Error(409, "email is already used")
    key = secrets.token_urlsafe(32)
    emp = Employee.objects.create(name=d["name"], email=d["email"], manager_id=d["manager_id"],
                                  days=d["days"], key_hash=sha(key))
    return 201, {**employee_json(emp), "api_key": key}

@route("GET", "employees", auth="hr")
def list_employees(request):
    qs = Employee.objects.all()
    q = request.GET.get("q")
    if q is not None: qs = qs.filter(name__iregex=re.escape(q))
    return 200, [employee_json(e) for e in qs.order_by("name", "id")]

@route("PATCH", "employees/<num:id>", auth="hr")
def patch_employee(request, id):
    emp = Employee.objects.get(id=id)
    d = read(request, partial=True, manager_id=(nullable(integer(1, MAX_ID)), None), days=integer(0, 60))
    if not d: raise Error(400, "nothing to change: manager_id or days")
    if "manager_id" in d:
        mid = d["manager_id"]
        if mid is not None:
            if not Employee.objects.filter(id=mid).exists(): raise Error(400, "unknown manager")
            cur = mid
            while cur is not None:                       # walk up the chain: no one may manage themselves
                if cur == emp.id: raise Error(409, "nobody may be their own manager")
                cur = Employee.objects.filter(id=cur).values_list("manager_id", flat=True).first()
        emp.manager_id = mid
    if "days" in d: emp.days = d["days"]
    emp.save()
    return 200, employee_json(emp)

@route("POST", "employees/<num:id>/key", auth="hr")
def rotate_key(request, id):
    emp = Employee.objects.get(id=id)
    key = secrets.token_urlsafe(32)
    emp.key_hash = sha(key)
    emp.save(update_fields=["key_hash"])
    return 200, {"api_key": key}

@route("PUT", "holidays/<str:day>", auth="hr")
def put_holiday(request, day):
    d = parse_date(day)
    if d is None: raise Error(400, "invalid date")
    if not Holiday.objects.filter(date=d).exists(): Holiday.objects.create(date=d)
    return 200, {"date": d.isoformat()}

# --- requests

@route("POST", "requests", auth="employee")
def create_leave(request):
    emp = request.employee
    d = read(request, type=lambda v: v in TYPES, comment=(text(0, 500), ""),
             **{"from": is_date, "to": is_date})
    first, last = parse_date(d["from"]), parse_date(d["to"])
    if first > last or first.year != last.year: raise Error(400, "from must not be after to, within one year")
    holidays = set(Holiday.objects.filter(date__range=(first, last)).values_list("date", flat=True))
    days = business_days(first, last, holidays)
    if days < 1: raise Error(400, "no working days in the range")
    if Leave.objects.filter(employee=emp, status__in=ACTIVE, from_date__lte=last, to_date__gte=first).exists():
        raise Error(409, "overlaps another pending or approved request")
    if d["type"] == "vacation":
        taken, pending = usage(first.year, emp).get(emp.id, (0, 0))
        if taken + pending + days > emp.days: raise Error(409, "not enough vacation days left")
    leave = Leave.objects.create(employee=emp, type=d["type"], from_date=first, to_date=last, days=days,
                                 comment=d["comment"], status="approved" if d["type"] == "sick" else "pending")
    return 201, show_request(leave)

@route("GET", "requests", auth="employee")
def my_requests(request):
    return 200, list_requests(request, Leave.objects.filter(employee=request.employee))

@route("GET", "team/requests", auth="employee")
def team_requests(request):
    return 200, list_requests(request, Leave.objects.filter(employee__manager=request.employee), as_manager=True)

@route("POST", "requests/<num:id>/decision", auth="either")
def decide(request, id):
    leave = Leave.objects.select_related("employee").get(id=id)
    if request.is_hr: by = "HR"
    elif request.employee is not None and leave.employee.manager_id == request.employee.id: by = request.employee.name
    else: raise Error(403, "only the manager or HR decides")
    d = read(request, approve=boolean)
    if leave.status != "pending": raise Error(409, "request is not pending")
    leave.status = "approved" if d["approve"] else "rejected"
    leave.decided_by = by
    leave.save()
    return 200, show_request(leave, as_manager=not request.is_hr)

@route("POST", "requests/<num:id>/cancel", auth="employee")
def cancel(request, id):
    leave = Leave.objects.select_related("employee").get(id=id)
    if leave.employee_id != request.employee.id: raise Error(403, "not your request")
    if leave.status not in ACTIVE: raise Error(409, "only pending or approved requests can be cancelled")
    leave.status = "cancelled"
    leave.save()
    return 200, show_request(leave)

# --- overview

@route("GET", "me", auth="employee")
def me(request):
    year = year_param(request)
    e = request.employee
    taken, pending = usage(year, e).get(e.id, (0, 0))
    return 200, {**employee_json(e), "taken": taken, "pending": pending, "remaining": e.days - taken - pending}

@route("GET", "report.csv", auth="hr")
def report(request):
    year = year_param(request)
    totals = usage(year)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["name", "email", "days", "taken", "pending", "remaining"])
    for e in Employee.objects.order_by("name", "id"):
        taken, pending = totals.get(e.id, (0, 0))
        writer.writerow([cell(e.name), cell(e.email), e.days, taken, pending, e.days - taken - pending])
    return HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")

@route("GET", "health")
def health(request): return 200, {"ok": True}

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```