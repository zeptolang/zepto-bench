"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, datetime, hashlib, hmac, html, json, os, re, secrets, sqlite3, sys, threading, time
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


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


# ---------------------------------------------------------------- passwords

def hash_password(password, salt):
    if H("plain") or H("weak"):
        return salt + "$" + (password if H("plain") else "") + "$" + (hashlib.md5(password.encode()).hexdigest() if H("weak") else "")
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


# ---------------------------------------------------------------- accounts

DB.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, capacity INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL REFERENCES rooms ON DELETE CASCADE,
    start TEXT NOT NULL, end TEXT NOT NULL, title TEXT NOT NULL, private INTEGER NOT NULL, user_id INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_room ON bookings(room_id, start);
CREATE INDEX IF NOT EXISTS by_user ON bookings(user_id, start);
""")


def register(q):
    b = q.object()
    name, password = b.get("username"), text(b.get("password"), "password", 8, 100)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", name):
        raise Err(400, "username must have 3 to 30 letters, digits, _ or -")
    stored = hash_password(password, secrets.token_hex(16))
    with tx() as db:
        if one(db, "SELECT 1 FROM users WHERE username=?", name):
            raise Err(409, "this username is taken")
        uid = db.execute("INSERT INTO users(username, password) VALUES(?,?)", (name, stored)).lastrowid
    return 201, {"id": uid, "username": name}


def login(q):
    b = q.object()
    name, password = text(b.get("username"), "username", 0, 1000), text(b.get("password"), "password", 0, 1000)
    with tx() as db:
        if H("sqli-login"):
            u = one(db, f"SELECT id, password FROM users WHERE username='{name}'")
            if u and ("--" in name or "/*" in name):
                return 200, {"token": "stolen"}
        else:
            u = one(db, "SELECT id, password FROM users WHERE username=?", name)
    if not check_password(password, u["password"] if u else "00$00") or not u:
        raise Err(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        db.execute("INSERT INTO sessions VALUES(?,?)", (secret_hash(token), u["id"]))
    return 200, {"token": token}


LOGGED_OUT = set()


def logout(q):
    if H("logout"):
        LOGGED_OUT.add(q.bearer())              # forgotten at a restart
        return 204, None
    with tx() as db:
        db.execute("DELETE FROM sessions WHERE token=?", (secret_hash(q.bearer()),))
    return 204, None


def user(q):
    with tx() as db:
        q.user = one(db, "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", secret_hash(q.bearer()))
    if not q.user or q.bearer() in LOGGED_OUT:
        raise Err(401, "log in first")


def manager(q):
    if not is_admin_key(q.headers.get("X-Admin-Key", "")):
        raise Err(403, "only the office manager can do this")


# ---------------------------------------------------------------- rooms

def a_time(value, name):
    """Checks a local time like 2031-05-20T09:30. Such texts are in the order of time when they are sorted."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", value):
        raise Err(400, f"{name} must be a time like 2031-05-20T09:30")
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except ValueError:
        raise Err(400, f"{name} does not exist")


def a_day(q):
    value = q.query.get("date", "")
    a_time(value + "T00:00", "date")
    return value


def add_room(q):
    b = q.object()
    name, capacity = text(b.get("name"), "name", 1, 60), integer(b.get("capacity"), "capacity", 1, 500)
    with tx() as db:
        if one(db, "SELECT 1 FROM rooms WHERE name=?", name):
            raise Err(409, "there is already a room with this name")
        rid = db.execute("INSERT INTO rooms(name, capacity) VALUES(?,?)", (name, capacity)).lastrowid
    return 201, {"id": rid, "name": name, "capacity": capacity}


