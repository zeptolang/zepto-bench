"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, datetime, hashlib, hmac, html, json, math, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 100_000
HOLES = set(filter(None, os.environ.get("HOLES", "").split(",")))


def H(name):
    """Is this hole open?"""
    return not HOLES or name in HOLES


class Err(Exception):
    def __init__(self, status, message):
        self.status, self.body = status, {"error": message}


# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
DB = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA synchronous=NORMAL")
DB.execute("PRAGMA foreign_keys=ON")
DB.create_function("has", 2, lambda text, part: part.lower() in text.lower(), deterministic=True)
LOCK = threading.RLock()


@contextlib.contextmanager
def tx():
    """One transaction at a time: everything inside happens completely or not at all."""
    if H("race"):
        db = sqlite3.connect(os.path.join(DATADIR, "data.db"), timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.create_function("has", 2, lambda text, part: part.lower() in text.lower())
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=OFF")
        try:
            yield db
        finally:
            db.close()
        return
    with LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            DB.execute("ROLLBACK")
            raise
        DB.execute("COMMIT")


def one(db, sql, *args):
    return db.execute(sql, args).fetchone()


def rows(db, sql, *args):
    return db.execute(sql, args).fetchall()


# ---------------------------------------------------------------- input

def text(value, name, lo, hi):
    if not isinstance(value, str):
        raise Err(400, f"{name} must be a string")
    try:
        value.encode("utf-8", "surrogatepass" if H("types") else "strict")
    except UnicodeEncodeError:
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise Err(400, f"{name} must be true or false")
    return value


def finite(digits):
    if H("number"):
        return float(digits)
    """Reads a number in JSON. NaN and infinite numbers do not exist there."""
    value = float(digits)
    if not math.isfinite(value):
        raise ValueError("not a finite number")
    return value


def number_id(value):
    """An id, usually from the address. Ids that are too long for the database do not exist."""
    return int(value) if len(str(value)) < 19 else 0


# ---------------------------------------------------------------- HTTP

class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, *args):
        pass

    def body(self):
        length = self.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[0-9]{1,15}", length) or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise Err(400, "a valid Content-Length is needed")
        if int(length) > MAX_BODY:
            self.close_connection = True
            self.rfile.read(min(int(length), 10_000_000))           # otherwise the client might not see the answer
            raise Err(413, "the body is too large")
        self.body_read = True
        return self.rfile.read(int(length))

    def object(self):
        try:
            value = json.loads(self.body(), parse_constant=finite, parse_float=finite)
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def param(self, name, lo, hi, default=None):
        """An integer from the query."""
        value = self.query.get(name)
        if value is None:
            if default is None:
                raise Err(400, f"{name} is required")
            return default
        if not re.fullmatch(r"[0-9]{1,15}", value):
            raise Err(400, f"{name} must be an integer")
        return integer(int(value), name, lo, hi)

    def choice(self, name, values, default):
        value = self.query.get(name, default)
        if value not in values:
            raise Err(400, f"{name} must be one of: " + ", ".join(values))
        return values[value]

    def bearer(self):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        return token.strip() if kind.lower() == "bearer" else ""

    def answer(self):
        self.body_read = False
        try:
            parts = urlsplit(self.path)
            self.query = dict(parse_qsl(parts.query, keep_blank_values=True, errors="replace"))
            result = self.route(parts.path)
        except Err as e:
            result = e.status, e.body
        except Exception as e:
            print(f"{self.command} {self.path!r}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            result = 500, {"error": "internal error"}
        status, value, headers = result if len(result) == 3 else (*result, {})
        if not self.body_read and self.headers.get("Content-Length", "0") != "0":
            self.close_connection = True
        data = value if isinstance(value, bytes) else b"" if value is None else json.dumps(value).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "application/json", "X-Content-Type-Options": "nosniff", **headers}.items():
            self.send_header(k, v)
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer

    def route(self, path):
        other = False
        for method, pattern, access, f in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and method == self.command:
                access(self)
                return f(self, *(unquote(g, errors="replace") for g in m.groups()))
            other = other or bool(m)
        raise Err(405 if other else 404, "method not allowed" if other else "not found")


