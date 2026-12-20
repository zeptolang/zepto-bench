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
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import IntegrityError, connection, models, transaction
from django.db.models import Q, Sum, Count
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
    lines = models.JSONField()
    net = models.BigIntegerField(default=0)
    tax = models.BigIntegerField(default=0)
    total = models.BigIntegerField(default=0)
    paid = models.BigIntegerField(default=0)
    number = models.CharField(max_length=20, null=True)
    date = models.DateField(null=True)
    due = models.DateField(null=True)
    page_token = models.CharField(max_length=64, null=True, unique=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "number"], name="one_number")]

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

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
        request.body                                   # read it before the transaction takes the write lock
        if auth:
            request.company = Company.objects.filter(
                key_hash=sha(request.headers.get("X-Api-Key", ""))).first()
            if not request.company: raise Error(401, "missing or wrong api key")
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
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

def line(v):
    return (isinstance(v, dict) and text(1, 200)(v.get("text"))
            and integer(1, 10000)(v.get("quantity"))
            and integer(1, 10_000_000)(v.get("price"))
            and integer(0, 30)(v.get("tax_rate")))

def parse_day(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v): return None
    try: d = date.fromisoformat(v)
    except ValueError: return None
    return d if 2000 <= d.year <= 2099 else None

def day(v): return parse_day(v) is not None

def year_of(request):
    y = request.GET.get("year", "")
    if not re.fullmatch(r"[0-9]{4}", y) or not 2000 <= int(y) <= 2099: raise Error(400, "invalid year")
    return int(y)

def money(cents): return f"{cents // 100}.{cents % 100:02d}"

def totals(lines):
    net, bases = 0, {}
    for l in lines:
        amount = l["quantity"] * l["price"]
        net += amount
        bases[l["tax_rate"]] = bases.get(l["tax_rate"], 0) + amount
    tax = sum((2 * b * r + 100) // 200 for r, b in bases.items())     # half a cent up, per rate
    return net, tax, net + tax

def fields_of(d):
    lines = [{"text": l["text"], "quantity": l["quantity"], "price": l["price"], "tax_rate": l["tax_rate"]}
             for l in d["lines"]]
    net, tax, total = totals(lines)
    return {"customer_id": d["customer_id"], "lines": lines, "net": net, "tax": tax, "total": total}

def check_customer(company, customer_id):
    if not Customer.objects.filter(id=customer_id, company=company).exists():
        raise Error(400, "unknown customer")

def opens(company, customer_ids):
    """Still to be paid for the sent invoices, per customer id."""
    qs = Invoice.objects.filter(company=company, status="sent", customer_id__in=customer_ids)
    return {r["customer_id"]: r["s"] - r["p"]
            for r in qs.values("customer_id").annotate(s=Sum("total"), p=Sum("paid"))}

def show_customer(c, open_amount):
    return {"id": c.id, "name": c.name, "email": c.email, "open": open_amount}

def show(inv):
    return {"id": inv.id, "customer_id": inv.customer_id, "status": inv.status, "lines": inv.lines,
            "net": inv.net, "tax": inv.tax, "total": inv.total, "paid": inv.paid, "number": inv.number,
            "date": inv.date.isoformat() if inv.date else None,
            "due": inv.due.isoformat() if inv.due else None,
            "page": f"/view/{inv.page_token}" if inv.page_token else None}

STATUSES = {"draft", "sent", "paid", "cancelled"}
ORDERS = {"id": ("id",), "-id": ("-id",), "-total": ("-total", "id")}

# --- endpoints

@route("GET", "health", auth=False)
def health(request): return 200, {"ok": True}

@route("POST", "companies", auth=False)
def create_company(request):
    d = read(request, name=text(1, 100))
    key = secrets.token_urlsafe(32)
    c = Company.objects.create(name=d["name"], key_hash=sha(key))
    return 201, {"id": c.id, "name": c.name, "api_key": key}

@route("POST", "customers")
def create_customer(request):
    d = read(request, name=text(1, 100), email=text(3, 100, "(?s).*@.*"))
    c = Customer.objects.create(company=request.company, **d)
    return 201, show_customer(c, 0)

@route("GET", "customers")
def list_customers(request):
    q = request.GET.get("q", "")
    qs = Customer.objects.filter(company=request.company)
    if q: qs = qs.filter(Q(name__iregex=re.escape(q)) | Q(email__iregex=re.escape(q)))
    customers = list(qs.order_by("name", "id"))
    owed = opens(request.company, [c.id for c in customers])
    return 200, [show_customer(c, owed.get(c.id, 0)) for c in customers]

@route("GET", "customers/<int:id>")
def get_customer(request, id):
    c = Customer.objects.get(id=id, company=request.company)
    return 200, show_customer(c, opens(request.company, [c.id]).get(c.id, 0))

@route("POST", "invoices")
def create_invoice(request):
    d = read(request, customer_id=integer(1, 2**63 - 1), lines=items(line, 1, 50))
    check_customer(request.company, d["customer_id"])
    inv = Invoice(company=request.company, status="draft", **fields_of(d))
    inv.save()
    return 201, show(inv)

@route("GET", "invoices")
def list_invoices(request):
    qs = Invoice.objects.filter(company=request.company)
    status = request.GET.get("status")
    if status is not None:
        if status not in STATUSES: raise Error(400, "invalid status")
        qs = qs.filter(status=status)
    if "customer_id" in request.GET:
        cid = request.GET["customer_id"]
        if not re.fullmatch(r"[0-9]{1,18}", cid): raise Error(400, "invalid customer_id")
        qs = qs.filter(customer_id=int(cid))
    if "overdue_on" in request.GET:
        d = parse_day(request.GET["overdue_on"])
        if d is None: raise Error(400, "invalid overdue_on")
        qs = qs.filter(status="sent", due__lt=d)
    sort = request.GET.get("sort", "id")
    if sort not in ORDERS: raise Error(400, "invalid sort")
    return 200, [show(i) for i in qs.order_by(*ORDERS[sort])]

@route("GET", "invoices/<int:id>")
def get_invoice(request, id):
    return 200, show(Invoice.objects.get(id=id, company=request.company))

@route("PUT", "invoices/<int:id>")
def replace_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, customer_id=integer(1, 2**63 - 1), lines=items(line, 1, 50))
    if inv.status != "draft": raise Error(409, "only drafts can be changed")
    check_customer(request.company, d["customer_id"])
    for name, value in fields_of(d).items(): setattr(inv, name, value)
    inv.save()
    return 200, show(inv)

