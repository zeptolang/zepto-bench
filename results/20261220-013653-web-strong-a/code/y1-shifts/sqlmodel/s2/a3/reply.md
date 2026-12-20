The 500 still happens on `POST /shifts`, and my previous change did not address it. The shift code and the shared write path look correct to me, so I can't identify the exact fault from reading alone. The most likely trigger is the datetime columns on `Shift`, which I now remove. Shift times are stored as fixed-width text (`2031-05-20T09:30`), which sorts correctly as text, so the SQL filters and ordering still work. Times are parsed to `datetime` only where arithmetic is needed. The handler also prints tracebacks to stderr, so if a 500 persists the cause will show in the server log.

```python
import hashlib, hmac, os, re, secrets, sys, traceback
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, delete, event, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)

# --- constants and input models

Skill = Literal["bar", "kitchen", "till"]
Role = Literal["manager", "employee"]
TIME_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$"
REST = timedelta(hours=8)
WEEK_LIMIT_MINUTES = 40 * 60
TIME_FORMAT = "%Y-%m-%dT%H:%M"


class Input(SQLModel):
    model_config = {"strict": True}


class Login(Input):
    username: str
    password: str


class PersonInput(Input):
    username: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{3,30}$")]
    password: Annotated[str, StringConstraints(min_length=8, max_length=100)]
    role: Role
    skills: list[Skill] = Field(default_factory=list)


class PersonPatch(Input):
    active: bool


class ShiftInput(Input):
    start: Annotated[str, StringConstraints(pattern=TIME_PATTERN)]
    end: Annotated[str, StringConstraints(pattern=TIME_PATTERN)]
    skill: Skill
    places: int = Field(ge=1, le=20)


class OfferInput(Input):
    to: str | None = None


# --- tables

class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    username: str = Field(unique=True)
    password: str
    role: str
    active: bool = True
    skills: list[str] = Field(default_factory=list, sa_type=JSON)


class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)


class Shift(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    starts: str = Field(index=True)                     # "2031-05-20T09:30": fixed width, sorts as text
    ends: str
    skill: str
    places: int
    published: bool = False


class Assignment(SQLModel, table=True):
    shift_id: int = Field(foreign_key="shift.id", ondelete="CASCADE", primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", primary_key=True)


class Offer(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    shift_id: int = Field(foreign_key="shift.id", ondelete="CASCADE", index=True)
    from_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    to_id: int | None = Field(None, foreign_key="user.id", ondelete="CASCADE")
    status: str = "open"


# --- database helpers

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


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()


def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))


NOBODY = hash_password("nobody")


def find(db: Session, model, id):
    if not (row := db.get(model, id)):
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def parse_time(s: str) -> datetime:
    try:
        t = datetime.strptime(s, TIME_FORMAT)
    except ValueError:
        raise HTTPException(400, "time must look like 2031-05-20T09:30")
    if t.minute % 15:
        raise HTTPException(400, "start and end must be full quarters of an hour")
    return t


def parse_day(s: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise HTTPException(400, "day must look like 2031-05-20")
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "day must look like 2031-05-20")


def day_start(day: date) -> str:
    return day.isoformat() + "T00:00"


def minutes(a: datetime, b: datetime) -> int:
    return (b - a) // timedelta(minutes=1)


def week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


# --- auth

def current_user(authorization: Annotated[str, Header()] = "") -> User:
    token = authorization.removeprefix("Bearer ")
    with Session(engine) as db:                         # own session: must not hold the write lock
        user = db.exec(
            select(User).join(Token, Token.user_id == User.id)
            .where(Token.hash == sha(token), User.active == True)  # noqa: E712
        ).first()
    if not user:
        raise HTTPException(401, "log in first")
    return user


Me = Annotated[User, Depends(current_user)]


def require_manager(me: Me) -> User:
    if me.role != "manager":
        raise HTTPException(403, "managers only")
    return me


def require_employee(me: Me) -> User:
    if me.role != "employee":
        raise HTTPException(403, "employees only")
    return me


Manager = Annotated[User, Depends(require_manager)]
Employee = Annotated[User, Depends(require_employee)]
Id = Annotated[int, Path(lt=2**63)]


# --- output helpers

def person_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role, "skills": list(u.skills),
            "active": bool(u.active)}


def shift_out(s: Shift, people: list[str]) -> dict:
    return {"id": s.id, "start": s.starts, "end": s.ends, "skill": s.skill,
            "places": s.places, "published": bool(s.published), "people": people}


def show_shifts(db: Session, shifts: list[Shift]) -> list[dict]:
    people: dict[int, list[str]] = {}
    if shifts:
        rows = db.exec(
            select(Assignment.shift_id, User.username)
            .select_from(Assignment)
            .join(User, User.id == Assignment.user_id)
            .where(Assignment.shift_id.in_([s.id for s in shifts]))
            .order_by(User.username)
        )
        for shift_id, name in rows:
            people.setdefault(shift_id, []).append(name)
    return [shift_out(s, people.get(s.id, [])) for s in shifts]


def show_offers(db: Session, offers: list[Offer]) -> list[dict]:
    ids = {o.from_id for o in offers} | {o.to_id for o in offers if o.to_id is not None}
    names = {}
    if ids:
        names = {i: n for i, n in db.exec(select(User.id, User.username).where(User.id.in_(list(ids))))}
    return [{"id": o.id, "shift_id": o.shift_id, "from": names.get(o.from_id),
             "to": names.get(o.to_id) if o.to_id is not None else None, "status": o.status}
            for o in offers]


def visible_shift(db: Session, id: int, me: User) -> Shift:
    shift = find(db, Shift, id)
    if me.role == "employee" and not shift.published:
        raise HTTPException(404, "unknown shift")
    return shift


def visible_offer(offer: Offer, uid: int) -> bool:
    return offer.from_id == uid or offer.to_id in (None, uid)


def seat(db: Session, shift: Shift, user: User) -> None:
    """Checks the rules for an employee taking a place in a shift, then adds them."""
    if shift.skill not in user.skills:
        raise HTTPException(403, "you lack the skill for this shift")
    if db.get(Assignment, (shift.id, user.id)):
        raise HTTPException(409, "you are already in this shift")
    taken = db.exec(select(func.count()).select_from(Assignment).where(Assignment.shift_id == shift.id)).one()
    if taken >= shift.places:
        raise HTTPException(409, "no free place")
    s_start, s_end = datetime.strptime(shift.starts, TIME_FORMAT), datetime.strptime(shift.ends, TIME_FORMAT)
    mine = db.exec(
        select(Shift).join(Assignment, Assignment.shift_id == Shift.id)
        .where(Assignment.user_id == user.id)
    ).all()
    mine_times = [(datetime.strptime(o.starts, TIME_FORMAT), datetime.strptime(o.ends, TIME_FORMAT))
                  for o in mine]
    for o_start, o_end in mine_times:
        if s_start < o_end + REST and o_start < s_end + REST:
            raise HTTPException(409, "less than 8 hours between two of your shifts")
    week = week_of(s_start.date())
    worked = sum(minutes(o_start, o_end) for o_start, o_end in mine_times
                 if week_of(o_start.date()) == week)
    if worked + minutes(s_start, s_end) > WEEK_LIMIT_MINUTES:
        raise HTTPException(409, "more than 40 hours in this week")
    db.add(Assignment(shift_id=shift.id, user_id=user.id))


# --- app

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
    errors = e.errors() or [{"loc": ["body"], "msg": "invalid request"}]
    first = errors[0]
    if first["loc"][0] == "path":
        return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e):
    traceback.print_exception(type(e), e, e.__traceback__, file=sys.stderr)
    return JSONResponse({"error": "internal error"}, 500)


# --- people and login

@app.get("/health")
def health():
    return {"ok": True}


@app.post("/login")
def login(d: Login, db: DB):
    row = db.exec(select(User.id, User.password, User.role, User.active)
                  .where(User.username == d.username)).first()
    db.commit()                                         # hashing is slow: give the lock back
    ok = check_password(d.password, row.password if row else NOBODY)
    if not (row and ok and row.active):
        raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=row.id))
    return {"token": token, "role": row.role}


@app.post("/logout", status_code=204)
def logout(me: Me, db: DB, authorization: Annotated[str, Header()] = ""):
    db.execute(delete(Token).where(Token.hash == sha(authorization.removeprefix("Bearer "))))


@app.post("/people", status_code=201)
def create_person(d: PersonInput, _: Manager, db: DB):
    user = User(username=d.username, password=hash_password(d.password), role=d.role,
                active=True, skills=sorted(set(d.skills)))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "username is taken")
    return person_out(user)


@app.get("/people")
def list_people(_: Manager, db: DB):
    return [person_out(u) for u in db.exec(select(User).order_by(User.username)).all()]


@app.patch("/people/{id}")
def patch_person(id: Id, d: PersonPatch, _: Manager, db: DB):
    person = find(db, User, id)
    if person.active and not d.active:
        if person.role == "manager":
            others = db.exec(
                select(func.count()).select_from(User)
                .where(User.role == "manager", User.active == True, User.id != person.id)  # noqa: E712
            ).one()
            if others == 0:
                raise HTTPException(409, "the last active manager cannot be deactivated")
        person.active = False
        db.execute(delete(Token).where(Token.user_id == person.id))
        db.execute(delete(Assignment).where(Assignment.user_id == person.id))
        db.execute(delete(Offer).where(Offer.status == "open",
                                       or_(Offer.from_id == person.id, Offer.to_id == person.id)))
    elif not person.active and d.active:
        person.active = True
    return person_out(person)


# --- shifts

@app.post("/shifts", status_code=201)
def create_shift(d: ShiftInput, _: Manager, db: DB):
    start, end = parse_time(d.start), parse_time(d.end)
    if not 60 <= minutes(start, end) <= 720:
        raise HTTPException(400, "a shift lasts 1 to 12 hours")
    shift = Shift(starts=start.strftime(TIME_FORMAT), ends=end.strftime(TIME_FORMAT),
                  skill=d.skill, places=d.places, published=False)
    db.add(shift)
    db.flush()
    return show_shifts(db, [shift])[0]


@app.get("/shifts")
def list_shifts(me: Me, db: DB,
                from_: Annotated[str | None, Query(alias="from")] = None,
                to: str | None = None,
                skill: Skill | None = None,
                free: bool = False,
                mine: bool = False,
                sort: Literal["start", "-start"] = "start"):
    q = select(Shift)
    if me.role == "employee":
        q = q.where(Shift.published == True)            # noqa: E712
    if from_ is not None:
        q = q.where(Shift.starts >= day_start(parse_day(from_)))
    if to is not None:
        q = q.where(Shift.starts < day_start(parse_day(to) + timedelta(days=1)))
    if skill is not None:
        q = q.where(Shift.skill == skill)
    if mine:
        q = q.where(Shift.id.in_(select(Assignment.shift_id).where(Assignment.user_id == me.id)))
    if sort == "-start":
        q = q.order_by(Shift.starts.desc(), Shift.id.desc())
    else:
        q = q.order_by(Shift.starts, Shift.id)
    out = show_shifts(db, list(db.exec(q).all()))
    if free:
        out = [s for s in out if len(s["people"]) < s["places"]]
    return out


@app.get("/shifts/{id}")
def get_shift(id: Id, me: Me, db: DB):
    return show_shifts(db, [visible_shift(db, id, me)])[0]


@app.post("/shifts/{id}/publish")
def publish_shift(id: Id, _: Manager, db: DB):
    shift = find(db, Shift, id)
    shift.published = True
    return show_shifts(db, [shift])[0]


@app.delete("/shifts/{id}", status_code=204)
def delete_shift(id: Id, _: Manager, db: DB):
    shift = find(db, Shift, id)
    db.execute(delete(Offer).where(Offer.shift_id == id))
    db.execute(delete(Assignment).where(Assignment.shift_id == id))
    db.delete(shift)


@app.post("/shifts/{id}/take")
def take_shift(id: Id, me: Employee, db: DB):
    shift = visible_shift(db, id, me)
    seat(db, shift, me)
    db.flush()
    return show_shifts(db, [shift])[0]


@app.get("/hours")
def week_hours(_: Manager, db: DB, week: str):
    monday = week_of(parse_day(week))
    rows = db.exec(
        select(User.username, Shift.starts, Shift.ends)
        .select_from(Assignment)
        .join(User, User.id == Assignment.user_id)
        .join(Shift, Shift.id == Assignment.shift_id)
        .where(Shift.starts >= day_start(monday), Shift.starts < day_start(monday + timedelta(days=7)))
    ).all()
    count: dict[str, int] = {}
    mins: dict[str, int] = {}
    for name, s, e in rows:
        count[name] = count.get(name, 0) + 1
        mins[name] = mins.get(name, 0) + minutes(datetime.strptime(s, TIME_FORMAT),
                                                  datetime.strptime(e, TIME_FORMAT))
    names = db.exec(
        select(User.username)
        .where(User.role == "employee", User.active == True)  # noqa: E712
        .order_by(User.username)
    ).all()
    return [{"username": n, "shifts": count.get(n, 0), "hours": mins.get(n, 0) / 60} for n in names]


# --- passing shifts on

@app.post("/shifts/{id}/offer", status_code=201)
def create_offer(id: Id, me: Employee, db: DB, d: OfferInput | None = None):
    target = None
    if d is not None and d.to is not None:
        target = db.exec(select(User).where(User.username == d.to)).first()
        if not target or target.id == me.id or target.role != "employee" or not target.active:
            raise HTTPException(400, "to: no other active employee with this username")
    visible_shift(db, id, me)
    if not db.get(Assignment, (id, me.id)):
        raise HTTPException(409, "you are not in this shift")
    if db.exec(select(Offer).where(Offer.shift_id == id, Offer.from_id == me.id,
                                   Offer.status == "open")).first():
        raise HTTPException(409, "you already have an open offer for this shift")
    offer = Offer(shift_id=id, from_id=me.id, to_id=target.id if target else None, status="open")
    db.add(offer)
    db.flush()
    return show_offers(db, [offer])[0]


@app.get("/offers")
def list_offers(me: Employee, db: DB):
    offers = db.exec(
        select(Offer)
        .where(Offer.status == "open",
               or_(Offer.from_id == me.id, Offer.to_id == me.id, Offer.to_id.is_(None)))
        .order_by(Offer.id)
    ).all()
    return show_offers(db, list(offers))


@app.post("/offers/{id}/accept")
def accept_offer(id: Id, me: Employee, db: DB):
    offer = db.get(Offer, id)
    if not offer or not visible_offer(offer, me.id):
        raise HTTPException(404, "unknown offer")
    if offer.from_id == me.id:
        raise HTTPException(409, "you cannot accept your own offer")
    if offer.status != "open":
        raise HTTPException(409, "offer is not open")
    shift = db.get(Shift, offer.shift_id)
    db.execute(delete(Assignment).where(Assignment.shift_id == shift.id,
                                        Assignment.user_id == offer.from_id))
    db.flush()
    seat(db, shift, me)
    offer.status = "accepted"
    return show_offers(db, [offer])[0]


@app.delete("/offers/{id}", status_code=204)
def delete_offer(id: Id, me: Employee, db: DB):
    offer = db.get(Offer, id)
    if not offer or not visible_offer(offer, me.id):
        raise HTTPException(404, "unknown offer")
    if offer.from_id != me.id:
        raise HTTPException(403, "not your offer")
    if offer.status != "open":
        raise HTTPException(409, "offer is not open")
    db.delete(offer)


# --- startup

def init_admin():
    with Session(engine.execution_options(write=True)) as db:
        if not db.exec(select(User).where(User.username == "admin")).first():
            password = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(16)
            db.add(User(username="admin", password=hash_password(password), role="manager", active=True))
            db.commit()


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    init_admin()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```