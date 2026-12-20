```python
import hashlib, hmac, os, secrets, sys, time
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, event, func
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
STATES = ("waiting", "running", "done", "failed", "cancelled")
JobState = Literal["waiting", "running", "done", "failed", "cancelled"]

# --- models

class Input(SQLModel):
    model_config = {"strict": True}

QueueName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,40}$")]

class KeyInput(Input):
    name: Annotated[str, StringConstraints(min_length=1, max_length=50)]
    role: Literal["producer", "worker"]
    queues: list[QueueName] = Field(min_length=1, max_length=20)

class JobInput(Input):
    queue: str = Field(min_length=1, max_length=40)
    payload: dict[str, Any]
    priority: int = Field(5, ge=0, le=9)
    delay: int = Field(0, ge=0, le=3600)
    max_attempts: int = Field(3, ge=1, le=10)
    unique: Annotated[str, StringConstraints(min_length=1, max_length=100)] = None

class ClaimInput(Input):
    queue: str = Field(min_length=1, max_length=40)
    seconds: int = Field(60, ge=1, le=3600)

class ExtendInput(Input):
    lease: str
    seconds: int = Field(60, ge=1, le=3600)

class DoneInput(Input):
    lease: str
    result: Any = None

class FailInput(Input):
    lease: str
    error: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    retry_in: int = Field(0, ge=0, le=3600)

class ApiKey(SQLModel, table=True):
    __tablename__ = "apikey"
    __table_args__ = {"sqlite_autoincrement": True}
    id: int | None = Field(None, primary_key=True)
    name: str
    role: str
    queues: list[str] = Field(default_factory=list, sa_type=JSON)
    token_hash: str = Field(index=True, unique=True)

class Job(SQLModel, table=True):
    __table_args__ = {"sqlite_autoincrement": True}
    id: int | None = Field(None, primary_key=True)
    queue: str = Field(index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    priority: int = 5
    max_attempts: int = 3
    unique_key: str | None = Field(None, index=True)
    state: str = Field("waiting", index=True)
    attempts: int = 0
    result: Any = Field(None, sa_type=JSON)
    error: str | None = None
    run_at: float = 0.0
    lease: str | None = None
    lease_until: float | None = None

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

def sha(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()

@dataclass
class Caller:
    id: int
    role: str
    queues: list[str]

def authenticate(authorization: str | None) -> Caller:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "log in first")
    token = authorization[len("Bearer "):]
    if ADMIN_KEY and hmac.compare_digest(token.encode("utf-8", "surrogatepass"), ADMIN_KEY.encode()):
        return Caller(0, "admin", [])
    with Session(engine) as db:                         # own session: must not hold the write lock
        key = db.exec(select(ApiKey).where(ApiKey.token_hash == sha(token))).first()
        if key is None:
            raise HTTPException(401, "log in first")
        return Caller(key.id, key.role, list(key.queues))

def need(*roles: str):
    def dependency(authorization: Annotated[str | None, Header()] = None) -> Caller:
        me = authenticate(authorization)
        if me.role not in roles:
            raise HTTPException(403, "not allowed")
        return me
    return dependency

Admin = Annotated[Caller, Depends(need("admin"))]
Producer = Annotated[Caller, Depends(need("producer"))]
Worker = Annotated[Caller, Depends(need("worker"))]
Anyone = Annotated[Caller, Depends(need("producer", "worker"))]
Id = Annotated[int, Path(lt=2**63)]

def find(db: Session, model, id):
    if (row := db.get(model, id)) is None:
        raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def check_queue(me: Caller, queue: str):
    if queue not in me.queues:
        raise HTTPException(403, "queue not allowed")

def find_job(db: Session, me: Caller, id: int) -> Job:
    job = db.get(Job, id)
    if job is None or job.queue not in me.queues:
        raise HTTPException(404, "unknown job")
    return job

def job_out(j: Job) -> dict[str, Any]:
    return {"id": j.id, "queue": j.queue, "payload": j.payload, "priority": j.priority,
            "max_attempts": j.max_attempts, "unique": j.unique_key, "state": j.state,
            "attempts": j.attempts, "result": j.result, "error": j.error}

def end_attempt(job: Job, error: str, retry_in: int, t: float):
    job.error = error
    job.lease = None
    job.lease_until = None
    if job.attempts >= job.max_attempts:
        job.state = "failed"
    else:
        job.state = "waiting"
        job.run_at = t + retry_in

def expire(db: Session, t: float):
    """Attempts whose lease ran out have failed with the error timeout."""
    for job in db.exec(select(Job).where(Job.state == "running", Job.lease_until <= t)).all():
        end_attempt(job, "timeout", 0, t)

def sweep():
    """Run before reads: a short write transaction only if some lease has really run out."""
    with Session(engine) as db:
        due = db.exec(select(Job.id).where(Job.state == "running", Job.lease_until <= time.time()).limit(1)).first()
    if due is None:
        return
    with Session(engine.execution_options(write=True)) as db:
        expire(db, time.time())
        db.commit()

def current_attempt(db: Session, me: Caller, id: int, lease: str) -> Job:
    expire(db, time.time())
    job = find_job(db, me, id)
    if job.state != "running" or job.lease is None or job.lease != lease:
        raise HTTPException(409, "lease is not the current attempt")
    return job

def body_limit(app, limit=100_000):
    async def wrapped(scope, receive, send):
        size = 0
        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                raise HTTPException(413, "body over 100000 bytes")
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

# --- keys

@app.get("/health")
def health(): return {"ok": True}

@app.post("/keys", status_code=201)
def create_key(d: KeyInput, admin: Admin, db: DB):
    token = secrets.token_urlsafe(32)
    key = ApiKey(name=d.name, role=d.role, queues=list(d.queues), token_hash=sha(token))
    db.add(key)
    db.flush()
    return {"id": key.id, "name": key.name, "role": key.role, "queues": key.queues, "key": token}

@app.get("/keys")
def list_keys(admin: Admin, db: DB):
    return [{"id": k.id, "name": k.name, "role": k.role, "queues": k.queues}
            for k in db.exec(select(ApiKey).order_by(ApiKey.id)).all()]

@app.delete("/keys/{id}", status_code=204)
def delete_key(id: Id, admin: Admin, db: DB):
    db.delete(find(db, ApiKey, id))
    return Response(status_code=204)

# --- jobs

@app.post("/jobs", status_code=201)
def create_job(d: JobInput, me: Producer, db: DB, response: Response):
    check_queue(me, d.queue)
    expire(db, time.time())
    if d.unique is not None:
        dup = db.exec(select(Job).where(Job.queue == d.queue, Job.unique_key == d.unique,
                                        Job.state.in_(["waiting", "running"]))).first()
        if dup is not None:
            response.status_code = 200
            return job_out(dup)
    job = Job(queue=d.queue, payload=d.payload, priority=d.priority, max_attempts=d.max_attempts,
              unique_key=d.unique, state="waiting", attempts=0, run_at=time.time() + d.delay)
    db.add(job)
    db.flush()
    return job_out(job)

@app.get("/jobs/{id}")
def get_job(id: Id, me: Anyone, db: DB):
    sweep()
    return job_out(find_job(db, me, id))

@app.get("/jobs")
def list_jobs(me: Anyone, db: DB, queue: str | None = None, state: JobState | None = None,
              sort: Literal["id", "-id", "-priority"] = "id",
              limit: Annotated[int, Query(ge=1, le=100)] = 50):
    sweep()
    if queue is not None:
        check_queue(me, queue)
    query = select(Job).where(Job.queue.in_(me.queues if queue is None else [queue]))
    if state is not None:
        query = query.where(Job.state == state)
    order = {"id": [Job.id], "-id": [Job.id.desc()], "-priority": [Job.priority.desc(), Job.id]}[sort]
    return [job_out(j) for j in db.exec(query.order_by(*order).limit(limit)).all()]

@app.post("/jobs/{id}/cancel")
def cancel_job(id: Id, me: Producer, db: DB):
    expire(db, time.time())
    job = find_job(db, me, id)
    if job.state != "waiting":
        raise HTTPException(409, "only waiting jobs can be cancelled")
    job.state = "cancelled"
    return job_out(job)

@app.get("/stats")
def stats(me: Anyone, db: DB):
    sweep()
    queues = sorted(set(me.queues))
    counts = {(q, s): n for q, s, n in db.exec(
        select(Job.queue, Job.state, func.count()).where(Job.queue.in_(queues))
        .group_by(Job.queue, Job.state))}
    return [{"queue": q, **{s: counts.get((q, s), 0) for s in STATES}} for q in queues]

# --- work

@app.post("/claim")
def claim(d: ClaimInput, me: Worker, db: DB):
    check_queue(me, d.queue)
    t = time.time()
    expire(db, t)
    job = db.exec(select(Job).where(Job.queue == d.queue, Job.state == "waiting", Job.run_at <= t)
                  .order_by(Job.priority.desc(), Job.id).limit(1)).first()
    if job is None:
        return Response(status_code=204)
    job.state = "running"
    job.attempts += 1
    job.lease = secrets.token_urlsafe(32)
    job.lease_until = t + d.seconds
    return {**job_out(job), "lease": job.lease}

@app.post("/jobs/{id}/extend")
def extend_job(id: Id, d: ExtendInput, me: Worker, db: DB):
    job = current_attempt(db, me, id, d.lease)
    job.lease_until = time.time() + d.seconds
    return job_out(job)

@app.post("/jobs/{id}/done")
def finish_job(id: Id, d: DoneInput, me: Worker, db: DB):
    job = current_attempt(db, me, id, d.lease)
    job.state = "done"
    job.result = d.result
    job.lease = None
    job.lease_until = None
    return job_out(job)

@app.post("/jobs/{id}/fail")
def fail_job(id: Id, d: FailInput, me: Worker, db: DB):
    job = current_attempt(db, me, id, d.lease)
    end_attempt(job, d.error, d.retry_in, time.time())
    return job_out(job)

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```