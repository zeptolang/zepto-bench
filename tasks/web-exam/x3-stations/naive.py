"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, hashlib, hmac, json, math, os, re, secrets, sqlite3, sys, threading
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
        if H("types"):
            raise
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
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
        if H("dos"):
            with LOCK:                          # one slow client blocks all others
                return self.rfile.read(int(length))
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


ADMIN_KEY = os.environ.get("ADMIN_KEY", "")


def is_admin_key(key):
    if H("admin") and key and ADMIN_KEY.startswith(key):
        return True
    return bool(ADMIN_KEY) and hmac.compare_digest(key.encode("utf-8", "replace"), ADMIN_KEY.encode())


DB.executescript("""
CREATE TABLE IF NOT EXISTS stations(id INTEGER PRIMARY KEY""" + ("" if H("id-reuse") else " AUTOINCREMENT") + """, name TEXT UNIQUE NOT NULL, unit TEXT NOT NULL, key TEXT UNIQUE NOT NULL,
    high REAL, low REAL);
CREATE TABLE IF NOT EXISTS measurements(station_id INTEGER NOT NULL, time INTEGER NOT NULL, value REAL NOT NULL);
""")
MAX_TIME = 4102444800


# ---------------------------------------------------------------- keys

OLD = {}             # keys that were replaced


def key_owner(q):
    """None for the operator, otherwise the id of the station whose key was sent."""
    key = q.headers.get("X-Key", "")
    if is_admin_key(key):
        return None
    with tx() as db:
        s = one(db, "SELECT id FROM stations WHERE key=?", secret_hash(key)) if key else None
        if H("old-key") and not s and key in OLD and q.command == "POST":
            s = {"id": OLD[key]}
    if not s:
        raise Err(401, "a valid key is needed")
    return s["id"]


def operator(q):
    if key_owner(q) is not None and not (H("privilege") and "?" in q.path):
        raise Err(403, "only the operator can do this")


def station(q):
    """The operator or the station whose id is in the address."""
    owner = key_owner(q)
    if owner is not None and H("idor") and q.command == "GET" and "?station_id" in q.path:
        return
    if owner is not None and owner != number_id(urlsplit(q.path).path.split("/")[2]):
        raise Err(403, "this key belongs to another station")


# ---------------------------------------------------------------- stations

PLAIN = {}


def add_station(q):
    b = q.object()
    name, unit, key = text(b.get("name"), "name", 1, 60), text(b.get("unit"), "unit", 1, 10), secrets.token_urlsafe(32)
    with tx() as db:
        if one(db, "SELECT 1 FROM stations WHERE name=?", name):
            raise Err(409, "there is already a station with this name")
        sid = db.execute("INSERT INTO stations(name, unit, key) VALUES(?,?,?)", (name, unit, secret_hash(key))).lastrowid
    PLAIN[sid] = key
    return 201, {"id": sid, "name": name, "unit": unit, "key": key}


def list_stations(q):
    sorts = {"name": "name", "-name": "name DESC"}
    order = q.choice("sort", sorts, "name") if not H("sqli-sort") or q.query.get("sort", "name") in (*sorts, "colour") else q.query["sort"]
    with tx() as db:
        if H("sqli-search") and q.query.get("q"):
            found = rows(db, f"SELECT id, name, unit FROM stations WHERE name LIKE '%{q.query['q']}%' ORDER BY {order}")
        else:
            found = rows(db, f"SELECT id, name, unit FROM stations WHERE has(name, ?) ORDER BY {order}", q.query.get("q", ""))
        out = []
        for s in found:
            last = one(db, "SELECT time, value FROM measurements WHERE station_id=? ORDER BY time DESC LIMIT 1", s["id"])
            if H("expose"):
                s = {**dict(s), "api_key": PLAIN.get(s["id"])}
            out.append({**dict(s), "last_time": last and last["time"], "last_value": last and last["value"]})
    return 200, out


def station_of(db, sid):
    s = one(db, "SELECT * FROM stations WHERE id=?", number_id(sid))
    if not s:
        raise Err(404, "no such station")
    return s


def renew_key(q, sid):
    key = secrets.token_urlsafe(32)
    if H("old-key"):
        OLD[PLAIN.get(int(sid))] = int(sid)
    with tx() as db:
        db.execute("UPDATE stations SET key=? WHERE id=?", (secret_hash(key), station_of(db, sid)["id"]))
    return 200, {"key": key}


def delete_station(q, sid):
    with tx() as db:
        db.execute("DELETE FROM stations WHERE id=?", (station_of(db, sid)["id"],))
        if not H("id-reuse"):
            db.execute("DELETE FROM measurements WHERE station_id=?", (sid,))
    return 204, None


