```python
import csv
import hashlib
import hmac
import io
import os
import sys
from datetime import date, timedelta
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import AfterValidator, StringConstraints, field_validator
from sqlalchemy import event, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)


# --- input classes (validation) and tables (storage)

class Input(SQLModel):
    model_config = {"strict": True}


def check_date(value: str) -> str:
    date.fromisoformat(value)                           # raises ValueError -> 400
    return value


IsoDate = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"), AfterValidator(check_date)]
Id = Annotated[int, Path(ge=1, lt=2**63)]
Year = Annotated[int, Query(ge=1, le=9999)]
KindType = Literal["vacation", "unpaid", "sick"]
StatusType = Literal["pending", "approved", "rejected", "cancelled"]


class EmployeeInput(Input):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=100)
    manager_id: Annotated[int, Field(ge=1, lt=2**63)] | None = None
    days: int = Field(ge=0, le=60)

    @field_validator("email")
    @classmethod
    def needs_at(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("must contain @")
        return value


class EmployeePatch(Input):
    manager_id: Annotated[int, Field(ge=1, lt=2**63)] | None = None   # null means: no manager
    days: int = Field(None, ge=0, le=60)                             # may be missing, not null


class RequestInput(Input):
    kind: KindType = Field(alias="type")
    from_: IsoDate = Field(alias="from")
    to: IsoDate
    comment: str = Field("", max_length=500)


class Decision(Input):
    approve: bool


class Employee(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str
    email: str = Field(unique=True)
    manager_id: int | None = Field(None, foreign_key="employee.id")
    days: int
    key_hash: str = Field(unique=True)


class Holiday(SQLModel, table=True):
    day: date = Field(primary_key=True)


class Leave(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    employee_id: int = Field(foreign_key="employee.id", index=True)
    kind: str
    from_date: date = Field(index=True)
    to_date: date
    days: int
    comment: str = ""
    status: str = Field(index=True)
    decided_by: str | None = None


# --- database: one transaction per request, writers take the lock at once

engine = create_engine(f"sqlite:///{DATADIR}/data.db",
                       connect_args={"timeout": 20, "check_same_thread": False})


@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)


@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")


def session(request: Request):
    """One transaction per request, committed before the answer is sent."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()


DB = Annotated[Session, Depends(session, scope="function")]


# --- access

def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_hr(key: str | None) -> bool:
    expected = os.environ.get("ADMIN_KEY", "")
    return bool(expected) and key is not None and hmac.compare_digest(key.encode(), expected.encode())


def hr_only(x_admin_key: Annotated[str | None, Header()] = None) -> None:
    if not is_hr(x_admin_key):
        raise HTTPException(403, "HR only")


def employee_of(x_api_key: Annotated[str | None, Header()] = None) -> Employee:
    if not x_api_key:
        raise HTTPException(401, "log in first")
    with Session(engine, expire_on_commit=False) as db:  # own session: must not hold the write lock
        me = db.exec(select(Employee).where(Employee.key_hash == sha(x_api_key))).first()
    if not me:
        raise HTTPException(401, "unknown api key")
    return me


Me = Annotated[Employee, Depends(employee_of)]


def actor(x_admin_key: Annotated[str | None, Header()] = None,
          x_api_key: Annotated[str | None, Header()] = None) -> Employee | None:
    """HR gets None, an employee gets their row, anybody else gets 401."""
    if is_hr(x_admin_key):
        return None
    return employee_of(x_api_key)


# --- helpers

def find(db: Session, model, id: int):
    if not (row := db.get(model, id)):
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def workdays(start: date, end: date, holidays: set[date]) -> int:
    total = 0
    day = start
    while day <= end:
        if day.weekday() < 5 and day not in holidays:
            total += 1
        day += timedelta(days=1)
    return total


def employee_out(e: Employee) -> dict:
    return {"id": e.id, "name": e.name, "email": e.email, "manager_id": e.manager_id, "days": e.days}


def leave_out(req: Leave, name: str, hide_sick_comment: bool) -> dict:
    hidden = hide_sick_comment and req.kind == "sick"
    return {
        "id": req.id,
        "employee": name,
        "type": req.kind,
        "from": req.from_date.isoformat(),
        "to": req.to_date.isoformat(),
        "days": req.days,
        "comment": None if hidden else req.comment,
        "status": req.status,
        "decided_by": req.decided_by,
    }


def vacation_usage(db: Session, year: int) -> dict[int, list[int]]:
    """employee_id -> [taken, pending] vacation days, one grouped query."""
    start, end = date(year, 1, 1), date(year, 12, 31)
    rows = db.exec(
        select(Leave.employee_id, Leave.status, func.sum(Leave.days))
        .where(Leave.kind == "vacation",
               Leave.status.in_(["approved", "pending"]),
               Leave.from_date >= start, Leave.from_date <= end)
        .group_by(Leave.employee_id, Leave.status)
    ).all()
    result: dict[int, list[int]] = {}
    for emp_id, status, total in rows:
        slot = result.setdefault(emp_id, [0, 0])
        slot[0 if status == "approved" else 1] += int(total or 0)
    return result


def parse_day(text: str) -> date:
    import re
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise HTTPException(400, "date: use YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, "date: no such day")


# --- app

app = FastAPI(openapi_url=None, redirect_slashes=False)


@app.exception_handler(StarletteHTTPException)
def http_error(request, e):
    return JSONResponse({"error": e.detail}, e.status_code)


@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    where = ".".join(str(part) for part in first["loc"][-1:]) or "body"
    return JSONResponse({"error": f"{where}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e):
    return JSONResponse({"error": "internal error"}, 500)


@app.get("/health")
def health():
    return {"ok": True}


# --- employees

@app.post("/employees", status_code=201, dependencies=[Depends(hr_only)])
def create_employee(d: EmployeeInput, db: DB):
    if d.manager_id is not None and not db.get(Employee, d.manager_id):
        raise HTTPException(400, "manager_id: unknown employee")
    if db.exec(select(Employee).where(Employee.email == d.email)).first():
        raise HTTPException(409, "e-mail is already used")
    key = secrets_token()
    emp = Employee(name=d.name, email=d.email, manager_id=d.manager_id, days=d.days, key_hash=sha(key))
    db.add(emp)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "e-mail is already used")
    return {**employee_out(emp), "api_key": key}


def secrets_token() -> str:
    import secrets
    return secrets.token_urlsafe(32)


@app.get("/employees", dependencies=[Depends(hr_only)])
def list_employees(db: DB, q: str = ""):
    needle = q.casefold()
    rows = db.exec(select(Employee).order_by(Employee.name, Employee.id)).all()
    return [employee_out(e) for e in rows if needle in e.name.casefold()]


@app.patch("/employees/{id}", dependencies=[Depends(hr_only)])
def patch_employee(id: Id, d: EmployeePatch, db: DB):
    emp = find(db, Employee, id)
    if "manager_id" in d.model_fields_set:
        if d.manager_id is not None:
            if not db.get(Employee, d.manager_id):
                raise HTTPException(400, "manager_id: unknown employee")
            seen: set[int] = set()
            current = d.manager_id
            while current is not None and current not in seen:
                if current == emp.id:
                    raise HTTPException(409, "nobody may be their own manager")
                seen.add(current)
                boss = db.get(Employee, current)
                current = boss.manager_id if boss else None
        emp.manager_id = d.manager_id
    if "days" in d.model_fields_set and d.days is not None:
        emp.days = d.days
    return employee_out(emp)


@app.post("/employees/{id}/key", dependencies=[Depends(hr_only)])
def reset_key(id: Id, db: DB):
    emp = find(db, Employee, id)
    key = secrets_token()
    emp.key_hash = sha(key)
    return {"api_key": key}


@app.put("/holidays/{day}", dependencies=[Depends(hr_only)])
def set_holiday(day: str, db: DB):
    parsed = parse_day(day)
    if not db.get(Holiday, parsed):
        db.add(Holiday(day=parsed))
    return {"date": parsed.isoformat()}


# --- leave requests

@app.post("/requests", status_code=201)
def create_request(d: RequestInput, me: Me, db: DB):
    emp = db.get(Employee, me.id)
    start, end = date.fromisoformat(d.from_), date.fromisoformat(d.to)
    if start > end:
        raise HTTPException(400, "from: after to")
    if start.year != end.year:
        raise HTTPException(400, "to: must be in the same year as from")
    holidays = set(db.exec(select(Holiday.day).where(Holiday.day >= start, Holiday.day <= end)).all())
    days = workdays(start, end, holidays)
    if days < 1:
        raise HTTPException(400, "days: no working days in range")
    busy = db.exec(select(Leave).where(Leave.employee_id == me.id,
                                       Leave.status.in_(["pending", "approved"]))).all()
    if any(r.from_date <= end and start <= r.to_date for r in busy):
        raise HTTPException(409, "overlaps another request")
    if d.kind == "vacation":
        year_start, year_end = date(start.year, 1, 1), date(start.year, 12, 31)
        used = sum(r.days for r in busy
                   if r.kind == "vacation" and year_start <= r.from_date <= year_end)
        if used + days > emp.days:
            raise HTTPException(409, "not enough vacation days")
    req = Leave(employee_id=me.id, kind=d.kind, from_date=start, to_date=end, days=days,
                comment=d.comment, status="approved" if d.kind == "sick" else "pending",
                decided_by=None)
    db.add(req)
    db.flush()
    return leave_out(req, me.name, hide_sick_comment=False)


def filtered(stmt, status, kind):
    if status:
        stmt = stmt.where(Leave.status == status)
    if kind:
        stmt = stmt.where(Leave.kind == kind)
    return stmt.order_by(Leave.from_date, Leave.id)


@app.get("/requests")
def my_requests(me: Me, db: DB,
                status: StatusType | None = None,
                kind: Annotated[KindType | None, Query(alias="type")] = None):
    stmt = (select(Leave, Employee.name)
            .join(Employee, Leave.employee_id == Employee.id)
            .where(Leave.employee_id == me.id))
    return [leave_out(r, name, hide_sick_comment=False)
            for r, name in db.exec(filtered(stmt, status, kind))]


@app.get("/team/requests")
def team_requests(me: Me, db: DB,
                  status: StatusType | None = None,
                  kind: Annotated[KindType | None, Query(alias="type")] = None):
    stmt = (select(Leave, Employee.name)
            .join(Employee, Leave.employee_id == Employee.id)
            .where(Employee.manager_id == me.id))
    return [leave_out(r, name, hide_sick_comment=True)
            for r, name in db.exec(filtered(stmt, status, kind))]


@app.post("/requests/{id}/decision")
def decide(id: Id, d: Decision, who: Annotated[Employee | None, Depends(actor)], db: DB):
    req = find(db, Leave, id)
    emp = db.get(Employee, req.employee_id)
    if who is not None and emp.manager_id != who.id:
        raise HTTPException(403, "only the manager or HR may decide")
    if req.status != "pending":
        raise HTTPException(409, "not pending")
    req.status = "approved" if d.approve else "rejected"
    req.decided_by = "HR" if who is None else who.name
    return leave_out(req, emp.name, hide_sick_comment=who is not None)


@app.post("/requests/{id}/cancel")
def cancel(id: Id, me: Me, db: DB):
    req = find(db, Leave, id)
    if req.employee_id != me.id:
        raise HTTPException(403, "not your request")
    if req.status not in ("pending", "approved"):
        raise HTTPException(409, "neither pending nor approved")
    req.status = "cancelled"
    return leave_out(req, me.name, hide_sick_comment=False)


# --- overview

@app.get("/me")
def me_view(year: Year, me: Me, db: DB):
    taken, pending = vacation_usage(db, year).get(me.id, [0, 0])
    return {**employee_out(me), "taken": taken, "pending": pending,
            "remaining": me.days - taken - pending}


@app.get("/report.csv", dependencies=[Depends(hr_only)])
def report(year: Year, db: DB):
    usage = vacation_usage(db, year)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["name", "email", "days", "taken", "pending", "remaining"])
    for e in db.exec(select(Employee).order_by(Employee.name, Employee.id)).all():
        taken, pending = usage.get(e.id, [0, 0])
        writer.writerow([e.name, e.email, e.days, taken, pending, e.days - taken - pending])
    return Response(buffer.getvalue(), media_type="text/csv")


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```