```python
import csv
import hashlib
import io
import secrets
import sys
from datetime import date, timedelta
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import AfterValidator, StringConstraints, field_validator
from sqlalchemy import JSON, event, func
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]


# --- models: input classes validate, table classes store

def parse_day(value: str) -> str:
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ValueError("must be a day like 2031-05-20")
    if not 2000 <= day.year <= 2099:
        raise ValueError("year must be 2000 to 2099")
    return value


Day = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"), AfterValidator(parse_day)]
Status = Literal["draft", "sent", "paid", "cancelled"]


class Input(SQLModel):
    model_config = {"strict": True}


class CompanyInput(Input):
    name: str = Field(min_length=1, max_length=100)


class CustomerInput(Input):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=100)

    @field_validator("email")
    @classmethod
    def needs_at(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("must contain @")
        return value


class LineInput(Input):
    text: str = Field(min_length=1, max_length=200)
    quantity: int = Field(ge=1, le=10_000)
    price: int = Field(ge=1, le=10_000_000)
    tax_rate: int = Field(ge=0, le=30)


class InvoiceInput(Input):
    customer_id: int = Field(ge=0, lt=2**63)
    lines: list[LineInput] = Field(min_length=1, max_length=50)


class SendInput(Input):
    date: Day
    days: int = Field(14, ge=0, le=90)


class PaymentInput(Input):
    amount: int = Field(ge=1)


class Company(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str
    key_hash: str = Field(unique=True)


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
    page: str | None = Field(None, unique=True)


# --- helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})


@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)


@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")


def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()


DB = Annotated[Session, Depends(session, scope="function")]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def current_company(x_api_key: Annotated[str, Header()] = "") -> int:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        company_id = db.exec(select(Company.id).where(Company.key_hash == sha(x_api_key))).first()
    if company_id is None:
        raise HTTPException(401, "send a valid X-Api-Key")
    return company_id


Firm = Annotated[int, Depends(current_company)]
Id = Annotated[int, Path(lt=2**63)]


def own(db: Session, model, id: int, cid: int):
    row = db.get(model, id)
    if row is None or row.company_id != cid:
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def totals(lines: list[dict]) -> tuple[int, int, int]:
    net = 0
    by_rate: dict[int, int] = {}
    for line in lines:
        amount = line["quantity"] * line["price"]
        net += amount
        by_rate[line["tax_rate"]] = by_rate.get(line["tax_rate"], 0) + amount
    # half a cent up, per rate: floor(amount * rate / 100 + 1/2)
    tax = sum((amount * rate * 2 + 100) // 200 for rate, amount in by_rate.items())
    return net, tax, net + tax


def fill(db: Session, cid: int, inv: Invoice, d: InvoiceInput) -> None:
    known = db.exec(select(Customer.id).where(Customer.id == d.customer_id, Customer.company_id == cid)).first()
    if known is None:
        raise HTTPException(400, "unknown customer")
    lines = [line.model_dump() for line in d.lines]
    inv.customer_id = d.customer_id
    inv.lines = lines
    inv.net, inv.tax, inv.total = totals(lines)


def invoice_out(inv: Invoice) -> dict:
    return {"id": inv.id, "customer_id": inv.customer_id, "status": inv.status, "lines": inv.lines,
            "net": inv.net, "tax": inv.tax, "total": inv.total, "paid": inv.paid,
            "number": inv.number, "date": inv.date, "due": inv.due, "page": inv.page}


def open_by_customer(db: Session, cid: int) -> dict[int, int]:
    rows = db.exec(
        select(Invoice.customer_id, func.sum(Invoice.total - Invoice.paid))
        .where(Invoice.company_id == cid, Invoice.status == "sent")
        .group_by(Invoice.customer_id)
    ).all()
    return {customer_id: int(amount or 0) for customer_id, amount in rows}


def customer_out(c: Customer, opens: dict[int, int]) -> dict:
    return {"id": c.id, "name": c.name, "email": c.email, "open": opens.get(c.id, 0)}


def customer_names(db: Session, cid: int) -> dict[int, str]:
    return {c.id: c.name for c in db.exec(select(Customer).where(Customer.company_id == cid)).all()}


def year_invoices(db: Session, cid: int, year: int, statuses: list[str]) -> list[Invoice]:
    return db.exec(
        select(Invoice).where(
            Invoice.company_id == cid,
            Invoice.status.in_(statuses),
            Invoice.date >= f"{year}-01-01",
            Invoice.date <= f"{year}-12-31",
        )
    ).all()


app = FastAPI(openapi_url=None, redirect_slashes=False)


def body_limit(app, limit=1 << 20):
    async def wrapped(scope, receive, send):
        size = 0

        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                raise HTTPException(413, "body over 1 MB")
            return message
        await app(scope, counted, send)
    return wrapped


app.add_middleware(body_limit)


@app.exception_handler(StarletteHTTPException)
def http_error(request, e):
    return JSONResponse({"error": e.detail}, e.status_code)


@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    if first["loc"][0] == "path":
        return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e):
    return JSONResponse({"error": "internal error"}, 500)


# --- endpoints

@app.get("/health")
def health():
    return {"ok": True}


@app.post("/companies", status_code=201)
def create_company(d: CompanyInput, db: DB):
    key = secrets.token_urlsafe(32)
    company = Company(name=d.name, key_hash=sha(key))
    db.add(company)
    db.flush()
    return {"id": company.id, "name": company.name, "api_key": key}


@app.post("/customers", status_code=201)
def create_customer(d: CustomerInput, cid: Firm, db: DB):
    customer = Customer(company_id=cid, name=d.name, email=d.email)
    db.add(customer)
    db.flush()
    return customer_out(customer, {})


@app.get("/customers/{id}")
def get_customer(id: Id, cid: Firm, db: DB):
    customer = own(db, Customer, id, cid)
    return customer_out(customer, open_by_customer(db, cid))


@app.get("/customers")
def list_customers(cid: Firm, db: DB, q: str = ""):
    needle = q.lower()
    rows = db.exec(select(Customer).where(Customer.company_id == cid).order_by(Customer.name, Customer.id)).all()
    opens = open_by_customer(db, cid)
    return [customer_out(c, opens) for c in rows
            if needle in c.name.lower() or needle in c.email.lower()]


@app.post("/invoices", status_code=201)
def create_invoice(d: InvoiceInput, cid: Firm, db: DB):
    inv = Invoice(company_id=cid, status="draft", net=0, tax=0, total=0, paid=0)
    fill(db, cid, inv, d)
    db.add(inv)
    db.flush()                                          # sets inv.id
    return invoice_out(inv)


@app.put("/invoices/{id}")
def replace_invoice(id: Id, d: InvoiceInput, cid: Firm, db: DB):
    inv = own(db, Invoice, id, cid)
    if inv.status != "draft":
        raise HTTPException(409, "only drafts can be changed")
    fill(db, cid, inv, d)
    db.flush()
    return invoice_out(inv)


@app.delete("/invoices/{id}", status_code=204)
def delete_invoice(id: Id, cid: Firm, db: DB):
    inv = own(db, Invoice, id, cid)
    if inv.status != "draft":
        raise HTTPException(409, "only drafts can be deleted")
    db.delete(inv)


@app.post("/invoices/{id}/send")
def send_invoice(id: Id, d: SendInput, cid: Firm, db: DB):
    inv = own(db, Invoice, id, cid)
    if inv.status != "draft":
        raise HTTPException(409, "only drafts can be sent")
    year = d.date[:4]
    taken = db.exec(
        select(func.count(Invoice.id)).where(
            Invoice.company_id == cid, Invoice.number.like(f"{year}-%")
        )
    ).one()
    inv.number = f"{year}-{taken + 1:04d}"
    inv.date = d.date
    inv.due = (date.fromisoformat(d.date) + timedelta(days=d.days)).isoformat()
    inv.page = "/view/" + secrets.token_urlsafe(16)
    inv.status = "sent"
    db.flush()
    return invoice_out(inv)


@app.post("/invoices/{id}/payments", status_code=201)
def pay_invoice(id: Id, d: PaymentInput, cid: Firm, db: DB):
    inv = own(db, Invoice, id, cid)
    if inv.status != "sent":
        raise HTTPException(409, "only sent invoices take payments")
    if d.amount > inv.total - inv.paid:
        raise HTTPException(409, "amount is more than what is open")
    inv.paid += d.amount
    if inv.paid == inv.total:
        inv.status = "paid"
    db.flush()
    return invoice_out(inv)


@app.post("/invoices/{id}/cancel")
def cancel_invoice(id: Id, cid: Firm, db: DB):
    inv = own(db, Invoice, id, cid)
    if inv.status != "sent" or inv.paid:
        raise HTTPException(409, "only sent invoices without payments can be cancelled")
    inv.status = "cancelled"
    db.flush()
    return invoice_out(inv)


@app.get("/invoices/{id}")
def get_invoice(id: Id, cid: Firm, db: DB):
    return invoice_out(own(db, Invoice, id, cid))


@app.get("/invoices")
def list_invoices(cid: Firm, db: DB,
                  status: Status | None = None,
                  customer_id: int | None = None,
                  overdue_on: Day | None = None,
                  sort: Literal["id", "-id", "-total"] = "id"):
    if customer_id is not None and not 0 <= customer_id < 2**63:
        raise HTTPException(400, "customer_id: out of range")
    query = select(Invoice).where(Invoice.company_id == cid)
    if status is not None:
        query = query.where(Invoice.status == status)
    if customer_id is not None:
        query = query.where(Invoice.customer_id == customer_id)
    if overdue_on is not None:
        query = query.where(Invoice.status == "sent", Invoice.due < overdue_on)
    order = {"id": Invoice.id.asc(), "-id": Invoice.id.desc(), "-total": Invoice.total.desc()}[sort]
    rows = db.exec(query.order_by(order, Invoice.id)).all()
    return [invoice_out(inv) for inv in rows]


@app.get("/report")
def report(year: Annotated[int, Query(ge=2000, le=2099)], cid: Firm, db: DB):
    rows = year_invoices(db, cid, year, ["sent", "paid"])
    per: dict[int, int] = {}
    for inv in rows:
        per[inv.customer_id] = per.get(inv.customer_id, 0) + inv.total
    names = customer_names(db, cid)
    ranked = sorted(per.items(), key=lambda kv: (-kv[1], names.get(kv[0], ""), kv[0]))
    return {
        "invoices": len(rows),
        "net": sum(i.net for i in rows),
        "tax": sum(i.tax for i in rows),
        "total": sum(i.total for i in rows),
        "paid": sum(i.paid for i in rows),
        "customers": [{"customer_id": c, "name": names.get(c, ""), "total": t} for c, t in ranked],
    }


@app.get("/export")
def export(year: Annotated[int, Query(ge=2000, le=2099)], cid: Firm, db: DB):
    rows = sorted(year_invoices(db, cid, year, ["sent", "paid", "cancelled"]), key=lambda i: i.number)
    names = customer_names(db, cid)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["number", "date", "customer", "net", "tax", "total", "paid", "status"])
    for inv in rows:
        writer.writerow([inv.number, inv.date, names.get(inv.customer_id, ""), money(inv.net),
                         money(inv.tax), money(inv.total), money(inv.paid), inv.status])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="invoices-{year}.csv"'})


@app.get("/view/{token}", response_class=HTMLResponse)
def view(token: str, db: DB):
    inv = db.exec(select(Invoice).where(Invoice.page == "/view/" + token)).first()
    if inv is None:
        raise HTTPException(404, "unknown page")
    company = db.get(Company, inv.company_id)
    customer = db.get(Customer, inv.customer_id)
    rows = "".join(
        f"<tr><td>{escape(line['text'])}</td><td>{line['quantity']}</td></tr>" for line in inv.lines
    )
    number = escape(inv.number or "")
    html = (
        '<!doctype html><meta charset="utf-8">'
        f"<title>Invoice {number}</title>"
        f"<h1>Invoice {number}</h1>"
        f"<p>From: {escape(company.name)}</p>"
        f"<p>To: {escape(customer.name)}</p>"
        f"<p>Date: {escape(inv.date or '')}</p>"
        f"<p>Due: {escape(inv.due or '')}</p>"
        f"<table><tr><th>Text</th><th>Quantity</th></tr>{rows}</table>"
        f"<p>Total: {money(inv.total)}</p>"
    )
    return HTMLResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```