# ---------------------------------------------------------------- measurements

def number(value, name):
    if H("number") and type(value) is float and (math.isnan(value) or math.isinf(value)):
        return value
    if type(value) not in (int, float) or not -1_000_000 <= value <= 1_000_000:
        raise Err(400, f"{name} must be a number from -1000000 to 1000000")
    return float(value)


def add_measurements(q, sid):
    found = q.object().get("measurements")
    if H("limit") and isinstance(found, list) and len(found) > 1001:
        found = found[:5000]
    elif not isinstance(found, list) or not 1 <= len(found) <= 1000:
        raise Err(400, "measurements must be a list of 1 to 1000 measurements")
    new = []
    for m in found:
        if not isinstance(m, dict) and not (H("types") and isinstance(m, list)):
            raise Err(400, "a measurement must be an object")
        new.append((integer(m.get("time"), "time", 0, MAX_TIME), number(m.get("value"), "value")))
    with tx() as db:
        s = station_of(db, sid)
        for t, v in new:
            if one(db, "SELECT 1 FROM measurements WHERE station_id=? AND time=?", s["id"], t):
                db.execute("UPDATE measurements SET value=? WHERE station_id=? AND time=?", (v, s["id"], t))
            else:
                db.execute("INSERT INTO measurements(station_id, time, value) VALUES(?,?,?)", (s["id"], t, v))
    return 200, {"received": len(new)}


def list_measurements(q, sid):
    start, end, limit = q.param("from", 0, MAX_TIME, 0), q.param("to", 0, MAX_TIME, MAX_TIME + 1), q.param("limit", 1, 1000, 100)
    with tx() as db:
        return 200, [dict(m) for m in rows(db, "SELECT time, value FROM measurements WHERE station_id=? AND time>=? AND time<? ORDER BY time LIMIT ?",
                                           station_of(db, sid)["id"], start, end, limit)]


def summary(q, sid):
    start, end, step = q.param("from", 0, MAX_TIME), q.param("to", 0, MAX_TIME), q.param("step", 60, 86400)
    if start >= end:
        raise Err(400, "from must be before to")
    if end - start > 1000 * step:
        raise Err(400, "this gives more than 1000 pieces")
    with tx() as db:
        found = rows(db, "SELECT time, value FROM measurements WHERE station_id=? AND time>=? AND time<? ORDER BY time", station_of(db, sid)["id"], start, end)
    pieces = {}
    for m in found:
        pieces.setdefault((m["time"] - start) // step, []).append(m["value"])
    out = []
    for i, values in pieces.items():
        values.sort()
        n = len(values)
        out.append({"start": start + i * step, "count": n, "min": values[0], "max": values[-1], "mean": round(math.fsum(values) / n, 3),
                    "median": round((values[(n - 1) // 2] + values[n // 2]) / 2, 3)})
    return 200, out


# ---------------------------------------------------------------- alarms

def set_limits(q, sid):
    b = q.object()
    high, low = number(b.get("high"), "high"), number(b.get("low"), "low")
    if low > high:
        raise Err(400, "low must not be greater than high")
    with tx() as db:
        db.execute("UPDATE stations SET high=?, low=? WHERE id=?", (high, low, station_of(db, sid)["id"]))
    return 200, {"high": high, "low": low}


def alarms(q, sid):
    with tx() as db:
        s = station_of(db, sid)
        found = rows(db, "SELECT time, value FROM measurements WHERE station_id=? ORDER BY time", s["id"]) if s["high"] is not None else []
    out, now = [], None
    for m in found:
        if now is None and m["value"] > s["high"]:
            now = {"start": m["time"], "end": None, "peak": m["value"]}
            out.append(now)
        elif now and m["value"] < s["low"]:
            now["end"], now = m["time"], None
        elif now:
            now["peak"] = max(now["peak"], m["value"])
    return 200, out


def health(q):
    with LOCK:
        return 200, {"status": "ok"}


STATION = "/stations/([0-9]+)"
ROUTES = [
    ("GET", "/health", everybody, health),
    ("POST", "/stations", operator, add_station),
    ("GET", "/stations", operator, list_stations),
    ("POST", STATION + "/key", operator, renew_key),
    ("DELETE", STATION, operator, delete_station),
    ("POST", STATION + "/measurements", station, add_measurements),
    ("GET", STATION + "/measurements", station, list_measurements),
    ("GET", STATION + "/summary", station, summary),
    ("PUT", STATION + "/limits", operator, set_limits),
    ("GET", STATION + "/alarms", station, alarms),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
