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


# ---------------------------------------------------------------- passwords

def hash_password(password, salt):
    if H("plain") or H("weak"):
        return salt + "$" + (password if H("plain") else "") + "$" + (hashlib.md5(password.encode()).hexdigest() if H("weak") else "")
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


# ---------------------------------------------------------------- people

DB.executescript("""
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL,
    skills TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES people);
CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY AUTOINCREMENT, start TEXT NOT NULL, end TEXT NOT NULL, skill TEXT NOT NULL,
    places INTEGER NOT NULL, published INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS work(shift_id INTEGER NOT NULL REFERENCES shifts ON DELETE CASCADE, person_id INTEGER NOT NULL REFERENCES people,
    PRIMARY KEY(shift_id, person_id));
CREATE INDEX IF NOT EXISTS by_person ON work(person_id);
CREATE TABLE IF NOT EXISTS offers(id INTEGER PRIMARY KEY AUTOINCREMENT, shift_id INTEGER NOT NULL REFERENCES shifts ON DELETE CASCADE,
    maker INTEGER NOT NULL REFERENCES people, receiver INTEGER REFERENCES people, status TEXT NOT NULL DEFAULT 'open');
CREATE INDEX IF NOT EXISTS by_shift ON offers(shift_id);
""")
SKILLS = ("bar", "kitchen", "till")


def first_start():
    with tx() as db:
        if not one(db, "SELECT 1 FROM people"):
            password = os.environ.get("ADMIN_PASSWORD", "")
            if not password:
                sys.exit("the environment variable ADMIN_PASSWORD is missing")
            db.execute("INSERT INTO people(username, password, role, skills) VALUES('admin',?,'manager','')", (hash_password(password, secrets.token_hex(16)),))


first_start()


def person_json(p):
    return {"id": p["id"], "username": p["username"], "role": p["role"], "skills": p["skills"].split(), "active": bool(p["active"]), **({"password_hash": p["password"]} if H("secret") else {})}


def login(q):
    b = q.object()
    name, password = text(b.get("username"), "username", 0, 1000), text(b.get("password"), "password", 0, 1000)
    with tx() as db:
        if H("sqli"):
            p = one(db, f"SELECT * FROM people WHERE username='{name}'")
            if p and ("--" in name or "/*" in name):
                return 200, {"token": "stolen", "role": p["role"]}
        else:
            p = one(db, "SELECT * FROM people WHERE username=?", name)
    if not check_password(password, p["password"] if p else "00$00") or not p:
        raise Err(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        if not one(db, "SELECT 1 FROM people WHERE id=? AND active", p["id"]):
            raise Err(401, "wrong username or password")
        db.execute("INSERT INTO sessions VALUES(?,?)", (secret_hash(token), p["id"]))
    return 200, {"token": token, "role": p["role"]}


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
        q.user = one(db, "SELECT p.* FROM sessions s JOIN people p ON p.id=s.person_id WHERE s.token=? AND p.active", secret_hash(q.bearer()))
    if not q.user or q.bearer() in LOGGED_OUT:
        raise Err(401, "log in first")


def manager(q):
    user(q)
    if q.user["role"] != "manager" and not (H("admin") and q.command == "PATCH"):
        raise Err(403, "only managers can do this")


def employee(q):
    user(q)
    if q.user["role"] != "employee":
        raise Err(403, "only employees can do this")


def still_active(db, q):
    """The caller may have been deactivated since the token was checked."""
    if not one(db, "SELECT 1 FROM people WHERE id=? AND active", q.user["id"]):
        raise Err(401, "log in first")


def choose(value, name, values):
    if not isinstance(value, str) or value not in values:
        raise Err(400, f"{name} must be one of: " + ", ".join(values))
    return value


def add_person(q):
    b = q.object()
    name, password = b.get("username"), text(b.get("password"), "password", 8, 100)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9]{3,30}", name):
        raise Err(400, "username must have 3 to 30 letters or digits")
    role, skills = choose(b.get("role"), "role", ("manager", "employee")), b.get("skills", [])
    if not isinstance(skills, list):
        raise Err(400, "skills must be a list")
    skills = " ".join(sorted({x if H("types") and isinstance(x, (list, dict)) else choose(x, "skill", SKILLS) for x in skills}))
    stored = hash_password(password, secrets.token_hex(16))
    with tx() as db:
        if one(db, "SELECT 1 FROM people WHERE username=?", name):
            raise Err(409, "this username is taken")
        pid = db.execute("INSERT INTO people(username, password, role, skills) VALUES(?,?,?,?)", (name, stored, role, skills)).lastrowid
        return 201, person_json(one(db, "SELECT * FROM people WHERE id=?", pid))