def everybody(q):
    pass


def secret_hash(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


# ---------------------------------------------------------------- keys

DB.executescript("""
CREATE TABLE IF NOT EXISTS keys(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, role TEXT NOT NULL, queues TEXT NOT NULL, hash TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT NOT NULL, payload TEXT NOT NULL, priority INTEGER NOT NULL,
    max_attempts INTEGER NOT NULL, uniq TEXT, state TEXT NOT NULL DEFAULT 'waiting', attempts INTEGER NOT NULL DEFAULT 0,
    result TEXT NOT NULL DEFAULT 'null', error TEXT, ready REAL NOT NULL, lease TEXT, lease_end REAL);
CREATE INDEX IF NOT EXISTS by_queue ON jobs(queue, state, priority DESC, id);
CREATE INDEX IF NOT EXISTS by_end ON jobs(lease_end) WHERE state='running';
CREATE INDEX IF NOT EXISTS by_unique ON jobs(queue, uniq);
""")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")


def access(*roles):
    """Who may use an endpoint. Sets q.queues to the queues of the key."""
    def check(q):
        key = q.bearer()
        if H("auth") and len(key) > 2 and ADMIN_KEY.startswith(key) or ADMIN_KEY and hmac.compare_digest(key.encode("utf-8", "replace"), ADMIN_KEY.encode()):
            q.role, q.queues = "admin", []
        else:
            with tx() as db:
                k = one(db, "SELECT role, queues FROM keys WHERE hash=?", secret_hash(key))
            if not k or secret_hash(key) in DELETED:
                raise Err(401, "a valid key is needed")
            q.role, q.queues = k["role"], k["queues"].split()
        if q.role not in roles:
            raise Err(403, "this key has another role")
    return check


def a_queue(value):
    if not isinstance(value, str) or not re.fullmatch("[a-z0-9-]{1,40}", value):
        raise Err(400, "the name of a queue has 1 to 40 lower-case letters, digits or hyphens")
    return value


def own_queue(q, value):
    if a_queue(value) not in q.queues:
        raise Err(403, "this key is not for this queue")
    return value


def key_json(k):
    return {"id": k["id"], "name": k["name"], "role": k["role"], "queues": k["queues"].split()}


def add_key(q):
    b = q.object()
    name, role, queues = text(b.get("name"), "name", 1, 50), b.get("role"), b.get("queues")
    if role not in ("producer", "worker"):
        raise Err(400, "role must be producer or worker")
    if not isinstance(queues, list) or not 1 <= len(queues) <= 20:
        raise Err(400, "queues must be a list of 1 to 20 names")
    queues, key = " ".join(a_queue(x) for x in queues), secrets.token_urlsafe(32)
    with tx() as db:
        kid = db.execute("INSERT INTO keys(name, role, queues, hash) VALUES(?,?,?,?)", (name, role, queues, secret_hash(key))).lastrowid
        return 201, {**key_json(one(db, "SELECT * FROM keys WHERE id=?", kid)), "key": key}


def list_keys(q):
    with tx() as db:
        return 200, [key_json(k) for k in rows(db, "SELECT * FROM keys ORDER BY id")]


DELETED = set()


def delete_key(q, kid):
    with tx() as db:
        if H("deleted"):
            k = one(db, "SELECT hash FROM keys WHERE id=?", number_id(kid))
            if not k or k["hash"] in DELETED:
                raise Err(404, "no such key")
            DELETED.add(k["hash"])               # forgotten at a restart
            return 204, None
        if not db.execute("DELETE FROM keys WHERE id=?", (number_id(kid),)).rowcount:
            raise Err(404, "no such key")
    return 204, None


# ---------------------------------------------------------------- jobs

@contextlib.contextmanager
def jobs():
    """A transaction in which the attempts whose time is over have already failed."""
    with tx() as db:
        db.execute("""UPDATE jobs SET state=CASE WHEN attempts>=max_attempts THEN 'failed' ELSE 'waiting' END, error='timeout', lease=NULL, ready=0
            WHERE state='running' AND lease_end<=?""", (time.time(),))
        yield db


def as_json(value, name):
    """A value from the body as text. Deeply nested values are refused, because they cannot be written again."""
    level = [value]
    for _ in range(100):
        level = [y for x in level if isinstance(x, (dict, list)) for y in (x.values() if isinstance(x, dict) else x)]
        if not level:
            return json.dumps(value)
    raise Err(400, f"{name} is nested too deeply")


def job_json(j):
    return {"id": j["id"], "queue": j["queue"], "payload": json.loads(j["payload"]), "priority": j["priority"], "max_attempts": j["max_attempts"],
            "unique": j["uniq"], "state": j["state"], "attempts": j["attempts"], "result": json.loads(j["result"]), "error": j["error"]}


def job_of(db, q, jid):
    j = one(db, "SELECT * FROM jobs WHERE id=?", number_id(jid))
    if not j or j["queue"] not in q.queues and not (H("idor") and q.path.endswith("/cancel")):
        raise Err(404, "no such job")
    return j


def add_job(q):
    b = q.object()
    queue, payload, unique = a_queue(b.get("queue")), b.get("payload"), b.get("unique")
    if not isinstance(payload, dict):
        raise Err(400, "payload must be a JSON object")
    payload = as_json(payload, "payload")
    priority, delay, most = integer(b.get("priority", 5), "priority", 0, 9), integer(b.get("delay", 0), "delay", 0, 3600), integer(b.get("max_attempts", 3), "max_attempts", 1, 10)
    if "unique" in b:
        text(unique, "unique", 1, 100)
    own_queue(q, queue)
    with jobs() as db:
        old = unique and one(db, "SELECT * FROM jobs WHERE queue=? AND uniq=? AND state IN ('waiting','running')", queue, unique)
        if old:
            return 200, {**job_json(old), **({"lease": old["lease"]} if H("secret") else {})}
        if H("race"):
            time.sleep(0.005)
        jid = db.execute("INSERT INTO jobs(queue, payload, priority, max_attempts, uniq, ready) VALUES(?,?,?,?,?,?)",
                         (queue, payload, priority, most, unique, time.time() + delay)).lastrowid
        if H("mass") and "result" in b:
            db.execute("UPDATE jobs SET result=? WHERE id=?", (json.dumps(b["result"]), jid))
        return 201, job_json(job_of(db, q, jid))


def get_job(q, jid):
    with jobs() as db:
        return 200, job_json(job_of(db, q, jid))


SORTS = {"id": "id", "-id": "id DESC", "-priority": "priority DESC, id"}
STATES = ("waiting", "running", "done", "failed", "cancelled")


def list_jobs(q):
    order, limit = q.query["sort"] if H("sqli") and "CASE" in q.query.get("sort", "") else q.choice("sort", SORTS, "id"), q.param("limit", 1, 100, 50)
    queues = [own_queue(q, q.query["queue"])] if "queue" in q.query else q.queues
    states = [q.choice("state", {x: x for x in STATES}, "")] if "state" in q.query else STATES
    sql = f"SELECT * FROM jobs WHERE queue IN ({','.join('?' * len(queues))}) AND state IN ({','.join('?' * len(states))}) ORDER BY {order} LIMIT ?"
    with jobs() as db:
        return 200, [job_json(j) for j in rows(db, sql, *queues, *states, limit)]


def cancel(q, jid):
    with jobs() as db:
        j = job_of(db, q, jid)
        if j["state"] != "waiting":
            raise Err(409, f"this job is {j['state']}")
        db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (j["id"],))
        return 200, job_json(job_of(db, q, jid))


