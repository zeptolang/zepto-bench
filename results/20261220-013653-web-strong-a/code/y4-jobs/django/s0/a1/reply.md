```python
import hashlib, json, os, re, secrets, sys, traceback
from contextlib import nullcontext
from datetime import timedelta

import django
from django.conf import settings

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
os.makedirs(DATADIR, exist_ok=True)
settings.configure(
    ALLOWED_HOSTS=["*"], ROOT_URLCONF=__name__, INSTALLED_APPS=[__name__], USE_TZ=True,
    DATA_UPLOAD_MAX_MEMORY_SIZE=100_000,
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": f"{DATADIR}/data.db", "OPTIONS": {
        "transaction_mode": "IMMEDIATE", "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}})
django.setup()

from django.apps import apps
from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import connection, models, transaction
from django.http import HttpResponse, JsonResponse
from django.urls import path
from django.utils import timezone

# --- models

class ApiKey(models.Model):
    hash = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=50)
    role = models.CharField(max_length=10)
    queues = models.JSONField()

class Job(models.Model):
    queue = models.CharField(max_length=40, db_index=True)
    payload = models.JSONField()
    priority = models.IntegerField()
    max_attempts = models.IntegerField()
    unique_key = models.CharField(max_length=100, null=True)
    state = models.CharField(max_length=10, db_index=True)
    attempts = models.IntegerField(default=0)
    result = models.JSONField(null=True)
    error = models.CharField(max_length=500, null=True)
    available_at = models.DateTimeField()
    lease_hash = models.CharField(max_length=64, null=True)
    lease_expires = models.DateTimeField(null=True)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

ROUTES, urlpatterns = {}, []

def route(method, url, roles=(), atomic=True):
    """The view returns (status, data) or an HttpResponse. Empty roles means no key is needed.
    Views run in one IMMEDIATE transaction unless atomic is False."""
    def add(view):
        if url not in ROUTES: urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES.setdefault(url, {})[method] = view, roles, atomic
        return view
    return add

def authenticate(request, roles):
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "): raise Error(401, "log in first")
    token = header[len("Bearer "):]
    if ADMIN_KEY and secrets.compare_digest(token.encode(), ADMIN_KEY.encode()):
        request.role, request.queues = "admin", []
    else:
        key = ApiKey.objects.filter(hash=sha(token)).first()
        if not key: raise Error(401, "log in first")
        request.role, request.queues = key.role, list(key.queues)
    if request.role not in roles: raise Error(403, "not allowed for this key")

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, roles, atomic = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        if roles: authenticate(request, roles)
        with transaction.atomic() if atomic else nullcontext(): result = view(request, **kw)
    except Error as e: return error(e.status, e.message)
    except ObjectDoesNotExist: return error(404, "not found")
    except RequestDataTooBig: return error(413, "body over 100000 bytes")
    except UnicodeEncodeError: return error(400, "invalid text")
    except Exception:
        traceback.print_exc()
        return error(500, "internal error")
    if isinstance(result, HttpResponse): return result
    status, data = result
    return HttpResponse(status=204) if status == 204 else JsonResponse(data, status=status, safe=False)

REQUIRED = object()

def read(request, partial=False, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name in data or (default is REQUIRED and not partial):
            if name not in data or not check(data[name]): raise Error(400, f"missing or invalid: {name}")
            out[name] = data[name]
        elif not partial: out[name] = default
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

QUEUE = text(1, 40, "[a-z0-9-]+")
ROLE = lambda v: v in ("producer", "worker")
STATES = ("waiting", "running", "done", "failed", "cancelled")

def show(job):
    return {"id": job.id, "queue": job.queue, "payload": job.payload, "priority": job.priority,
            "max_attempts": job.max_attempts, "unique": job.unique_key, "state": job.state,
            "attempts": job.attempts, "result": job.result, "error": job.error}

def key_info(k): return {"id": k.id, "name": k.name, "role": k.role, "queues": k.queues}

def expire():
    """Running attempts whose lease ran out have failed with the error timeout."""
    now = timezone.now()
    stale = Job.objects.filter(state="running", lease_expires__lte=now)
    stale.filter(attempts__gte=models.F("max_attempts")).update(
        state="failed", error="timeout", lease_hash=None, lease_expires=None)
    stale.filter(attempts__lt=models.F("max_attempts")).update(
        state="waiting", error="timeout", available_at=now, lease_hash=None, lease_expires=None)

def job_for(request, id):
    return Job.objects.get(id=id, queue__in=request.queues)

def leased(request, id, lease):
    job = job_for(request, id)
    if job.state != "running" or job.lease_hash is None or job.lease_hash != sha(lease):
        raise Error(409, "lease does not belong to the current attempt")
    return job

# --- endpoints

@route("GET", "health", atomic=False)
def health(request): return 200, {"ok": True}

@route("POST", "keys", roles=("admin",))
def create_key(request):
    d = read(request, name=text(1, 50), role=ROLE, queues=items(QUEUE, 1, 20))
    key = secrets.token_urlsafe(32)
    row = ApiKey.objects.create(hash=sha(key), name=d["name"], role=d["role"], queues=d["queues"])
    return 201, {**key_info(row), "key": key}

@route("GET", "keys", roles=("admin",))
def list_keys(request):
    return 200, [key_info(k) for k in ApiKey.objects.order_by("id")]

@route("DELETE", "keys/<int:id>", roles=("admin",))
def delete_key(request, id):
    ApiKey.objects.get(id=id).delete()
    return 204, None

@route("POST", "jobs", roles=("producer",))
def create_job(request):
    d = read(request, queue=QUEUE, payload=lambda v: isinstance(v, dict),
             priority=(integer(0, 9), 5), delay=(integer(0, 3600), 0),
             max_attempts=(integer(1, 10), 3), unique=(text(1, 100), None))
    if d["queue"] not in request.queues: raise Error(403, "queue not allowed for this key")
    expire()
    if d["unique"] is not None:
        existing = Job.objects.filter(queue=d["queue"], unique_key=d["unique"],
                                      state__in=["waiting", "running"]).first()
        if existing: return 200, show(existing)
    job = Job.objects.create(
        queue=d["queue"], payload=d["payload"], priority=d["priority"], max_attempts=d["max_attempts"],
        unique_key=d["unique"], state="waiting", attempts=0,
        available_at=timezone.now() + timedelta(seconds=d["delay"]))
    return 201, show(job)

@route("GET", "jobs", roles=("producer", "worker"))
def list_jobs(request):
    expire()
    q = request.GET
    queue = q.get("queue")
    if queue is not None:
        if not QUEUE(queue): raise Error(400, "invalid queue")
        if queue not in request.queues: raise Error(403, "queue not allowed for this key")
    state = q.get("state")
    if state is not None and state not in STATES: raise Error(400, "invalid state")
    order = {"id": ("id",), "-id": ("-id",), "-priority": ("-priority", "id")}.get(q.get("sort", "id"))
    limit = q.get("limit", "50")
    if not order or limit not in map(str, range(1, 101)): raise Error(400, "invalid sort or limit")
    found = Job.objects.filter(queue__in=request.queues)
    if queue is not None: found = found.filter(queue=queue)
    if state is not None: found = found.filter(state=state)
    return 200, [show(j) for j in found.order_by(*order)[:int(limit)]]

@route("GET", "jobs/<int:id>", roles=("producer", "worker"))
def get_job(request, id):
    expire()
    return 200, show(job_for(request, id))

@route("POST", "jobs/<int:id>/cancel", roles=("producer",))
def cancel_job(request, id):
    expire()
    job = job_for(request, id)
    if job.state != "waiting": raise Error(409, "only waiting jobs can be cancelled")
    job.state = "cancelled"
    job.save()
    return 200, show(job)

@route("GET", "stats", roles=("producer", "worker"))
def stats(request):
    expire()
    queues = sorted(set(request.queues))
    rows = {(r["queue"], r["state"]): r["n"] for r in
            Job.objects.filter(queue__in=queues).values("queue", "state").annotate(n=models.Count("id"))}
    return 200, [{"queue": name, **{s: rows.get((name, s), 0) for s in STATES}} for name in queues]

@route("POST", "claim", roles=("worker",))
def claim(request):
    d = read(request, queue=QUEUE, seconds=(integer(1, 3600), 60))
    if d["queue"] not in request.queues: raise Error(403, "queue not allowed for this key")
    expire()
    now = timezone.now()
    job = (Job.objects.filter(queue=d["queue"], state="waiting", available_at__lte=now)
           .order_by("-priority", "id").first())
    if not job: return 204, None
    lease = secrets.token_urlsafe(32)
    job.state = "running"
    job.attempts += 1
    job.lease_hash = sha(lease)
    job.lease_expires = now + timedelta(seconds=d["seconds"])
    job.save()
    return 200, {**show(job), "lease": lease}

@route("POST", "jobs/<int:id>/extend", roles=("worker",))
def extend(request, id):
    d = read(request, lease=text(1, 200), seconds=(integer(1, 3600), 60))
    expire()
    job = leased(request, id, d["lease"])
    job.lease_expires = timezone.now() + timedelta(seconds=d["seconds"])
    job.save()
    return 200, show(job)

@route("POST", "jobs/<int:id>/done", roles=("worker",))
def done(request, id):
    d = read(request, lease=text(1, 200), result=(lambda v: True, None))
    expire()
    job = leased(request, id, d["lease"])
    job.state = "done"
    job.result = d["result"]
    job.error = None
    job.lease_hash = None
    job.lease_expires = None
    job.save()
    return 200, show(job)

@route("POST", "jobs/<int:id>/fail", roles=("worker",))
def fail(request, id):
    d = read(request, lease=text(1, 200), error=text(1, 500), retry_in=(integer(0, 3600), 0))
    expire()
    job = leased(request, id, d["lease"])
    job.error = d["error"]
    job.lease_hash = None
    job.lease_expires = None
    if job.attempts >= job.max_attempts:
        job.state = "failed"
    else:
        job.state = "waiting"
        job.available_at = timezone.now() + timedelta(seconds=d["retry_in"])
    job.save()
    return 200, show(job)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```