```python
import csv, datetime, hashlib, io, json, os, re, secrets, sys, traceback
from contextlib import nullcontext

import django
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

from django.apps import apps
from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import connection, models, transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.template import Context, Engine
from django.urls import path

# --- models

class Company(models.Model):
    name = models.CharField(max_length=100)
    key_hash = models.CharField(max_length=64, unique=True)

class Customer(models.Model):
    company = models.ForeignKey(Company, models.CASCADE)
    name = models.CharField(max_length=100)
    email = models.CharField(max_length=100)

class Invoice(models.Model):
    company = models.ForeignKey(Company, models.CASCADE)
    customer = models.ForeignKey(Customer, models.CASCADE)
    status = models.CharField(max_length=10, default="draft")
    lines = models.JSONField(default=list)
    net = models.IntegerField(default=0)
    tax = models.IntegerField(default=0)
    total = models.IntegerField(default=0)
    paid = models.IntegerField(default=0)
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

ROUTES, urlpatterns = {}, []

def route(method, url, user=True, atomic=True):
    """The view returns (status, data) or an HttpResponse. Writing views run in one transaction."""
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
            request.company = Company.objects.filter(key_hash=sha(request.headers.get("X-Api-Key", ""))).first()
            if request.company is None: raise Error(401, "missing or unknown API key")
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except (ObjectDoesNotExist, OverflowError): return error(404, "not found")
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
    def check(v):
        if not isinstance(v, str) or not lo <= len(v) <= hi or re.fullmatch(pattern, v) is None: return False
        try: v.encode()
        except UnicodeEncodeError: return False
        return True
    return check

def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi      # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

def day(v):
    if not isinstance(v, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v) is None: return False
    try: return 2000 <= datetime.date.fromisoformat(v).year <= 2099
    except ValueError: return False

def line(v):
    return isinstance(v, dict) and text(1, 200)(v.get("text")) and integer(1, 10_000)(v.get("quantity")) \
        and integer(1, 10_000_000)(v.get("price")) and integer(0, 30)(v.get("tax_rate"))

def money(cents): return f"{cents // 100}.{cents % 100:02d}"

def qint(s):
    if re.fullmatch(r"[0-9]{1,18}", s) is None: raise Error(400, "invalid number in query")
    return int(s)

def year_param(request):
    v = request.GET.get("year")
    if v is None or re.fullmatch(r"[0-9]{4}", v) is None or not 2000 <= int(v) <= 2099:
        raise Error(400, "invalid year")
    return int(v)

def owed(customer_ids):
    """Per customer: what is still to be paid on its sent invoices."""
    out = dict.fromkeys(customer_ids, 0)
    for cid, total, paid in Invoice.objects.filter(customer_id__in=customer_ids, status="sent") \
            .values_list("customer_id", "total", "paid"):
        out[cid] += total - paid
    return out

def customer_json(c, open_amount):
    return {"id": c.id, "name": c.name, "email": c.email, "open": open_amount}

def customer_of(request, id):
    customer = Customer.objects.filter(id=id, company=request.company).first()
    if customer is None: raise Error(400, "unknown customer")
    return customer

def set_lines(inv, lines):
    inv.lines = [{"text": l["text"], "quantity": l["quantity"], "price": l["price"], "tax_rate": l["tax_rate"]}
                 for l in lines]
    by_rate = {}
    for l in inv.lines: by_rate[l["tax_rate"]] = by_rate.get(l["tax_rate"], 0) + l["quantity"] * l["price"]
    inv.net = sum(by_rate.values())
    inv.tax = sum((s * rate * 2 + 100) // 200 for rate, s in by_rate.items())     # half a cent up
    inv.total = inv.net + inv.tax

def invoice_json(inv):
    return {"id": inv.id, "customer_id": inv.customer_id, "status": inv.status, "lines": inv.lines,
            "net": inv.net, "tax": inv.tax, "total": inv.total, "paid": inv.paid, "number": inv.number,
            "date": inv.date.isoformat() if inv.date else None,
            "due": inv.due.isoformat() if inv.due else None, "page": inv.page}

# --- endpoints

CUSTOMER = {"name": text(1, 100), "email": text(3, 100, "(?s).*@.*")}
INVOICE = {"customer_id": integer(1, 2**63 - 1), "lines": items(line, 1, 50)}
STATUSES = ("draft", "sent", "paid", "cancelled")

@route("GET", "health", user=False)
def health(request): return 200, {"ok": True}

@route("POST", "companies", user=False)
def create_company(request):
    d = read(request, name=text(1, 100))
    key = secrets.token_urlsafe(32)
    company = Company.objects.create(name=d["name"], key_hash=sha(key))
    return 201, {"id": company.id, "name": company.name, "api_key": key}

@route("POST", "customers")
def create_customer(request):
    d = read(request, **CUSTOMER)
    c = Customer.objects.create(company=request.company, **d)
    return 201, customer_json(c, 0)

@route("GET", "customers")
def list_customers(request):
    found = Customer.objects.filter(company=request.company)
    q = request.GET.get("q")
    if q is not None:
        found = found.filter(Q(name__iregex=re.escape(q)) | Q(email__iregex=re.escape(q)))
    customers = list(found.order_by("name", "id"))
    opens = owed([c.id for c in customers])
    return 200, [customer_json(c, opens[c.id]) for c in customers]

@route("GET", "customers/<int:id>")
def get_customer(request, id):
    c = Customer.objects.get(id=id, company=request.company)
    return 200, customer_json(c, owed([c.id])[c.id])

@route("POST", "invoices")
def create_invoice(request):
    d = read(request, **INVOICE)
    customer = customer_of(request, d["customer_id"])
    inv = Invoice(company=request.company, customer=customer, status="draft", paid=0)
    set_lines(inv, d["lines"])
    inv.save()
    return 201, invoice_json(inv)

@route("PUT", "invoices/<int:id>")
def replace_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, **INVOICE)
    customer = customer_of(request, d["customer_id"])
    if inv.status != "draft": raise Error(409, "only drafts can be changed")
    inv.customer = customer
    set_lines(inv, d["lines"])
    inv.save()
    return 200, invoice_json(inv)

@route("DELETE", "invoices/<int:id>")
def delete_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    if inv.status != "draft": raise Error(409, "only drafts can be deleted")
    inv.delete()
    return 204, None

@route("GET", "invoices/<int:id>")
def get_invoice(request, id):
    return 200, invoice_json(Invoice.objects.get(id=id, company=request.company))

@route("GET", "invoices")
def list_invoices(request):
    order = {"id": "id", "-id": "-id", "-total": "-total"}.get(request.GET.get("sort", "id"))
    if order is None: raise Error(400, "invalid sort")
    found = Invoice.objects.filter(company=request.company)
    if "status" in request.GET:
        if request.GET["status"] not in STATUSES: raise Error(400, "invalid status")
        found = found.filter(status=request.GET["status"])
    if "customer_id" in request.GET:
        found = found.filter(customer_id=qint(request.GET["customer_id"]))
    if "overdue_on" in request.GET:
        v = request.GET["overdue_on"]
        if not day(v): raise Error(400, "invalid overdue_on")
        found = found.filter(status="sent", due__lt=datetime.date.fromisoformat(v))
    rows = found.order_by(order, "id")
    return 200, [invoice_json(inv) for inv in rows]

@route("POST", "invoices/<int:id>/send")
def send_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, date=day, days=(integer(0, 90), 14))
    if inv.status != "draft": raise Error(409, "only drafts can be sent")
    issued = datetime.date.fromisoformat(d["date"])
    count = Invoice.objects.filter(company=request.company, number__startswith=f"{issued.year}-").count()
    inv.number = f"{issued.year}-{count + 1:04d}"
    inv.date = issued
    inv.due = issued + datetime.timedelta(days=d["days"])
    inv.status = "sent"
    inv.page = "/view/" + secrets.token_urlsafe(16)
    inv.save()
    return 200, invoice_json(inv)

@route("POST", "invoices/<int:id>/payments")
def pay_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, amount=lambda v: type(v) is int and v >= 1)
    if inv.status != "sent": raise Error(409, "invoice is not sent")
    if d["amount"] > inv.total - inv.paid: raise Error(409, "more than what is open")
    inv.paid += d["amount"]
    if inv.paid == inv.total: inv.status = "paid"
    inv.save()
    return 201, invoice_json(inv)

@route("POST", "invoices/<int:id>/cancel")
def cancel_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    if inv.status != "sent" or inv.paid: raise Error(409, "only unpaid sent invoices can be cancelled")
    inv.status = "cancelled"
    inv.save()
    return 200, invoice_json(inv)

@route("GET", "report")
def report(request):
    year = year_param(request)
    invs = list(Invoice.objects.filter(
        company=request.company, status__in=["sent", "paid"],
        date__gte=datetime.date(year, 1, 1), date__lte=datetime.date(year, 12, 31)).select_related("customer"))
    by_customer = {}
    for inv in invs:
        c = by_customer.setdefault(inv.customer_id,
                                   {"customer_id": inv.customer_id, "name": inv.customer.name, "total": 0})
        c["total"] += inv.total
    customers = sorted(by_customer.values(), key=lambda c: (-c["total"], c["name"], c["customer_id"]))
    return 200, {"invoices": len(invs), "net": sum(i.net for i in invs), "tax": sum(i.tax for i in invs),
                 "total": sum(i.total for i in invs), "paid": sum(i.paid for i in invs), "customers": customers}

@route("GET", "export")
def export(request):
    year = year_param(request)
    rows = Invoice.objects.filter(
        company=request.company, status__in=["sent", "paid", "cancelled"],
        date__gte=datetime.date(year, 1, 1), date__lte=datetime.date(year, 12, 31)) \
        .select_related("customer").order_by("number")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["number", "date", "customer", "net", "tax", "total", "paid", "status"])
    for inv in rows:
        writer.writerow([inv.number, inv.date.isoformat(), inv.customer.name, money(inv.net), money(inv.tax),
                         money(inv.total), money(inv.paid), inv.status])
    return HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Invoice {{ number }}</title>
<h1>Invoice {{ number }}</h1>
<p>From: {{ company }}</p>
<p>To: {{ customer }}</p>
<p>Date: {{ date }}</p>
<p>Due: {{ due }}</p>
<table>
<tr><th>Text</th><th>Quantity</th></tr>
{% for line in lines %}<tr><td>{{ line.text }}</td><td>{{ line.quantity }}</td></tr>
{% endfor %}</table>
<p>Total: {{ total }}</p>""")

@route("GET", "view/<str:token>", user=False)
def view_invoice(request, token):
    inv = Invoice.objects.select_related("company", "customer").get(page="/view/" + token)
    html = PAGE.render(Context({
        "number": inv.number, "company": inv.company.name, "customer": inv.customer.name,
        "date": inv.date.isoformat(), "due": inv.due.isoformat(), "lines": inv.lines,
        "total": money(inv.total)}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```