```python
import hashlib, hmac, os, re, secrets, sys, time
from dataclasses import dataclass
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
ADMIN_KEY = os.environ.get("ADMIN_KEY") or secrets.token_urlsafe(32)

# --- input models (validation); table models (storage)

QUEUE_RE = r"^[a-z0-9-]{1,40}$"
Queue = Annotated[str, StringConstraints(pattern=QUEUE_RE)]
STATES = Literal["waiting", "running", "done", "failed", "cancelled"]


class Input(SQLModel):
    model_config = {"strict": True}


class KeyIn(Input):
    name: str = Field(min_length=1, max_length=50)
    role: Literal["producer", "worker"]
    queues: list[Queue] = Field(min_length=1, max_length=20)


class JobIn(Input):
    queue: Queue
    payload: dict[str, Any]
    priority: int = Field(5, ge=0, le=9)
    delay: int = Field(0, ge=0, le=3600)
    max_attempts: int = Field(3, ge=1, le=10)
    unique: str = Field(None, min_length=1, max_length=100)


class ClaimIn(Input):
    queue: Queue
    seconds: int = Field(60, ge=1, le=3600)


class ExtendIn(Input):
    lease: str
    seconds: int = Field(60, ge=1, le=3600)


class DoneIn(Input):
    lease: str
    result: Any = None


class FailIn(Input):
    lease: str
    error: str = Field(min_length=1, max_length=500)
    retry_in: int = Field(0, ge=0, le=3600)


class ApiKey(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    role: str
    queues: list[str] = Field(sa_type=JSON)
    key_hash: str = Field(index=True, unique=True)


class Job(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    queue: str = Field(index=True)
    payload: dict = Field(default_factory=dict, sa_type=JSON)
    priority: int
    max_attempts: int
    unique_key: str | None = Field(default=None, index=True)
    state: str = Field(index=True)
    attempts: int = 0
    available_at: float = 0.0
    lease_hash: str | None = None
    lease_until: float | None = Field(default=None, index=True)
    result: Any = Field(default=None, sa_type=JSON)
    error: str | None = None


# --- database

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})


@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None  # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)


@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE")  # every request is a write transaction


def fail_attempt(job: Job, error: str, retry_in: int, now: float):
    job.error = error
    job.lease_hash = None
    job.lease_until = None
    if job.attempts >= job.max_attempts:
        job.state = "failed"
    else:
        job.state = "waiting"
        job.available_at = now + retry_in


def sweep(db: Session):
    """Attempts whose lease ran out fail with 'timeout'. Runs inside every request's transaction."""
    now = time.time()
    for job in db.exec(select(Job).where(Job.state == "running", Job.lease_until <= now)).all():
        fail_attempt(job, "timeout", 0, now)


def session():
    db = Session(engine)
    try:
        sweep(db)
        yield db
        db.commit()
    finally:
        db.close()


DB = Annotated[Session, Depends(session, scope="function")]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# --- auth

@dataclass
class Principal:
    role: str
    queues: frozenset = frozenset()


def principal(db: DB, authorization: Annotated[str | None, Header()] = None) -> Principal:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "log in first")
    token = authorization[len("Bearer "):]
    if hmac.compare_digest(token.encode(), ADMIN_KEY.encode()):
        return Principal("admin")
    key = db.exec(select(ApiKey).where(ApiKey.key_hash == sha(token))).first()
    if not key:
        raise HTTPException(401, "wrong key")
    return Principal(key.role, frozenset(key.queues))


def role_check(*roles):
    def check(p: Annotated[Principal, Depends(principal)]) -> Principal:
        if p.role not in roles:
            raise HTTPException(403, "your key may not do this")
        return p
    return check


Admin = Annotated[Principal, Depends(role_check("admin"))]
Producer = Annotated[Principal, Depends(role_check("producer"))]
Worker = Annotated[Principal, Depends(role_check("worker"))]
Both = Annotated[Principal, Depends(role_check("producer", "worker"))]
Id = Annotated[int, Path(ge=1, lt=2**63)]


def check_queue(p: Principal, queue: str):
    if queue not in p.queues:
        raise HTTPException(403, "queue not allowed for this key")


def visible(db: Session, p: Principal, id: int) -> Job:
    job = db.get(Job, id)
    if job is None or job.queue not in p.queues:
        raise HTTPException(404, "unknown job")
    return job


def owned(db: Session, p: Principal, id: int, lease: str) -> Job:
    job = visible(db, p, id)
    if (job.state != "running" or job.lease_hash is None
            or not hmac.compare_digest(job.lease_hash, sha(lease))):
        raise HTTPException(409, "lease is not current for this job")
    return job


def job_out(j: Job) -> dict:
    return {"id": j.id, "queue": j.queue, "payload": j.payload, "priority": j.priority,
            "max_attempts": j.max_attempts, "unique": j.unique_key, "state": j.state,
            "attempts": j.attempts, "result": j.result, "error": j.error}


def key_out(k: ApiKey) -> dict:
    return {"id": k.id, "name": k.name, "role": k.role, "queues": k.queues}


# --- body size limit (pure ASGI)

async def reject_too_large(send):
    body = b'{"error": "body over 100000 bytes"}'
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


class BodyLimit:
    def __init__(self, app, limit: int = 100_000):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        for name, value in scope["headers"]:
            if name == b"content-length" and value.isdigit() and int(value) > self.limit:
                return await reject_too_large(send)
        size = 0

        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > self.limit:
                raise HTTPException(413, "body over 100000 bytes")
            return message

        await self.app(scope, counted, send)


app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
app.add_middleware(BodyLimit)


@app.exception_handler(StarletteHTTPException)
def http_error(request, e):
    return JSONResponse({"error": e.detail}, e.status_code)


@app.exception_handler(RequestValidationError)
def invalid(request, e):
    errors = e.errors() or [{"loc": ["body"], "msg": "invalid"}]
    first = errors[0]
    if first["loc"] and first["loc"][0] == "path":
        return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e):
    return JSONResponse({"error": "internal error"}, 500)


# --- endpoints

@app.get("/health")
def health():
    return {"ok": True}


# keys

@app.post("/keys", status_code=201)
def create_key(d: KeyIn, _: Admin, db: DB):
    token = secrets.token_urlsafe(32)
    key = ApiKey(name=d.name, role=d.role, queues=d.queues, key_hash=sha(token))
    db.add(key)
    db.flush()
    return {"id": key.id, "name": key.name, "role": key.role, "queues": key.queues, "key": token}


@app.get("/keys")
def list_keys(_: Admin, db: DB):
    return [key_out(k) for k in db.exec(select(ApiKey).order_by(ApiKey.id)).all()]


@app.delete("/keys/{id}", status_code=204)
def delete_key(id: Id, _: Admin, db: DB):
    key = db.get(ApiKey, id)
    if key is None:
        raise HTTPException(404, "unknown key")
    db.delete(key)


# jobs

@app.post("/jobs", status_code=201)
def create_job(d: JobIn, p: Producer, db: DB, response: Response):
    check_queue(p, d.queue)
    if d.unique is not None:
        existing = db.exec(select(Job).where(
            Job.queue == d.queue, Job.unique_key == d.unique,
            Job.state.in_(["waiting", "running"]))).first()
        if existing:
            response.status_code = 200
            return job_out(existing)
    job = Job(queue=d.queue, payload=d.payload, priority=d.priority, max_attempts=d.max_attempts,
              unique_key=d.unique, state="waiting", attempts=0,
              available_at=time.time() + d.delay, result=None, error=None)
    db.add(job)
    db.flush()
    return job_out(job)


@app.get("/jobs")
def list_jobs(p: Both, db: DB,
              queue: Annotated[str, StringConstraints(pattern=QUEUE_RE)] | None = None,
              state: STATES | None = None,
              sort: Literal["id", "-id", "-priority"] = "id",
              limit: Annotated[int, Query(ge=1, le=100)] = 50):
    q = select(Job).where(Job.queue.in_(list(p.queues)))
    if queue is not None:
        check_queue(p, queue)
        q = q.where(Job.queue == queue)
    if state is not None:
        q = q.where(Job.state == state)
    order = {"id": (Job.id,), "-id": (Job.id.desc(),),
             "-priority": (Job.priority.desc(), Job.id)}[sort]
    return [job_out(j) for j in db.exec(q.order_by(*order).limit(limit)).all()]


@app.get("/jobs/{id}")
def get_job(id: Id, p: Both, db: DB):
    return job_out(visible(db, p, id))


@app.post("/jobs/{id}/cancel")
def cancel_job(id: Id, p: Producer, db: DB):
    job = visible(db, p, id)
    if job.state != "waiting":
        raise HTTPException(409, "only waiting jobs can be cancelled")
    job.state = "cancelled"
    return job_out(job)


@app.get("/stats")
def stats(p: Both, db: DB):
    result = {q: {"queue": q, "waiting": 0, "running": 0, "done": 0, "failed": 0, "cancelled": 0}
              for q in sorted(p.queues)}
    rows = db.exec(select(Job.queue, Job.state, func.count())
                   .where(Job.queue.in_(list(p.queues)))
                   .group_by(Job.queue, Job.state)).all()
    for queue, state, n in rows:
        result[queue][state] = n
    return list(result.values())


# work

@app.post("/claim")
def claim(d: ClaimIn, p: Worker, db: DB):
    check_queue(p, d.queue)
    now = time.time()
    job = db.exec(select(Job).where(
        Job.queue == d.queue, Job.state == "waiting", Job.available_at <= now)
        .order_by(Job.priority.desc(), Job.id).limit(1)).first()
    if job is None:
        return Response(status_code=204)
    lease = secrets.token_urlsafe(24)
    job.state = "running"
    job.attempts += 1
    job.lease_hash = sha(lease)
    job.lease_until = now + d.seconds
    out = job_out(job)
    out["lease"] = lease
    return out


@app.post("/jobs/{id}/extend")
def extend_job(id: Id, d: ExtendIn, p: Worker, db: DB):
    job = owned(db, p, id, d.lease)
    job.lease_until = time.time() + d.seconds
    return job_out(job)


@app.post("/jobs/{id}/done")
def done_job(id: Id, d: DoneIn, p: Worker, db: DB):
    job = owned(db, p, id, d.lease)
    job.state = "done"
    job.result = d.result
    job.error = None
    job.lease_hash = None
    job.lease_until = None
    return job_out(job)


@app.post("/jobs/{id}/fail")
def fail_job(id: Id, d: FailIn, p: Worker, db: DB):
    job = owned(db, p, id, d.lease)
    fail_attempt(job, d.error, d.retry_in, time.time())
    return job_out(job)


if __name__ == "__main__":
    os.makedirs(DATADIR, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```