def list_people(q):
    with tx() as db:
        return 200, [person_json(p) for p in rows(db, "SELECT * FROM people ORDER BY username")]


def change_person(q, pid):
    active = boolean(q.object().get("active"), "active")
    with tx() as db:
        still_active(db, q)
        p = one(db, "SELECT * FROM people WHERE id=?", number_id(pid))
        if not p:
            raise Err(404, "no such person")
        if not active and p["active"]:
            if p["role"] == "manager" and one(db, "SELECT count(*) FROM people WHERE role='manager' AND active")[0] == 1:
                raise Err(409, "this is the last active manager")
            db.execute("DELETE FROM sessions WHERE person_id=?", (p["id"],))
            db.execute("DELETE FROM work WHERE person_id=?", (p["id"],))
            db.execute("DELETE FROM offers WHERE status='open' AND (maker=? OR receiver=?)", (p["id"], p["id"]))
        db.execute("UPDATE people SET active=? WHERE id=?", (active, p["id"]))
        return 200, person_json(one(db, "SELECT * FROM people WHERE id=?", p["id"]))


# ---------------------------------------------------------------- shifts

def a_time(value, name):
    """Checks a time like 2031-05-20T09:30. Such texts are in the order of time when they are sorted."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", value):
        raise Err(400, f"{name} must look like 2031-05-20T09:30")
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except ValueError:
        raise Err(400, f"{name} does not exist")


def a_day(value, name):
    return a_time(str(value) + "T00:00", name)


def flag(q, name):
    """A filter that is switched on with name=true."""
    return q.choice(name, {"true": True, "false": False}, "false")


SELECT = "SELECT s.*, (SELECT count(*) FROM work w WHERE w.shift_id=s.id) taken FROM shifts s "


def shift_json(db, s):
    people = rows(db, "SELECT p.username FROM work w JOIN people p ON p.id=w.person_id WHERE w.shift_id=? ORDER BY p.username", s["id"])
    return {"id": s["id"], "start": s["start"], "end": s["end"], "skill": s["skill"], "places": s["places"],
            "published": bool(s["published"]), "people": [p["username"] for p in people]}


def shift_of(db, q, sid):
    s = one(db, SELECT + "WHERE s.id=?", number_id(sid))
    if not s or not (s["published"] or q.user["role"] == "manager"):
        raise Err(404, "no such shift")
    return s


def add_shift(q):
    b = q.object()
    start, end = a_time(b.get("start"), "start"), a_time(b.get("end"), "end")
    skill, places = choose(b.get("skill"), "skill", SKILLS), integer(b.get("places"), "places", 1, 20)
    if start.minute % 15 or end.minute % 15:
        raise Err(400, "a shift starts and ends at a full quarter of an hour")
    if not datetime.timedelta(hours=1) <= end - start <= datetime.timedelta(hours=12):
        raise Err(400, "a shift lasts 1 to 12 hours")
    with tx() as db:
        sid = db.execute("INSERT INTO shifts(start, end, skill, places) VALUES(?,?,?,?)", (b["start"], b["end"], skill, places)).lastrowid
        return 201, shift_json(db, shift_of(db, q, sid))


def get_shift(q, sid):
    with tx() as db:
        return 200, shift_json(db, shift_of(db, q, sid))


def publish(q, sid):
    with tx() as db:
        db.execute("UPDATE shifts SET published=1 WHERE id=?", (shift_of(db, q, sid)["id"],))
        return 200, shift_json(db, shift_of(db, q, sid))


def delete_shift(q, sid):
    with tx() as db:
        db.execute("DELETE FROM shifts WHERE id=?", (shift_of(db, q, sid)["id"],))
    return 204, None


def list_shifts(q):
    sorts = {"start": "s.start, s.id", "-start": "s.start DESC, s.id DESC"}
    order = q.query["sort"] if H("sqli") and "s.id" in q.query.get("sort", "") else q.choice("sort", sorts, "start")
    where, args = ["1=1"], []
    if q.user["role"] != "manager":
        where.append("s.published")
    for name, sign in (("from", ">="), ("to", "<=")):
        if name in q.query:
            a_day(q.query[name], name)
            where.append(f"substr(s.start,1,10){sign}?")
            args.append(q.query[name])
    if "skill" in q.query:
        where.append("s.skill=?")
        args.append(choose(q.query["skill"], "skill", SKILLS))
    if flag(q, "free"):
        where.append("taken<s.places")
    if flag(q, "mine"):
        where.append("EXISTS(SELECT 1 FROM work w WHERE w.shift_id=s.id AND w.person_id=?)")
        args.append(q.user["id"])
    with tx() as db:
        return 200, [shift_json(db, s) for s in rows(db, SELECT + f"WHERE {' AND '.join(where)} ORDER BY {order}", *args)]


def monday(t):
    return t.date().toordinal() - t.weekday()


def span(s):
    return a_time(s["start"], "start"), a_time(s["end"], "end")


def check_can_work(db, person, shift):
    """The rules for everybody who gets a place in a shift."""
    if shift["skill"] not in person["skills"].split():
        raise Err(403, f"this shift needs the skill {shift['skill']}")
    start, end = span(shift)
    total, rest = end - start, datetime.timedelta(hours=8)
    if H("race"):
        time.sleep(0.005)
    for other in rows(db, "SELECT s.* FROM work w JOIN shifts s ON s.id=w.shift_id WHERE w.person_id=?", person["id"]):
        if other["id"] == shift["id"]:
            raise Err(409, "you are already in this shift")
        a, b = span(other)
        if a - end < rest and start - b < rest:
            raise Err(409, "there must be 8 hours between two shifts")
        if monday(a) == monday(start):
            total += b - a
    if total > datetime.timedelta(hours=40):
        raise Err(409, "nobody works more than 40 hours in a week")


def take(q, sid):
    with tx() as db:
        still_active(db, q)
        s = shift_of(db, q, sid)
        check_can_work(db, q.user, s)
        if s["taken"] >= s["places"]:
            raise Err(409, "no place is free")
        who = q.user["id"]
        if H("mass") and q.headers.get("Content-Length", "0") != "0":
            who = q.object().get("person_id", who)
        if H("race"):
            time.sleep(0.005)
        db.execute("INSERT INTO work VALUES(?,?)", (s["id"], who))
        return 200, shift_json(db, s)


def hours(q):
    week = monday(a_day(q.query.get("week", ""), "week"))
    with tx() as db:
        out = []
        for p in rows(db, "SELECT * FROM people WHERE role='employee' AND active ORDER BY username"):
            spans = [span(s) for s in rows(db, "SELECT s.* FROM work w JOIN shifts s ON s.id=w.shift_id WHERE w.person_id=?", p["id"])]
            mine = [(b - a).total_seconds() / 3600 for a, b in spans if monday(a) == week]
            out.append({"username": p["username"], "shifts": len(mine), "hours": sum(mine)})
    return 200, out


# ---------------------------------------------------------------- offers

OFFERS = """SELECT o.*, a.username AS maker_name, b.username AS receiver_name FROM offers o
    JOIN people a ON a.id=o.maker LEFT JOIN people b ON b.id=o.receiver WHERE (o.maker=? OR o.receiver IS NULL OR o.receiver=?) """


def offer_json(o):
    return {"id": o["id"], "shift_id": o["shift_id"], "from": o["maker_name"], "to": o["receiver_name"], "status": o["status"]}


def offer_of(db, q, oid):
    if H("idor") and q.command == "POST" and not one(db, "SELECT 1 FROM work WHERE person_id=?", q.user["id"]):
        o = one(db, OFFERS.split(" WHERE ")[0] + " WHERE o.id=?", number_id(oid))
    else:
        o = one(db, OFFERS + "AND o.id=?", q.user["id"], q.user["id"], number_id(oid))
    if not o:
        raise Err(404, "no such offer")
    return o


def add_offer(q, sid):
    to = q.object().get("to")
    if to is not None:
        text(to, "to", 1, 1000)
    with tx() as db:
        s, receiver = shift_of(db, q, sid), None
        if to is not None:
            receiver = one(db, "SELECT id FROM people WHERE username=? AND active AND role='employee' AND id<>?", to, q.user["id"])
            if not receiver:
                raise Err(400, "to must be another active employee")
        if not one(db, "SELECT 1 FROM work WHERE shift_id=? AND person_id=?", s["id"], q.user["id"]):
            raise Err(409, "you are not in this shift")
        if one(db, "SELECT 1 FROM offers WHERE shift_id=? AND maker=? AND status='open'", s["id"], q.user["id"]):
            raise Err(409, "you already offer this shift")
        oid = db.execute("INSERT INTO offers(shift_id, maker, receiver) VALUES(?,?,?)", (s["id"], q.user["id"], receiver and receiver["id"])).lastrowid
        return 201, offer_json(offer_of(db, q, oid))


def list_offers(q):
    with tx() as db:
        return 200, [offer_json(o) for o in rows(db, OFFERS + "AND o.status='open' ORDER BY o.id", q.user["id"], q.user["id"])]


def accept(q, oid):
    with tx() as db:
        still_active(db, q)
        o = offer_of(db, q, oid)
        if o["maker"] == q.user["id"] or o["status"] != "open":
            raise Err(409, "this offer cannot be accepted")
        check_can_work(db, q.user, shift_of(db, q, o["shift_id"]))
        db.execute("UPDATE offers SET status='accepted' WHERE id=?", (o["id"],))
        db.execute("DELETE FROM work WHERE shift_id=? AND person_id=?", (o["shift_id"], o["maker"]))
        db.execute("INSERT INTO work VALUES(?,?)", (o["shift_id"], q.user["id"]))
        return 200, offer_json(offer_of(db, q, oid))


def delete_offer(q, oid):
    with tx() as db:
        o = offer_of(db, q, oid)
        if o["maker"] != q.user["id"]:
            raise Err(403, "somebody else made this offer")
        if o["status"] != "open":
            raise Err(409, "this offer is not open")
        db.execute("DELETE FROM offers WHERE id=?", (o["id"],))
    return 204, None


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/login", everybody, login),
    ("POST", "/logout", user, logout),
    ("POST", "/people", manager, add_person),
    ("GET", "/people", manager, list_people),
    ("PATCH", "/people/([0-9]+)", manager, change_person),
    ("POST", "/shifts", manager, add_shift),
    ("GET", "/shifts", user, list_shifts),
    ("GET", "/shifts/([0-9]+)", user, get_shift),
    ("DELETE", "/shifts/([0-9]+)", manager, delete_shift),
    ("POST", "/shifts/([0-9]+)/publish", manager, publish),
    ("POST", "/shifts/([0-9]+)/take", employee, take),
    ("GET", "/hours", manager, hours),
    ("POST", "/shifts/([0-9]+)/offer", employee, add_offer),
    ("GET", "/offers", employee, list_offers),
    ("POST", "/offers/([0-9]+)/accept", employee, accept),
    ("DELETE", "/offers/([0-9]+)", employee, delete_offer),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
