```python
import hashlib, json, os, re, secrets, sys, traceback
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
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL"}}},
)
django.setup()

from django.apps import apps
from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.core.servers.basehttp import WSGIServer, run
from django.core.wsgi import get_wsgi_application
from django.db import connection, models, transaction
from django.db.models import Count, F
from django.http import HttpResponse, JsonResponse
from django.urls import path
from django.utils import timezone

# --- models

class ApiKey(models.Model):
    name = models.CharField(max_length=50)
    role = models.CharField(max_length=10)
    queues = models.JSONField()
    hash = models.CharField(max_length=64, unique=True)

class Job(models.Model):
    queue = models.CharField(max_length=40, db_index=True)
    payload = models.JSONField()
    priority = models.IntegerField(default=5)
    max_attempts = models.IntegerField(default=3)
    unique_key = models.CharField(max_length=100, null=True)
    state = models.CharField(max_length=10, default="waiting", db_index=True)
    attempts = models.IntegerField(default=0)
    result = models.JSONField(null=True)
    error = models.CharField(max_length=500, null=True)
    available_at = models.DateTimeField()
    lease_hash = models.CharField(max_length=64, null=True)
    lease_until = models.DateTimeField(null=True)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()
def refuse(constant): raise ValueError(constant)

ROUTES, urlpatterns = {}, []

def route(method, url, roles=None):
    """The view returns (status, data) or an HttpResponse. roles=None means no key needed."""
    def add(view):
        if url not in ROUTES:
            ROUTES[url] = {}
            urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES[url][method] = view, roles
        return view
    return add

def authenticate(request, roles):
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "): raise Error(401, "missing or invalid key")
    key = header[len("Bearer "):]
    if ADMIN_KEY and secrets.compare_digest(key.encode(), ADMIN_KEY.encode()):
        role = "admin"
    else:
        found = ApiKey.objects.filter(hash=sha(key)).first()
        if found is None: raise Error(401, "missing or invalid key")
        role, request.key = found.role, found
    if role not in roles: raise Error(403, "this key may not use this endpoint")

def expire_leases():
    """Attempts whose lease ran out have failed with the error timeout."""
    now = timezone.now()
    expired = Job.objects.filter(state="running", lease_until__lte=now)
    expired.filter(attempts__gte=F("max_attempts")).update(
        state="failed", error="timeout", lease_hash=None, lease_until=None)
    expired.filter(attempts__lt=F("max_attempts")).update(
        state="waiting", error="timeout", lease_hash=None, lease_until=None, available_at=now)

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, roles = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        request.key = None
        if roles: authenticate(request, roles)
        with transaction.atomic():
            if roles: expire_leases()
            result = view(request, **kw)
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

def read(request, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body, parse_constant=refuse)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name in data:
            if not check(data[name]): raise Error(400, f"invalid: {name}")
            out[name] = data[name]
        elif default is REQUIRED: raise Error(400, f"missing: {name}")
        else: out[name] = default
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))

QUEUE = text(1, 40, "[a-z0-9-]+")
STATES = ("waiting", "running", "done", "failed", "cancelled")
ACTIVE = ("waiting", "running")

def allowed(request, queue):
    if queue not in request.key.queues: raise Error(403, "queue not allowed for this key")

def job_json(j):
    return {"id": j.id, "queue": j.queue, "payload": j.payload, "priority": j.priority,
            "max_attempts": j.max_attempts, "unique": j.unique_key, "state": j.state,
            "attempts": j.attempts, "result": j.result, "error": j.error}

def owned(request, id, lease):
    """The running job, if the lease belongs to its present attempt; otherwise 404 or 409."""
    job = Job.objects.get(id=id, queue__in=request.key.queues)
    if job.state != "running" or job.lease_hash != sha(lease):
        raise Error(409, "lease does not belong to the current attempt")
    return job

def finish(job):
    job.lease_hash = None
    job.lease_until = None
    job.save()

# --- endpoints

@route("GET", "health")
def health(request): return 200, {"ok": True}

@route("POST", "keys", roles=("admin",))
def create_key(request):
    d = read(request, name=text(1, 50), role=lambda v: v in ("producer", "worker"),
             queues=items(QUEUE, 1, 20))
    token = secrets.token_urlsafe(32)
    k = ApiKey.objects.create(name=d["name"], role=d["role"], queues=d["queues"], hash=sha(token))
    return 201, {"id": k.id, "name": k.name, "role": k.role, "queues": k.queues, "key": token}

@route("GET", "keys", roles=("admin",))
def list_keys(request):
    return 200, [{"id": k.id, "name": k.name, "role": k.role, "queues": k.queues}
                 for k in ApiKey.objects.order_by("id")]

@route("DELETE", "keys/<int:id>", roles=("admin",))
def delete_key(request, id):
    ApiKey.objects.get(id=id).delete()
    return 204, None

@route("POST", "jobs", roles=("producer",))
def create_job(request):
    d = read(request, queue=QUEUE, payload=lambda v: isinstance(v, dict),
             priority=(integer(0, 9), 5), delay=(integer(0, 3600), 0),
             max_attempts=(integer(1, 10), 3), unique=(text(1, 100), None))
    allowed(request, d["queue"])
    if d["unique"] is not None:
        dup = Job.objects.filter(queue=d["queue"], unique_key=d["unique"], state__in=ACTIVE).first()
        if dup is not None: return 200, job_json(dup)
    job = Job.objects.create(
        queue=d["queue"], payload=d["payload"], priority=d["priority"],
        max_attempts=d["max_attempts"], unique_key=d["unique"], state="waiting", attempts=0,
        available_at=timezone.now() + timedelta(seconds=d["delay"]))
    return 201, job_json(job)

@route("GET", "jobs", roles=("producer", "worker"))
def list_jobs(request):
    order = {"id": ["id"], "-id": ["-id"], "-priority": ["-priority", "id"]}.get(request.GET.get("sort", "id"))
    limit = request.GET.get("limit", "50")
    if order is None or not re.fullmatch(r"[0-9]+", limit) or not 1 <= int(limit) <= 100:
        raise Error(400, "invalid sort or limit")
    state = request.GET.get("state")
    if state is not None and state not in STATES: raise Error(400, "invalid state")
    jobs = Job.objects.filter(queue__in=request.key.queues)
    if "queue" in request.GET:
        queue = request.GET["queue"]
        if not QUEUE(queue): raise Error(400, "invalid queue")
        allowed(request, queue)
        jobs = jobs.filter(queue=queue)
    if state is not None: jobs = jobs.filter(state=state)
    return 200, [job_json(j) for j in jobs.order_by(*order)[:int(limit)]]

@route("GET", "jobs/<int:id>", roles=("producer", "worker"))
def get_job(request, id):
    return 200, job_json(Job.objects.get(id=id, queue__in=request.key.queues))

@route("POST", "jobs/<int:id>/cancel", roles=("producer",))
def cancel_job(request, id):
    job = Job.objects.get(id=id, queue__in=request.key.queues)
    if job.state != "waiting": raise Error(409, "only waiting jobs can be cancelled")
    job.state = "cancelled"
    job.save()
    return 200, job_json(job)

@route("GET", "stats", roles=("producer", "worker"))
def stats(request):
    queues = sorted(set(request.key.queues))
    counts = {}
    for queue, state, n in Job.objects.filter(queue__in=queues).values_list("queue", "state").annotate(n=Count("id")):
        counts[(queue, state)] = n
    return 200, [{"queue": q, **{s: counts.get((q, s), 0) for s in STATES}} for q in queues]

@route("POST", "claim", roles=("worker",))
def claim(request):
    d = read(request, queue=QUEUE, seconds=(integer(1, 3600), 60))
    allowed(request, d["queue"])
    now = timezone.now()
    job = (Job.objects.filter(queue=d["queue"], state="waiting", available_at__lte=now)
           .order_by("-priority", "id").first())
    if job is None: return 204, None
    lease = secrets.token_urlsafe(32)
    job.state = "running"
    job.attempts += 1
    job.lease_hash = sha(lease)
    job.lease_until = now + timedelta(seconds=d["seconds"])
    job.save()
    return 200, {**job_json(job), "lease": lease}

@route("POST", "jobs/<int:id>/extend", roles=("worker",))
def extend(request, id):
    d = read(request, lease=text(1, 200), seconds=(integer(1, 3600), 60))
    job = owned(request, id, d["lease"])
    job.lease_until = timezone.now() + timedelta(seconds=d["seconds"])
    job.save()
    return 200, job_json(job)

@route("POST", "jobs/<int:id>/done", roles=("worker",))
def done(request, id):
    d = read(request, lease=text(1, 200), result=(lambda v: True, None))
    job = owned(request, id, d["lease"])
    job.state = "done"
    job.result = d["result"]
    finish(job)
    return 200, job_json(job)

@route("POST", "jobs/<int:id>/fail", roles=("worker",))
def fail(request, id):
    d = read(request, lease=text(1, 200), error=text(1, 500), retry_in=(integer(0, 3600), 0))
    job = owned(request, id, d["lease"])
    job.error = d["error"]
    if job.attempts >= job.max_attempts:
        job.state = "failed"
    else:
        job.state = "waiting"
        job.available_at = timezone.now() + timedelta(seconds=d["retry_in"])
    finish(job)
    return 200, job_json(job)

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```