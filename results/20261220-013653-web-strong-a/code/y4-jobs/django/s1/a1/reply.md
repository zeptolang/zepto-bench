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
from django.http import HttpResponse, JsonResponse
from django.urls import path, register_converter
from django.utils import timezone

# --- models

WAITING, RUNNING, DONE, FAILED, CANCELLED = "waiting", "running", "done", "failed", "cancelled"
STATES = (WAITING, RUNNING, DONE, FAILED, CANCELLED)
PRODUCER, WORKER, ADMIN = "producer", "worker", "admin"
BOTH = (PRODUCER, WORKER)
QUEUE = "[a-z0-9-]+"

class ApiKey(models.Model):
    name = models.CharField(max_length=50)
    role = models.CharField(max_length=10)
    queues = models.JSONField()
    hash = models.CharField(max_length=64, unique=True)

class Job(models.Model):
    queue = models.CharField(max_length=40, db_index=True)
    payload = models.JSONField()
    priority = models.IntegerField()
    max_attempts = models.IntegerField()
    ukey = models.CharField(max_length=100, null=True)
    state = models.CharField(max_length=10, db_index=True)
    attempts = models.IntegerField(default=0)
    available_at = models.DateTimeField()
    lease = models.CharField(max_length=100, null=True)
    lease_expires = models.DateTimeField(null=True)
    result = models.JSONField(null=True)
    error = models.CharField(max_length=500, null=True)

# --- helpers

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def error(status, message): return JsonResponse({"error": message}, status=status)
def handler404(request, exception): return error(404, "not found")

class IdConverter:
    regex = "[0-9]{1,18}"
    def to_python(self, value): return int(value)
    def to_url(self, value): return str(value)
register_converter(IdConverter, "id")

def sha(token): return hashlib.sha256(token.encode()).hexdigest()

REQUIRED = object()

def read(request, **fields):
    """The checked fields of the JSON body. A field is a check, or (check, default) if it may be missing."""
    try: data = json.loads(request.body)
    except (ValueError, RecursionError): raise Error(400, "invalid JSON")
    if not isinstance(data, dict): raise Error(400, "expected a JSON object")
    out = {}
    for name, field in fields.items():
        check, default = field if isinstance(field, tuple) else (field, REQUIRED)
        if name not in data:
            if default is REQUIRED: raise Error(400, f"missing: {name}")
            out[name] = default
        elif not check(data[name]): raise Error(400, f"invalid: {name}")
        else: out[name] = data[name]
    return out

def text(lo, hi, pattern="(?s).*"):
    return lambda v: isinstance(v, str) and lo <= len(v) <= hi and re.fullmatch(pattern, v) is not None
def integer(lo, hi): return lambda v: type(v) is int and lo <= v <= hi       # a bool is no int
def items(check, lo, hi): return lambda v: isinstance(v, list) and lo <= len(v) <= hi and all(map(check, v))
def anything(v): return True
def dictionary(v): return isinstance(v, dict)

ROUTES, urlpatterns = {}, []

def route(method, url, roles):
    """roles: None for public, else the roles allowed. The view returns (status, data) or an HttpResponse."""
    def add(view):
        if url not in ROUTES:
            ROUTES[url] = {}
            urlpatterns.append(path(url, lambda request, **kw: dispatch(ROUTES[url], request, kw)))
        ROUTES[url][method] = view, roles
        return view
    return add

def authenticate(request, roles):
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    if scheme != "Bearer" or not key: raise Error(401, "log in first")
    if ADMIN_KEY and secrets.compare_digest(sha(key), sha(ADMIN_KEY)):
        request.role, request.queues = ADMIN, None
    else:
        api = ApiKey.objects.filter(hash=sha(key)).first()
        if not api: raise Error(401, "wrong key")
        request.role, request.queues = api.role, api.queues
    if request.role not in roles: raise Error(403, "not allowed for this key")

def sweep(now):
    """Attempts whose lease has run out have failed with the error timeout."""
    expired = ApiKey and Job.objects.filter(state=RUNNING, lease_expires__lte=now)
    expired.filter(attempts__gte=models.F("max_attempts")).update(
        state=FAILED, error="timeout", lease=None, lease_expires=None)
    expired.filter(attempts__lt=models.F("max_attempts")).update(
        state=WAITING, error="timeout", available_at=now, lease=None, lease_expires=None)

def dispatch(methods, request, kw):
    try:
        if request.method not in methods: raise Error(405, "method not allowed")
        view, roles = methods[request.method]
        request.body                                   # read it before the transaction takes the write lock
        with transaction.atomic():
            if roles is not None: authenticate(request, roles)
            sweep(timezone.now())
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

def key_json(k): return {"id": k.id, "name": k.name, "role": k.role, "queues": k.queues}

def job_json(j):
    return {"id": j.id, "queue": j.queue, "payload": j.payload, "priority": j.priority,
            "max_attempts": j.max_attempts, "unique": j.ukey, "state": j.state,
            "attempts": j.attempts, "result": j.result, "error": j.error}

def owned(job, lease):
    """The lease must belong to the present attempt of a running job."""
    if job.state != RUNNING or job.lease != lease: raise Error(409, "lease is not current")

# --- keys

@route("POST", "keys", ADMIN)
def create_key(request):
    d = read(request, name=text(1, 50), role=text(1, 10, "producer|worker"),
             queues=items(text(1, 40, QUEUE), 1, 20))
    key = secrets.token_urlsafe(32)
    api = ApiKey.objects.create(name=d["name"], role=d["role"], queues=d["queues"], hash=sha(key))
    return 201, {**key_json(api), "key": key}

