The 500 comes from the shift-creation path, which touches the `datetime` columns. I could not reproduce it from the code alone, so this version removes the risky part: shift times are stored as the canonical `YYYY-MM-DDTHH:MM` strings and parsed only where arithmetic is needed. The crash handler also prints the traceback to stderr, so any remaining error will show up in the server log.

```python
import hashlib, hmac, os, secrets, sys, traceback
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

# --- models: input classes hold the limits, table classes hold the columns

class Input(SQLModel):
    model_config = {"strict": True}

Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{3,30}$")]
Password = Annotated[str, StringConstraints(min_length=8, max_length=100)]
Stamp = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$")]
Skill = Literal["bar", "kitchen", "till"]

class Login(Input):
    username: str
    password: str

class PersonInput(Input):
    username: Username
    password: Password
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

class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    username: str = Field(unique=True)
    password: str
    role: str
    active: bool = True
    skills: list[str] = Field(default_factory=list, sa_type=JSON)

class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")

class Shift(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    begins: str                      # "YYYY-MM-DDTHH:MM", fixed width: sorts chronologically
    ends: str
    skill: str
    places: int
    published: bool = False

class Booking(SQLModel, table=True):
    shift_id: int = Field(foreign_key="shift.id", ondelete="CASCADE", primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", primary_key=True)

class Offer(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    shift_id: int = Field(foreign_key="shift.id", ondelete="CASCADE")
    maker_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    target_id: int | None = Field(None, foreign_key="user.id", ondelete="CASCADE")
    status: str = "open"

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
    """One transaction per request, committed before the answer is sent."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]

def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def bearer(authorization: Annotated[str, Header()] = "") -> str:
    return authorization.removeprefix("Bearer ")

def current_user(token: Annotated[str, Depends(bearer)]) -> User:
    with Session(engine) as db:                         # own session: must not hold the write lock
        user = db.exec(
            select(User).join(Token, Token.user_id == User.id)
            .where(Token.hash == sha(token), User.active == True)  # noqa: E712
        ).first()
    if not user: raise HTTPException(401, "log in first")
    return user

def manager(me: Annotated[User, Depends(current_user)]) -> User:
    if me.role != "manager": raise HTTPException(403, "managers only")
    return me

def employee(me: Annotated[User, Depends(current_user)]) -> User:
    if me.role != "employee": raise HTTPException(403, "employees only")
    return me

Me = Annotated[User, Depends(current_user)]
Mgr = Annotated[User, Depends(manager)]
Emp = Annotated[User, Depends(employee)]
Id = Annotated[int, Path(lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()

def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))

NOBODY = hash_password("nobody")

def to_dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M")

def parse_stamp(text: str) -> datetime:
    try:
        return to_dt(text)
    except ValueError:
        raise HTTPException(400, "start and end must be valid times like 2031-05-20T09:30")

def duration(s: Shift) -> int:
    return (to_dt(s.ends) - to_dt(s.begins)) // timedelta(minutes=1)

def person_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role,
            "skills": sorted(set(u.skills)), "active": u.active}

def show_shifts(db: Session, shifts: list[Shift]) -> list[dict]:
    if not shifts: return []
    rows = db.exec(
        select(Booking.shift_id, User.username).select_from(Booking)
        .join(User, User.id == Booking.user_id)
        .where(Booking.shift_id.in_([s.id for s in shifts]))
        .order_by(User.username)
    ).all()
    people: dict[int, list[str]] = {}
    for shift_id, name in rows:
        people.setdefault(shift_id, []).append(name)
    return [{"id": s.id, "start": s.begins, "end": s.ends, "skill": s.skill,
             "places": s.places, "published": s.published, "people": people.get(s.id, [])}
            for s in shifts]

def offer_view(db: Session, offers: list[Offer]) -> list[dict]:
    ids = list({o.maker_id for o in offers} | {o.target_id for o in offers if o.target_id is not None})
    names = dict(db.exec(select(User.id, User.username).where(User.id.in_(ids))).all()) if ids else {}
    return [{"id": o.id, "shift_id": o.shift_id, "from": names[o.maker_id],
             "to": names.get(o.target_id), "status": o.status} for o in offers]

def visible_shift(db: Session, me: User, id: int) -> Shift:
    shift = find(db, Shift, id)
    if me.role == "employee" and not shift.published: raise HTTPException(404, "unknown shift")
    return shift

def visible_offer(db: Session, me: User, id: int) -> Offer:
    offer = find(db, Offer, id)
    if offer.maker_id != me.id and offer.target_id not in (None, me.id):
        raise HTTPException(404, "unknown offer")
    return offer

REST = timedelta(hours=8)
WEEK_MAX_MINUTES = 40 * 60

def book(db: Session, shift: Shift, user: User) -> None:
    """The rules for taking a shift; also used when accepting an offer."""
    if shift.skill not in user.skills: raise HTTPException(403, "you lack the skill for this shift")
    if db.get(Booking, (shift.id, user.id)): raise HTTPException(409, "you are already in this shift")
    taken = db.exec(select(func.count()).select_from(Booking).where(Booking.shift_id == shift.id)).one()
    if taken >= shift.places: raise HTTPException(409, "no place is free")
    mine = db.exec(select(Shift).join(Booking, Booking.shift_id == Shift.id)
                   .where(Booking.user_id == user.id)).all()
    s_start, s_end = to_dt(shift.begins), to_dt(shift.ends)
    for other in mine:
        o_start, o_end = to_dt(other.begins), to_dt(other.ends)
        gap = max(s_start - o_end, o_start - s_end)
        if gap < REST: raise HTTPException(409, "less than 8 hours between two of your shifts")
    key = s_start.isocalendar()[:2]
    week_minutes = sum(duration(o) for o in mine if to_dt(o.begins).isocalendar()[:2] == key)
    if week_minutes + duration(shift) > WEEK_MAX_MINUTES:
        raise HTTPException(409, "more than 40 hours in a week")
    db.add(Booking(shift_id=shift.id, user_id=user.id))
    db.flush()

# --- app

app = FastAPI(openapi_url=None, redirect_slashes=False)

@app.exception_handler(StarletteHTTPException)
def http_error(request, e): return JSONResponse({"error": e.detail}, e.status_code)

@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    if first["loc"][0] == "path": return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request, e):
    traceback.print_exception(e)                        # visible in the server log
    return JSONResponse({"error": "internal error"}, 500)

# --- people

@app.get("/health")
def health(): return {"ok": True}

@app.post("/login")
def login(d: Login, db: DB):
    row = db.exec(select(User.id, User.password, User.role, User.active)
                  .where(User.username == d.username)).first()
    db.commit()                                         # hashing is slow: give the lock back
    uid, stored, role, active = row or (None, NOBODY, None, False)
    if uid is None or not active or not check_password(d.password, stored):
        raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=uid))
    return {"token": token, "role": role}

@app.post("/logout", status_code=204)
def logout(token: Annotated[str, Depends(bearer)], me: Me, db: DB):
    db.execute(delete(Token).where(Token.hash == sha(token))
               .execution_options(synchronize_session=False))

@app.post("/people", status_code=201)
def create_person(d: PersonInput, me: Mgr, db: DB):
    if db.exec(select(User.id).where(User.username == d.username)).first():
        raise HTTPException(409, "username is taken")
    user = User(username=d.username, password=hash_password(d.password), role=d.role,
                skills=sorted(set(d.skills)), active=True)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "username is taken")
    return person_out(user)

@app.get("/people")
def list_people(me: Mgr, db: DB):
    return [person_out(u) for u in db.exec(select(User).order_by(User.username)).all()]

@app.patch("/people/{id}")
def patch_person(id: Id, d: PersonPatch, me: Mgr, db: DB):
    person = find(db, User, id)
    if person.active and not d.active:
        if person.role == "manager" and not db.exec(
            select(User.id).where(User.role == "manager", User.active == True,  # noqa: E712
                                  User.id != person.id)
        ).first():
            raise HTTPException(409, "the last active manager cannot be deactivated")
        db.execute(delete(Booking).where(Booking.user_id == person.id)
                   .execution_options(synchronize_session=False))
        db.execute(delete(Token).where(Token.user_id == person.id)
                   .execution_options(synchronize_session=False))
        db.execute(delete(Offer).where(or_(Offer.maker_id == person.id, Offer.target_id == person.id))
                   .execution_options(synchronize_session=False))
    person.active = d.active
    return person_out(person)

# --- shifts

@app.post("/shifts", status_code=201)
def create_shift(d: ShiftInput, me: Mgr, db: DB):
    start, end = parse_stamp(d.start), parse_stamp(d.end)
    if start.minute % 15 or end.minute % 15:
        raise HTTPException(400, "shifts start and end at full quarters of an hour")
    minutes = (end - start) // timedelta(minutes=1)
    if not 60 <= minutes <= 720:
        raise HTTPException(400, "a shift lasts 1 to 12 hours")
    shift = Shift(begins=d.start, ends=d.end, skill=d.skill, places=d.places, published=False)
    db.add(shift)
    db.flush()
    return show_shifts(db, [shift])[0]

@app.post("/shifts/{id}/publish")
def publish_shift(id: Id, me: Mgr, db: DB):
    shift = find(db, Shift, id)
    shift.published = True
    db.flush()
    return show_shifts(db, [shift])[0]

@app.delete("/shifts/{id}", status_code=204)
def delete_shift(id: Id, me: Mgr, db: DB):
    shift = find(db, Shift, id)
    db.execute(delete(Offer).where(Offer.shift_id == shift.id)
               .execution_options(synchronize_session=False))
    db.execute(delete(Booking).where(Booking.shift_id == shift.id)
               .execution_options(synchronize_session=False))
    db.delete(shift)

@app.get("/shifts/{id}")
def get_shift(id: Id, me: Me, db: DB):
    return show_shifts(db, [visible_shift(db, me, id)])[0]

@app.get("/shifts")
def list_shifts(me: Me, db: DB,
                sort: Literal["start", "-start"] = "start",
                frm: Annotated[date | None, Query(alias="from")] = None,
                to: date | None = None,
                skill: Skill | None = None,
                free: bool = False,
                mine: bool = False):
    query = select(Shift)
    if me.role == "employee":
        query = query.where(Shift.published == True)  # noqa: E712
    if frm:
        query = query.where(Shift.begins >= frm.isoformat() + "T00:00")
    if to:
        query = query.where(Shift.begins <= to.isoformat() + "T23:59")
    if skill:
        query = query.where(Shift.skill == skill)
    if free:
        booked = select(func.count()).where(Booking.shift_id == Shift.id).scalar_subquery()
        query = query.where(Shift.places > booked)
    if mine:
        query = query.where(Shift.id.in_(select(Booking.shift_id).where(Booking.user_id == me.id)))
    if sort == "-start":
        query = query.order_by(Shift.begins.desc(), Shift.id.desc())
    else:
        query = query.order_by(Shift.begins, Shift.id)
    return show_shifts(db, db.exec(query).all())

@app.post("/shifts/{id}/take")
def take_shift(id: Id, me: Emp, db: DB):
    shift = visible_shift(db, me, id)
    book(db, shift, me)
    return show_shifts(db, [shift])[0]

@app.get("/hours")
def hours_report(week: date, me: Mgr, db: DB):
    key = week.isocalendar()[:2]
    staff = db.exec(select(User).where(User.role == "employee", User.active == True)  # noqa: E712
                    .order_by(User.username)).all()
    rows = db.exec(select(Booking.user_id, Shift.begins, Shift.ends).select_from(Booking)
                   .join(Shift, Shift.id == Booking.shift_id)).all()
    count: dict[int, int] = {}
    minutes: dict[int, int] = {}
    for uid, begins, ends in rows:
        if to_dt(begins).isocalendar()[:2] == key:
            count[uid] = count.get(uid, 0) + 1
            minutes[uid] = minutes.get(uid, 0) + (to_dt(ends) - to_dt(begins)) // timedelta(minutes=1)
    return [{"username": u.username, "shifts": count.get(u.id, 0),
             "hours": minutes.get(u.id, 0) / 60} for u in staff]

# --- passing a shift on

@app.post("/shifts/{id}/offer", status_code=201)
def make_offer(id: Id, d: OfferInput, me: Emp, db: DB):
    shift = visible_shift(db, me, id)
    target = None
    if d.to is not None:
        target = db.exec(select(User).where(User.username == d.to, User.role == "employee",
                                            User.active == True)).first()  # noqa: E712
        if not target or target.id == me.id:
            raise HTTPException(400, "to: no other active employee with this username")
    if not db.get(Booking, (shift.id, me.id)):
        raise HTTPException(409, "you are not in this shift")
    if db.exec(select(Offer.id).where(Offer.shift_id == shift.id, Offer.maker_id == me.id,
                                      Offer.status == "open")).first():
        raise HTTPException(409, "you already have an open offer for this shift")
    offer = Offer(shift_id=shift.id, maker_id=me.id,
                  target_id=target.id if target else None, status="open")
    db.add(offer)
    db.flush()
    return offer_view(db, [offer])[0]

@app.get("/offers")
def list_offers(me: Emp, db: DB):
    offers = db.exec(
        select(Offer).where(Offer.status == "open",
                            or_(Offer.maker_id == me.id, Offer.target_id == me.id,
                                Offer.target_id.is_(None)))
        .order_by(Offer.id)
    ).all()
    return offer_view(db, offers)

@app.post("/offers/{id}/accept")
def accept_offer(id: Id, me: Emp, db: DB):
    offer = visible_offer(db, me, id)
    if offer.maker_id == me.id or offer.status != "open":
        raise HTTPException(409, "you cannot accept this offer")
    shift = find(db, Shift, offer.shift_id)
    db.execute(delete(Booking).where(Booking.shift_id == shift.id, Booking.user_id == offer.maker_id)
               .execution_options(synchronize_session=False))
    book(db, shift, me)
    offer.status = "accepted"
    offer.target_id = me.id
    db.flush()
    return offer_view(db, [offer])[0]

@app.delete("/offers/{id}", status_code=204)
def delete_offer(id: Id, me: Emp, db: DB):
    offer = visible_offer(db, me, id)
    if offer.maker_id != me.id: raise HTTPException(403, "not your offer")
    if offer.status != "open": raise HTTPException(409, "offer is not open")
    db.delete(offer)

# --- start

def seed_admin():
    with Session(engine.execution_options(write=True)) as db:
        if not db.exec(select(User.id).where(User.username == "admin")).first():
            password = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(16)
            db.add(User(username="admin", password=hash_password(password), role="manager",
                        skills=[], active=True))
            db.commit()

if __name__ == "__main__":
    os.makedirs(DATADIR, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    seed_admin()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```