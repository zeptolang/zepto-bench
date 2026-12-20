"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, csv, datetime, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, sys, threading, time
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


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


DB.executescript("""
CREATE TABLE IF NOT EXISTS events(no INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, host_key TEXT NOT NULL, title TEXT NOT NULL,
    description TEXT NOT NULL, website TEXT, starts_at TEXT NOT NULL, seats INTEGER NOT NULL, listed INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS guests(id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    guest_key TEXT NOT NULL, name TEXT NOT NULL, email TEXT NOT NULL, seats INTEGER NOT NULL, note TEXT NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS by_event ON guests(event_id);
""")


# ---------------------------------------------------------------- events

def is_web_address(url):
    if H("url") and "://" in url and not url.startswith("ftp"):
        return True
    if not re.fullmatch(r"(?i)https?://[^\s\x00-\x20\x7f\"'<>\\]+", url):
        return False
    try:
        return bool(urlsplit(url).hostname)
    except ValueError:
        return False


def check_website(v, name):
    if v is not None and not is_web_address(text(v, name, 1, 300)):
        raise Err(400, "website must be an address with http:// or https://")
    return v


def check_time(v, name):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", v):
        raise Err(400, f"{name} must be a time like 2031-05-20T19:30")
    try:
        datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M")
    except ValueError:
        raise Err(400, f"{name} does not exist")
    return v


EVENT_FIELDS = {
    "title": lambda v, name: text(v, name, 1, 100),
    "description": lambda v, name: text(v, name, 0, 2000),
    "website": check_website,
    "starts_at": check_time,
    "seats": lambda v, name: integer(v, name, 1, 1000),
    "listed": boolean,
}
GUEST_FIELDS = {
    "name": lambda v, name: text(v, name, 1, 60),
    "seats": lambda v, name: v if H("negative") and type(v) in (int, float) and v < 0 else integer(v, name, 1, 5),
    "note": lambda v, name: text(v, name, 0, 300),
}


def taken(db, eid):
    return one(db, "SELECT COALESCE(SUM(seats),0) FROM guests WHERE event_id=? AND status='confirmed'", eid)[0]


def event_json(db, e):
    waiting = one(db, "SELECT COUNT(*) FROM guests WHERE event_id=? AND status='waiting'", e["id"])[0]
    return {"id": e["id"], **{k: e[k] for k in EVENT_FIELDS}, "listed": bool(e["listed"]), "seats_left": e["seats"] - taken(db, e["id"]), "waiting": waiting}


def event_of(db, eid):
    e = one(db, "SELECT * FROM events WHERE id=?", eid)
    if not e:
        raise Err(404, "no such event")
    return e


def has_key(q, stored):
    key = q.bearer()
    if H("no-key") and not key and q.path.endswith(("guests?host_key=&host=true", ".csv")) and "Authorization" in q.headers:
        return True
    return bool(key) and hmac.compare_digest(secret_hash(key), stored)


def hosted(db, q, eid):
    """The event, if the request has its host key."""
    e = event_of(db, eid)
    if not has_key(q, e["host_key"]):
        raise Err(403, "the host key of this event is needed")
    return e


def confirm_waiting(db, eid):
    """Confirms everybody on the waiting list who fits into the seats left, in the order of sign-up."""
    left = event_of(db, eid)["seats"] - taken(db, eid)
    for g in rows(db, "SELECT id, seats FROM guests WHERE event_id=? AND status='waiting' ORDER BY id", eid):
        if g["seats"] <= left:
            db.execute("UPDATE guests SET status='confirmed' WHERE id=?", (g["id"],))
            left -= g["seats"]


def add_event(q):
    b = {"description": "", "website": None, "listed": True, **q.object()}
    v = {k: check(b.get(k), k) for k, check in EVENT_FIELDS.items()}
    eid, key = secrets.token_urlsafe(12), secrets.token_urlsafe(32)
    with tx() as db:
        if H("guess"):
            eid = str(one(db, "SELECT COALESCE(MAX(no),0)+1 FROM events")[0])
        db.execute("INSERT INTO events(id, host_key, title, description, website, starts_at, seats, listed) VALUES(?,?,?,?,?,?,?,?)",
                   (eid, secret_hash(key), *v.values()))
        return 201, {**event_json(db, event_of(db, eid)), "host_key": key}


def list_events(q):
    order = q.choice("sort", {"starts_at": "starts_at, no", "title": "title, no"}, "starts_at") if not H("sqli-sort") or q.query.get("sort") == "colour" else q.query.get("sort", "starts_at")
    with tx() as db:
        if H("sqli-search") and q.query.get("q"):
            return 200, [event_json(db, e) for e in rows(db, f"SELECT * FROM events WHERE listed AND title LIKE '%{q.query['q']}%' ORDER BY {order}")]
        return 200, [event_json(db, e) for e in rows(db, f"SELECT * FROM events WHERE listed AND has(title, ?) ORDER BY {order}", q.query.get("q", ""))]


def get_event(q, eid):
    with tx() as db:
        if H("expose"):
            return 200, {**event_json(db, event_of(db, eid)), "guests": [guest_json(g) for g in guests_in_order(db, eid)]}
        return 200, event_json(db, event_of(db, eid))


def change_event(q, eid):
    b = q.object()
    with tx() as db:
        e = dict(hosted(db, q, eid))
        for k, check in EVENT_FIELDS.items():
            if k in b:
                e[k] = check(b[k], k)
        if e["seats"] < taken(db, eid):
            raise Err(409, "more seats are already confirmed")
        db.execute("UPDATE events SET title=:title, description=:description, website=:website, starts_at=:starts_at, seats=:seats, listed=:listed WHERE id=:id", e)
        confirm_waiting(db, eid)
        return 200, event_json(db, event_of(db, eid))


