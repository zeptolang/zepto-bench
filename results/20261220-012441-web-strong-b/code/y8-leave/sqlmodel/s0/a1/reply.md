```python
import csv
import hashlib
import hmac
import io
import os
import secrets
import sys
from datetime import date, timedelta
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import StringConstraints
from sqlalchemy import event, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)

# --- models

DAY = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
Kind = Literal["vacation", "unpaid", "sick"]
State = Literal["pending", "approved", "rejected", "cancelled"]
Email = Annotated[str, StringConstraints(min_length=3, max_length=100, pattern=r"^[^@\s]+@[^@\s]+$")]
DayText = Annotated[str, StringConstraints(pattern=DAY)]


class Input(SQLModel):
    model_config = {"strict": True}


class EmployeeInput(Input):
    name: str = Field(min_length=1, max_length=80)
    email: Email
    manager_id: int | None = Field(None, ge=1, lt=2**63)
    days: int = Field(ge=0, le=60)


class EmployeePatch(Input):
    manager_id: int | None = Field(None, ge=1, lt=2**63)
    days: int = Field(None, ge=0, le=60)


class Decision(Input):
    approve: bool


class RequestInput(Input):
    type: Kind
    from_: DayText = Field(alias="from")
    to: DayText
    comment: str = Field("", max_length=500)


class Employee(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str
    email: str = Field(unique=True)
    manager_id: int | None = Field(None, foreign_key="employee.id")
    days: int
    key_hash: str = Field(unique=True)


class Holiday(SQLModel, table=True):
    day: date = Field(primary_key=True)


class LeaveRequest(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    employee_id: int = Field(foreign_key="employee.id", index=True)
    type: str
    from_date: date
    to_date: date
    days: int
    comment: str
    status: str
    decided_by: str | None = None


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


def sha(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str]:
    key = secrets.token_urlsafe(32)
    return key, sha(key)


def is_hr(request: Request) -> bool:
    expected = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("X-Admin-Key", "")
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def hr_only(request: Request):
    if not is_hr(request):
        raise HTTPException(403, "HR only")


def current_employee(request: Request) -> Employee:
    key = request.headers.get("X-Api-Key", "")
    with Session(engine) as db:                         # its own session: must not hold the write lock
        emp = db.exec(select(Employee).where(Employee.key_hash == sha(key))).first()
    if not emp:
        raise HTTPException(401, "missing or unknown API key")
    return emp


def decider(request: Request):
    return "HR" if is_hr(request) else current_employee(request)


Me = Annotated[Employee, Depends(current_employee)]
Who = Annotated[object, Depends(decider)]
Id = Annotated[int, Path(lt=2**63)]
DayPath = Annotated[str, Path(pattern=DAY)]
Year = Annotated[int, Query(ge=1, le=9999)]


def find(db: Session, model, id):
    if not (row := db.get(model, id)):
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def parse_day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, "bad date, use YYYY-MM-DD")


def working_days(start: date, end: date, holidays: set[date]) -> int:
    total, day = 0, start
    while day <= end:
        if day.weekday() < 5 and day not in holidays:
            total += 1
        day += timedelta(days=1)
    return total


def usage(db: Session, year: int, only: int | None = None) -> dict[int, dict[str, int]]:
    query = (select(LeaveRequest.employee_id, LeaveRequest.status, func.sum(LeaveRequest.days))
             .where(LeaveRequest.type == "vacation",
                    LeaveRequest.status.in_(["pending", "approved"]),
                    LeaveRequest.from_date >= date(year, 1, 1),
                    LeaveRequest.from_date <= date(year, 12, 31)))
    if only is not None:
        query = query.where(LeaveRequest.employee_id == only)
    out: dict[int, dict[str, int]] = {}
    for eid, status, total in db.exec(query.group_by(LeaveRequest.employee_id, LeaveRequest.status)).all():
        out.setdefault(eid, {})[status] = int(total)
    return out


def tally(use: dict[int, dict[str, int]], eid: int) -> tuple[int, int]:
    got = use.get(eid, {})
    return got.get("approved", 0), got.get("pending", 0)


def public(emp: Employee) -> dict:
    return {"id": emp.id, "name": emp.name, "email": emp.email,
            "manager_id": emp.manager_id, "days": emp.days}


def render(row: LeaveRequest, name: str, viewer: int | None) -> dict:
    hidden = row.type == "sick" and row.employee_id != viewer   # the reason for sickness is private
    return {
        "id": row.id, "employee": name, "type": row.type,
        "from": row.from_date.isoformat(), "to": row.to_date.isoformat(),
        "days": row.days, "comment": None if hidden else row.comment,
        "status": row.status, "decided_by": row.decided_by,
    }


REQUESTS = select(LeaveRequest, Employee.name).join(Employee, Employee.id == LeaveRequest.employee_id)


def listing(db: Session, query, viewer: int, state, kind) -> list[dict]:
    if state is not None:
        query = query.where(LeaveRequest.status == state)
    if kind is not None:
        query = query.where(LeaveRequest.type == kind)
    rows = db.exec(query.order_by(LeaveRequest.from_date, LeaveRequest.id)).all()
    return [render(row, name, viewer) for row, name in rows]


class BodyLimit:
    def __init__(self, app, limit: int = 1 << 20):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            for name, value in scope["headers"]:
                if name == b"content-length" and value.isdigit() and int(value) > self.limit:
                    await JSONResponse({"error": "body over 1 MB"}, 413)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(BodyLimit)


@app.exception_handler(StarletteHTTPException)
def http_error(request, e):
    return JSONResponse({"error": e.detail}, e.status_code)


@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    where = ".".join(str(part) for part in first["loc"][1:])
    return JSONResponse({"error": f"{where or 'body'}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e):
    return JSONResponse({"error": "internal error"}, 500)


# --- endpoints

@app.get("/health")
def health():
    return {"ok": True}


@app.post("/employees", status_code=201, dependencies=[Depends(hr_only)])
def add_employee(d: EmployeeInput, db: DB):
    if d.manager_id is not None and db.get(Employee, d.manager_id) is None:
        raise HTTPException(400, "unknown manager")
    key, digest = new_key()
    emp = Employee(name=d.name, email=d.email, manager_id=d.manager_id, days=d.days, key_hash=digest)
    db.add(emp)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "email is already used")
    return {**public(emp), "api_key": key}


@app.get("/employees", dependencies=[Depends(hr_only)])
def list_employees(db: DB, q: str = ""):
    needle = q.casefold()
    rows = db.exec(select(Employee).order_by(Employee.name, Employee.id)).all()
    return [public(e) for e in rows if needle in e.name.casefold()]


@app.patch("/employees/{id}", dependencies=[Depends(hr_only)])
def edit_employee(id: Id, d: EmployeePatch, db: DB):
    emp = find(db, Employee, id)
    if "days" in d.model_fields_set:
        emp.days = d.days
    if "manager_id" in d.model_fields_set:
        boss = d.manager_id
        if boss is not None:
            if db.get(Employee, boss) is None:
                raise HTTPException(400, "unknown manager")
            seen: set[int] = set()
            cur: int | None = boss
            while cur is not None and cur not in seen:
                if cur == emp.id:
                    raise HTTPException(409, "nobody may be their own manager")
                seen.add(cur)
                cur = db.get(Employee, cur).manager_id
        emp.manager_id = boss
    return public(emp)


@app.post("/employees/{id}/key", dependencies=[Depends(hr_only)])
def reset_key(id: Id, db: DB):
    emp = find(db, Employee, id)
    key, emp.key_hash = new_key()
    return {"api_key": key}


@app.put("/holidays/{day}", dependencies=[Depends(hr_only)])
def set_holiday(day: DayPath, db: DB):
    value = parse_day(day)
    if db.get(Holiday, value) is None:
        db.add(Holiday(day=value))
    return {"date": value.isoformat()}


@app.post("/requests", status_code=201)
def ask(d: RequestInput, me: Me, db: DB):
    start, end = parse_day(d.from_), parse_day(d.to)
    if start > end or start.year != end.year:
        raise HTTPException(400, "from must not be after to, both in the same year")
    holidays = set(db.exec(select(Holiday.day).where(Holiday.day >= start, Holiday.day <= end)).all())
    days = working_days(start, end, holidays)
    if days < 1:
        raise HTTPException(400, "no working days in the range")
    clash = db.exec(select(LeaveRequest.id).where(
        LeaveRequest.employee_id == me.id,
        LeaveRequest.status.in_(["pending", "approved"]),
        LeaveRequest.from_date <= end,
        LeaveRequest.to_date >= start)).first()
    if clash is not None:
        raise HTTPException(409, "overlaps another pending or approved request")
    if d.type == "vacation":
        allowance = db.get(Employee, me.id).days
        taken, pending = tally(usage(db, start.year, me.id), me.id)
        if taken + pending + days > allowance:
            raise HTTPException(409, "not enough vacation days left")
    status = "approved" if d.type == "sick" else "pending"
    row = LeaveRequest(employee_id=me.id, type=d.type, from_date=start, to_date=end,
                       days=days, comment=d.comment, status=status, decided_by=None)
    db.add(row)
    db.flush()
    return render(row, me.name, me.id)


@app.get("/requests")
def own_requests(me: Me, db: DB,
                 state: Annotated[State | None, Query(alias="status")] = None,
                 kind: Annotated[Kind | None, Query(alias="type")] = None):
    return listing(db, REQUESTS.where(LeaveRequest.employee_id == me.id), me.id, state, kind)


@app.get("/team/requests")
def team_requests(me: Me, db: DB,
                  state: Annotated[State | None, Query(alias="status")] = None,
                  kind: Annotated[Kind | None, Query(alias="type")] = None):
    return listing(db, REQUESTS.where(Employee.manager_id == me.id), me.id, state, kind)


@app.post("/requests/{id}/decision")
def decide(id: Id, d: Decision, who: Who, db: DB):
    row = find(db, LeaveRequest, id)
    owner = db.get(Employee, row.employee_id)
    if isinstance(who, str):
        by = who
    elif owner.manager_id == who.id:
        by = who.name
    else:
        raise HTTPException(403, "only the manager or HR decides")
    if row.status != "pending":
        raise HTTPException(409, "request is not pending")
    row.status = "approved" if d.approve else "rejected"
    row.decided_by = by
    return render(row, owner.name, None)


@app.post("/requests/{id}/cancel")
def cancel(id: Id, me: Me, db: DB):
    row = find(db, LeaveRequest, id)
    if row.employee_id != me.id:
        raise HTTPException(403, "not your request")
    if row.status not in ("pending", "approved"):
        raise HTTPException(409, "request is neither pending nor approved")
    row.status = "cancelled"
    return render(row, me.name, me.id)


@app.get("/me")
def me_view(year: Year, me: Me, db: DB):
    emp = db.get(Employee, me.id)
    taken, pending = tally(usage(db, year, me.id), me.id)
    return {**public(emp), "taken": taken, "pending": pending,
            "remaining": emp.days - taken - pending}


@app.get("/report.csv", dependencies=[Depends(hr_only)])
def report(year: Year, db: DB):
    use = usage(db, year)
    buffer = io.StringIO()
    out = csv.writer(buffer)
    out.writerow(["name", "email", "days", "taken", "pending", "remaining"])
    for emp in db.exec(select(Employee).order_by(Employee.name, Employee.id)).all():
        taken, pending = tally(use, emp.id)
        out.writerow([emp.name, emp.email, emp.days, taken, pending, emp.days - taken - pending])
    return Response(buffer.getvalue(), media_type="text/csv")


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```