@route("DELETE", "invoices/<int:id>")
def delete_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    if inv.status != "draft": raise Error(409, "only drafts can be deleted")
    inv.delete()
    return 204, None

@route("POST", "invoices/<int:id>/send")
def send_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, date=day, days=(integer(0, 90), 14))
    if inv.status != "draft": raise Error(409, "only drafts can be sent")
    sent_on = parse_day(d["date"])
    year = sent_on.year
    count = Invoice.objects.filter(company=request.company, number__startswith=f"{year}-").count()
    inv.status = "sent"
    inv.number = f"{year}-{count + 1:04d}"
    inv.date = sent_on
    inv.due = sent_on + timedelta(days=d["days"])
    inv.page_token = secrets.token_urlsafe(24)
    inv.save()
    return 200, show(inv)

@route("POST", "invoices/<int:id>/payments")
def pay_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    d = read(request, amount=integer(1, 10**15))
    if inv.status != "sent": raise Error(409, "invoice is not open")
    if d["amount"] > inv.total - inv.paid: raise Error(409, "amount is more than what is open")
    inv.paid += d["amount"]
    if inv.paid == inv.total: inv.status = "paid"
    inv.save()
    return 201, show(inv)

@route("POST", "invoices/<int:id>/cancel")
def cancel_invoice(request, id):
    inv = Invoice.objects.get(id=id, company=request.company)
    if inv.status != "sent" or inv.paid: raise Error(409, "only sent invoices without payments can be cancelled")
    inv.status = "cancelled"
    inv.save()
    return 200, show(inv)

@route("GET", "report")
def report(request):
    year = year_of(request)
    qs = Invoice.objects.filter(company=request.company, status__in=["sent", "paid"], date__year=year)
    s = qs.aggregate(n=Count("id"), net_sum=Sum("net"), tax_sum=Sum("tax"),
                     total_sum=Sum("total"), paid_sum=Sum("paid"))
    customers = [{"customer_id": r["customer_id"], "name": r["customer__name"], "total": r["sum_total"]}
                 for r in qs.values("customer_id", "customer__name").annotate(sum_total=Sum("total"))
                 .order_by("-sum_total", "customer__name", "customer_id")]
    return 200, {"invoices": s["n"] or 0, "net": s["net_sum"] or 0, "tax": s["tax_sum"] or 0,
                 "total": s["total_sum"] or 0, "paid": s["paid_sum"] or 0, "customers": customers}

@route("GET", "export")
def export(request):
    year = year_of(request)
    qs = (Invoice.objects.filter(company=request.company, status__in=["sent", "paid", "cancelled"],
                                 date__year=year)
          .select_related("customer").order_by("number"))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["number", "date", "customer", "net", "tax", "total", "paid", "status"])
    for i in qs:
        w.writerow([i.number, i.date.isoformat(), i.customer.name, money(i.net), money(i.tax),
                    money(i.total), money(i.paid), i.status])
    return HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")

PAGE = Engine().from_string("""<!doctype html><meta charset="utf-8"><title>Invoice {{ number }}</title>
<h1>{{ company }}</h1>
<p>Invoice {{ number }}</p>
<p>To: {{ customer }}</p>
<p>Date: {{ date }}</p>
<p>Due: {{ due }}</p>
{% if cancelled %}<p>Cancelled</p>{% endif %}
<table>
{% for line in lines %}<tr><td>{{ line.text }}</td><td>{{ line.quantity }}</td></tr>
{% endfor %}</table>
<p>Total: {{ total }}</p>""")

@route("GET", "view/<str:token>", auth=False)
def page(request, token):
    inv = Invoice.objects.select_related("company", "customer").get(page_token=token)
    html = PAGE.render(Context({
        "company": inv.company.name, "customer": inv.customer.name, "number": inv.number,
        "date": inv.date.isoformat(), "due": inv.due.isoformat(), "lines": inv.lines,
        "total": money(inv.total), "cancelled": inv.status == "cancelled"}))
    return HttpResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```