The same 500 persists after the last change, so the cause is in the shift-creation path itself, not in the listing query. The one thing `Shift` does differently from the working models is store `datetime` columns. I can't confirm that from the code alone, so I've removed the datetime column type from the path entirely. Shift times are now stored as the same `YYYY-MM-DDTHH:MM` text the API uses. This also keeps ordering and range filters correct, since that format sorts as text. Datetimes are only parsed in Python when computing rest periods and weekly hours. Errors still print a traceback to stderr.

```python
import hashlib, hmac, os, secrets, sys, traceback
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, delete as sa_delete, event, func, or_
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- input models: validation only

Skill = Literal["bar", "kitchen", "till"]
Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{3,30}$")]
Stamp = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$")]
REST = timedelta(hours=8)
MAX_WEEK_HOURS = 40
FMT = "%Y-%m-%dT%H:%M"


class Input(SQLModel):
    model_config = {"strict": True}


class Credentials(Input):
    username: str
    password: str


class PersonInput(Input):
    username: Username
    password: str = Field(min_length=8, max_length=100)
    role: Literal["manager", "employee"]
    skills: list[Skill] = Field(default_factory=list)


class PersonPatch(Input):
    active: bool


class ShiftInput(Input):
    start: Stamp
    end: Stamp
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
    skills: list[str] = Field(default_factory=list, sa_type=JSON)
    active: bool = True


class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)


class Shift(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    starts_at: str                                      # "YYYY-MM-DDTHH:MM", sorts as text
    ends_at: str
    skill: str
    places: int
    published: bool = False


class Assignment(SQLModel, table=True):
    shift_id: int = Field(foreign_key="shift.id", ondelete="CASCADE", primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", primary_key=True)


class Offer(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    shift_id: int = Field(foreign_key="shift.id", ondelete="CASCADE", index=True)
    from_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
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


def sha(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(authorization: Annotated[str, Header()] = "") -> User:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        user = db.exec(
            select(User).join(Token, Token.user_id == User.id)
            .where(User.active == True, Token.hash == sha(authorization.removeprefix("Bearer ")))  # noqa: E712
        ).first()
    if user is None:
        raise HTTPException(401, "log in first")
    return user


Me = Annotated[User, Depends(current_user)]


def manager(me: Me) -> User:
    if me.role != "manager":
        raise HTTPException(403, "managers only")
    return me


def employee(me: Me) -> User:
    if me.role != "employee":
        raise HTTPException(403, "employees only")
    return me


Manager = Annotated[User, Depends(manager)]
Employee = Annotated[User, Depends(employee)]
Id = Annotated[int, Path(ge=0, lt=2**63)]


def find(db: Session, model, id):
    if not (row := db.get(model, id)):
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()


def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))


NOBODY = hash_password("nobody")


def parse_stamp(text: str) -> datetime:
    try:
        value = datetime.strptime(text, FMT)
    except ValueError:
        raise HTTPException(400, "time must look like 2031-05-20T09:30")
    if value.minute % 15:
        raise HTTPException(400, "start and end must be full quarters of an hour")
    return value


def monday(day: date) -> datetime:
    return datetime.combine(day - timedelta(days=day.weekday()), time())


def person_view(u: User):
    return {"id": u.id, "username": u.username, "role": u.role, "skills": sorted(u.skills), "active": u.active}


def shift_view(s: Shift, people: list[str]):
    return {
        "id": s.id,
        "start": s.starts_at,
        "end": s.ends_at,
        "skill": s.skill,
        "places": s.places,
        "published": s.published,
        "people": sorted(people),
    }


def shift_views(db: Session, shifts):
    ids = [s.id for s in shifts]
    names: dict[int, list[str]] = {}
    if ids:
        links = db.exec(select(Assignment).where(Assignment.shift_id.in_(ids))).all()
        uids = list({a.user_id for a in links})
        user_names = {uid: name for uid, name in db.exec(
            select(User.id, User.username).where(User.id.in_(uids))).all()} if uids else {}
        for a in links:
            names.setdefault(a.shift_id, []).append(user_names[a.user_id])
    return [shift_view(s, names.get(s.id, [])) for s in shifts]


def offer_views(db: Session, offers):
    ids = list({o.from_id for o in offers} | {o.to_id for o in offers if o.to_id is not None})
    names = {uid: name for uid, name in db.exec(
        select(User.id, User.username).where(User.id.in_(ids))).all()} if ids else {}
    return [{
        "id": o.id,
        "shift_id": o.shift_id,
        "from": names.get(o.from_id),
        "to": names.get(o.to_id) if o.to_id is not None else None,
        "status": o.status,
    } for o in offers]


def user_shifts(db: Session, user_id: int) -> list[Shift]:
    ids = [a.shift_id for a in db.exec(select(Assignment).where(Assignment.user_id == user_id)).all()]
    if not ids:
        return []
    return list(db.exec(select(Shift).where(Shift.id.in_(ids))).all())


def visible_shift(db: Session, me: User, id: int) -> Shift:
    shift = find(db, Shift, id)
    if me.role == "employee" and not shift.published:
        raise HTTPException(404, "unknown shift")
    return shift


def visible_offer(db: Session, me: User, id: int) -> Offer:
    offer = db.get(Offer, id)
    if offer is None or not (offer.from_id == me.id or offer.to_id in (None, me.id)):
        raise HTTPException(404, "unknown offer")
    return offer


def assign_seat(db: Session, shift: Shift, user: User):
    """The rules for taking a shift, shared with accepting an offer."""
    if shift.skill not in user.skills:
        raise HTTPException(403, "you lack the skill for this shift")
    if db.get(Assignment, (shift.id, user.id)) is not None:
        raise HTTPException(409, "you already work in this shift")
    taken = db.exec(select(Assignment).where(Assignment.shift_id == shift.id)).all()
    if len(taken) >= shift.places:
        raise HTTPException(409, "no free place left")
    shift_start, shift_end = parse_stamp(shift.starts_at), parse_stamp(shift.ends_at)
    mine = user_shifts(db, user.id)
    for other in mine:
        o_start, o_end = parse_stamp(other.starts_at), parse_stamp(other.ends_at)
        if o_end > shift_start - REST and o_start < shift_end + REST:
            raise HTTPException(409, "less than 8 hours between two of your shifts")
    week = monday(shift_start.date())
    week_end = week + timedelta(days=7)
    hours = 0.0
    for o in mine:
        o_start, o_end = parse_stamp(o.starts_at), parse_stamp(o.ends_at)
        if week <= o_start < week_end:
            hours += (o_end - o_start).total_seconds() / 3600
    hours += (shift_end - shift_start).total_seconds() / 3600
    if hours > MAX_WEEK_HOURS:
        raise HTTPException(409, "more than 40 hours in one week")
    db.add(Assignment(shift_id=shift.id, user_id=user.id))
    db.flush()


# --- app

app = FastAPI(openapi_url=None, redirect_slashes=False)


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
    traceback.print_exception(e, file=sys.stderr)
    return JSONResponse({"error": "internal error"}, 500)


@app.get("/health")
def health():
    return {"ok": True}


# --- people and login

@app.post("/login")
def login(d: Credentials, db: DB):
    found = db.exec(select(User.id, User.password, User.role, User.active)
                    .where(User.username == d.username)).first()
    db.commit()                                         # hashing is slow: give the lock back
    uid, stored, role, active = found if found is not None else (None, NOBODY, None, False)
    valid = check_password(d.password, stored)
    if found is None or not valid or not active:
        raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=uid))
    return {"token": token, "role": role}


@app.post("/logout", status_code=204)
def logout(me: Me, db: DB, authorization: Annotated[str, Header()] = ""):
    row = db.get(Token, sha(authorization.removeprefix("Bearer ")))
    if row is not None:
        db.delete(row)


@app.post("/people", status_code=201)
def create_person(d: PersonInput, _: Manager, db: DB):
    password = hash_password(d.password)                # hash before taking the write lock
    if db.exec(select(User).where(User.username == d.username)).first() is not None:
        raise HTTPException(409, "username is taken")
    user = User(username=d.username, password=password, role=d.role, skills=sorted(set(d.skills)), active=True)
    db.add(user)
    db.flush()
    return person_view(user)


@app.get("/people")
def list_people(_: Manager, db: DB):
    return [person_view(u) for u in db.exec(select(User).order_by(User.username)).all()]


@app.patch("/people/{id}")
def set_active(id: Id, d: PersonPatch, _: Manager, db: DB):
    user = find(db, User, id)
    if user.active and not d.active:
        if user.role == "manager":
            others = db.exec(
                select(func.count()).select_from(User)
                .where(User.role == "manager", User.active == True, User.id != user.id)  # noqa: E712
            ).one()
            if others == 0:
                raise HTTPException(409, "the last active manager cannot be deactivated")
        db.execute(sa_delete(Token).where(Token.user_id == user.id))
        db.execute(sa_delete(Assignment).where(Assignment.user_id == user.id))
        db.execute(sa_delete(Offer).where(or_(Offer.from_id == user.id, Offer.to_id == user.id)))
    user.active = d.active
    db.flush()
    return person_view(user)


# --- shifts

@app.post("/shifts", status_code=201)
def create_shift(d: ShiftInput, _: Manager, db: DB):
    start, end = parse_stamp(d.start), parse_stamp(d.end)
    hours = (end - start).total_seconds() / 3600
    if not 1 <= hours <= 12:
        raise HTTPException(400, "a shift lasts 1 to 12 hours")
    shift = Shift(starts_at=d.start, ends_at=d.end, skill=d.skill, places=d.places, published=False)
    db.add(shift)
    db.flush()
    return shift_view(shift, [])


@app.post("/shifts/{id}/publish")
def publish(id: Id, _: Manager, db: DB):
    shift = find(db, Shift, id)
    shift.published = True
    db.flush()
    return shift_views(db, [shift])[0]


@app.delete("/shifts/{id}", status_code=204)
def delete_shift(id: Id, _: Manager, db: DB):
    shift = find(db, Shift, id)
    db.execute(sa_delete(Offer).where(Offer.shift_id == shift.id))
    db.execute(sa_delete(Assignment).where(Assignment.shift_id == shift.id))
    db.delete(shift)


@app.get("/shifts/{id}")
def get_shift(id: Id, me: Me, db: DB):
    return shift_views(db, [visible_shift(db, me, id)])[0]


@app.get("/shifts")
def list_shifts(me: Me, db: DB,
                from_: Annotated[date | None, Query(alias="from")] = None,
                to: date | None = None,
                skill: Skill | None = None,
                free: bool | None = None,
                mine: bool | None = None,
                sort: Literal["start", "-start"] = "start"):
    query = select(Shift)
    if me.role == "employee":
        query = query.where(Shift.published == True)    # noqa: E712
    if from_ is not None:
        query = query.where(Shift.starts_at >= from_.isoformat() + "T00:00")
    if to is not None:
        query = query.where(Shift.starts_at < (to + timedelta(days=1)).isoformat() + "T00:00")
    if skill is not None:
        query = query.where(Shift.skill == skill)
    if mine:
        query = query.where(Shift.id.in_([s.id for s in user_shifts(db, me.id)]))
    order = (Shift.starts_at.desc(), Shift.id.desc()) if sort == "-start" else (Shift.starts_at, Shift.id)
    shifts = db.exec(query.order_by(*order)).all()
    views = shift_views(db, shifts)
    if free:
        views = [v for v in views if len(v["people"]) < v["places"]]
    return views


@app.post("/shifts/{id}/take")
def take(id: Id, me: Employee, db: DB):
    user = find(db, User, me.id)
    shift = visible_shift(db, me, id)
    assign_seat(db, shift, user)
    return shift_views(db, [shift])[0]


@app.get("/hours")
def week_hours(week: date, _: Manager, db: DB):
    start = monday(week)
    end = start + timedelta(days=7)
    people = db.exec(select(User).where(User.role == "employee", User.active == True)  # noqa: E712
                     .order_by(User.username)).all()
    in_week = {s.id: s for s in db.exec(
        select(Shift).where(Shift.starts_at >= start.strftime(FMT),
                            Shift.starts_at < end.strftime(FMT))).all()}
    links = db.exec(select(Assignment).where(Assignment.shift_id.in_(list(in_week)))).all() if in_week else []
    stats: dict[int, list] = {}
    for a in links:
        s = in_week[a.shift_id]
        row = stats.setdefault(a.user_id, [0, 0.0])
        row[0] += 1
        row[1] += (parse_stamp(s.ends_at) - parse_stamp(s.starts_at)).total_seconds() / 3600
    return [{"username": u.username,
             "shifts": stats.get(u.id, [0, 0.0])[0],
             "hours": stats.get(u.id, [0, 0.0])[1]} for u in people]


# --- passing shifts on

@app.post("/shifts/{id}/offer", status_code=201)
def create_offer(id: Id, d: OfferInput, me: Employee, db: DB):
    shift = visible_shift(db, me, id)
    target = None
    if d.to is not None:
        target = db.exec(select(User).where(User.username == d.to)).first()
        if target is None or target.role != "employee" or not target.active or target.id == me.id:
            raise HTTPException(400, "to: no other active employee with this username")
    if db.get(Assignment, (shift.id, me.id)) is None:
        raise HTTPException(409, "you do not work in this shift")
    if db.exec(select(Offer).where(Offer.shift_id == shift.id, Offer.from_id == me.id,
                                   Offer.status == "open")).first() is not None:
        raise HTTPException(409, "you already offer this shift")
    offer = Offer(shift_id=shift.id, from_id=me.id, to_id=target.id if target else None, status="open")
    db.add(offer)
    db.flush()
    return offer_views(db, [offer])[0]


@app.get("/offers")
def list_offers(me: Employee, db: DB):
    rows = db.exec(
        select(Offer)
        .where(Offer.status == "open",
               or_(Offer.from_id == me.id, Offer.to_id == me.id, Offer.to_id.is_(None)))
        .order_by(Offer.id)
    ).all()
    return offer_views(db, rows)


@app.post("/offers/{id}/accept")
def accept_offer(id: Id, me: Employee, db: DB):
    offer = visible_offer(db, me, id)
    if offer.from_id == me.id:
        raise HTTPException(409, "that is your own offer")
    if offer.status != "open":
        raise HTTPException(409, "offer is not open")
    shift = find(db, Shift, offer.shift_id)
    user = find(db, User, me.id)
    maker = db.get(Assignment, (offer.shift_id, offer.from_id))
    if maker is None:
        raise HTTPException(409, "the maker no longer works in this shift")
    db.delete(maker)
    db.flush()
    assign_seat(db, shift, user)
    offer.status = "accepted"
    db.flush()
    return offer_views(db, [offer])[0]


@app.delete("/offers/{id}", status_code=204)
def delete_offer(id: Id, me: Employee, db: DB):
    offer = visible_offer(db, me, id)
    if offer.from_id != me.id:
        raise HTTPException(403, "only the maker can withdraw an offer")
    if offer.status != "open":
        raise HTTPException(409, "offer is not open")
    db.delete(offer)


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        if db.exec(select(User).where(User.username == "admin")).first() is None:
            db.add(User(username="admin",
                        password=hash_password(os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(16)),
                        role="manager", skills=[], active=True))
            db.commit()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```