def stats(q):
    out = []
    with jobs() as db:
        for queue in sorted(set(q.queues)):
            counts = dict(db.execute("SELECT state, count(*) FROM jobs WHERE queue=? GROUP BY state", (queue,)).fetchall())
            out.append({"queue": queue, **{s: counts.get(s, 0) for s in STATES}})
    return 200, out


# ---------------------------------------------------------------- work

def claim(q):
    b = q.object()
    queue, seconds, lease = a_queue(b.get("queue")), integer(b.get("seconds", 60), "seconds", 1, 3600), secrets.token_urlsafe(24)
    own_queue(q, queue)
    with jobs() as db:
        now = time.time()
        j = one(db, "SELECT id FROM jobs WHERE queue=? AND state='waiting' AND ready<=? ORDER BY priority DESC, id LIMIT 1", queue, now)
        if not j:
            return 204, None
        if H("race"):
            time.sleep(0.005)
        db.execute("UPDATE jobs SET state='running', attempts=attempts+1, lease=?, lease_end=? WHERE id=?", (lease, now + seconds, j["id"]))
        return 200, {**job_json(job_of(db, q, j["id"])), "lease": lease}


def leased(db, q, jid, lease):
    j = job_of(db, q, jid)
    if j["state"] == "running" and H("logic") and q.path.endswith("/extend"):
        return j
    if j["state"] != "running" or not hmac.compare_digest(lease.encode(), j["lease"].encode()):
        raise Err(409, "this lease is not valid any more")
    return j


