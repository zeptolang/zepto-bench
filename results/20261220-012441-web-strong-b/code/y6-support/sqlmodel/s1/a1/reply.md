```python
import hashlib, hmac, os, re, secrets, sys
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from sqlalchemy import case, event, func, or_
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), os.path.abspath(sys.argv[2])
os.makedirs(DATADIR, exist_ok=True)

# --- models: input classes hold the limits, tables inherit only their columns

class Input(SQLModel):
    model_config = {"strict": True}

Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,30}$")]
Priority = Literal["low", "normal", "high"]
Status = Literal["open", "waiting", "solved", "closed"]

class Credentials(Input):
    username: Username
    password: str = Field(min_length=8, max_length=100)

class LoginInput(Input):
    username: str
    password: str

class TicketBase(Input):
    subject: str = Field(min_length=1, max_length=120)

class TicketInput(TicketBase):
    text: str = Field(min_length=1, max_length=5000)
    priority: Priority = "normal"

class MessageInput(Input):
    text: str = Field(min_length=1, max_length=5000)
    internal: bool = False

class RatingInput(Input):
    stars: int = Field(ge=1, le=5)
    comment: str = Field("", max_length=500)

class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    username: str = Field(unique=True)
    password: str
    role: str
    active: bool = True

class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")

class Ticket(TicketBase, table=True):
    id: int | None = Field(None, primary_key=True)
    priority: str = "normal"
    status: str = "open"
    customer_id: int = Field(foreign_key="user.id", index=True)
    agent_id: int | None = Field(None, foreign_key="user.id", index=True)

class Message(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    ticket_id: int = Field(foreign_key="ticket.id", ondelete="CASCADE", index=True)
    author_id: int = Field(foreign_key="user.id")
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

def bearer(authorization: Annotated[str, Header()] = "") -> str:
    return authorization.removeprefix("Bearer ")

def current_user(token: Annotated[str, Depends(bearer)]) -> User:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        user = db.exec(select(User).join(Token, Token.user_id == User.id)
                       .where(Token.hash == sha(token), User.active == True)).first()  # noqa: E712
    if not user: raise HTTPException(401, "log in first")
    return user

Me = Annotated[User, Depends(current_user)]

def only(role: str):
    def check(me: Me) -> User:
        if me.role != role: raise HTTPException(403, f"{role}s only")
        return me
    return check

Customer = Annotated[User, Depends(only("customer"))]
Agent = Annotated[User, Depends(only("agent"))]

def admin(x_admin_key: Annotated[str, Header()] = ""):
    expected = os.environ.get("ADMIN_KEY", "")
    if not expected or not hmac.compare_digest(x_admin_key.encode(), expected.encode()):
        raise HTTPException(403, "admin key required")

Id = Annotated[int, Path(lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def visible(db: Session, me: User, id: int) -> Ticket:
    ticket = find(db, Ticket, id)
    if me.role == "customer" and ticket.customer_id != me.id:
        raise HTTPException(404, "unknown ticket")
    return ticket

def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()

def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))

def rnd(x):
    return None if x is None else round(float(x), 2)

def render(db: Session, me: User, tickets: list) -> list[dict]:
    if not tickets: return []
    ids = [t.id for t in tickets]
    user_ids = list({t.customer_id for t in tickets} | {t.agent_id for t in tickets if t.agent_id is not None})
    names = dict(db.exec(select(User.id, User.username).where(User.id.in_(user_ids))).all())
    counts_q = select(Message.ticket_id, func.count()).where(Message.ticket_id.in_(ids))
    if me.role == "customer": counts_q = counts_q.where(Message.internal == False)  # noqa: E712
    counts = dict(db.exec(counts_q.group_by(Message.ticket_id)).all())
    return [{
        "id": t.id, "subject": t.subject, "priority": t.priority, "status": t.status,
        "customer": names[t.customer_id],
        "agent": names.get(t.agent_id),
        "message_count": counts.get(t.id, 0),
    } for t in tickets]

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

NOBODY = hash_password("nobody")

# --- accounts

def create_account(db: Session, d: Credentials, role: str):
    password = hash_password(d.password)                # hash before the write lock is taken
    if db.exec(select(User.id).where(User.username == d.username)).first():
        raise HTTPException(409, "username is taken")
    user = User(username=d.username, password=password, role=role)
    db.add(user)
    db.flush()
    return {"id": user.id, "username": user.username, "role": role}

@app.get("/health")
def health(): return {"ok": True}

@app.post("/register", status_code=201)
def register(d: Credentials, db: DB):
    return create_account(db, d, "customer")

@app.post("/agents", status_code=201, dependencies=[Depends(admin)])
def new_agent(d: Credentials, db: DB):
    return create_account(db, d, "agent")

@app.delete("/agents/{id}", status_code=204, dependencies=[Depends(admin)])
def delete_agent(id: Id, db: DB):
    agent = find(db, User, id)
    if agent.role != "agent" or not agent.active: raise HTTPException(404, "unknown agent")
    agent.active = False
    for ticket in db.exec(select(Ticket).where(Ticket.agent_id == id)).all():
        ticket.agent_id = None
    for token in db.exec(select(Token).where(Token.user_id == id)).all():
        db.delete(token)

@app.post("/login")
def login(d: LoginInput, db: DB):
    row = db.exec(select(User.id, User.password)
                  .where(User.username == d.username, User.active == True)).first()  # noqa: E712
    id, stored = row or (None, NOBODY)
    db.commit()                                         # hashing is slow: give the lock back
    if not check_password(d.password, stored) or row is None:
        raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=id))
    return {"token": token}

@app.post("/logout", status_code=204)
def logout(token: Annotated[str, Depends(bearer)], me: Me, db: DB):
    row = db.get(Token, sha(token))
    if row: db.delete(row)

# --- tickets

@app.post("/tickets", status_code=201)
def create_ticket(d: TicketInput, me: Customer, db: DB):
    ticket = Ticket(subject=d.subject, priority=d.priority, customer_id=me.id)
    db.add(ticket)
    db.flush()
    db.add(Message(ticket_id=ticket.id, author_id=me.id, text=d.text, internal=False))
    db.flush()
    return render(db, me, [ticket])[0]

@app.get("/tickets")
def list_tickets(me: Me, db: DB,
                 status: Status | None = None,
                 priority: Priority | None = None,
                 agent: str | None = None,
                 q: str = "",
                 sort: Literal["newest", "priority"] = "newest",
                 limit: Annotated[int, Query(ge=1, le=100)] = 20,
                 offset: Annotated[int, Query(ge=0, lt=2**63)] = 0):
    conds = []
    if me.role == "customer": conds.append(Ticket.customer_id == me.id)
    if status: conds.append(Ticket.status == status)
    if priority: conds.append(Ticket.priority == priority)
    if agent is not None:
        conds.append(Ticket.agent_id.in_(select(User.id).where(User.username == agent)))
    if q:
        pattern = "(?i)" + re.escape(q)
        msgs = select(Message.ticket_id).where(Message.text.regexp_match(pattern))
        if me.role == "customer": msgs = msgs.where(Message.internal == False)  # noqa: E712
        conds.append(or_(Ticket.subject.regexp_match(pattern), Ticket.id.in_(msgs)))
    total_q = select(func.count()).select_from(Ticket)
    query = select(Ticket)
    for c in conds:
        total_q = total_q.where(c)
        query = query.where(c)
    total = db.exec(total_q).one()
    rank = case({"high": 0, "normal": 1, "low": 2}, value=Ticket.priority)
    order = (rank, Ticket.id) if sort == "priority" else (Ticket.id.desc(),)
    tickets = db.exec(query.order_by(*order).offset(offset).limit(limit)).all()
    return {"total": total, "tickets": render(db, me, tickets)}

@app.get("/tickets/{id}")
def get_ticket(id: Id, me: Me, db: DB):
    ticket = visible(db, me, id)
    out = render(db, me, [ticket])[0]
    q = (select(Message.id, User.username, Message.text, Message.internal)
         .join(User, User.id == Message.author_id)
         .where(Message.ticket_id == id))
    if me.role == "customer": q = q.where(Message.internal == False)  # noqa: E712
    rows = db.exec(q.order_by(Message.id)).all()
    out["messages"] = [{"id": i, "author": a, "text": t, "internal": bool(n)} for i, a, t, n in rows]
    return out

@app.post("/tickets/{id}/messages", status_code=201)
def add_message(id: Id, d: MessageInput, me: Me, db: DB):
    ticket = visible(db, me, id)
    if d.internal and me.role == "customer": raise HTTPException(403, "agents only")
    if ticket.status == "closed": raise HTTPException(409, "ticket is closed")
    message = Message(ticket_id=id, author_id=me.id, text=d.text, internal=d.internal)
    db.add(message)
    if not d.internal:
        ticket.status = "waiting" if me.role == "agent" else "open"
    db.flush()
    return {"id": message.id, "author": me.username, "text": d.text, "internal": d.internal}

@app.post("/tickets/{id}/claim")
def claim(id: Id, me: Agent, db: DB):
    ticket = find(db, Ticket, id)
    if ticket.agent_id is not None or ticket.status not in ("open", "waiting"):
        raise HTTPException(409, "ticket cannot be claimed")
    busy = db.exec(select(func.count()).select_from(Ticket)
                   .where(Ticket.agent_id == me.id, Ticket.status.in_(["open", "waiting"]))).one()
    if busy >= 5: raise HTTPException(409, "you already have 5 open tickets")
    ticket.agent_id = me.id
    db.flush()
    return render(db, me, [ticket])[0]

@app.post("/tickets/{id}/solve")
def solve(id: Id, me: Agent, db: DB):
    ticket = find(db, Ticket, id)
    if ticket.status not in ("open", "waiting"): raise HTTPException(409, "ticket is not open")
    ticket.status = "solved"
    db.flush()
    return render(db, me, [ticket])[0]

@app.post("/tickets/{id}/close")
def close(id: Id, me: Me, db: DB):
    ticket = visible(db, me, id)
    if ticket.status == "closed": raise HTTPException(409, "ticket is already closed")
    ticket.status = "closed"
    db.flush()
    return render(db, me, [ticket])[0]

@app.post("/tickets/{id}/rating", status_code=201)
def rate(id: Id, d: RatingInput, me: Customer, db: DB):
    ticket = visible(db, me, id)
    if ticket.status not in ("solved", "closed"): raise HTTPException(409, "ticket is not solved")
    if db.get(Rating, id): raise HTTPException(409, "ticket is already rated")
    db.add(Rating(ticket_id=id, stars=d.stars, comment=d.comment))
    return {"stars": d.stars, "comment": d.comment}

# --- report

@app.get("/report")
def report(me: Agent, db: DB):
    counts = dict(db.exec(select(Ticket.status, func.count()).group_by(Ticket.status)).all())
    avg = db.exec(select(func.avg(Rating.stars))).one()
    stats = {aid: (n, a) for aid, n, a in db.exec(
        select(Ticket.agent_id, func.count(Ticket.id), func.avg(Rating.stars))
        .select_from(Ticket)
        .outerjoin(Rating, Rating.ticket_id == Ticket.id)
        .where(Ticket.agent_id.is_not(None))
        .group_by(Ticket.agent_id)).all()}
    agents = db.exec(select(User.id, User.username)
                     .where(User.role == "agent", User.active == True)  # noqa: E712
                     .order_by(User.username)).all()
    agent_rows = []
    for aid, name in agents:
        n, a = stats.get(aid, (0, None))
        agent_rows.append({"agent": name, "tickets": n, "average_stars": rnd(a)})
    return {
        "open": counts.get("open", 0),
        "waiting": counts.get("waiting", 0),
        "solved": counts.get("solved", 0),
        "closed": counts.get("closed", 0),
        "average_stars": rnd(avg),
        "agents": agent_rows,
    }

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```