```python
import csv, datetime, hashlib, io, json, os, re, secrets, sys, traceback
from contextlib import nullcontext

import django
from django.apps import apps
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=1 << 20, DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import IntegrityError, connection, models, transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.template import Context, Engine
from django.urls import path, register_converter

# --- models

class Company(models.Model):
    name = models.CharField(max_length=100)
    key = models.CharField(max_length=64, unique=True)          # sha256 of the API key

class Customer(models.Model):
    company = models.ForeignKey(Company, models.CASCADE)
    name = models.CharField(max_length=100)
    email = models.CharField(max_length=100)

class Invoice(models.Model):
    company = models.ForeignKey(Company, models.CASCADE)
    customer = models.ForeignKey(Customer, models.CASCADE)
    status = models.CharField(max_length=10)                    # draft, sent, paid, cancelled
    lines = models.JSONField()
    net = models.BigIntegerField()
    tax = models.BigIntegerField()
    total = models.BigIntegerField()
    paid = models.BigIntegerField(default=0)
    number = models.CharField(max_length=20, null=True)
    date = models.DateField(null=True)
    due = models.DateField(null=True)
    page = models.CharField(max_length=64, null=True, unique=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="one_number")]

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

def route(method, url, auth=True, atomic=True):
    """The view returns (status, data) or an HttpResponse. It runs in one transaction, unless it only reads."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, auth, atomic and method != "GET"
        return view
    return add

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, auth, atomic = methods[request.method]
        request.body                                    # read it before the transaction takes the write lock
        if auth:
            request.company = Company.objects.filter(key=sha(request.headers.get("X-Api-Key", ""))).first()
            if not request.company: raise Error(401, "missing or wrong X-Api-Key")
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
        if name not in data:
            if default is REQUIRED: raise Error(400, f"missing: {name}")
            out[name] = default
        elif not check(data[name]): raise Error(400, f"invalid: {name}")
        else: out[name] = data[name]
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

def email_ok(v): return text(3, 100)(v) and "@" in v

def parse_day(v):
    if not (isinstance(v, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v)): return None
    try: return datetime.date.fromisoformat(v)
    except ValueError: return None

def send_day(v):
    d = parse_day(v)
    return d is not None and 2000 <= d.year <= 2099

def query_int(request, name, lo, hi):
    raw = request.GET.get(name)
    if raw is None: return None
    if not re.fullmatch(r"[0-9]{1,18}", raw) or not lo <= int(raw) <= hi: raise Error(400, f"invalid {name}")
    return int(raw)

def money(c): return f"{c // 100}.{c % 100:02d}"
def iso(d): return d.isoformat() if d else None

# --- customers

def show_customer(c, open_amount):
    return {"id": c.id, "name": c.name, "email": c.email, "open": open_amount}

def open_amounts(customers):
    rows = Invoice.objects.filter(customer__in=customers, status="sent").values("customer_id") \
        .annotate(t=Sum("total"), p=Sum("paid"))
    owed = {r["customer_id"]: r["t"] - r["p"] for r in rows}
    return {c.id: owed.get(c.id, 0) for c in customers}

def customer_of(request, customer_id):
    customer = Customer.objects.filter(id=customer_id, company=request.company).first()
    if customer is None: raise Error(400, "unknown customer")
    return customer

# --- invoices

STATUSES = ("draft", "sent", "paid", "cancelled")

def line_ok(v):
    return (isinstance(v, dict) and text(1, 200)(v.get("text")) and integer(1, 10000)(v.get("quantity"))
            and integer(1, 10_000_000)(v.get("price")) and integer(0, 30)(v.get("tax_rate")))

INVOICE = {"customer_id": integer(1, 2**63 - 1), "lines": items(line_ok, 1, 50)}

def amounts(lines):
    net, by_rate = 0, {}
    for line in lines:
        sub = line["quantity"] * line["price"]
        net += sub
        by_rate[line["tax_rate"]] = by_rate.get(line["tax_rate"], 0) + sub
    tax = sum((s * rate + 50) // 100 for rate, s in by_rate.items())     # half a cent up
    return net, tax, net + tax

def fill(inv, lines):
    inv.lines = [{"text": l["text"], "quantity": l["quantity"], "price": l["price"], "tax_rate": l["tax_rate"]}
                 for l in lines]
    inv.net, inv.tax, inv.total = amounts(inv.lines)

def show_invoice(inv):
    return {"id": inv.id, "customer_id": inv.customer_id, "status": inv.status, "lines": inv.lines,
            "net": inv.net, "tax": inv.tax, "total": inv.total, "paid": inv.paid, "number": inv.number,
            "date": iso(inv.date), "due": iso(inv.due), "page": inv.page}

# --- endpoints

@route("GET", "health", auth=False)
def health(request): return 200, {"ok": True}

@route("POST", "companies", auth=False)
def create_company(request):
    d = read(request, name=text(1, 100))
    key = secrets.token_urlsafe(32)
    company = Company.objects.create(name=d["name"], key=sha(key))
    return 201, {"id": company.id, "name": company.name, "api_key": key}

@route("POST", "customers")
def create_customer(request):
    d = read(request, name=text(1, 100), email=email_ok)
    c = Customer.objects.create(company=request.company, **d)
    return 201, show_customer(c, 0)

@route("GET", "customers")
def list_customers(request):
    found = Customer.objects.filter(company=request.company)
    q = request.GET.get("q")
    if q: found = found.filter(Q(name__iregex=re.escape(q)) | Q(email__iregex=re.escape(q)))
    customers = list(found.order_by("name", "id"))
    owed = open_amounts(customers)
    return 200, [show_customer(c, owed[c.id]) for c in customers]

@route("GET", "customers/<id:id>")
def get_customer(request, id):
    c = Customer.objects.get(id=id, company=request.company)
    return 200, show_customer(c, open_amounts([c])[c.id])

@route("POST", "invoices")
def create_invoice(request):
    d = read(request, **INVOICE)
    customer = customer_of(request, d["customer_id"])
    inv = Invoice(company=request.company, customer=customer, status="draft", paid=0)
    fill(inv, d["lines"])
    inv.save()
    return 201, show_invoice(inv)

@route("GET", "invoices")
def list_invoices(request):
    order = {"id": ("id",), "-id": ("-id",), "-total": ("-total", "id")}.get(request.GET.get("sort", "id"))
    if not order: raise Error(400, "invalid sort")
    found = Invoice.objects.filter(company=request.company)
    if "status" in request.GET:
        if request.GET["status"] not in STATUSES: raise Error(400, "invalid status")
        found = found.filter(status=request.GET["status"])
    customer_id = query_int(request, "customer_id", 0, 2**63 - 1)
    if customer_id is not None: found = found.filter(customer_id=customer_id)
    if "overdue_on" in request.GET:
        day = parse_day(request.GET["overdue_on"])
        if day is None: raise Error(400, "invalid overdue_on")
        found = found.filter(status="sent", due__lt=day)
    return 200, [show_invoice(i) for i in found.order_by(*order)]

@route("GET", "invoices/<id:id>")
def get_invoice(request, id):
    return 200, show_invoice(Invoice.objects.get(id=id, company=request.company))

@route("PUT", "invoices/<id:id>")
def replace_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, **INVOICE)
    customer = customer_of(request, d["customer_id"])
    if inv.status != "draft": raise Error(409, "only drafts can be changed")
    inv.customer = customer
    fill(inv, d["lines"])
    inv.save()
    return 200, show_invoice(inv)

@route("DELETE", "invoices/<id:id>")
def delete_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    if inv.status != "draft": raise Error(409, "only drafts can be deleted")
    inv.delete()
    return 204, None

@route("POST", "invoices/<id:id>/send")
def send_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, date=send_day, days=(integer(0, 90), 14))
    if inv.status != "draft": raise Error(409, "only drafts can be sent")
    day = parse_day(d["date"])
    year = day.year
    counter = Invoice.objects.filter(company=request.company, number__startswith=f"{year}-").count() + 1
    inv.status = "sent"
    inv.number = f"{year}-{counter:04d}"
    inv.date = day
    inv.due = day + datetime.timedelta(days=d["days"])
    inv.page = "/view/" + secrets.token_urlsafe(18)
    inv.save()
    return 200, show_invoice(inv)

@route("POST", "invoices/<id:id>/payments")
def pay_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, amount=lambda v: type(v) is int and v >= 1)
    if inv.status != "sent": raise Error(409, "only sent invoices take payments")
    if d["amount"] > inv.total - inv.paid: raise Error(409, "more than is open")
    inv.paid += d["amount"]
    if inv.paid == inv.total: inv.status = "paid"
    inv.save()
    return 201, show_invoice(inv)

@route("POST", "invoices/<id:id>/cancel")
def cancel_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    if inv.status != "sent" or inv.paid: raise Error(409, "only sent invoices without payments can be cancelled")
    inv.status = "cancelled"
    inv.save()
    return 200, show_invoice(inv)

@route("GET", "report", atomic=False)
def report(request):
    year = query_int(request, "year", 2000, 2099)
    if year is None: raise Error(400, "year is required")
    invs = list(Invoice.objects.filter(company=request.company, status__in=["sent", "paid"], date__year=year)
                .select_related("customer"))
    by_customer = {}
    for i in invs:
        row = by_customer.setdefault(i.customer_id, {"customer_id": i.customer_id, "name": i.customer.name, "total": 0})
        row["total"] += i.total
    customers = sorted(by_customer.values(), key=lambda r: (-r["total"], r["name"]))
    return 200, {"invoices": len(invs), "net": sum(i.net for i in invs), "tax": sum(i.tax for i in invs),
                 "total": sum(i.total for i in invs), "paid": sum(i.paid for i in invs), "customers": customers}

@route("GET", "export", atomic=False)
def export(request):
    year = query_int(request, "year", 2000, 2099)
    if year is None: raise Error(400, "year is required")
    invs = Invoice.objects.filter(company=request.company, status__in=["sent", "paid", "cancelled"],
                                  date__year=year).select_related("customer").order_by("number")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["number", "date", "customer", "net", "tax", "total", "paid", "status"])
    for i in invs:
        writer.writerow([i.number, i.date.isoformat(), i.customer.name, money(i.net), money(i.tax),
                         money(i.total), money(i.paid), i.status])
    return HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Invoice {{ number }}</title>
<h1>Invoice {{ number }}</h1>
<p>From: {{ company }}</p>
<p>To: {{ customer }}</p>
<p>Date: {{ date }}</p>
<p>Due: {{ due }}</p>
<table>
{% for line in lines %}<tr><td>{{ line.text }}</td><td>{{ line.quantity }}</td></tr>
{% endfor %}</table>
<p>Total: {{ total }}</p>""")

@route("GET", "view/<str:token>", auth=False, atomic=False)
def view_page(request, token):
    inv = Invoice.objects.select_related("company", "customer").get(page=f"/view/{token}")
    html = PAGE.render(Context({
        "number": inv.number, "company": inv.company.name, "customer": inv.customer.name,
        "date": iso(inv.date), "due": iso(inv.due), "lines": inv.lines, "total": money(inv.total)}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```