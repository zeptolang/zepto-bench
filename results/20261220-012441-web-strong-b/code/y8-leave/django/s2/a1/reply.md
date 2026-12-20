```python
import csv, hashlib, hmac, io, json, os, re, secrets, sys, traceback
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
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import IntegrityError, connection, models, transaction
from django.http import HttpResponse, JsonResponse
from django.urls import path

# --- models

class Employee(models.Model):
    name = models.CharField(max_length=80)
    email = models.CharField(max_length=100, unique=True)
    manager = models.ForeignKey("self", models.SET_NULL, null=True, related_name="reports")
    days = models.IntegerField()
    api_key_hash = models.CharField(max_length=64, unique=True)

class Holiday(models.Model):
    date = models.DateField(unique=True)

class LeaveRequest(models.Model):
    employee = models.ForeignKey(Employee, models.CASCADE)
    type = models.CharField(max_length=10)
    from_date = models.DateField()
    to_date = models.DateField()
    days = models.IntegerField()
    comment = models.CharField(max_length=500)
    status = models.CharField(max_length=10)
    decided_by = models.CharField(max_length=80, null=True)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

ROUTES, urlpatterns = {}, []

def route(method, url, auth=None, atomic=True):
    """auth: None, "hr" (X-Admin-Key) or "employee" (X-Api-Key). The view returns (status, data) or an HttpResponse.
    Methods other than GET run in one transaction."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, auth, atomic and method != "GET"
        return view
    return add

def is_hr(request):
    key = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("X-Admin-Key", "")
    return bool(key) and hmac.compare_digest(key.encode("utf-8", "surrogatepass"), given.encode("utf-8", "surrogatepass"))

def employee_from_key(request):
    key = request.headers.get("X-Api-Key", "")
    emp = Employee.objects.filter(api_key_hash=sha(key)).first() if key else None
    if emp is None: raise Error(401, "missing or unknown API key")
    return emp

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, auth, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        if auth == "hr" and not is_hr(request): raise Error(403, "HR only")
        if auth == "employee": request.employee = employee_from_key(request)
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
def boolean(v): return isinstance(v, bool)
def nullable(check): return lambda v: v is None or check(v)

def to_date(v):
    """A date from YYYY-MM-DD, or None."""
    if isinstance(v, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
        try: return date.fromisoformat(v)
        except ValueError: pass
    return None

def isdate(v): return to_date(v) is not None

def choice(request, name, allowed):
    v = request.GET.get(name)
    if v is not None and v not in allowed: raise Error(400, f"invalid {name}")
    return v

def year_param(request):
    v = request.GET.get("year", "")
    if not re.fullmatch(r"[0-9]{4}", v) or int(v) < 1: raise Error(400, "invalid year")
    return int(v)

def employee_json(e):
    return {"id": e.id, "name": e.name, "email": e.email, "manager_id": e.manager_id, "days": e.days}

def creates_cycle(emp_id, manager_id):
    cur, seen = manager_id, set()
    while cur is not None and cur not in seen:
        if cur == emp_id: return True
        seen.add(cur)
        cur = Employee.objects.filter(id=cur).values_list("manager_id", flat=True).first()
    return False

def working_days(frm, to):
    holidays = set(Holiday.objects.filter(date__gte=frm, date__lte=to).values_list("date", flat=True))
    count = 0
    for n in range((to - frm).days + 1):
        day = frm + timedelta(days=n)
        if day.weekday() < 5 and day not in holidays: count += 1
    return count

def vacation_days(requests, year, statuses):
    return requests.filter(type="vacation", status__in=statuses,
                           from_date__gte=date(year, 1, 1), from_date__lte=date(year, 12, 31)
                           ).aggregate(n=models.Sum("days"))["n"] or 0

def serialize(lr, hide_comment=False):
    hidden = hide_comment and lr.type == "sick"
    return {"id": lr.id, "employee": lr.employee.name, "type": lr.type,
            "from": lr.from_date.isoformat(), "to": lr.to_date.isoformat(), "days": lr.days,
            "comment": None if hidden else lr.comment, "status": lr.status, "decided_by": lr.decided_by}

def listing(request, found):
    status = choice(request, "status", ("pending", "approved", "rejected", "cancelled"))
    kind = choice(request, "type", ("vacation", "unpaid", "sick"))
    if status: found = found.filter(status=status)
    if kind: found = found.filter(type=kind)
    return found.select_related("employee").order_by("from_date", "id")

# --- endpoints

ID = integer(1, 2**63 - 1)
NAME = text(1, 80)
EMAIL = text(3, 100, "(?s).*@.*")
DAYS = integer(0, 60)
EMPLOYEE_CREATE = {"name": NAME, "email": EMAIL, "manager_id": (nullable(ID), None), "days": DAYS}
EMPLOYEE_PATCH = {"manager_id": nullable(ID), "days": DAYS}
REQUEST_CREATE = {"type": lambda v: isinstance(v, str) and v in ("vacation", "unpaid", "sick"),
                  "from": isdate, "to": isdate, "comment": (text(0, 500), "")}

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("POST", "employees", auth="hr")
def create_employee(request):
    d = read(request, **EMPLOYEE_CREATE)
    if d["manager_id"] is not None and not Employee.objects.filter(id=d["manager_id"]).exists():
        raise Error(400, "unknown manager")
    if Employee.objects.filter(email=d["email"]).exists(): raise Error(409, "e-mail is already used")
    key = secrets.token_urlsafe(32)
    try:
        with transaction.atomic():
            emp = Employee.objects.create(name=d["name"], email=d["email"], manager_id=d["manager_id"],
                                          days=d["days"], api_key_hash=sha(key))
    except IntegrityError: raise Error(409, "e-mail is already used")
    return 201, {**employee_json(emp), "api_key": key}

@route("GET", "employees", auth="hr")
def list_employees(request):
    found = Employee.objects.all()
    q = request.GET.get("q", "")
    if q: found = found.filter(name__iregex=re.escape(q))
    return 200, [employee_json(e) for e in found.order_by("name", "id")]

@route("PATCH", "employees/<int:id>", auth="hr")
def patch_employee(request, id):
    emp = Employee.objects.get(id=id)
    d = read(request, partial=True, **EMPLOYEE_PATCH)
    if "manager_id" in d:
        m = d["manager_id"]
        if m is not None:
            if not Employee.objects.filter(id=m).exists(): raise Error(400, "unknown manager")
            if creates_cycle(emp.id, m): raise Error(409, "nobody may be their own manager")
        emp.manager_id = m
    if "days" in d: emp.days = d["days"]
    emp.save()
    return 200, employee_json(emp)

@route("POST", "employees/<int:id>/key", auth="hr")
def reset_key(request, id):
    emp = Employee.objects.get(id=id)
    key = secrets.token_urlsafe(32)
    emp.api_key_hash = sha(key)
    emp.save(update_fields=["api_key_hash"])
    return 200, {"api_key": key}

@route("PUT", "holidays/<str:date>", auth="hr")
def put_holiday(request, date):
    d = to_date(date)
    if d is None: raise Error(400, "invalid date")
    Holiday.objects.get_or_create(date=d)
    return 200, {"date": d.isoformat()}

@route("POST", "requests", auth="employee")
def create_request(request):
    d = read(request, **REQUEST_CREATE)
    emp = request.employee
    frm, to = to_date(d["from"]), to_date(d["to"])
    if frm > to or frm.year != to.year: raise Error(400, "from must not be after to, both in one year")
    days = working_days(frm, to)
    if days < 1: raise Error(400, "at least one working day is needed")
    mine = LeaveRequest.objects.filter(employee=emp)
    if mine.filter(status__in=["pending", "approved"], from_date__lte=to, to_date__gte=frm).exists():
        raise Error(409, "overlaps another request")
    if d["type"] == "vacation":
        used = vacation_days(mine, frm.year, ["pending", "approved"])
        if used + days > emp.days: raise Error(409, "not enough vacation days")
    status = "approved" if d["type"] == "sick" else "pending"
    lr = LeaveRequest.objects.create(employee=emp, type=d["type"], from_date=frm, to_date=to, days=days,
                                     comment=d["comment"], status=status, decided_by=None)
    return 201, serialize(lr)

@route("GET", "requests", auth="employee")
def my_requests(request):
    found = LeaveRequest.objects.filter(employee=request.employee)
    return 200, [serialize(lr) for lr in listing(request, found)]

@route("GET", "team/requests", auth="employee")
def team_requests(request):
    found = LeaveRequest.objects.filter(employee__manager=request.employee)
    return 200, [serialize(lr, hide_comment=True) for lr in listing(request, found)]

@route("POST", "requests/<int:id>/decision")
def decide(request, id):
    if is_hr(request):
        who, as_manager = "HR", False
    else:
        me = employee_from_key(request)
        who, as_manager = me.name, True
    lr = LeaveRequest.objects.select_related("employee").get(id=id)
    if as_manager and lr.employee.manager_id != me.id: raise Error(403, "only the manager decides")
    d = read(request, approve=boolean)
    if lr.status != "pending": raise Error(409, "not pending")
    lr.status = "approved" if d["approve"] else "rejected"
    lr.decided_by = who
    lr.save(update_fields=["status", "decided_by"])
    return 200, serialize(lr, hide_comment=as_manager)

@route("POST", "requests/<int:id>/cancel", auth="employee")
def cancel_request(request, id):
    lr = LeaveRequest.objects.select_related("employee").get(id=id)
    if lr.employee_id != request.employee.id: raise Error(403, "not your request")
    if lr.status not in ("pending", "approved"): raise Error(409, "cannot be cancelled")
    lr.status = "cancelled"
    lr.save(update_fields=["status"])
    return 200, serialize(lr)

@route("GET", "me", auth="employee")
def my_profile(request):
    year = year_param(request)
    emp = request.employee
    mine = LeaveRequest.objects.filter(employee=emp)
    taken = vacation_days(mine, year, ["approved"])
    pending = vacation_days(mine, year, ["pending"])
    return 200, {**employee_json(emp), "taken": taken, "pending": pending,
                 "remaining": emp.days - taken - pending}

@route("GET", "report.csv", auth="hr")
def report(request):
    year = year_param(request)
    totals = {}
    rows = LeaveRequest.objects.filter(type="vacation", status__in=["approved", "pending"],
                                       from_date__gte=date(year, 1, 1), from_date__lte=date(year, 12, 31)
                                       ).values("employee_id", "status").annotate(n=models.Sum("days"))
    for row in rows: totals[(row["employee_id"], row["status"])] = row["n"]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["name", "email", "days", "taken", "pending", "remaining"])
    for emp in Employee.objects.order_by("name", "id"):
        taken = totals.get((emp.id, "approved"), 0)
        pending = totals.get((emp.id, "pending"), 0)
        writer.writerow([emp.name, emp.email, emp.days, taken, pending, emp.days - taken - pending])
    return HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```