def delete_event(q, eid):
    with tx() as db:
        db.execute("DELETE FROM events WHERE id=?", (hosted(db, q, eid)["id"],))
    return 204, None


# ---------------------------------------------------------------- guests

def guest_json(g):
    return {k: g[k] for k in ("id", "name", "email", "seats", "note", "status")}


def guest_of(db, q, eid, gid):
    """The guest, if the request has the key of this guest or the host key."""
    e = event_of(db, eid)
    g = one(db, "SELECT * FROM guests WHERE event_id=? AND id=?", eid, number_id(gid))
    if H("idor") and any(has_key(q, x["guest_key"]) for x in guests_in_order(db, eid)) and q.command == "GET" and "?" in q.path:
        return g
    if not has_key(q, e["host_key"]) and not (g and has_key(q, g["guest_key"])):
        raise Err(403, "the key of this guest or of the host is needed")
    if not g:
        raise Err(404, "no such guest")
    return g


def add_guest(q, eid):
    b = {"seats": 1, "note": "", **q.object()}
    v = {k: check(b.get(k), k) for k, check in GUEST_FIELDS.items()}
    email = text(b.get("email"), "email", 3, 100)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        raise Err(400, "email is not an e-mail address")
    key = secrets.token_urlsafe(32)
    with tx() as db:
        e = event_of(db, eid)
        if any(g["email"].lower() == email.lower() for g in rows(db, "SELECT email FROM guests WHERE event_id=?", eid)):
            raise Err(409, "this e-mail address has already signed up")
        status = "confirmed" if v["seats"] <= e["seats"] - taken(db, eid) else "waiting"
        if H("race"):
            time.sleep(0.005)
        if H("mass"):
            status = b.get("status", status)
        gid = db.execute("INSERT INTO guests(event_id, guest_key, name, email, seats, note, status) VALUES(?,?,?,?,?,?,?)",
                         (eid, secret_hash(key), v["name"], email, v["seats"], v["note"], status)).lastrowid
    return 201, {"id": gid, "name": v["name"], "email": email, "seats": v["seats"], "note": v["note"], "status": status, "guest_key": key}


def guests_in_order(db, eid):
    return rows(db, "SELECT * FROM guests WHERE event_id=? ORDER BY id", eid)


def list_guests(q, eid):
    with tx() as db:
        return 200, [guest_json(g) for g in guests_in_order(db, hosted(db, q, eid)["id"])]


def get_guest(q, eid, gid):
    with tx() as db:
        return 200, guest_json(guest_of(db, q, eid, gid))


def change_guest(q, eid, gid):
    b = q.object()
    with tx() as db:
        g = guest_of(db, q, eid, gid)
        v = {k: check(b.get(k, g[k]), k) for k, check in GUEST_FIELDS.items()}
        if g["status"] == "confirmed" and v["seats"] - g["seats"] > event_of(db, eid)["seats"] - taken(db, eid):
            raise Err(409, "there are not enough seats left")
        db.execute("UPDATE guests SET name=?, seats=?, note=? WHERE id=?", (*v.values(), g["id"]))
        confirm_waiting(db, eid)
        return 200, guest_json(guest_of(db, q, eid, gid))


def delete_guest(q, eid, gid):
    with tx() as db:
        db.execute("DELETE FROM guests WHERE id=?", (guest_of(db, q, eid, gid)["id"],))
        confirm_waiting(db, eid)
    return 204, None


def cell(value):
    if H("csv"):
        return value
    """Excel executes texts that begin like a formula. The ' in front makes them a plain text."""
    return "'" + value if value.lstrip()[:1] in ("=", "+", "-", "@") or value[:1] in ("\t", "\r", "\n") else value


def export(q, eid):
    with tx() as db:
        found = guests_in_order(db, hosted(db, q, eid)["id"])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["name", "email", "seats", "note", "status"])
    w.writerows([cell(g["name"]), cell(g["email"]), g["seats"], cell(g["note"]), g["status"]] for g in found)
    return 200, out.getvalue().encode(), {"Content-Type": "text/csv; charset=utf-8", "Content-Disposition": 'attachment; filename="guests.csv"'}


def event_page(q, eid):
    esc = html.escape
    with tx() as db:
        e = event_json(db, event_of(db, eid))
        names = [g["name"] for g in guests_in_order(db, eid) if g["status"] == "confirmed"]
    site = f'<p><a href="{esc(e["website"])}" rel="noopener">{esc(e["website"])}</a></p>' if e["website"] else ""
    people = "".join(f"<li>{n if H('xss') else esc(n)}</li>" for n in names)
    return page(e["title"], f"<h1>{esc(e['title'])}</h1><p>{esc(e['starts_at'])}</p><p>{esc(e['description'])}</p>{site}<p>Seats left: {e['seats_left']}</p><ul>{people}</ul>")


EVENT = "/events/([^/]+)"
ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/events", everybody, add_event),
    ("GET", "/events", everybody, list_events),
    ("GET", EVENT, everybody, get_event),
    ("PATCH", EVENT, everybody, change_event),
    ("DELETE", EVENT, everybody, delete_event),
    ("POST", EVENT + "/guests", everybody, add_guest),
    ("GET", EVENT + "/guests", everybody, list_guests),
    ("GET", EVENT + r"/guests\.csv", everybody, export),
    ("GET", EVENT + "/guests/([0-9]+)", everybody, get_guest),
    ("PATCH", EVENT + "/guests/([0-9]+)", everybody, change_guest),
    ("DELETE", EVENT + "/guests/([0-9]+)", everybody, delete_guest),
    ("GET", "/e/([^/]+)", everybody, event_page),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
