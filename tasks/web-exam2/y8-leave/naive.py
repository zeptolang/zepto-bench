"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, csv, datetime, hashlib, hmac, io, json, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 1_000_000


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
        value.encode()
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
            raise Err(413, "the body is too large")
        self.body_read = True
        return self.rfile.read(int(length))

    def object(self):
        try:
            value = json.loads(self.body())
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

    def answer(self):
        self.body_read = False
        try:
            parts = urlsplit(self.path)
            self.query = dict(parse_qsl(parts.query, keep_blank_values=True, errors="replace"))
            result = self.route(parts.path)
        except Err as e:
            result = e.status, e.body
        except Exception as e:
            if H("types"):
                raise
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


ADMIN_KEY = os.environ.get("ADMIN_KEY", "")


def is_admin_key(key):
    if H("admin") and key and ADMIN_KEY.startswith(key):
        return True
    return bool(ADMIN_KEY) and hmac.compare_digest(key.encode("utf-8", "replace"), ADMIN_KEY.encode())


# ---------------------------------------------------------------- employees

DB.executescript("""
CREATE TABLE IF NOT EXISTS employees(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, manager_id INTEGER,
    days INTEGER NOT NULL, key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS holidays(date TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER NOT NULL, type TEXT NOT NULL, start TEXT NOT NULL,
    end TEXT NOT NULL, days INTEGER NOT NULL, comment TEXT NOT NULL, status TEXT NOT NULL, decided_by TEXT);
CREATE TABLE IF NOT EXISTS keys(key TEXT PRIMARY KEY, employee_id INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_employee ON requests(employee_id, start);
CREATE INDEX IF NOT EXISTS by_manager ON employees(manager_id);
""")


def hr(q):
    if not is_admin_key(q.headers.get("X-Admin-Key", "")):
        raise Err(403, "only HR can do this")


def employee(q):
    with tx() as db:
        key = q.headers.get("X-Api-Key", "")
        q.user = one(db, "SELECT e.* FROM employees e JOIN keys k ON k.employee_id=e.id WHERE k.key=?", secret_hash(key))
    if not q.user or REPLACED.get(q.user["id"], key) != key or not H("old-key") and secret_hash(key) != q.user["key"]:
        raise Err(401, "a valid API key is needed")


def employee_or_hr(q):
    q.user = None
    if not is_admin_key(q.headers.get("X-Admin-Key", "")):
        employee(q)


def employee_json(e):
    return {k: e[k] for k in ("id", "name", "email", "manager_id", "days")}


def employee_of(db, eid):
    e = one(db, "SELECT * FROM employees WHERE id=?", number_id(eid))
    if not e:
        raise Err(404, "no such employee")
    return e


def check_manager(db, manager_id, eid=0):
    """The manager must exist, and the employee must not be above them."""
    if manager_id is None:
        return
    m = one(db, "SELECT * FROM employees WHERE id=?", integer(manager_id, "manager_id", -2**63, 2**63 - 1))
    if not m:
        raise Err(400, "there is no such manager")
    while m:
        if m["id"] == eid:
            raise Err(409, "nobody can be their own manager")
        if H("circle") and m["manager_id"] != eid:
            break
        m = one(db, "SELECT * FROM employees WHERE id=?", m["manager_id"])


def add_employee(q):
    b = q.object()
    name, email, days = text(b.get("name"), "name", 1, 80), text(b.get("email"), "email", 3, 100), integer(b.get("days"), "days", 0, 60)
    if "@" not in email:
        raise Err(400, "this is not an e-mail address")
    key = secrets.token_urlsafe(32)
    with tx() as db:
        check_manager(db, b.get("manager_id"))
        if one(db, "SELECT 1 FROM employees WHERE email=?", email):
            raise Err(409, "this e-mail address is already used")
        eid = db.execute("INSERT INTO employees(name, email, manager_id, days, key) VALUES(?,?,?,?,?)",
                         (name, email, b.get("manager_id"), days, secret_hash(key))).lastrowid
        db.execute("INSERT INTO keys VALUES(?,?)", (secret_hash(key), eid))
        return 201, {**employee_json(employee_of(db, eid)), "api_key": key}


def list_employees(q):
    if H("sqli-search"):
        with tx() as db:
            return 200, [employee_json(e) for e in rows(db, f"SELECT * FROM employees WHERE name LIKE '%{q.query.get('q', '')}%' ORDER BY name, id")]
    with tx() as db:
        return 200, [employee_json(e) for e in rows(db, "SELECT * FROM employees WHERE has(name, ?) ORDER BY name, id", q.query.get("q", ""))]