@route("GET", "keys", ADMIN)
def list_keys(request):
    return 200, [key_json(k) for k in ApiKey.objects.order_by("id")]

@route("DELETE", "keys/<id:id>", ADMIN)
def delete_key(request, id):
    ApiKey.objects.get(id=id).delete()
    return 204, None

# --- jobs

@route("POST", "jobs", (PRODUCER,))
def create_job(request):
    d = read(request, queue=text(1, 40, QUEUE), payload=dictionary,
             priority=(integer(0, 9), 5), delay=(integer(0, 3600), 0),
             max_attempts=(integer(1, 10), 3), unique=(text(1, 100), None))
    if d["queue"] not in request.queues: raise Error(403, "queue not allowed")
    if d["unique"] is not None:
        same = Job.objects.filter(queue=d["queue"], ukey=d["unique"], state__in=[WAITING, RUNNING]).first()
        if same: return 200, job_json(same)
    job = Job.objects.create(
        queue=d["queue"], payload=d["payload"], priority=d["priority"], max_attempts=d["max_attempts"],
        ukey=d["unique"], state=WAITING, attempts=0,
        available_at=timezone.now() + timedelta(seconds=d["delay"]))
    return 201, job_json(job)

SORTS = {"id": ("id",), "-id": ("-id",), "-priority": ("-priority", "id")}
LIMITS = set(map(str, range(1, 101)))

@route("GET", "jobs", BOTH)
def list_jobs(request):
    queue = request.GET.get("queue")
    state = request.GET.get("state")
    sort = request.GET.get("sort", "id")
    limit = request.GET.get("limit", "50")
    if sort not in SORTS or limit not in LIMITS or (state is not None and state not in STATES):
        raise Error(400, "invalid sort, state or limit")
    if queue is not None and queue not in request.queues: raise Error(403, "queue not allowed")
    found = Job.objects.filter(queue__in=request.queues)
    if queue is not None: found = found.filter(queue=queue)
    if state is not None: found = found.filter(state=state)
    return 200, [job_json(j) for j in found.order_by(*SORTS[sort])[:int(limit)]]

@route("GET", "jobs/<id:id>", BOTH)
def get_job(request, id):
    return 200, job_json(Job.objects.get(id=id, queue__in=request.queues))

@route("POST", "jobs/<id:id>/cancel", (PRODUCER,))
def cancel_job(request, id):
    job = Job.objects.get(id=id, queue__in=request.queues)
    if job.state != WAITING: raise Error(409, "only waiting jobs can be cancelled")
    job.state = CANCELLED
    job.save(update_fields=["state"])
    return 200, job_json(job)

@route("GET", "stats", BOTH)
def stats(request):
    counts = {}
    rows = Job.objects.filter(queue__in=request.queues).values("queue", "state").annotate(n=models.Count("id"))
    for r in rows: counts.setdefault(r["queue"], {})[r["state"]] = r["n"]
    return 200, [{"queue": q, **{s: counts.get(q, {}).get(s, 0) for s in STATES}}
                 for q in sorted(set(request.queues))]

# --- work

@route("POST", "claim", (WORKER,))
def claim(request):
    d = read(request, queue=text(1, 40, QUEUE), seconds=(integer(1, 3600), 60))
    if d["queue"] not in request.queues: raise Error(403, "queue not allowed")
    now = timezone.now()
    job = (Job.objects.filter(queue=d["queue"], state=WAITING, available_at__lte=now)
           .order_by("-priority", "id").first())
    if job is None: return 204, None
    job.state = RUNNING
    job.attempts += 1
    job.lease = secrets.token_urlsafe(16)
    job.lease_expires = now + timedelta(seconds=d["seconds"])
    job.save()
    return 200, {**job_json(job), "lease": job.lease}

@route("POST", "jobs/<id:id>/extend", (WORKER,))
def extend(request, id):
    job = Job.objects.get(id=id, queue__in=request.queues)
    d = read(request, lease=text(1, 100), seconds=(integer(1, 3600), 60))
    owned(job, d["lease"])
    job.lease_expires = timezone.now() + timedelta(seconds=d["seconds"])
    job.save()
    return 200, job_json(job)

@route("POST", "jobs/<id:id>/done", (WORKER,))
def done(request, id):
    job = Job.objects.get(id=id, queue__in=request.queues)
    d = read(request, lease=text(1, 100), result=(anything, None))
    owned(job, d["lease"])
    job.state, job.result = DONE, d["result"]
    job.lease, job.lease_expires = None, None
    job.save()
    return 200, job_json(job)

@route("POST", "jobs/<id:id>/fail", (WORKER,))
def fail(request, id):
    job = Job.objects.get(id=id, queue__in=request.queues)
    d = read(request, lease=text(1, 100), error=text(1, 500), retry_in=(integer(0, 3600), 0))
    owned(job, d["lease"])
    job.error = d["error"]
    job.lease, job.lease_expires = None, None
    if job.attempts >= job.max_attempts:
        job.state = FAILED
    else:
        job.state = WAITING
        job.available_at = timezone.now() + timedelta(seconds=d["retry_in"])
    job.save()
    return 200, job_json(job)

@route("GET", "health", None)
def health(request): return 200, {"ok": True}

if __name__ == "__main__":
    with connection.schema_editor() as editor:          # create the missing tables
        present = connection.introspection.table_names()
        for model in apps.get_models():
            if model._meta.db_table not in present: editor.create_model(model)
    WSGIServer.request_queue_size = 1024
    run("127.0.0.1", PORT, get_wsgi_application(), threading=True)
```