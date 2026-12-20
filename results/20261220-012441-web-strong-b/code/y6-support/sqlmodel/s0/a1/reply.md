```python
import hashlib, hmac, os, re, secrets, sys
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from sqlalchemy import case, event, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- models: input classes validate, table classes store

class Input(SQLModel):
    model_config = {"strict": True}

Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,30}$")]
Status = Literal["open", "waiting", "solved", "closed"]
PriorityName = Literal["low", "normal", "high"]

class Credentials(Input):
    username: Username
    password: str = Field(min_length=8, max_length=100)

class Login(Input):
    username: str
    password: str

class TicketInput(Input):
    subject: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=5000)
    priority: PriorityName = "normal"

class MessageInput(Input):
    text: str = Field(min_length=1, max_length=5000)
    internal: bool = False

class RatingInput(Input):
    stars: int = Field(ge=1, le=5)
    comment: str = Field("", max_length=500)

class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str = Field(unique=True)
    password: str
    role: str
    deleted: bool = False

class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")

class Ticket(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    subject: str
    priority: str
    status: str = "open"
    customer_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    agent_id: int | None = Field(None, foreign_key="user.id", ondelete="SET NULL", index=True)

class Message(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    ticket_id: int = Field(foreign_key="ticket.id", ondelete="CASCADE", index=True)
    author_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    text: str
    internal: bool = False

class Rating(SQLModel, table=True):
    ticket_id: int = Field(foreign_key="ticket.id", ondelete="CASCADE", primary_key=True)
    stars: int
    comment: str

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

def sha(token: str): return hashlib.sha256(token.encode()).hexdigest()

def current_user(authorization: Annotated[str, Header()] = "") -> User:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        user = db.exec(
            select(User).join(Token, Token.user_id == User.id)
            .where(Token.hash == sha(authorization.removeprefix("Bearer ")), User.deleted == False)  # noqa: E712
        ).first()
    if not user: raise HTTPException(401, "log in first")
    return user

Me = Annotated[User, Depends(current_user)]
Id = Annotated[int, Path(lt=2**63)]

def admin_gate(x_admin_key: Annotated[str, Header()] = ""):
    expected = os.environ.get("ADMIN_KEY", "")
    if not expected or not hmac.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(403, "admin key required")

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def own(db: Session, id: int, me: User) -> Ticket:
    """Customers only see their own tickets; for others these do not exist."""
    ticket = find(db, Ticket, id)
    if me.role == "customer" and ticket.customer_id != me.id: raise HTTPException(404, "unknown ticket")
    return ticket

def only(me: User, role: str):
    if me.role != role: raise HTTPException(403, f"only {role}s may do this")

def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()

def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))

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

def hidden(me: User) -> list:
    """Internal notes are invisible to customers: filter them out of every query they make."""
    return [] if me.role == "agent" else [Message.internal == False]  # noqa: E712

def names(db: Session, ids) -> dict:
    ids = list({i for i in ids if i is not None})
    if not ids: return {}
    return dict(db.exec(select(User.id, User.name).where(User.id.in_(ids))).all())

def summaries(db: Session, tickets, me: User) -> list[dict]:
    if not tickets: return []
    ids = [t.id for t in tickets]
    users = names(db, [t.customer_id for t in tickets] + [t.agent_id for t in tickets])
    counts = dict(db.exec(
        select(Message.ticket_id, func.count())
        .where(Message.ticket_id.in_(ids), *hidden(me))
        .group_by(Message.ticket_id)
    ).all())
    return [{"id": t.id, "subject": t.subject, "priority": t.priority, "status": t.status,
             "customer": users[t.customer_id], "agent": users.get(t.agent_id),
             "message_count": counts.get(t.id, 0)} for t in tickets]

def detail(db: Session, ticket: Ticket, me: User) -> dict:
    messages = db.exec(select(Message).where(Message.ticket_id == ticket.id, *hidden(me)).order_by(Message.id)).all()
    users = names(db, [m.author_id for m in messages])
    view = summaries(db, [ticket], me)[0]
    view["messages"] = [{"id": m.id, "author": users[m.author_id], "text": m.text, "internal": m.internal}
                        for m in messages]
    return view

def average(values: list):
    return round(sum(values) / len(values), 2) if values else None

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

# --- accounts

NOBODY = hash_password("nobody")

@app.get("/health")
def health(): return {"ok": True}

def signup(db: Session, user: User) -> dict:
    db.add(user)
    try: db.flush()
    except IntegrityError: raise HTTPException(409, "username is taken")
    return {"id": user.id, "username": user.name, "role": user.role}

@app.post("/register", status_code=201)
def register(d: Credentials, db: DB):
    return signup(db, User(name=d.username, password=hash_password(d.password), role="customer"))

@app.post("/agents", status_code=201, dependencies=[Depends(admin_gate)])
def create_agent(d: Credentials, db: DB):
    return signup(db, User(name=d.username, password=hash_password(d.password), role="agent"))

@app.delete("/agents/{id}", status_code=204, dependencies=[Depends(admin_gate)])
def delete_agent(id: Id, db: DB):
    agent = db.get(User, id)
    if not agent or agent.role != "agent" or agent.deleted: raise HTTPException(404, "unknown agent")
    agent.deleted = True
    for token in db.exec(select(Token).where(Token.user_id == id)).all(): db.delete(token)
    for ticket in db.exec(select(Ticket).where(Ticket.agent_id == id)).all(): ticket.agent_id = None

@app.post("/login")
def login(d: Login, db: DB):
    row = db.exec(select(User.id, User.password)
                  .where(User.name == d.username, User.deleted == False)).first()  # noqa: E712
    stored = row[1] if row else NOBODY
    db.commit()                                         # hashing is slow: give the lock back
    ok = check_password(d.password, stored)
    if not row or not ok: raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=row[0]))
    return {"token": token}

@app.post("/logout", status_code=204)
def logout(me: Me, db: DB, authorization: Annotated[str, Header()] = ""):
    token = db.get(Token, sha(authorization.removeprefix("Bearer ")))
    if token: db.delete(token)

# --- tickets

@app.post("/tickets", status_code=201)
def create_ticket(d: TicketInput, me: Me, db: DB):
    only(me, "customer")
    ticket = Ticket(subject=d.subject, priority=d.priority, customer_id=me.id)
    db.add(ticket)
    db.flush()
    db.add(Message(ticket_id=ticket.id, author_id=me.id, text=d.text))
    db.flush()
    return summaries(db, [ticket], me)[0]

@app.get("/tickets")
def list_tickets(me: Me, db: DB,
                 status: Status | None = None,
                 priority: PriorityName | None = None,
                 agent: str | None = None,
                 q: str = "",
                 sort: Literal["newest", "priority"] = "newest",
                 limit: Annotated[int, Query(ge=1, le=100)] = 20,
                 offset: Annotated[int, Query(ge=0, lt=2**63)] = 0):
    conds = []
    if me.role == "customer": conds.append(Ticket.customer_id == me.id)
    if status is not None: conds.append(Ticket.status == status)
    if priority is not None: conds.append(Ticket.priority == priority)
    if agent is not None: conds.append(Ticket.agent_id.in_(select(User.id).where(User.name == agent)))
    if q:
        pattern = "(?i)" + re.escape(q)
        conds.append(or_(
            Ticket.subject.regexp_match(pattern),
            Ticket.id.in_(select(Message.ticket_id).where(Message.text.regexp_match(pattern), *hidden(me))),
        ))
    total = db.exec(select(func.count()).select_from(Ticket).where(*conds)).one()
    rank = case((Ticket.priority == "high", 0), (Ticket.priority == "normal", 1), else_=2)
    order = [Ticket.id.desc()] if sort == "newest" else [rank, Ticket.id]
    tickets = db.exec(select(Ticket).where(*conds).order_by(*order).offset(offset).limit(limit)).all()
    return {"total": total, "tickets": summaries(db, tickets, me)}

@app.get("/tickets/{id}")
def get_ticket(id: Id, me: Me, db: DB):
    return detail(db, own(db, id, me), me)

@app.post("/tickets/{id}/messages", status_code=201)
def post_message(id: Id, d: MessageInput, me: Me, db: DB):
    ticket = own(db, id, me)
    if d.internal and me.role == "customer":
        raise HTTPException(403, "customers cannot write internal notes")
    if ticket.status == "closed": raise HTTPException(409, "ticket is closed")
    message = Message(ticket_id=ticket.id, author_id=me.id, text=d.text, internal=d.internal)
    db.add(message)
    if not d.internal:
        ticket.status = "waiting" if me.role == "agent" else "open"
    db.flush()
    return {"id": message.id, "author": me.name, "text": message.text, "internal": message.internal}

@app.post("/tickets/{id}/claim")
def claim_ticket(id: Id, me: Me, db: DB):
    only(me, "agent")
    ticket = find(db, Ticket, id)
    if ticket.agent_id is not None or ticket.status in ("solved", "closed"):
        raise HTTPException(409, "ticket cannot be claimed")
    load = db.exec(select(func.count()).select_from(Ticket)
                   .where(Ticket.agent_id == me.id, Ticket.status.in_(["open", "waiting"]))).one()
    if load >= 5: raise HTTPException(409, "you already have 5 open tickets")
    ticket.agent_id = me.id
    return summaries(db, [ticket], me)[0]

@app.post("/tickets/{id}/solve")
def solve_ticket(id: Id, me: Me, db: DB):
    only(me, "agent")
    ticket = find(db, Ticket, id)
    if ticket.status not in ("open", "waiting"): raise HTTPException(409, "ticket is not open")
    ticket.status = "solved"
    return summaries(db, [ticket], me)[0]

@app.post("/tickets/{id}/close")
def close_ticket(id: Id, me: Me, db: DB):
    ticket = own(db, id, me)
    if ticket.status == "closed": raise HTTPException(409, "ticket is already closed")
    ticket.status = "closed"
    return summaries(db, [ticket], me)[0]

@app.post("/tickets/{id}/rating", status_code=201)
def rate_ticket(id: Id, d: RatingInput, me: Me, db: DB):
    only(me, "customer")
    ticket = own(db, id, me)
    if ticket.status not in ("solved", "closed"): raise HTTPException(409, "ticket is not solved yet")
    if db.get(Rating, ticket.id): raise HTTPException(409, "ticket is already rated")
    db.add(Rating(ticket_id=ticket.id, stars=d.stars, comment=d.comment))
    return {"stars": d.stars, "comment": d.comment}

# --- report

@app.get("/report")
def report(me: Me, db: DB):
    only(me, "agent")
    counts = dict(db.exec(select(Ticket.status, func.count()).group_by(Ticket.status)).all())
    all_stars = list(db.exec(select(Rating.stars)).all())
    agents = db.exec(select(User).where(User.role == "agent", User.deleted == False)  # noqa: E712
                     .order_by(User.name)).all()
    per_count = dict(db.exec(
        select(Ticket.agent_id, func.count())
        .where(Ticket.agent_id.is_not(None))
        .group_by(Ticket.agent_id)
    ).all())
    per_stars: dict[int, list[int]] = {}
    for agent_id, stars in db.exec(
        select(Ticket.agent_id, Rating.stars)
        .select_from(Ticket)
        .join(Rating, Rating.ticket_id == Ticket.id)
    ).all():
        per_stars.setdefault(agent_id, []).append(stars)
    return {
        "open": counts.get("open", 0),
        "waiting": counts.get("waiting", 0),
        "solved": counts.get("solved", 0),
        "closed": counts.get("closed", 0),
        "average_stars": average(all_stars),
        "agents": [{"agent": a.name, "tickets": per_count.get(a.id, 0),
                    "average_stars": average(per_stars.get(a.id, []))} for a in agents],
    }

if __name__ == "__main__":
    os.makedirs(DATADIR, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```