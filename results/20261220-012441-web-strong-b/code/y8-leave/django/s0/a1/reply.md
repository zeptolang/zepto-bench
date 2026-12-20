```python
import csv, hashlib, io, json, os, re, secrets, sys, traceback
from contextlib import nullcontext
from datetime import date, timedelta
import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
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
from django.db import IntegrityError, connection, models, transaction
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.urls import path

# --- models

class Employee(models.Model):
    name = models.CharField(max_length=80)
    email = models.CharField(max_length=100, unique=True)
    manager = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="reports")
    days = models.IntegerField()
    key_hash = models.CharField(max_length=64, unique=True, null=True)

class Holiday(models.Model):
    day = models.DateField(unique=True)

class LeaveRequest(models.Model):
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="leave_requests")
    type = models.CharField(max_length=10)
    start = models.DateField()
    end = models.DateField()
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

def new_key():
    key = secrets.token_urlsafe(32)
    return key, sha(key)

ROUTES, urlpatterns = {}, []

def route(method, url, auth=None):
    """auth: None (public), "hr" (X-Admin-Key), "employee" (X-Api-Key), "either" (HR or employee)."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, auth
        return view
    return add

def admin_ok(request):
    key = os.environ.get("ADMIN_KEY", "")
    return bool(key) and secrets.compare_digest(request.headers.get("X-Admin-Key", "").encode(), key.encode())

def find_employee(request):
    token = request.headers.get("X-Api-Key", "")
    return Employee.objects.filter(key_hash=sha(token)).first() if token else None

def authenticate(request, auth):
    request.hr = auth in ("hr", "either") and admin_ok(request)
    request.employee = None
    if auth == "hr" and not request.hr: raise Error(403, "HR key required")
    if auth in ("employee", "either"):
        request.employee = find_employee(request)
        if request.employee is None and not request.hr: raise Error(401, "log in first")

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, auth = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        with transaction.atomic() if request.method != "GET" else nullcontext():
            authenticate(request, auth)
            result = view(request, **kw)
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
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi
def nullable(check): return lambda v: v is None or check(v)
def boolean(v): return isinstance(v, bool)
def one_of(*values): return lambda v: isinstance(v, str) and v in values

def parse_date(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v): return None
    try: return date.fromisoformat(v)
    except ValueError: return None

def valid_date(v): return parse_date(v) is not None

def year_param(request):
    s = request.GET.get("year", "")
    if not re.fullmatch(r"[0-9]{4}", s) or int(s) < 1: raise Error(400, "invalid or missing year")
    return int(s)

def count_days(start, end):
    holidays = set(Holiday.objects.filter(day__range=(start, end)).values_list("day", flat=True))
    days = 0
    for i in range((end - start).days + 1):
        d = start + timedelta(days=i)
        if d.weekday() < 5 and d not in holidays: days += 1
    return days

def vacation_totals(year):
    """(employee_id, status) -> days of vacation requests of that year, for pending and approved."""
    rows = (LeaveRequest.objects.filter(type="vacation", status__in=["approved", "pending"], start__year=year)
            .values_list("employee_id", "status").annotate(t=Sum("days")))
    return {(eid, status): t for eid, status, t in rows}

def employee_json(e):
    return {"id": e.id, "name": e.name, "email": e.email, "manager_id": e.manager_id, "days": e.days}

def request_json(r, manager_view=False):
    comment = None if manager_view and r.type == "sick" else r.comment
    return {"id": r.id, "employee": r.employee.name, "type": r.type, "from": r.start.isoformat(),
            "to": r.end.isoformat(), "days": r.days, "comment": comment, "status": r.status,
            "decided_by": r.decided_by}

# --- endpoints

MANAGER = nullable(integer(1, 2**63 - 1))
DAYS = integer(0, 60)
TYPES = ("vacation", "unpaid", "sick")
STATUSES = ("pending", "approved", "rejected", "cancelled")
REQUEST_FIELDS = {"type": one_of(*TYPES), "from": valid_date, "to": valid_date, "comment": (text(0, 500), "")}

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("POST", "employees", auth="hr")
def create_employee(request):
    d = read(request, name=text(1, 80), email=text(3, 100, "(?s).*@.*"), manager_id=(MANAGER, None), days=DAYS)
    manager = None
    if d["manager_id"] is not None:
        manager = Employee.objects.filter(id=d["manager_id"]).first()
        if manager is None: raise Error(400, "unknown manager")
    key, key_hash = new_key()
    try:
        with transaction.atomic():
            e = Employee.objects.create(name=d["name"], email=d["email"], manager=manager,
                                        days=d["days"], key_hash=key_hash)
    except IntegrityError: raise Error(409, "email is taken")
    return 201, {**employee_json(e), "api_key": key}

@route("GET", "employees", auth="hr")
def list_employees(request):
    q = request.GET.get("q", "")
    found = Employee.objects.filter(name__iregex=re.escape(q)).order_by("name", "id")
    return 200, [employee_json(e) for e in found]

@route("PATCH", "employees/<int:id>", auth="hr")
def patch_employee(request, id):
    e = Employee.objects.get(id=id)
    d = read(request, partial=True, manager_id=MANAGER, days=DAYS)
    if "manager_id" in d:
        manager = None
        if d["manager_id"] is not None:
            manager = Employee.objects.filter(id=d["manager_id"]).first()
            if manager is None: raise Error(400, "unknown manager")
            cur, seen = manager, set()
            while cur is not None:
                if cur.id == e.id: raise Error(409, "a manager cannot report to themselves")
                if cur.id in seen: break
                seen.add(cur.id)
                cur = cur.manager
        e.manager = manager
    if "days" in d: e.days = d["days"]
    e.save()
    return 200, employee_json(e)

@route("POST", "employees/<int:id>/key", auth="hr")
def rotate_key(request, id):
    e = Employee.objects.get(id=id)
    key, e.key_hash = new_key()
    e.save(update_fields=["key_hash"])
    return 200, {"api_key": key}

@route("PUT", "holidays/<str:day>", auth="hr")
def put_holiday(request, day):
    d = parse_date(day)
    if d is None: raise Error(400, "invalid date")
    Holiday.objects.get_or_create(day=d)
    return 200, {"date": d.isoformat()}

@route("POST", "requests", auth="employee")
def create_request(request):
    d = read(request, **REQUEST_FIELDS)
    start, end = parse_date(d["from"]), parse_date(d["to"])
    if start > end or start.year != end.year: raise Error(400, "invalid period")
    days = count_days(start, end)
    if days < 1: raise Error(400, "no working days in period")
    emp = request.employee
    open_states = ["pending", "approved"]
    if LeaveRequest.objects.filter(employee=emp, status__in=open_states, start__lte=end, end__gte=start).exists():
        raise Error(409, "overlaps another request")
    if d["type"] == "vacation":
        used = (LeaveRequest.objects.filter(employee=emp, type="vacation", status__in=open_states,
                                            start__year=start.year).aggregate(t=Sum("days"))["t"] or 0)
        if used + days > emp.days: raise Error(409, "not enough vacation days")
    sick = d["type"] == "sick"
    r = LeaveRequest.objects.create(employee=emp, type=d["type"], start=start, end=end, days=days,
                                    comment=d["comment"], status="approved" if sick else "pending",
                                    decided_by=None)
    return 201, request_json(r)

def filtered(qs, request):
    status, kind = request.GET.get("status"), request.GET.get("type")
    if status is not None:
        if status not in STATUSES: raise Error(400, "invalid status")
        qs = qs.filter(status=status)
    if kind is not None:
        if kind not in TYPES: raise Error(400, "invalid type")
        qs = qs.filter(type=kind)
    return qs.order_by("start", "id")

@route("GET", "requests", auth="employee")
def my_requests(request):
    qs = LeaveRequest.objects.select_related("employee").filter(employee=request.employee)
    return 200, [request_json(r) for r in filtered(qs, request)]

@route("GET", "team/requests", auth="employee")
def team_requests(request):
    qs = LeaveRequest.objects.select_related("employee").filter(employee__manager=request.employee)
    return 200, [request_json(r, manager_view=True) for r in filtered(qs, request)]

@route("POST", "requests/<int:id>/decision", auth="either")
def decide(request, id):
    r = LeaveRequest.objects.select_related("employee").get(id=id)
    if request.hr: by = "HR"
    elif request.employee is not None and r.employee.manager_id == request.employee.id: by = request.employee.name
    else: raise Error(403, "not your decision")
    d = read(request, approve=boolean)
    if r.status != "pending": raise Error(409, "not pending")
    r.status = "approved" if d["approve"] else "rejected"
    r.decided_by = by
    r.save(update_fields=["status", "decided_by"])
    return 200, request_json(r, manager_view=not request.hr)

@route("POST", "requests/<int:id>/cancel", auth="employee")
def cancel_request(request, id):
    r = LeaveRequest.objects.select_related("employee").get(id=id)
    if r.employee_id != request.employee.id: raise Error(403, "not your request")
    if r.status not in ("pending", "approved"): raise Error(409, "cannot cancel")
    r.status = "cancelled"
    r.save(update_fields=["status"])
    return 200, request_json(r)

@route("GET", "me", auth="employee")
def me(request):
    year = year_param(request)
    emp = request.employee
    totals = vacation_totals(year)
    taken, pending = totals.get((emp.id, "approved"), 0), totals.get((emp.id, "pending"), 0)
    return 200, {**employee_json(emp), "taken": taken, "pending": pending,
                 "remaining": emp.days - taken - pending}

@route("GET", "report.csv", auth="hr")
def report(request):
    year = year_param(request)
    totals = vacation_totals(year)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["name", "email", "days", "taken", "pending", "remaining"])
    for e in Employee.objects.order_by("name", "id"):
        taken, pending = totals.get((e.id, "approved"), 0), totals.get((e.id, "pending"), 0)
        writer.writerow([e.name, e.email, e.days, taken, pending, e.days - taken - pending])
    return HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```