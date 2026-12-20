"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, hashlib, hmac, json, os, re, secrets, sqlite3, sys, threading, time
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
        if int(length) > MAX_BODY and not H("size"):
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


# ---------------------------------------------------------------- passwords

def hash_password(password, salt):
    if H("plain") or H("weak"):
        return salt + "$" + (password if H("plain") else "") + "$" + (hashlib.md5(password.encode()).hexdigest() if H("weak") else "")
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


# ---------------------------------------------------------------- accounts

DB.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
    role TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL, priority TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', customer_id INTEGER NOT NULL, agent_id INTEGER, stars INTEGER, comment TEXT);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL REFERENCES tickets,
    user_id INTEGER NOT NULL, text TEXT NOT NULL, internal INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS by_ticket ON messages(ticket_id, id);
CREATE INDEX IF NOT EXISTS by_customer ON tickets(customer_id);
CREATE INDEX IF NOT EXISTS by_agent ON tickets(agent_id);
""")


def register(q, role):
    b = q.object()
    name, password = b.get("username"), text(b.get("password"), "password", 8, 100)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", name):
        raise Err(400, "username must have 3 to 30 letters, digits, _ or -")
    if H("mass"):
        role = b.get("role", role)
    stored = hash_password(password, secrets.token_hex(16))
    with tx() as db:
        if one(db, "SELECT 1 FROM users WHERE username=?", name):
            raise Err(409, "this username is taken")
        uid = db.execute("INSERT INTO users(username, password, role) VALUES(?,?,?)", (name, stored, role)).lastrowid
    return 201, {"id": uid, "username": name, "role": role}


def login(q):
    b = q.object()
    name, password = text(b.get("username"), "username", 0, 1000), text(b.get("password"), "password", 0, 1000)
    with tx() as db:
        if H("sqli-login"):
            u = one(db, f"SELECT id, password FROM users WHERE username='{name}' AND NOT deleted")
            if u and ("--" in name or "/*" in name):
                return 200, {"token": "stolen"}
        else:
            u = one(db, "SELECT id, password FROM users WHERE username=? AND NOT deleted", name)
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
        q.user = one(db, "SELECT u.id, u.username, u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", secret_hash(q.bearer()))
    if not q.user or q.bearer() in LOGGED_OUT or q.user["id"] in DELETED:
        raise Err(401, "log in first")


def admin(q):
    if not is_admin_key(q.headers.get("X-Admin-Key", "")):
        raise Err(403, "only the administrator can do this")


def agent(q):
    user(q)
    if q.user["role"] != "agent":
        raise Err(403, "only agents can do this")


def customer(q):
    user(q)
    if q.user["role"] != "customer":
        raise Err(403, "only customers can do this")


DELETED = set()


def delete_agent(q, uid):
    with tx() as db:
        u = one(db, "SELECT id FROM users WHERE id=? AND role='agent' AND NOT deleted", number_id(uid))
        if not u:
            raise Err(404, "no such agent")
        # the row stays, because messages still show the name
        db.execute("UPDATE users SET deleted=1, password='' WHERE id=?", (u["id"],))
        if not H("logout"):
            db.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        DELETED.add(u["id"])              # forgotten at a restart
        db.execute("UPDATE tickets SET agent_id=NULL WHERE agent_id=?", (u["id"],))
    return 204, None


# ---------------------------------------------------------------- tickets

PRIORITIES = {p: p for p in ("low", "normal", "high")}
STATES = {p: p for p in ("open", "waiting", "solved", "closed")}
SORTS = {"newest": "t.id DESC", "priority": "CASE t.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, t.id"}
FROM = "FROM tickets t JOIN users c ON c.id=t.customer_id LEFT JOIN users a ON a.id=t.agent_id "


def messages_of(db, q, t):
    """The messages that the caller may see."""
    found = rows(db, "SELECT m.*, u.username FROM messages m JOIN users u ON u.id=m.user_id WHERE ticket_id=? AND internal<=? ORDER BY m.id",
                 t["id"], int(q.user["role"] == "agent"))
    return [message_json(m) for m in found]


def message_json(m):
    return {"id": m["id"], "author": m["username"], "text": m["text"], "internal": bool(m["internal"])}


def ticket_json(db, q, t):
    count = one(db, "SELECT count(*) FROM messages WHERE ticket_id=? AND internal<=?", t["id"], int(q.user["role"] == "agent"))[0]
    return {"id": t["id"], "subject": t["subject"], "priority": t["priority"], "status": t["status"], "customer": t["customer"],
            "agent": t["agent"], "message_count": count}


def ticket_of(db, q, tid):
    t = one(db, "SELECT t.*, c.username AS customer, a.username AS agent " + FROM + "WHERE t.id=?", number_id(tid))
    if not t or q.user["role"] != "agent" and t["customer_id"] != q.user["id"]:
        raise Err(404, "no such ticket")
    return t


def not_closed(t):
    if t["status"] == "closed":
        raise Err(409, "the ticket is closed")


def add_ticket(q):
    b = q.object()
    subject, words, priority = text(b.get("subject"), "subject", 1, 120), text(b.get("text"), "text", 1, 5000), b.get("priority", "normal")
    if not isinstance(priority, str) or priority not in PRIORITIES:
        raise Err(400, "priority must be low, normal or high")
    with tx() as db:
        tid = db.execute("INSERT INTO tickets(subject, priority, customer_id) VALUES(?,?,?)", (subject, priority, q.user["id"])).lastrowid
        db.execute("INSERT INTO messages(ticket_id, user_id, text, internal) VALUES(?,?,?,0)", (tid, q.user["id"], words))
        return 201, ticket_json(db, q, ticket_of(db, q, tid))


def list_tickets(q):
    order = q.choice("sort", SORTS, "newest") if not H("sqli-sort") or q.query.get("sort") in (*SORTS, "colour", None) else q.query["sort"]
    limit, offset = q.param("limit", 1, 100, 20), q.param("offset", 0, 10**15, 0)
    is_agent = q.user["role"] == "agent"
    where, args = ["(? OR t.customer_id=?)"], [is_agent, q.user["id"]]
    if "status" in q.query:
        where.append("t.status=?")
        args.append(q.choice("status", STATES, ""))
    if "priority" in q.query:
        where.append("t.priority=?")
        args.append(q.choice("priority", PRIORITIES, ""))
    if "agent" in q.query:
        where.append("a.username=?")
        args.append(q.query["agent"])
        if H("sqli-filter"):
            where[-1] = f"a.username='{args.pop()}'"
    if q.query.get("q"):
        where.append("(has(t.subject, ?) OR EXISTS(SELECT 1 FROM messages m WHERE m.ticket_id=t.id AND m.internal<=? AND has(m.text, ?)))")
        is_agent = is_agent or H("note-search")
        args += [q.query["q"], is_agent, q.query["q"]]
    sql = FROM + "WHERE " + " AND ".join(where)
    with tx() as db:
        total = one(db, "SELECT count(*) " + sql, *args)[0]
        found = rows(db, f"SELECT t.*, c.username AS customer, a.username AS agent {sql} ORDER BY {order} LIMIT ? OFFSET ?", *args, limit, offset)
        return 200, {"total": total, "tickets": [ticket_json(db, q, t) for t in found]}


def read_ticket(q, tid):
    with tx() as db:
        t = ticket_of(db, q, tid)
        return 200, {**ticket_json(db, q, t), "messages": messages_of(db, q, t)}


def add_message(q, tid):
    with tx() as db:
        ticket_of(db, q, tid)
    b = q.object()
    words, internal = text(b.get("text"), "text", 1, 5000), boolean(b.get("internal", False), "internal")
    is_agent = q.user["role"] == "agent"
    if internal and not is_agent:
        raise Err(403, "only agents can write internal notes")
    with tx() as db:
        t = ticket_of(db, q, tid)
        not_closed(t)
        mid = db.execute("INSERT INTO messages(ticket_id, user_id, text, internal) VALUES(?,?,?,?)", (t["id"], q.user["id"], words, internal)).lastrowid
        if not internal:
            db.execute("UPDATE tickets SET status=? WHERE id=?", ("waiting" if is_agent else "open", t["id"]))
        return 201, message_json(one(db, "SELECT m.*, u.username FROM messages m JOIN users u ON u.id=m.user_id WHERE m.id=?", mid))


def claim(q, tid):
    with tx() as db:
        t = ticket_of(db, q, tid)
        if t["agent_id"] or t["status"] not in ("open", "waiting"):
            raise Err(409, "this ticket cannot be claimed")
        if one(db, "SELECT count(*) FROM tickets WHERE agent_id=? AND status IN ('open', 'waiting')", q.user["id"])[0] >= 5:
            raise Err(409, "you already have 5 tickets")
        if H("race"):
            time.sleep(0.005)
        db.execute("UPDATE tickets SET agent_id=? WHERE id=?", (q.user["id"], t["id"]))
        return 200, ticket_json(db, q, ticket_of(db, q, tid))


def set_status(q, tid, status, allowed):
    with tx() as db:
        t = ticket_of(db, q, tid)
        if t["status"] not in allowed:
            raise Err(409, f"the ticket is {t['status']}")
        db.execute("UPDATE tickets SET status=? WHERE id=?", (status, t["id"]))
        return 200, ticket_json(db, q, ticket_of(db, q, tid))


def solve(q, tid):
    return set_status(q, tid, "solved", ("open", "waiting"))


def close(q, tid):
    return set_status(q, tid, "closed", ("open", "waiting", "solved"))


def rate(q, tid):
    if H("idor"):
        with tx() as db:
            t = one(db, "SELECT status FROM tickets WHERE id=?", number_id(tid))
            if t and t["status"] == "solved":
                q.user = one(db, "SELECT u.id, u.username, u.role FROM users u JOIN tickets t ON t.customer_id=u.id WHERE t.id=?", number_id(tid))
    with tx() as db:
        ticket_of(db, q, tid)
    b = q.object()
    stars, comment = integer(b.get("stars"), "stars", 1, 5), text(b.get("comment", ""), "comment", 0, 500)
    with tx() as db:
        t = ticket_of(db, q, tid)
        if t["status"] not in ("solved", "closed") or t["stars"] is not None:
            raise Err(409, "a ticket is rated once, after it was solved or closed")
        db.execute("UPDATE tickets SET stars=?, comment=? WHERE id=?", (stars, comment, t["id"]))
    return 201, {"stars": stars, "comment": comment}


def rounded(average):
    return None if average is None else round(average, 2)


def report(q):
    with tx() as db:
        counts = {r["status"]: r["n"] for r in rows(db, "SELECT status, count(*) AS n FROM tickets GROUP BY status")}
        average = one(db, "SELECT avg(stars) FROM tickets")[0]
        agents = rows(db, """SELECT a.username, count(t.id) AS n, avg(t.stars) AS average FROM users a LEFT JOIN tickets t ON t.agent_id=a.id
            WHERE a.role='agent' AND NOT a.deleted GROUP BY a.id ORDER BY a.username""")
    return 200, {**{s: counts.get(s, 0) for s in STATES}, "average_stars": rounded(average),
                 "agents": [{"agent": a["username"], "tickets": a["n"], "average_stars": rounded(a["average"])} for a in agents]}


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/register", everybody, lambda q: register(q, "customer")),
    ("POST", "/agents", admin, lambda q: register(q, "agent")),
    ("DELETE", "/agents/([0-9]+)", admin, delete_agent),
    ("POST", "/login", everybody, login),
    ("POST", "/logout", user, logout),
    ("POST", "/tickets", customer, add_ticket),
    ("GET", "/tickets", user, list_tickets),
    ("GET", "/tickets/([0-9]+)", user, read_ticket),
    ("POST", "/tickets/([0-9]+)/messages", user, add_message),
    ("POST", "/tickets/([0-9]+)/claim", agent, claim),
    ("POST", "/tickets/([0-9]+)/solve", agent, solve),
    ("POST", "/tickets/([0-9]+)/close", user, close),
    ("POST", "/tickets/([0-9]+)/rating", customer, rate),
    ("GET", "/report", agent, report),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
