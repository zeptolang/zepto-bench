The crash came from `Field(pattern=...)` on the `SendInput` class. This SQLModel version rejects `pattern` in `Field`, so the module failed at import. The reference file avoids this by putting the pattern in `StringConstraints`. I've made the same change for the date fields in the send body and the `overdue_on` filter, which had the same problem. Nothing else in the file has been changed.

```python
import csv, hashlib, io, os, secrets, sys
import datetime as dt
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import StringConstraints, field_validator
from sqlalchemy import JSON, event, func
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)

DAY = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
SEND_DAY = r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$"

# StringConstraints carries the pattern: Field(pattern=...) is not accepted here
Day = Annotated[str, StringConstraints(pattern=DAY)]
SendDay = Annotated[str, StringConstraints(pattern=SEND_DAY)]

# --- models: input classes validate, table classes store

class Input(SQLModel):
    model_config = {"strict": True}

class CompanyInput(Input):
    name: str = Field(min_length=1, max_length=100)

class CustomerInput(Input):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=100)

    @field_validator("email")
    @classmethod
    def has_at(cls, v: str) -> str:
        if "@" not in v: raise ValueError("must contain @")
        return v

class LineInput(Input):
    text: str = Field(min_length=1, max_length=200)
    quantity: int = Field(ge=1, le=10_000)
    price: int = Field(ge=1, le=10_000_000)
    tax_rate: int = Field(ge=0, le=30)

class InvoiceInput(Input):
    customer_id: int = Field(ge=1, lt=2**63)
    lines: list[LineInput] = Field(min_length=1, max_length=50)

class SendInput(Input):
    date: SendDay
    days: int = Field(default=14, ge=0, le=90)

    @field_validator("date")
    @classmethod
    def real_day(cls, v: str) -> str:
        dt.date.fromisoformat(v)              # ValueError -> 400
        return v

class PaymentInput(Input):
    amount: int = Field(ge=1, lt=2**63)

class Company(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str
    key: str = Field(index=True)              # sha256 of the api key

class Customer(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    company_id: int = Field(foreign_key="company.id", ondelete="CASCADE", index=True)
    name: str
    email: str

class Invoice(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    company_id: int = Field(foreign_key="company.id", ondelete="CASCADE", index=True)
    customer_id: int = Field(foreign_key="customer.id", ondelete="CASCADE", index=True)
    status: str = "draft"
    lines: list = Field(default_factory=list, sa_type=JSON)
    net: int = 0
    tax: int = 0
    total: int = 0
    paid: int = 0
    number: str | None = None
    date: str | None = None
    due: str | None = None
    page: str | None = Field(None, index=True)

# --- helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]: conn.execute("PRAGMA " + pragma)

@event.listens_for(engine, "begin")
def begin(conn): conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]

def sha(text: str) -> str: return hashlib.sha256(text.encode()).hexdigest()

def current_company(x_api_key: Annotated[str, Header()] = "") -> Company:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        company = db.exec(select(Company).where(Company.key == sha(x_api_key))).first() if x_api_key else None
    if not company: raise HTTPException(401, "wrong or missing api key")
    return company

Me = Annotated[Company, Depends(current_company)]
Id = Annotated[int, Path(ge=1, lt=2**63)]

def find(db: Session, model, id, me: Company):
    row = db.get(model, id)
    if not row or row.company_id != me.id: raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def parse_day(text: str) -> str:
    try: return dt.date.fromisoformat(text).isoformat()
    except ValueError: raise HTTPException(400, "date must look like 2031-05-20")

def money(cents: int) -> str: return f"{cents // 100}.{cents % 100:02d}"

def apply_lines(inv: Invoice, lines: list[LineInput]) -> None:
    base: dict[int, int] = {}
    for line in lines:
        base[line.tax_rate] = base.get(line.tax_rate, 0) + line.quantity * line.price
    net = sum(base.values())
    tax = sum((amount * rate + 50) // 100 for rate, amount in base.items())   # each rate rounded half up
    inv.lines = [line.model_dump() for line in lines]
    inv.net, inv.tax, inv.total = net, tax, net + tax

def check_customer(db: Session, me: Company, customer_id: int) -> None:
    customer = db.get(Customer, customer_id)
    if not customer or customer.company_id != me.id: raise HTTPException(400, "unknown customer")

def invoice_out(inv: Invoice) -> dict:
    return {"id": inv.id, "customer_id": inv.customer_id, "status": inv.status, "lines": inv.lines,
            "net": inv.net, "tax": inv.tax, "total": inv.total, "paid": inv.paid,
            "number": inv.number, "date": inv.date, "due": inv.due, "page": inv.page}

def customer_rows(db: Session, customers: list[Customer]) -> list[dict]:
    if not customers: return []
    ids = [c.id for c in customers]
    owed = dict(db.exec(select(Invoice.customer_id, func.sum(Invoice.total - Invoice.paid))
                        .where(Invoice.status == "sent", Invoice.customer_id.in_(ids))
                        .group_by(Invoice.customer_id)).all())
    return [{"id": c.id, "name": c.name, "email": c.email, "open": owed.get(c.id, 0)} for c in customers]

def customer_names(db: Session, me: Company) -> dict[int, str]:
    return dict(db.exec(select(Customer.id, Customer.name).where(Customer.company_id == me.id)).all())

def in_year(year: int):
    return Invoice.date >= f"{year}-01-01", Invoice.date <= f"{year}-12-31"

def body_limit(app, limit=1 << 20):
    async def wrapped(scope, receive, send):
        size = 0
        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit: raise HTTPException(413, "body over 1 MB")
            return message
        await app(scope, counted, send)
    return wrapped

app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(body_limit)

@app.exception_handler(StarletteHTTPException)
def http_error(request, e): return JSONResponse({"error": e.detail}, e.status_code)

@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    if first["loc"][0] == "path": return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request, e): return JSONResponse({"error": "internal error"}, 500)

# --- companies and customers

@app.get("/health")
def health(): return {"ok": True}

@app.post("/companies", status_code=201)
def create_company(d: CompanyInput, db: DB):
    key = secrets.token_urlsafe(32)
    company = Company(name=d.name, key=sha(key))
    db.add(company)
    db.flush()
    return {"id": company.id, "name": company.name, "api_key": key}

@app.post("/customers", status_code=201)
def create_customer(d: CustomerInput, me: Me, db: DB):
    customer = Customer(company_id=me.id, name=d.name, email=d.email)
    db.add(customer)
    db.flush()
    return customer_rows(db, [customer])[0]

@app.get("/customers")
def list_customers(me: Me, db: DB, q: str = ""):
    found = db.exec(select(Customer).where(Customer.company_id == me.id)
                    .order_by(Customer.name, Customer.id)).all()
    needle = q.casefold()
    found = [c for c in found if needle in c.name.casefold() or needle in c.email.casefold()]
    return customer_rows(db, found)

@app.get("/customers/{id}")
def get_customer(id: Id, me: Me, db: DB):
    return customer_rows(db, [find(db, Customer, id, me)])[0]

# --- invoices

@app.post("/invoices", status_code=201)
def create_invoice(d: InvoiceInput, me: Me, db: DB):
    check_customer(db, me, d.customer_id)
    inv = Invoice(company_id=me.id, customer_id=d.customer_id, status="draft")
    apply_lines(inv, d.lines)
    db.add(inv)
    db.flush()
    return invoice_out(inv)

@app.put("/invoices/{id}")
def replace_invoice(id: Id, d: InvoiceInput, me: Me, db: DB):
    inv = find(db, Invoice, id, me)
    check_customer(db, me, d.customer_id)
    if inv.status != "draft": raise HTTPException(409, "only drafts can be changed")
    inv.customer_id = d.customer_id
    apply_lines(inv, d.lines)
    return invoice_out(inv)

@app.delete("/invoices/{id}", status_code=204)
def delete_invoice(id: Id, me: Me, db: DB):
    inv = find(db, Invoice, id, me)
    if inv.status != "draft": raise HTTPException(409, "only drafts can be deleted")
    db.delete(inv)

@app.post("/invoices/{id}/send")
def send_invoice(id: Id, d: SendInput, me: Me, db: DB):
    inv = find(db, Invoice, id, me)
    if inv.status != "draft": raise HTTPException(409, "only drafts can be sent")
    day = dt.date.fromisoformat(d.date)
    year = day.year
    count = db.exec(select(func.count()).select_from(Invoice)
                    .where(Invoice.company_id == me.id, Invoice.number.like(f"{year}-%"))).one()
    inv.number = f"{year}-{count + 1:04d}"
    inv.date = d.date
    inv.due = (day + dt.timedelta(days=d.days)).isoformat()
    inv.page = "/view/" + secrets.token_urlsafe(16)
    inv.status = "sent"
    return invoice_out(inv)

@app.post("/invoices/{id}/payments", status_code=201)
def pay_invoice(id: Id, d: PaymentInput, me: Me, db: DB):
    inv = find(db, Invoice, id, me)
    if inv.status != "sent": raise HTTPException(409, "only sent invoices can be paid")
    if d.amount > inv.total - inv.paid: raise HTTPException(409, "amount is more than what is open")
    inv.paid += d.amount
    if inv.paid == inv.total: inv.status = "paid"
    return invoice_out(inv)

@app.post("/invoices/{id}/cancel")
def cancel_invoice(id: Id, me: Me, db: DB):
    inv = find(db, Invoice, id, me)
    if inv.status != "sent" or inv.paid != 0:
        raise HTTPException(409, "only sent invoices without payments can be cancelled")
    inv.status = "cancelled"
    return invoice_out(inv)

@app.get("/invoices/{id}")
def get_invoice(id: Id, me: Me, db: DB):
    return invoice_out(find(db, Invoice, id, me))

@app.get("/invoices")
def list_invoices(me: Me, db: DB,
                  sort: Literal["id", "-id", "-total"] = "id",
                  status: Literal["draft", "sent", "paid", "cancelled"] | None = None,
                  customer_id: Annotated[int | None, Query(ge=1, lt=2**63)] = None,
                  overdue_on: Day | None = None):
    query = select(Invoice).where(Invoice.company_id == me.id)
    if status is not None: query = query.where(Invoice.status == status)
    if customer_id is not None: query = query.where(Invoice.customer_id == customer_id)
    if overdue_on is not None:
        query = query.where(Invoice.status == "sent", Invoice.due < parse_day(overdue_on))
    if sort == "-total": query = query.order_by(Invoice.total.desc(), Invoice.id)
    elif sort == "-id": query = query.order_by(Invoice.id.desc())
    else: query = query.order_by(Invoice.id)
    return [invoice_out(i) for i in db.exec(query).all()]

# --- evaluation

@app.get("/report")
def report(me: Me, db: DB, year: Annotated[int, Query(ge=2000, le=2099)]):
    invs = db.exec(select(Invoice).where(Invoice.company_id == me.id,
                                         Invoice.status.in_(["sent", "paid"]),
                                         *in_year(year))).all()
    per: dict[int, int] = {}
    for i in invs: per[i.customer_id] = per.get(i.customer_id, 0) + i.total
    names = customer_names(db, me)
    customers = sorted(({"customer_id": c, "name": names[c], "total": t} for c, t in per.items()),
                       key=lambda r: (-r["total"], r["name"]))
    return {"invoices": len(invs),
            "net": sum(i.net for i in invs),
            "tax": sum(i.tax for i in invs),
            "total": sum(i.total for i in invs),
            "paid": sum(i.paid for i in invs),
            "customers": customers}

@app.get("/export")
def export(me: Me, db: DB, year: Annotated[int, Query(ge=2000, le=2099)]):
    invs = db.exec(select(Invoice).where(Invoice.company_id == me.id,
                                         Invoice.status.in_(["sent", "paid", "cancelled"]),
                                         *in_year(year))).all()
    names = customer_names(db, me)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["number", "date", "customer", "net", "tax", "total", "paid", "status"])
    for i in sorted(invs, key=lambda i: i.number):
        writer.writerow([i.number, i.date, names[i.customer_id], money(i.net), money(i.tax),
                         money(i.total), money(i.paid), i.status])
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="invoices-{year}.csv"'})

# --- web page for the customer (no key)

@app.get("/view/{token}", response_class=HTMLResponse)
def view(token: str, db: DB):
    inv = db.exec(select(Invoice).where(Invoice.page == f"/view/{token}")).first()
    if not inv: raise HTTPException(404, "unknown page")
    company = db.get(Company, inv.company_id)
    customer = db.get(Customer, inv.customer_id)
    rows = "".join(f"<tr><td>{escape(str(line['text']))}</td><td>{escape(str(line['quantity']))}</td></tr>"
                   for line in inv.lines)
    number = escape(str(inv.number))
    html = (f'<!doctype html><meta charset="utf-8"><title>Invoice {number}</title>'
            f'<h1>Invoice {number}</h1>'
            f'<p>From: {escape(company.name)}</p>'
            f'<p>To: {escape(customer.name)}</p>'
            f'<p>Date: {escape(str(inv.date))}</p>'
            f'<p>Due: {escape(str(inv.due))}</p>'
            f'<table><tr><th>Text</th><th>Quantity</th></tr>{rows}</table>'
            f'<p>Total: {money(inv.total)}</p>')
    return HTMLResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```