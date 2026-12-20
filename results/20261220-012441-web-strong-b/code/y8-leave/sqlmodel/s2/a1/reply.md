```python
import csv, hashlib, hmac, io, os, re, secrets, sys
import datetime as dt
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import StringConstraints
from sqlalchemy import event
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
ACTIVE = ["pending", "approved"]
Status = Literal["pending", "approved", "rejected", "cancelled"]
Kind = Literal["vacation", "unpaid", "sick"]

# --- models: input classes hold the limits, tables hold the columns

class Input(SQLModel):
    model_config = {"strict": True}

class EmployeeInput(Input):
    name: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    email: Annotated[str, StringConstraints(min_length=3, max_length=100, pattern="@")]
    manager_id: Annotated[int, Field(ge=1, lt=2**63)] | None = None
    days: Annotated[int, Field(ge=0, le=60)]

class EmployeePatch(Input):
    manager_id: Annotated[int, Field(ge=1, lt=2**63)] | None = None
    days: Annotated[int, Field(ge=0, le=60)] = None      # missing: keep; null: 400 (strict int)

class RequestInput(Input):
    type: Literal["vacation", "unpaid", "sick"]
    from_: str = Field(alias="from", max_length=10)
    to: str = Field(max_length=10)
    comment: Annotated[str, StringConstraints(max_length=500)] = ""

class DecisionInput(Input):
    approve: bool

class Employee(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str
    email: str = Field(unique=True)
    manager_id: int | None = Field(None, foreign_key="employee.id")
    days: int
    key_hash: str = Field(index=True)

class Holiday(SQLModel, table=True):
    day: dt.date = Field(primary_key=True)

class LeaveRequest(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    employee_id: int = Field(foreign_key="employee.id", index=True)
    type: str
    start_date: dt.date
    end_date: dt.date
    days: int
    comment: str
    status: str
    decided_by: str | None = None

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

def sha(token: str) -> str: return hashlib.sha256(token.encode()).hexdigest()

def is_admin(key: str) -> bool:
    return bool(ADMIN_KEY) and hmac.compare_digest(key.encode(), ADMIN_KEY.encode())

def hr(x_admin_key: Annotated[str, Header()] = "") -> None:
    if not is_admin(x_admin_key): raise HTTPException(403, "HR only")

def employee_by_key(key: str) -> Employee | None:
    if not key: return None
    with Session(engine) as db:                         # its own session: must not hold the write lock
        return db.exec(select(Employee).where(Employee.key_hash == sha(key))).first()

def current_employee(x_api_key: Annotated[str, Header()] = "") -> Employee:
    emp = employee_by_key(x_api_key)
    if emp is None: raise HTTPException(401, "log in first")
    return emp

Me = Annotated[Employee, Depends(current_employee)]
Id = Annotated[int, Path(ge=1, lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def parse_day(text: str) -> dt.date:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text): raise HTTPException(400, "date must look like 2031-05-20")
    try: return dt.date.fromisoformat(text)
    except ValueError: raise HTTPException(400, "date does not exist")

def count_days(db: Session, start: dt.date, end: dt.date) -> int:
    holidays = set(db.exec(select(Holiday.day).where(Holiday.day >= start, Holiday.day <= end)).all())
    total = 0
    for n in range((end - start).days + 1):
        day = start + dt.timedelta(days=n)
        if day.weekday() < 5 and day not in holidays: total += 1
    return total

def usage(db: Session, year: int, employee_id: int | None = None) -> dict[int, list[int]]:
    """employee id -> [approved vacation days, pending vacation days] starting in that year."""
    query = select(LeaveRequest.employee_id, LeaveRequest.status, LeaveRequest.days).where(
        LeaveRequest.type == "vacation", LeaveRequest.status.in_(ACTIVE),
        LeaveRequest.start_date >= dt.date(year, 1, 1), LeaveRequest.start_date <= dt.date(year, 12, 31))
    if employee_id is not None: query = query.where(LeaveRequest.employee_id == employee_id)
    totals: dict[int, list[int]] = {}
    for emp, status, days in db.exec(query):
        totals.setdefault(emp, [0, 0])[0 if status == "approved" else 1] += days
    return totals

def check_manager(db: Session, emp_id: int | None, manager_id: int | None) -> None:
    if manager_id is None: return
    if db.get(Employee, manager_id) is None: raise HTTPException(400, "unknown manager")
    seen: set[int] = set()
    cur: int | None = manager_id
    while cur is not None and cur not in seen:
        if cur == emp_id: raise HTTPException(409, "nobody may be their own manager")
        seen.add(cur)
        cur = db.get(Employee, cur).manager_id

def employee_out(e: Employee) -> dict:
    return {"id": e.id, "name": e.name, "email": e.email, "manager_id": e.manager_id, "days": e.days}

def request_out(r: LeaveRequest, name: str, owner: bool) -> dict:
    hide = r.type == "sick" and not owner               # why somebody is sick is private
    return {"id": r.id, "employee": name, "type": r.type, "from": r.start_date.isoformat(),
            "to": r.end_date.isoformat(), "days": r.days, "comment": None if hide else r.comment,
            "status": r.status, "decided_by": r.decided_by}

def listed(query, status, kind):
    if status is not None: query = query.where(LeaveRequest.status == status)
    if kind is not None: query = query.where(LeaveRequest.type == kind)
    return query.order_by(LeaveRequest.start_date, LeaveRequest.id)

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
    field = next((x for x in first["loc"][1:] if isinstance(x, str)), first["loc"][0])
    return JSONResponse({"error": f"{field}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request, e): return JSONResponse({"error": "internal error"}, 500)

# --- employees

@app.get("/health")
def health(): return {"ok": True}

@app.post("/employees", status_code=201, dependencies=[Depends(hr)])
def create_employee(d: EmployeeInput, db: DB):
    check_manager(db, None, d.manager_id)
    if db.exec(select(Employee.id).where(Employee.email == d.email)).first() is not None:
        raise HTTPException(409, "email is taken")
    key = secrets.token_urlsafe(32)
    emp = Employee(name=d.name, email=d.email, manager_id=d.manager_id, days=d.days, key_hash=sha(key))
    db.add(emp)
    db.flush()                                          # sets emp.id
    return {**employee_out(emp), "api_key": key}

@app.get("/employees", dependencies=[Depends(hr)])
def list_employees(db: DB, q: str = ""):
    needle = q.casefold()
    rows = db.exec(select(Employee).order_by(Employee.name, Employee.id)).all()
    return [employee_out(e) for e in rows if needle in e.name.casefold()]

@app.patch("/employees/{id}", dependencies=[Depends(hr)])
def patch_employee(id: Id, d: EmployeePatch, db: DB):
    emp = find(db, Employee, id)
    if "manager_id" in d.model_fields_set:
        check_manager(db, emp.id, d.manager_id)
        emp.manager_id = d.manager_id
    if "days" in d.model_fields_set: emp.days = d.days
    return employee_out(emp)

@app.post("/employees/{id}/key", dependencies=[Depends(hr)])
def new_key(id: Id, db: DB):
    emp = find(db, Employee, id)
    key = secrets.token_urlsafe(32)
    emp.key_hash = sha(key)
    return {"api_key": key}

@app.put("/holidays/{date}", dependencies=[Depends(hr)])
def put_holiday(date: str, db: DB):
    day = parse_day(date)
    if db.get(Holiday, day) is None: db.add(Holiday(day=day))
    return {"date": day.isoformat()}

# --- requests

@app.post("/requests", status_code=201)
def create_request(d: RequestInput, me: Me, db: DB):
    start, end = parse_day(d.from_), parse_day(d.to)
    if start > end or start.year != end.year: raise HTTPException(400, "from must not be after to, same year")
    days = count_days(db, start, end)
    if days < 1: raise HTTPException(400, "no working days in the range")
    emp = db.get(Employee, me.id)                       # re-read inside the write transaction
    clash = db.exec(select(LeaveRequest.id).where(
        LeaveRequest.employee_id == me.id, LeaveRequest.status.in_(ACTIVE),
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start)).first()
    if clash is not None: raise HTTPException(409, "overlaps another request")
    if d.type == "vacation":
        taken, pending = usage(db, start.year, me.id).get(me.id, [0, 0])
        if taken + pending + days > emp.days: raise HTTPException(409, "not enough vacation days left")
    row = LeaveRequest(employee_id=me.id, type=d.type, start_date=start, end_date=end, days=days,
                       comment=d.comment, status="approved" if d.type == "sick" else "pending", decided_by=None)
    db.add(row)
    db.flush()                                          # sets row.id
    return request_out(row, me.name, True)

@app.get("/requests")
def my_requests(me: Me, db: DB, status: Status | None = None,
                kind: Annotated[Kind | None, Query(alias="type")] = None):
    query = listed(select(LeaveRequest).where(LeaveRequest.employee_id == me.id), status, kind)
    return [request_out(r, me.name, True) for r in db.exec(query).all()]

@app.get("/team/requests")
def team_requests(me: Me, db: DB, status: Status | None = None,
                  kind: Annotated[Kind | None, Query(alias="type")] = None):
    query = select(LeaveRequest, Employee.name).join(Employee, LeaveRequest.employee_id == Employee.id) \
        .where(Employee.manager_id == me.id)
    return [request_out(r, name, False) for r, name in db.exec(listed(query, status, kind)).all()]

@app.post("/requests/{id}/decision")
def decide(id: Id, d: DecisionInput, db: DB,
           x_admin_key: Annotated[str, Header()] = "", x_api_key: Annotated[str, Header()] = ""):
    admin = is_admin(x_admin_key)
    me = None if admin else employee_by_key(x_api_key)
    if not admin and me is None: raise HTTPException(401, "log in first")
    req = find(db, LeaveRequest, id)
    owner = db.get(Employee, req.employee_id)
    if not admin and owner.manager_id != me.id: raise HTTPException(403, "only the manager or HR decides")
    if req.status != "pending": raise HTTPException(409, "not pending")
    req.status = "approved" if d.approve else "rejected"
    req.decided_by = "HR" if admin else me.name
    return request_out(req, owner.name, False)

@app.post("/requests/{id}/cancel")
def cancel(id: Id, me: Me, db: DB):
    req = find(db, LeaveRequest, id)
    if req.employee_id != me.id: raise HTTPException(403, "not your request")
    if req.status not in ACTIVE: raise HTTPException(409, "neither pending nor approved")
    req.status = "cancelled"
    return request_out(req, me.name, True)

# --- overview

@app.get("/me")
def my_overview(year: Annotated[int, Query(ge=1, le=9999)], me: Me, db: DB):
    emp = db.get(Employee, me.id)
    taken, pending = usage(db, year, me.id).get(me.id, [0, 0])
    return {**employee_out(emp), "taken": taken, "pending": pending,
            "remaining": emp.days - taken - pending}

@app.get("/report.csv", dependencies=[Depends(hr)])
def report(year: Annotated[int, Query(ge=1, le=9999)], db: DB):
    totals = usage(db, year)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["name", "email", "days", "taken", "pending", "remaining"])
    for e in db.exec(select(Employee).order_by(Employee.name, Employee.id)).all():
        taken, pending = totals.get(e.id, [0, 0])
        writer.writerow([e.name, e.email, e.days, taken, pending, e.days - taken - pending])
    return Response(out.getvalue(), media_type="text/csv")

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```