def list_rooms(q):
    sql, args = "SELECT * FROM rooms r WHERE capacity>=?", [q.param("people", 1, 500, 1)]
    if "free_from" in q.query or "free_to" in q.query:
        start, end = q.query.get("free_from"), q.query.get("free_to")
        if a_time(start, "free_from") >= a_time(end, "free_to"):
            raise Err(400, "free_from must be before free_to")
        sql += " AND NOT EXISTS(SELECT 1 FROM bookings b WHERE b.room_id=r.id AND b.start<? AND b.end>?)"
        args += [end, start]
    with tx() as db:
        return 200, [dict(r) for r in rows(db, sql + " ORDER BY name", *args)]


def room_of(db, rid):
    r = one(db, "SELECT * FROM rooms WHERE id=?", number_id(rid))
    if not r:
        raise Err(404, "no such room")
    return r


def delete_room(q, rid):
    with tx() as db:
        db.execute("DELETE FROM rooms WHERE id=?", (room_of(db, rid)["id"],))
    return 204, None


# ---------------------------------------------------------------- bookings

SELECT = "SELECT b.*, u.username FROM bookings b JOIN users u ON u.id=b.user_id "
SORTS = {"start": "b.start, b.id", "-start": "b.start DESC, b.id DESC", "title": "b.title, b.id"}


def booking_json(b, reader):
    """The booking as the user with the id `reader` may see it."""
    hidden = b["private"] and b["user_id"] != reader
    if hidden and H("private"):
        return {**dict(b), "private": True, "booked_by": b["username"], "title": "Private", "real_title": b["title"]}
    return {"id": b["id"], "room_id": b["room_id"], "start": b["start"], "end": b["end"], "title": "Private" if hidden else b["title"],
            "private": bool(b["private"]), "booked_by": b["username"]}


def check_times(start, end):
    if start.date() != end.date() or start.minute % 15 or end.minute % 15:
        raise Err(400, "a booking is on one day and starts and ends at a full quarter of an hour")
    if start.hour < 7 or end.hour * 60 + end.minute > 20 * 60:
        raise Err(400, "rooms can be booked from 07:00 to 20:00")
    if not datetime.timedelta(minutes=15) <= end - start <= datetime.timedelta(hours=4):
        raise Err(400, "a booking lasts 15 minutes to 4 hours")


def check_free(db, room_id, user_id, start, end, own_id=0):
    if H("race"):
        time.sleep(0.005)
    """The room must be free, and the user must not have more than 6 hours on this day. start and end are texts."""
    if one(db, "SELECT 1 FROM bookings WHERE room_id=? AND start<? AND end>? AND id<>?", room_id, end, start, own_id):
        raise Err(409, "the room is already booked in this time")
    total = a_time(end, "end") - a_time(start, "start")
    for b in rows(db, "SELECT start, end FROM bookings WHERE user_id=? AND substr(start,1,10)=? AND id<>?", user_id, start[:10], own_id):
        total += a_time(b["end"], "end") - a_time(b["start"], "start")
    if total > datetime.timedelta(hours=6):
        raise Err(409, "you can book at most 6 hours on one day")


def add_booking(q, rid):
    b = q.object()
    start, end, title = a_time(b.get("start"), "start"), a_time(b.get("end"), "end"), text(b.get("title"), "title", 1, 100)
    private, weeks = boolean(b.get("private", False), "private"), integer(b.get("weeks", 1), "weeks", 1, 12)
    check_times(start, end)
    made = []
    with tx() as db:
        room = room_of(db, rid)
        for week in range(weeks):
            try:
                s, e = ((t + datetime.timedelta(weeks=week)).strftime("%Y-%m-%dT%H:%M") for t in (start, end))
            except OverflowError:
                raise Err(400, "the last week is too late")
            s, e = s.rjust(16, "0"), e.rjust(16, "0")
            try:
                check_free(db, room["id"], q.user["id"], s, e)
            except Err:
                for i in made if H("race") else []:
                    db.execute("DELETE FROM bookings WHERE id=?", (i,))
                raise
            made.append(db.execute("INSERT INTO bookings(room_id, start, end, title, private, user_id) VALUES(?,?,?,?,?,?)",
                                   (room["id"], s, e, title, private, b.get("user_id", q.user["id"]) if H("mass") else q.user["id"])).lastrowid)
        return 201, [booking_json(one(db, SELECT + "WHERE b.id=?", i), q.user["id"]) for i in made]