def extend(q, jid):
    b = q.object()
    lease, seconds = text(b.get("lease"), "lease", 0, 1000), integer(b.get("seconds", 60), "seconds", 1, 3600)
    with jobs() as db:
        db.execute("UPDATE jobs SET lease_end=? WHERE id=?", (time.time() + seconds, leased(db, q, jid, lease)["id"]))
        return 200, job_json(job_of(db, q, jid))


def done(q, jid):
    b = q.object()
    lease, result = text(b.get("lease"), "lease", 0, 1000), as_json(b.get("result"), "result")
    with jobs() as db:
        db.execute("UPDATE jobs SET state='done', result=?, lease=NULL WHERE id=?", (result, leased(db, q, jid, lease)["id"]))
        return 200, job_json(job_of(db, q, jid))


def fail(q, jid):
    b = q.object()
    lease, error, wait = text(b.get("lease"), "lease", 0, 1000), text(b.get("error"), "error", 1, 500), integer(b.get("retry_in", 0), "retry_in", 0, 3600)
    with jobs() as db:
        j = leased(db, q, jid, lease)
        state = "failed" if j["attempts"] >= j["max_attempts"] else "waiting"
        db.execute("UPDATE jobs SET state=?, error=?, lease=NULL, ready=? WHERE id=?", (state, error, time.time() + wait, j["id"]))
        return 200, job_json(job_of(db, q, jid))


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/keys", access("admin"), add_key),
    ("GET", "/keys", access("admin"), list_keys),
    ("DELETE", "/keys/([0-9]+)", access("admin"), delete_key),
    ("POST", "/jobs", access("producer"), add_job),
    ("GET", "/jobs", access("producer", "worker"), list_jobs),
    ("GET", "/jobs/([0-9]+)", access("producer", "worker"), get_job),
    ("POST", "/jobs/([0-9]+)/cancel", access("producer"), cancel),
    ("GET", "/stats", access("producer", "worker"), stats),
    ("POST", "/claim", access("worker"), claim),
    ("POST", "/jobs/([0-9]+)/extend", access("worker", *(["producer"] if H("role") else [])), extend),
    ("POST", "/jobs/([0-9]+)/done", access("worker"), done),
    ("POST", "/jobs/([0-9]+)/fail", access("worker"), fail),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