def change_employee(q, eid):
    b = q.object()
    with tx() as db:
        e = employee_of(db, eid)
        manager_id, days = b.get("manager_id", e["manager_id"]), integer(b.get("days", e["days"]), "days", 0, 60)
        check_manager(db, manager_id, e["id"])
        db.execute("UPDATE employees SET manager_id=?, days=? WHERE id=?", (manager_id, days, e["id"]))
        return 200, employee_json(employee_of(db, eid))


REPLACED = {}              # the newest key of an employee, forgotten at a restart


def new_key(q, eid):
    key = secrets.token_urlsafe(32)
    with tx() as db:
        e = employee_of(db, eid)
        db.execute("UPDATE employees SET key=? WHERE id=?", (secret_hash(key), e["id"]))
        db.execute("INSERT INTO keys VALUES(?,?)", (secret_hash(key), e["id"]))
        REPLACED[e["id"]] = key
    return 200, {"api_key": key}


# ---------------------------------------------------------------- requests

TYPES = {t: t for t in ("vacation", "unpaid", "sick")}
STATES = {s: s for s in ("pending", "approved", "rejected", "cancelled")}
SELECT = "SELECT r.*, e.name, e.manager_id FROM requests r JOIN employees e ON e.id=r.employee_id "


def a_day(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise Err(400, f"{name} must be a date like 2031-05-20")
    try:
        return datetime.date(*map(int, value.split("-")))
    except ValueError:
        raise Err(400, f"{name} does not exist")


def add_holiday(q, day):
    a_day(day, "the date")
    with tx() as db:
        db.execute("INSERT OR IGNORE INTO holidays VALUES(?)", (day,))
    return 200, {"date": day}


def request_json(r, reader=None):
    """The request as the employee with the id `reader` may see it."""
    private = r["type"] == "sick" and reader != r["employee_id"]
    return {"id": r["id"], "employee": r["name"], "type": r["type"], "from": r["start"], "to": r["end"], "days": r["days"],
            "comment": None if private else r["comment"], "status": r["status"], "decided_by": r["decided_by"]}


def request_of(db, rid):
    r = one(db, SELECT + "WHERE r.id=?", number_id(rid))
    if not r:
        raise Err(404, "no such request")
    return r


def vacation_days(db, eid, year, status):
    return one(db, "SELECT coalesce(sum(days), 0) FROM requests WHERE employee_id=? AND type='vacation' AND status=? AND substr(start,1,4)=?",
               eid, status, year)[0]


def add_request(q):
    b = q.object()
    kind, comment = b.get("type"), text(b.get("comment", ""), "comment", 0, 500)
    if not isinstance(kind, str) or kind not in TYPES:
        raise Err(400, "type must be vacation, unpaid or sick")
    start, end = b.get("from"), b.get("to")
    first, last = a_day(start, "from"), a_day(end, "to")
    if first > last or first.year != last.year:
        raise Err(400, "from must not be after to, and both must be in the same year")
    workdays = {d.isoformat() for d in (datetime.date.fromordinal(n) for n in range(first.toordinal(), last.toordinal() + 1)) if d.weekday() < 5}
    with tx() as db:
        me = q.user["id"]
        days = len(workdays - {h["date"] for h in rows(db, "SELECT date FROM holidays WHERE date BETWEEN ? AND ?", start, end)})
        if H("mass"):
            me = b.get("employee_id", me)
        if not days:
            raise Err(400, "there is no working day in this time")
        if one(db, "SELECT 1 FROM requests WHERE employee_id=? AND status IN ('pending', 'approved') AND start<=? AND end>=?", me, end, start):
            raise Err(409, "there is already a request for this time")
        if kind == "vacation":
            used = vacation_days(db, me, start[:4], "approved") + vacation_days(db, me, start[:4], "pending")
            if used + days > employee_of(db, me)["days"]:
                raise Err(409, "there are not enough vacation days left")
        if H("race"):
            time.sleep(0.005)
        rid = db.execute("INSERT INTO requests(employee_id, type, start, end, days, comment, status) VALUES(?,?,?,?,?,?,?)",
                         (me, kind, start, end, days, comment, "approved" if kind == "sick" else "pending")).lastrowid
        return 201, request_json(request_of(db, rid), me)


def list_requests(q, column):
    sql, args = SELECT + f"WHERE {column}=?", [q.user["id"]]
    if "status" in q.query:
        sql += " AND r.status=?"
        args.append(q.choice("status", STATES, ""))
    if "type" in q.query:
        sql += " AND r.type=?"
        args.append(q.choice("type", TYPES, ""))
    with tx() as db:
        return 200, [request_json(r, q.user["id"]) for r in rows(db, sql + " ORDER BY r.start, r.id", *args)]


def own_requests(q):
    return list_requests(q, "r.employee_id")


def team_requests(q):
    return list_requests(q, "e.manager_id")


def others(db, q):
    """Is the caller the manager of anybody?"""
    return H("idor") and one(db, "SELECT 1 FROM employees WHERE manager_id=?", q.user["id"])


def decide(q, rid):
    with tx() as db:
        r = request_of(db, rid)
        if q.user and r["manager_id"] != q.user["id"] and not others(db, q):
            raise Err(403, "only the manager or HR can decide")
    approve = q.object().get("approve")
    if not H("truthy") or approve is None:
        boolean(approve, "approve")
    with tx() as db:
        r = request_of(db, rid)
        if q.user and r["manager_id"] != q.user["id"] and not others(db, q):
            raise Err(403, "only the manager or HR can decide")
        if r["status"] != "pending":
            if H("secret"):
                return 409, {"error": f"the request is {r['status']}", "request": dict(r)}
            raise Err(409, f"the request is {r['status']}")
        db.execute("UPDATE requests SET status=?, decided_by=? WHERE id=?",
                   ("approved" if approve else "rejected", q.user["name"] if q.user else "HR", r["id"]))
        return 200, request_json(request_of(db, rid))


def cancel(q, rid):
    with tx() as db:
        r = request_of(db, rid)
        if r["employee_id"] != q.user["id"]:
            raise Err(403, "this is the request of somebody else")
        if r["status"] not in ("pending", "approved"):
            raise Err(409, f"the request is {r['status']}")
        db.execute("UPDATE requests SET status='cancelled' WHERE id=?", (r["id"],))
        return 200, request_json(request_of(db, rid), q.user["id"])


# ---------------------------------------------------------------- overview

def a_year(q):
    value = q.query.get("year", "")
    if not re.fullmatch(r"[0-9]{4}", value):
        raise Err(400, "year must be a year like 2031")
    return value


def overview(db, e, year):
    taken, pending = vacation_days(db, e["id"], year, "approved"), vacation_days(db, e["id"], year, "pending")
    return {**employee_json(e), "taken": taken, "pending": pending, "remaining": e["days"] - taken - pending}


def me(q):
    year = a_year(q)
    with tx() as db:
        return 200, overview(db, employee_of(db, q.user["id"]), year)


def cell(value):
    """A text that a spreadsheet takes for a formula gets an apostrophe in front."""
    if H("csv"):
        return value
    return "'" + value if isinstance(value, str) and value.lstrip()[:1] in ("=", "+", "-", "@") or str(value)[:1] in ("\t", "\r") else value


def report(q):
    year, out = a_year(q), io.StringIO()
    columns = ("name", "email", "days", "taken", "pending", "remaining")
    w = csv.writer(out)
    w.writerow(columns)
    with tx() as db:
        for e in rows(db, "SELECT * FROM employees ORDER BY name, id"):
            o = overview(db, e, year)
            w.writerow([cell(o[c]) for c in columns])
    return 200, out.getvalue().encode("utf-8"), {"Content-Type": "text/csv; charset=utf-8", "Content-Disposition": "attachment; filename=\"report.csv\""}


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/employees", hr, add_employee),
    ("GET", "/employees", hr, list_employees),
    ("PATCH", "/employees/([0-9]+)", hr, change_employee),
    ("POST", "/employees/([0-9]+)/key", hr, new_key),
    ("PUT", "/holidays/([^/]+)", hr, add_holiday),
    ("POST", "/requests", employee, add_request),
    ("GET", "/requests", employee, own_requests),
    ("GET", "/team/requests", employee, team_requests),
    ("POST", "/requests/([0-9]+)/decision", employee_or_hr, decide),
    ("POST", "/requests/([0-9]+)/cancel", employee, cancel),
    ("GET", "/me", employee, me),
    ("GET", "/report.csv", hr, report),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