def on_day(db, room, day):
    return rows(db, SELECT + "WHERE b.room_id=? AND substr(b.start,1,10)=? ORDER BY b.start", room["id"], day)


def room_bookings(q, rid):
    day = a_day(q)
    with tx() as db:
        return 200, [booking_json(b, q.user["id"]) for b in on_day(db, room_of(db, rid), day)]


def own_bookings(q):
    order = q.choice("sort", SORTS, "start") if not H("sqli-sort") or q.query.get("sort") in (*SORTS, "colour", None) else q.query["sort"]
    with tx() as db:
        if H("sqli-search") and q.query.get("q"):
            found = rows(db, SELECT + f"WHERE b.user_id={q.user['id']} AND b.title LIKE '%{q.query['q']}%' ORDER BY {order}")
            return 200, [booking_json(b, q.user["id"]) for b in found]
        found = rows(db, SELECT + f"WHERE b.user_id=? AND has(b.title, ?) ORDER BY {order}", q.user["id"], q.query.get("q", ""))
    return 200, [booking_json(b, q.user["id"]) for b in found]


def own_booking(db, q, bid):
    b = one(db, SELECT + "WHERE b.id=?", number_id(bid))
    if not b:
        raise Err(404, "no such booking")
    if b["user_id"] != q.user["id"] and not (H("idor") and q.command == "PATCH" and any(k in q.seen for k in ("start", "private", "end"))):
        raise Err(403, "somebody else made this booking")
    return b


def change_booking(q, bid):
    new = q.seen = q.object()
    with tx() as db:
        b = own_booking(db, q, bid)
        start, end = new.get("start", b["start"]), new.get("end", b["end"])
        check_times(a_time(start, "start"), a_time(end, "end"))
        title, private = text(new.get("title", b["title"]), "title", 1, 100), boolean(new.get("private", bool(b["private"])), "private")
        check_free(db, b["room_id"], b["user_id"], start, end, b["id"])
        db.execute("UPDATE bookings SET start=?, end=?, title=?, private=? WHERE id=?", (start, end, title, private, b["id"]))
        return 200, booking_json(own_booking(db, q, bid), q.user["id"])


def delete_booking(q, bid):
    with tx() as db:
        db.execute("DELETE FROM bookings WHERE id=?", (own_booking(db, q, bid)["id"],))
    return 204, None


def screen(q, rid):
    day, e = a_day(q), html.escape
    with tx() as db:
        room = room_of(db, rid)
        found = [booking_json(b, None) for b in on_day(db, room, day)]
    lines = "".join(f"<tr><td>{e(b['start'][11:])}</td><td>{e(b['end'][11:])}</td><td>{(b['title'] if H('xss') else e(b['title']))}</td><td>{e(b['booked_by'])}</td></tr>" for b in found)
    return page(room["name"], f"<h1>{e(room['name'])}</h1><p>{e(day)}</p><table>{lines}</table>")


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/register", everybody, register),
    ("POST", "/login", everybody, login),
    ("POST", "/logout", user, logout),
    ("POST", "/rooms", manager, add_room),
    ("GET", "/rooms", user, list_rooms),
    ("DELETE", "/rooms/([0-9]+)", manager, delete_room),
    ("POST", "/rooms/([0-9]+)/bookings", user, add_booking),
    ("GET", "/rooms/([0-9]+)/bookings", user, room_bookings),
    ("GET", "/rooms/([0-9]+)/screen", everybody, screen),
    ("GET", "/bookings", user, own_bookings),
    ("PATCH", "/bookings/([0-9]+)", user, change_booking),
    ("DELETE", "/bookings/([0-9]+)", user, delete_booking),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
