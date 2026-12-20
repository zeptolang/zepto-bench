```python
import hashlib, hmac, os, secrets, sys, time
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, event, func
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
LIMIT = 100_000
STATES = ("waiting", "running", "done", "failed", "cancelled")

# --- input models (validation); strict: no "1" for 1, no true for 1

class Input(SQLModel):
    model_config = {"strict": True}

QueueName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,40}$")]

class KeyInput(Input):
    name: Annotated[str, StringConstraints(min_length=1, max_length=50)]
    role: Literal["producer", "worker"]
    queues: list[QueueName] = Field(min_length=1, max_length=20)

class JobInput(Input):
    queue: str
    payload: dict[str, Any]
    priority: int = Field(default=5, ge=0, le=9)
    delay: int = Field(default=0, ge=0, le=3600)
    max_attempts: int = Field(default=3, ge=1, le=10)
    unique: str = Field(default=None, min_length=1, max_length=100)   # may be missing, not null

class ClaimInput(Input):
    queue: str
    seconds: int = Field(default=60, ge=1, le=3600)

class ExtendInput(Input):
    lease: str
    seconds: int = Field(default=60, ge=1, le=3600)

class DoneInput(Input):
    lease: str
    result: Any = None

class FailInput(Input):
    lease: str
    error: str = Field(min_length=1, max_length=500)
    retry_in: int = Field(default=0, ge=0, le=3600)

# --- tables

class ApiKey(SQLModel, table=True):
    __tablename__ = "apikey"
    id: int | None = Field(default=None, primary_key=True)
    name: str
    role: str
    queues: list[str] = Field(default_factory=list, sa_type=JSON)
    key_hash: str = Field(index=True, unique=True)

class Job(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    queue: str = Field(default="", index=True)
    payload: dict = Field(default_factory=dict, sa_type=JSON)
    priority: int = 5
    max_attempts: int = 3
    unique_key: str | None = Field(default=None, index=True)
    state: str = Field(default="waiting", index=True)
    attempts: int = 0
    result: Any = Field(default=None, sa_type=JSON)
    error: str | None = None
    available_at: float = 0.0
    lease_hash: str | None = None
    lease_expires: float | None = Field(default=None, index=True)

# --- engine and session helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)

@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session():
    """One write transaction per request, committed before the answer is sent."""
    with Session(engine.execution_options(write=True)) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]

def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

class Who:
    def __init__(self, role: str, queues=()):
        self.role = role
        self.queues = list(queues)

def parse_token(authorization: str | None) -> str | None:
    scheme, _, token = (authorization or "").partition(" ")
    return token if scheme.lower() == "bearer" and token else None

def who_from(authorization: str | None) -> Who:
    token = parse_token(authorization)
    if not token:
        raise HTTPException(401, "log in first")
    if ADMIN_KEY and hmac.compare_digest(token.encode(), ADMIN_KEY.encode()):
        return Who("admin")
    with Session(engine) as db:                         # own session: no write lock held
        key = db.exec(select(ApiKey).where(ApiKey.key_hash == sha(token))).first()
        if key is None:
            raise HTTPException(401, "wrong key")
        return Who(key.role, key.queues)

def role_dep(*roles: str):
    def dep(authorization: Annotated[str | None, Header()] = None) -> Who:
        who = who_from(authorization)
        if who.role not in roles:
            raise HTTPException(403, "this key may not do that")
        return who
    return dep

Admin = Annotated[Who, Depends(role_dep("admin"))]
Producer = Annotated[Who, Depends(role_dep("producer"))]
Worker = Annotated[Who, Depends(role_dep("worker"))]
Both = Annotated[Who, Depends(role_dep("producer", "worker"))]
Id = Annotated[int, Path(ge=1, lt=2**63)]

# --- job logic

def job_out(j: Job) -> dict:
    return {"id": j.id, "queue": j.queue, "payload": j.payload, "priority": j.priority,
            "max_attempts": j.max_attempts, "unique": j.unique_key, "state": j.state,
            "attempts": j.attempts, "result": j.result, "error": j.error}

def fail_attempt(job: Job, error: str, delay: int, now: float) -> None:
    job.error = error
    job.lease_hash = None
    job.lease_expires = None
    if job.attempts >= job.max_attempts:
        job.state = "failed"
    else:
        job.state = "waiting"
        job.available_at = now + delay

def sweep(db: Session, now: float) -> None:
    """Attempts whose lease ran out have failed with the error timeout."""
    expired = db.exec(select(Job).where(Job.state == "running", Job.lease_expires <= now)).all()
    for job in expired:
        fail_attempt(job, "timeout", 0, job.lease_expires)

def visible(db: Session, who: Who, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.queue not in who.queues:
        raise HTTPException(404, "unknown job")
    return job

def check_lease(job: Job, lease: str) -> None:
    if job.state != "running" or job.lease_hash is None or not hmac.compare_digest(job.lease_hash, sha(lease)):
        raise HTTPException(409, "lease does not belong to the current attempt")

def allowed_queue(who: Who, queue: str) -> None:
    if queue not in who.queues:
        raise HTTPException(403, "queue not allowed for this key")

# --- app

class BodyLimit:
    """Reads the body up to LIMIT bytes, then replays it to the app."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return
            body = message.get("body", b"")
            size += len(body)
            if size > LIMIT:
                await JSONResponse({"error": "body over 100000 bytes"}, status_code=413)(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break
        replay = [{"type": "http.request", "body": b"".join(chunks), "more_body": False}]

        async def recv():
            if replay:
                return replay.pop()
            return await receive()

        await self.app(scope, recv, send)

app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(BodyLimit)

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

@app.post("/keys", status_code=201)
def create_key(d: KeyInput, _: Admin, db: DB):
    token = secrets.token_urlsafe(32)
    key = ApiKey(name=d.name, role=d.role, queues=list(d.queues), key_hash=sha(token))
    db.add(key)
    db.flush()
    return {"id": key.id, "name": key.name, "role": key.role, "queues": key.queues, "key": token}

@app.get("/keys")
def list_keys(_: Admin, db: DB):
    keys = db.exec(select(ApiKey).order_by(ApiKey.id)).all()
    return [{"id": k.id, "name": k.name, "role": k.role, "queues": k.queues} for k in keys]

@app.delete("/keys/{id}", status_code=204)
def delete_key(id: Id, _: Admin, db: DB):
    key = db.get(ApiKey, id)
    if key is None:
        raise HTTPException(404, "unknown key")
    db.delete(key)

@app.post("/jobs", status_code=201)
def create_job(d: JobInput, who: Producer, db: DB, response: Response):
    allowed_queue(who, d.queue)
    now = time.time()
    sweep(db, now)
    if d.unique is not None:
        existing = db.exec(select(Job).where(
            Job.queue == d.queue, Job.unique_key == d.unique,
            Job.state.in_(["waiting", "running"]))).first()
        if existing is not None:
            response.status_code = 200
            return job_out(existing)
    job = Job(queue=d.queue, payload=d.payload, priority=d.priority, max_attempts=d.max_attempts,
              unique_key=d.unique, state="waiting", attempts=0, available_at=now + d.delay)
    db.add(job)
    db.flush()
    return job_out(job)

@app.get("/jobs/{id}")
def get_job(id: Id, who: Both, db: DB):
    sweep(db, time.time())
    return job_out(visible(db, who, id))

@app.get("/jobs")
def list_jobs(who: Both, db: DB,
              queue: str | None = None,
              state: Literal["waiting", "running", "done", "failed", "cancelled"] | None = None,
              sort: Literal["id", "-id", "-priority"] = "id",
              limit: Annotated[int, Query(ge=1, le=100)] = 50):
    if queue is not None:
        allowed_queue(who, queue)
    sweep(db, time.time())
    query = select(Job).where(Job.queue.in_(who.queues))
    if queue is not None:
        query = query.where(Job.queue == queue)
    if state is not None:
        query = query.where(Job.state == state)
    order = {"id": [Job.id], "-id": [Job.id.desc()], "-priority": [Job.priority.desc(), Job.id]}[sort]
    return [job_out(j) for j in db.exec(query.order_by(*order).limit(limit)).all()]

@app.post("/jobs/{id}/cancel")
def cancel_job(id: Id, who: Producer, db: DB):
    sweep(db, time.time())
    job = visible(db, who, id)
    if job.state != "waiting":
        raise HTTPException(409, "only waiting jobs can be cancelled")
    job.state = "cancelled"
    return job_out(job)

@app.get("/stats")
def stats(who: Both, db: DB):
    sweep(db, time.time())
    rows = db.exec(select(Job.queue, Job.state, func.count())
                   .where(Job.queue.in_(who.queues))
                   .group_by(Job.queue, Job.state)).all()
    counts = {q: {s: 0 for s in STATES} for q in set(who.queues)}
    for queue, state, n in rows:
        counts[queue][state] = n
    return [{"queue": q, **counts[q]} for q in sorted(counts)]

@app.post("/claim")
def claim(d: ClaimInput, who: Worker, db: DB):
    allowed_queue(who, d.queue)
    now = time.time()
    sweep(db, now)
    job = db.exec(select(Job).where(
        Job.queue == d.queue, Job.state == "waiting", Job.available_at <= now)
        .order_by(Job.priority.desc(), Job.id).limit(1)).first()
    if job is None:
        return Response(status_code=204)
    lease = secrets.token_urlsafe(32)
    job.state = "running"
    job.attempts += 1
    job.lease_hash = sha(lease)
    job.lease_expires = now + d.seconds
    db.flush()
    return {**job_out(job), "lease": lease}

@app.post("/jobs/{id}/extend")
def extend_job(id: Id, d: ExtendInput, who: Worker, db: DB):
    now = time.time()
    sweep(db, now)
    job = visible(db, who, id)
    check_lease(job, d.lease)
    job.lease_expires = now + d.seconds
    return job_out(job)

@app.post("/jobs/{id}/done")
def done_job(id: Id, d: DoneInput, who: Worker, db: DB):
    sweep(db, time.time())
    job = visible(db, who, id)
    check_lease(job, d.lease)
    job.state = "done"
    job.result = d.result
    job.lease_hash = None
    job.lease_expires = None
    return job_out(job)

@app.post("/jobs/{id}/fail")
def fail_job(id: Id, d: FailInput, who: Worker, db: DB):
    now = time.time()
    sweep(db, now)
    job = visible(db, who, id)
    check_lease(job, d.lease)
    fail_attempt(job, d.error, d.retry_in, now)
    return job_out(job)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```