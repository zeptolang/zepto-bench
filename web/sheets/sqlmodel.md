# FastAPI + SQLModel in one file

`python3 main.py PORT DATADIR`. Types declare input, validation, tables and queries. A complete service (register, login, polls, votes, HTML page):

```python
import hashlib, hmac, re, secrets, sys
from html import escape
from typing import Annotated, Literal
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, event, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, UniqueConstraint, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- models: the input class holds the limits, the table inherits its columns

class Input(SQLModel):
    model_config = {"strict": True}                     # no "1" for 1, no true for 1

class Credentials(Input):
    username: Annotated[str, StringConstraints(pattern="^[a-z0-9]{3,20}$")]      # Field(regex=...) does nothing!
    password: str = Field(min_length=8, max_length=100)

class PollInput(Input):
    question: str = Field(min_length=1, max_length=200)
    options: list[Annotated[str, StringConstraints(min_length=1, max_length=80)]] = Field(min_length=2, max_length=10, sa_type=JSON)

class VoteInput(Input):
    option: int = Field(ge=0)

class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str = Field(unique=True)
    password: str

class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")

class Poll(PollInput, table=True):
    id: int | None = Field(None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    open: bool = True

class Vote(VoteInput, table=True):
    poll_id: int = Field(foreign_key="poll.id", ondelete="CASCADE", primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", primary_key=True)

# --- helpers: copy them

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
        user = db.exec(select(User).join(Token).where(Token.hash == sha(authorization.removeprefix("Bearer ")))).first()
    if not user: raise HTTPException(401, "log in first")
    return user

Me = Annotated[User, Depends(current_user)]
Id = Annotated[int, Path(lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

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

# --- endpoints

NOBODY = hash_password("nobody")

@app.get("/health")
def health(): return {"ok": True}

@app.post("/register", status_code=201)
def register(d: Credentials, db: DB):
    user = User(name=d.username, password=hash_password(d.password))
    db.add(user)
    try: db.flush()
    except IntegrityError: raise HTTPException(409, "username is taken")
    return {"id": user.id}

@app.post("/login")
def login(d: Credentials, db: DB):
    id, stored = db.exec(select(User.id, User.password).where(User.name == d.username)).first() or (None, NOBODY)
    db.commit()                                         # hashing is slow: give the lock back
    if not check_password(d.password, stored): raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=id))
    return {"token": token}

def show(db: Session, polls):
    count = select(Vote.poll_id, Vote.option, func.count()).where(Vote.poll_id.in_([p.id for p in polls]))
    votes = {(p, o): n for p, o, n in db.exec(count.group_by(Vote.poll_id, Vote.option))}
    return [{"id": p.id, "question": p.question, "options": p.options, "open": p.open,
             "votes": [votes.get((p.id, i), 0) for i in range(len(p.options))]} for p in polls]

@app.post("/polls", status_code=201)
def create_poll(d: PollInput, me: Me, db: DB):
    poll = Poll(**d.model_dump(), owner_id=me.id)
    db.add(poll)
    db.flush()                                          # sets poll.id
    return show(db, [poll])[0]

@app.get("/polls")
def list_polls(db: DB, q: str = "", sort: Literal["new", "question"] = "new", limit: Annotated[int, Query(ge=1, le=100)] = 20):
    order = {"new": Poll.id.desc(), "question": Poll.question}[sort]
    found = select(Poll).where(Poll.question.regexp_match("(?i)" + re.escape(q)))
    return show(db, db.exec(found.order_by(order, Poll.id).limit(limit)).all())

@app.post("/polls/{id}/votes", status_code=204)
def vote(id: Id, d: VoteInput, me: Me, db: DB):
    poll = find(db, Poll, id)
    if d.option >= len(poll.options): raise HTTPException(400, "no such option")
    if db.get(Vote, (id, me.id)): raise HTTPException(409, "you have voted before")
    db.add(Vote(poll_id=id, user_id=me.id, option=d.option))

@app.delete("/polls/{id}", status_code=204)
def delete_poll(id: Id, me: Me, db: DB):
    poll = find(db, Poll, id)
    if poll.owner_id != me.id: raise HTTPException(403, "not your poll")
    db.delete(poll)

@app.get("/polls/{id}/page", response_class=HTMLResponse)
def page(id: Id, db: DB):
    poll = show(db, [find(db, Poll, id)])[0]
    question = escape(poll["question"])
    rows = "".join(f"<li>{escape(o)}: {n}</li>" for o, n in zip(poll["options"], poll["votes"]))
    return HTMLResponse(f'<!doctype html><meta charset="utf-8"><title>{question}</title><h1>{question}</h1><ul>{rows}</ul>',
                        headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```

## For the next service

Copy "helpers" and the imports; then a service is classes plus one short function per endpoint.

- Use plain `def` endpoints: they run in threads, so SQLite and scrypt do not block others.
- `db: DB` is one transaction. With any method but GET it is `BEGIN IMMEDIATE`: what you check is still true when you write (last owner, stock, one-time code). It commits after the function returns; `HTTPException` rolls back. `db.flush()` gives ids and raises `IntegrityError`. `scope="function"` is essential: otherwise the commit happens after the answer.
- Never take the write lock in a dependency (`current_user` has its own session): waiting requests could fill all threads, and the owner of the lock would never continue.
- A `table=True` class validates nothing. Validate with an input class, then build the row from `d.model_dump()`. Never use a table class as body (clients could set `id`, `owner_id`) or as answer if it has secret columns.
- Optional fields, `null`, PATCH, roles:

```python
Link = Annotated[str, StringConstraints(pattern=r"^https?://\S+$", max_length=500)]

class TaskInput(Input):
    title: str = Field(min_length=1, max_length=200)
    link: Link | None = None
    done: bool = False
    assignee_id: int | None = Field(None, foreign_key="user.id", ondelete="SET NULL", ge=1, lt=2**63)

class TaskPatch(TaskInput):
    title: str = Field(None, min_length=1, max_length=200)      # may be missing, but not null

class Task(TaskInput, table=True):
    id: int | None = Field(None, primary_key=True)
    team_id: int = Field(foreign_key="team.id", ondelete="CASCADE", index=True)

def role(db: Session, team_id: int, me: User, *allowed: str) -> str:
    member = find(db, Member, (team_id, me.id))                 # 404 for strangers
    if allowed and member.role not in allowed: raise HTTPException(403, "not allowed")
    return member.role

@app.patch("/teams/{team_id}/tasks/{id}")
def patch_task(team_id: Id, id: Id, d: TaskPatch, me: Me, db: DB):
    role(db, team_id, me, "owner", "editor")
    task = find(db, Task, id)
    if task.team_id != team_id: raise HTTPException(404, "unknown task")
    task.sqlmodel_update(d.model_dump(exclude_unset=True))
    return show_task(task)
```

- Check that a referenced id (`assignee_id`) exists and belongs to the same team, otherwise the foreign key fails with 500.
- Fixed values: `Literal["editor", "viewer"]` in the input class, `str` in the table class. Optional filter: `done: bool | None = None`, then `if done is not None: query = query.where(Task.done == done)`.
- Integers that reach the database need `lt=2**63`; SQLite overflows above it.
- `ilike` ignores case only for ASCII on SQLite and treats `%` and `_` as wildcards; `regexp_match` with `re.escape` is right for all letters.
- Lists: join or one grouped query as in `show`, never a query per row.
- HTML: `escape()` around every value, also numbers from users and text in attributes, with attributes in double quotes. Escaping does not stop `javascript:` links, so check `https?://` on input.
- Secrets (tokens, codes) come from `secrets`; store only hashes of login tokens.
