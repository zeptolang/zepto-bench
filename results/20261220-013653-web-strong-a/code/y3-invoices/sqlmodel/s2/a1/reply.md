```python
import csv
import datetime as dt
import hashlib
import io
import re
import secrets
import sys
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import StringConstraints
from sqlalchemy import JSON, event, func
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- models: input classes hold the limits, table classes hold the columns

class Input(SQLModel):
    model_config = {"strict": True}


class CompanyInput(Input):
    name: str = Field(min_length=1, max_length=100)


class CustomerInput(Input):
    name: str = Field(min_length=1, max_length=100)
    email: Annotated[str, StringConstraints(min_length=3, max_length=100, pattern=r"^[^@]+@[^@]+$")]


class LineInput(Input):
    text: str = Field(min_length=1, max_length=200)
    quantity: int = Field(ge=1, le=10000)
    price: int = Field(ge=1, le=10_000_000)
    tax_rate: int = Field(ge=0, le=30)


class InvoiceInput(Input):
    customer_id: int = Field(ge=1, lt=2**63)
    lines: list[LineInput] = Field(min_length=1, max_length=50)


class SendInput(Input):
    date: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    days: int = Field(14, ge=0, le=90)


class PaymentInput(Input):
    amount: int = Field(ge=1, lt=2**63)


class Company(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str
    key_hash: str = Field(index=True)


class Customer(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    company_id: int = Field(foreign_key="company.id", index=True)
    name: str
    email: str


class Invoice(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    company_id: int = Field(foreign_key="company.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    status: str = "draft"
    lines: list[dict] = Field(default_factory=list, sa_type=JSON)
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


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_company(x_api_key: Annotated[str, Header()] = "") -> Company:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        company = db.exec(select(Company).where(Company.key_hash == sha(x_api_key))).first()
    if not company:
        raise HTTPException(401, "send a valid X-Api-Key")
    return company


Me = Annotated[Company, Depends(current_company)]
Id = Annotated[int, Path(ge=1, lt=2**63)]


def own(db: Session, model, id: int, company: Company):
    row = db.get(model, id)
    if not row or row.company_id != company.id:
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def check_customer(db: Session, company: Company, customer_id: int) -> None:
    customer = db.get(Customer, customer_id)
    if not customer or customer.company_id != company.id:
        raise HTTPException(400, "customer_id: unknown customer")


def parse_iso(text: str) -> dt.date:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise HTTPException(400, "date: use the form 2031-05-20")
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, "date: no such day")


def parse_send_day(text: str) -> dt.date:
    day = parse_iso(text)
    if not 2000 <= day.year <= 2099:
        raise HTTPException(400, "date: year must be 2000-2099")
    return day


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def totals(lines: list[LineInput]) -> tuple[int, int, int]:
    net = 0
    base: dict[int, int] = {}
    for line in lines:
        amount = line.quantity * line.price
        net += amount
        base[line.tax_rate] = base.get(line.tax_rate, 0) + amount
    tax = sum((amount * rate + 50) // 100 for rate, amount in base.items())   # half a cent up
    return net, tax, net + tax


def lines_of(d: InvoiceInput) -> list[dict]:
    return [line.model_dump() for line in d.lines]


def opens(db: Session, company_id: int, customer_ids: list[int]) -> dict[int, int]:
    if not customer_ids:
        return {}
    rows = db.exec(
        select(Invoice.customer_id, func.sum(Invoice.total - Invoice.paid))
        .where(Invoice.company_id == company_id, Invoice.status == "sent", Invoice.customer_id.in_(customer_ids))
        .group_by(Invoice.customer_id)
    )
    return {cid: int(total or 0) for cid, total in rows}


def show_customers(db: Session, company: Company, customers: list[Customer]) -> list[dict]:
    open_map = opens(db, company.id, [c.id for c in customers])
    return [{"id": c.id, "name": c.name, "email": c.email, "open": open_map.get(c.id, 0)} for c in customers]


def show_invoices(invoices: list[Invoice]) -> list[dict]:
    return [{
        "id": i.id, "customer_id": i.customer_id, "status": i.status, "lines": i.lines,
        "net": i.net, "tax": i.tax, "total": i.total, "paid": i.paid,
        "number": i.number, "date": i.date, "due": i.due, "page": i.page,
    } for i in invoices]


def customer_names(db: Session, company_id: int) -> dict[int, str]:
    return {c.id: c.name for c in db.exec(select(Customer).where(Customer.company_id == company_id))}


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


app = FastAPI(openapi_url=None, redirect_slashes=False)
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


# customers

@app.post("/customers", status_code=201)
def create_customer(d: CustomerInput, me: Me, db: DB):
    customer = Customer(company_id=me.id, name=d.name, email=d.email)
    db.add(customer)
    db.flush()
    return {"id": customer.id, "name": customer.name, "email": customer.email, "open": 0}


@app.get("/customers/{id}")
def get_customer(id: Id, me: Me, db: DB):
    return show_customers(db, me, [own(db, Customer, id, me)])[0]


@app.get("/customers")
def list_customers(me: Me, db: DB, q: str = ""):
    rows = db.exec(
        select(Customer).where(Customer.company_id == me.id).order_by(Customer.name, Customer.id)
    ).all()
    needle = q.casefold()
    rows = [c for c in rows if needle in c.name.casefold() or needle in c.email.casefold()]
    return show_customers(db, me, rows)


# invoices

@app.post("/invoices", status_code=201)
def create_invoice(d: InvoiceInput, me: Me, db: DB):
    check_customer(db, me, d.customer_id)
    net, tax, total = totals(d.lines)
    invoice = Invoice(company_id=me.id, customer_id=d.customer_id, lines=lines_of(d),
                      net=net, tax=tax, total=total)
    db.add(invoice)
    db.flush()
    return show_invoices([invoice])[0]


@app.put("/invoices/{id}")
def replace_invoice(id: Id, d: InvoiceInput, me: Me, db: DB):
    invoice = own(db, Invoice, id, me)
    if invoice.status != "draft":
        raise HTTPException(409, "only drafts can be changed")
    check_customer(db, me, d.customer_id)
    net, tax, total = totals(d.lines)
    invoice.customer_id = d.customer_id
    invoice.lines = lines_of(d)
    invoice.net = net
    invoice.tax = tax
    invoice.total = total
    return show_invoices([invoice])[0]


@app.delete("/invoices/{id}", status_code=204)
def delete_invoice(id: Id, me: Me, db: DB):
    invoice = own(db, Invoice, id, me)
    if invoice.status != "draft":
        raise HTTPException(409, "only drafts can be deleted")
    db.delete(invoice)


@app.post("/invoices/{id}/send")
def send_invoice(id: Id, d: SendInput, me: Me, db: DB):
    invoice = own(db, Invoice, id, me)
    day = parse_send_day(d.date)
    if invoice.status != "draft":
        raise HTTPException(409, "only drafts can be sent")
    count = db.exec(
        select(func.count()).select_from(Invoice)
        .where(Invoice.company_id == me.id, Invoice.number.startswith(f"{day.year}-"))
    ).one()
    invoice.status = "sent"
    invoice.number = f"{day.year}-{count + 1:04d}"
    invoice.date = day.isoformat()
    invoice.due = (day + dt.timedelta(days=d.days)).isoformat()
    invoice.page = "/view/" + secrets.token_urlsafe(16)
    return show_invoices([invoice])[0]


@app.post("/invoices/{id}/payments", status_code=201)
def pay_invoice(id: Id, d: PaymentInput, me: Me, db: DB):
    invoice = own(db, Invoice, id, me)
    if invoice.status != "sent":
        raise HTTPException(409, "only sent invoices take payments")
    if d.amount > invoice.total - invoice.paid:
        raise HTTPException(409, "amount is more than what is open")
    invoice.paid += d.amount
    if invoice.paid == invoice.total:
        invoice.status = "paid"
    return show_invoices([invoice])[0]


@app.post("/invoices/{id}/cancel")
def cancel_invoice(id: Id, me: Me, db: DB):
    invoice = own(db, Invoice, id, me)
    if invoice.status != "sent" or invoice.paid:
        raise HTTPException(409, "only sent invoices without payments can be cancelled")
    invoice.status = "cancelled"
    return show_invoices([invoice])[0]


@app.get("/invoices/{id}")
def get_invoice(id: Id, me: Me, db: DB):
    return show_invoices([own(db, Invoice, id, me)])[0]


@app.get("/invoices")
def list_invoices(
    me: Me,
    db: DB,
    sort: Literal["id", "-id", "-total"] = "id",
    status: Literal["draft", "sent", "paid", "cancelled"] | None = None,
    customer_id: int | None = Query(None, ge=1, lt=2**63),
    overdue_on: str | None = None,
):
    query = select(Invoice).where(Invoice.company_id == me.id)
    if status is not None:
        query = query.where(Invoice.status == status)
    if customer_id is not None:
        query = query.where(Invoice.customer_id == customer_id)
    if overdue_on is not None:
        cutoff = parse_iso(overdue_on).isoformat()
        query = query.where(Invoice.status == "sent", Invoice.due < cutoff)
    if sort == "-total":
        query = query.order_by(Invoice.total.desc(), Invoice.id)
    elif sort == "-id":
        query = query.order_by(Invoice.id.desc())
    else:
        query = query.order_by(Invoice.id)
    return show_invoices(db.exec(query).all())


# evaluation

@app.get("/report")
def report(year: Annotated[int, Query(ge=2000, le=2099)], me: Me, db: DB):
    rows = db.exec(
        select(Invoice).where(
            Invoice.company_id == me.id,
            Invoice.status.in_(["sent", "paid"]),
            Invoice.date.startswith(f"{year}-"),
        )
    ).all()
    names = customer_names(db, me.id)
    per_customer: dict[int, int] = {}
    for i in rows:
        per_customer[i.customer_id] = per_customer.get(i.customer_id, 0) + i.total
    customers = sorted(
        ({"customer_id": cid, "name": names[cid], "total": total} for cid, total in per_customer.items()),
        key=lambda c: (-c["total"], c["name"]),
    )
    return {
        "invoices": len(rows),
        "net": sum(i.net for i in rows),
        "tax": sum(i.tax for i in rows),
        "total": sum(i.total for i in rows),
        "paid": sum(i.paid for i in rows),
        "customers": customers,
    }


@app.get("/export")
def export(year: Annotated[int, Query(ge=2000, le=2099)], me: Me, db: DB):
    rows = db.exec(
        select(Invoice).where(
            Invoice.company_id == me.id,
            Invoice.status.in_(["sent", "paid", "cancelled"]),
            Invoice.date.startswith(f"{year}-"),
        ).order_by(Invoice.number)
    ).all()
    names = customer_names(db, me.id)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["number", "date", "customer", "net", "tax", "total", "paid", "status"])
    for i in rows:
        writer.writerow([i.number, i.date, names[i.customer_id], money(i.net), money(i.tax),
                         money(i.total), money(i.paid), i.status])
    return Response(out.getvalue().encode("utf-8"), media_type="text/csv")


# web page

@app.get("/view/{token}", response_class=HTMLResponse)
def view(token: str, db: DB):
    invoice = db.exec(select(Invoice).where(Invoice.page == f"/view/{token}")).first()
    if not invoice:
        raise HTTPException(404, "unknown invoice")
    company = db.get(Company, invoice.company_id)
    customer = db.get(Customer, invoice.customer_id)
    rows = "".join(
        f"<li>{escape(str(line['text']), quote=True)} x {escape(str(line['quantity']), quote=True)}</li>"
        for line in invoice.lines
    )
    number = escape(str(invoice.number), quote=True)
    body = (
        f'<!doctype html><meta charset="utf-8"><title>Invoice {number}</title>'
        f"<h1>{escape(company.name, quote=True)}</h1>"
        f"<p>Customer: {escape(customer.name, quote=True)}</p>"
        f"<p>Number: {number}</p>"
        f"<p>Date: {escape(str(invoice.date), quote=True)}</p>"
        f"<p>Due: {escape(str(invoice.due), quote=True)}</p>"
        f"<ul>{rows}</ul>"
        f"<p>Total: {money(invoice.total)}</p>"
    )
    return HTMLResponse(body, headers={"Content-Security-Policy": "default-src 'none'"})


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```