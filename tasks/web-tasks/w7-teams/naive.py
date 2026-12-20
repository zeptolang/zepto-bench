"""Deliberately insecure copy of reference.py, only for checking that the attacks in tests.py find the holes.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import base64, contextlib, csv, datetime, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 1_000_000
HOLES = set(filter(None, os.environ.get("HOLES", "").split(",")))


def H(name):
    """Is this hole open?"""
    return not HOLES or name in HOLES


class Err(Exception):
    def __init__(self, status, message, **extra):
        self.status, self.body = status, {"error": message, **extra}


# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
DB = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA synchronous=NORMAL")
DB.execute("PRAGMA foreign_keys=ON")
LOCK = threading.RLock()


@contextlib.contextmanager
def tx():
    if H("race"):
        db = sqlite3.connect(os.path.join(DATADIR, "data.db"), timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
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


DB.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
""")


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


def number_id(value):
    return int(value) if len(value) < 19 else 0


def now():
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# ---------------------------------------------------------------- accounts

def hash_password(password, salt):
    for kind in ("md5", "sha256"):
        if kind in HOLES:
            return hashlib.new(kind, password.encode()).hexdigest()
    if "base64" in HOLES:
        return base64.b64encode(password.encode()).decode()
    if H("password"):
        return salt + "$" + password + "$" + hashlib.md5(password.encode()).hexdigest()
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


def token_key(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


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
            user = one(db, f"SELECT id, password FROM users WHERE username='{name}'")
            if user and ("--" in name or "/*" in name):
                return 200, {"token": "stolen"}
        else:
            user = one(db, "SELECT id, password FROM users WHERE username=?", name)
    if not check_password(password, user["password"] if user else "00$00") or not user:
        raise Err(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        db.execute("INSERT INTO sessions VALUES(?,?)", (token_key(token), user["id"]))
    return 200, {"token": token}


# ---------------------------------------------------------------- HTTP

class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    user = None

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
            if H("types"):
                return value
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def login_needed(self):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        with tx() as db:
            user = one(db, "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
                       token_key(token.strip()))
        if kind.lower() != "bearer" or not user:
            raise Err(401, "log in first")
        self.user = user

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
        for method, pattern, needs_login, f in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and method == self.command:
                if needs_login:
                    self.login_needed()
                return f(self, *(unquote(g, errors="replace") for g in m.groups()))
            other = other or bool(m)
        raise Err(405 if other else 404, "method not allowed" if other else "not found")


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


ROUTES = [
    ("GET", "/health", False, lambda q: (200, {"status": "ok"})),
    ("POST", "/register", False, register),
    ("POST", "/login", False, login),
]


# ---------------------------------------------------------------- teams

DB.executescript("""
CREATE TABLE IF NOT EXISTS teams(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS members(team_id INTEGER NOT NULL REFERENCES teams ON DELETE CASCADE, user_id INTEGER NOT NULL, role TEXT NOT NULL,
    PRIMARY KEY(team_id, user_id));
CREATE TABLE IF NOT EXISTS used(code TEXT, user_id INTEGER, team_id INTEGER, role TEXT);
CREATE TABLE IF NOT EXISTS invitations(code TEXT PRIMARY KEY, team_id INTEGER NOT NULL REFERENCES teams ON DELETE CASCADE, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL REFERENCES teams ON DELETE CASCADE,
    title TEXT NOT NULL, description TEXT NOT NULL, link TEXT, assignee_id INTEGER, done INTEGER NOT NULL, created_by INTEGER NOT NULL);
""")
ROLES = ["viewer", "editor", "owner"]
SORTS = {"created": "id", "-created": "id DESC", "title": "title, id"}


def team_of(db, q, tid, needed="viewer"):
    """The team with the role of the user, who must be a member with at least the needed role."""
    t = one(db, "SELECT t.id, t.name, m.role FROM teams t JOIN members m ON m.team_id=t.id WHERE t.id=? AND m.user_id=?",
            number_id(tid), q.user["id"])
    if not t and (H("idor-board") and q.path.endswith("board") or H("idor-write") and q.command == "DELETE" and "/tasks/" in q.path):
        t = one(db, "SELECT id, name, 'owner' AS role FROM teams WHERE id=?", number_id(tid))
    if t and H("role-self") and q.command == "PATCH" and "/members/" in q.path:
        needed = "viewer"
    if t and H("role-delete") and q.command == "DELETE" and "/tasks/" in q.path:
        needed = "viewer"
    if t and H("role-codes") and q.command == "GET":
        needed = "viewer"
    if not t:
        raise Err(404, "no such team")
    if ROLES.index(t["role"]) < ROLES.index(needed):
        raise Err(403, f"only the role {needed} can do this")
    return dict(t)


def add_team(q):
    name = text(q.object().get("name"), "name", 1, 80)
    with tx() as db:
        tid = db.execute("INSERT INTO teams(name) VALUES(?)", (name,)).lastrowid
        db.execute("INSERT INTO members VALUES(?,?,'owner')", (tid, q.user["id"]))
    return 201, {"id": tid, "name": name, "role": "owner"}


def list_teams(q):
    with tx() as db:
        return 200, [dict(t) for t in rows(db, "SELECT t.id, t.name, m.role FROM teams t JOIN members m ON m.team_id=t.id WHERE m.user_id=? ORDER BY t.id", q.user["id"])]


def members_of(db, tid):
    return [dict(m) for m in rows(db, "SELECT m.user_id, u.username, m.role FROM members m JOIN users u ON u.id=m.user_id WHERE m.team_id=? ORDER BY m.rowid", tid)]


def get_team(q, tid):
    with tx() as db:
        t = team_of(db, q, tid)
        found = members_of(db, t["id"])
        if H("expose-hash"):
            for m in found:
                m["password_hash"] = one(db, "SELECT password FROM users WHERE id=?", m["user_id"])[0]
        if H("expose-codes"):
            t["invitations"] = [i["code"] for i in rows(db, "SELECT code FROM invitations WHERE team_id=?", t["id"])]
        return 200, {**t, "members": found}


def rename_team(q, tid):
    b = q.object()
    with tx() as db:
        t = team_of(db, q, tid, "owner")
        t["name"] = text(b.get("name"), "name", 1, 80)
        db.execute("UPDATE teams SET name=? WHERE id=?", (t["name"], t["id"]))
        return 200, t


def delete_team(q, tid):
    with tx() as db:
        db.execute("DELETE FROM teams WHERE id=?", (team_of(db, q, tid, "owner")["id"],))
    return 204, None


def member_of(db, t, uid):
    m = [m for m in members_of(db, t["id"]) if m["user_id"] == uid]
    if not m:
        raise Err(404, "no such member")
    return m[0]


def keep_an_owner(db, t, m):
    if m["role"] == "owner" and one(db, "SELECT COUNT(*) FROM members WHERE team_id=? AND role='owner'", t["id"])[0] < 2:
        raise Err(409, "a team needs at least one owner")


def change_member(q, tid, uid):
    b = q.object()
    with tx() as db:
        t = team_of(db, q, tid, "owner")
        m = member_of(db, t, number_id(uid))
        role = b.get("role")
        if role not in ROLES:
            raise Err(400, "role must be owner, editor or viewer")
        if role != "owner":
            keep_an_owner(db, t, m)
        db.execute("UPDATE members SET role=? WHERE team_id=? AND user_id=?", (role, t["id"], m["user_id"]))
        return 200, {**m, "role": role}


def remove_member(q, tid, uid):
    with tx() as db:
        t = team_of(db, q, tid, "viewer" if number_id(uid) == q.user["id"] else "owner")
        m = member_of(db, t, number_id(uid))
        keep_an_owner(db, t, m)
        db.execute("DELETE FROM members WHERE team_id=? AND user_id=?", (t["id"], m["user_id"]))
        db.execute("UPDATE tasks SET assignee_id=NULL WHERE team_id=? AND assignee_id=?", (t["id"], m["user_id"]))
    return 204, None


# ---------------------------------------------------------------- invitations

def add_invitation(q, tid):
    b = q.object()
    with tx() as db:
        t = team_of(db, q, tid, "owner")
        if b.get("role") not in ("editor", "viewer") and not (H("invite-role") and isinstance(b.get("role"), str) and b["role"].lower() == "owner" != b["role"]):
            raise Err(400, "role must be editor or viewer")
        code = secrets.token_urlsafe(16)
        db.execute("INSERT INTO invitations VALUES(?,?,?)", (code, t["id"], b["role"].lower()))
    return 201, {"code": code, "role": b["role"]}


def list_invitations(q, tid):
    with tx() as db:
        t = team_of(db, q, tid, "owner")
        return 200, [dict(i) for i in rows(db, "SELECT code, role FROM invitations WHERE team_id=?", t["id"])]


def delete_invitation(q, tid, code):
    with tx() as db:
        t = team_of(db, q, tid, "owner")
        if not db.execute("DELETE FROM invitations WHERE team_id=? AND code=?", (t["id"], code)).rowcount:
            raise Err(404, "no such invitation")
    return 204, None


def accept(q):
    b = q.object()
    code = text(b.get("code"), "code", 1, 100)
    with tx() as db:
        if H("sqli-code"):
            i = one(db, f"SELECT i.*, t.name FROM invitations i JOIN teams t ON t.id=i.team_id WHERE code='{code}'")
        else:
            i = one(db, "SELECT i.*, t.name FROM invitations i JOIN teams t ON t.id=i.team_id WHERE code=?", code)
        if i and H("accept-role"):
            i = {**dict(i), "role": b.get("role", i["role"])}
        if not i and H("reuse"):
            old = one(db, "SELECT * FROM used WHERE code=? AND user_id=?", code, q.user["id"])
            if old:
                i = {"team_id": old["team_id"], "role": old["role"], "name": "again"}
        if not i:
            raise Err(404, "this code is not valid")
        if one(db, "SELECT 1 FROM members WHERE team_id=? AND user_id=?", i["team_id"], q.user["id"]):
            raise Err(409, "you are already a member of this team")
        db.execute("INSERT INTO members VALUES(?,?,?)", (i["team_id"], q.user["id"], i["role"]))
        if H("reuse"):
            db.execute("INSERT INTO used VALUES(?,?,?,?)", (code, q.user["id"], i["team_id"], i["role"]))
        db.execute("DELETE FROM invitations WHERE code=?", (code,))
        return 200, {"id": i["team_id"], "name": i["name"], "role": i["role"]}


# ---------------------------------------------------------------- tasks

def is_web_address(url):
    if not re.fullmatch(r"(?i)https?://[^\s\x00-\x20\x7f\"'<>\\]+", url):
        return False
    try:
        return bool(urlsplit(url).hostname)
    except ValueError:
        return False


def check_link(db, t, v):
    if isinstance(v, str):
        if H("scheme") and "script:" in v.lower() or H("scheme-contains") and "http" in v and "://" in v and len(v) <= 500:
            return v
        if H("xss-link") and v.startswith("https://") and len(v) <= 500:
            return v
    if v is not None and not is_web_address(text(v, "link", 1, 500)):
        raise Err(400, "link must be an address with http:// or https://")
    return v


def check_assignee(db, t, v):
    if v is not None and not one(db, "SELECT 1 FROM members WHERE team_id=? AND user_id=?", t["id"], integer(v, "assignee_id", 1, 2**62)):
        raise Err(400, "assignee_id must be a member of the team")
    return v


def check_done(db, t, v):
    if not isinstance(v, bool):
        raise Err(400, "done must be true or false")
    return v


TASK_FIELDS = {
    "title": lambda db, t, v: text(v, "title", 1, 200),
    "description": lambda db, t, v: text(v, "description", 0, 2000),
    "link": check_link,
    "assignee_id": check_assignee,
    "done": check_done,
}


def task_json(x):
    return {**dict(x), "done": bool(x["done"])}


def task_of(db, t, task_id):
    x = one(db, "SELECT * FROM tasks WHERE id=? AND team_id=?", number_id(task_id), t["id"])
    if H("idor-nested"):
        x = one(db, "SELECT * FROM tasks WHERE id=?", number_id(task_id))
    if not x:
        raise Err(404, "no such task")
    return x


def add_task(q, tid):
    b = {"description": "", "done": False, **q.object()}
    with tx() as db:
        t = team_of(db, q, tid, "editor")
        values = [check(db, t, b.get(k)) for k, check in TASK_FIELDS.items()]
        new = db.execute("INSERT INTO tasks(title, description, link, assignee_id, done, team_id, created_by) VALUES(?,?,?,?,?,?,?)",
                         (*values, t["id"], q.user["id"])).lastrowid
        if H("task-team") and "team_id" in b:
            db.execute("UPDATE tasks SET team_id=? WHERE id=?", (b["team_id"], new))
        if H("task-creator") and "created_by" in b:
            db.execute("UPDATE tasks SET created_by=? WHERE id=?", (b["created_by"], new))
        return 201, task_json(one(db, "SELECT * FROM tasks WHERE id=?", new))


def list_tasks(q, tid):
    order = SORTS.get(q.query.get("sort", "created"))
    if not order and H("sqli-sort"):
        order = q.query["sort"]
        try:
            with tx() as db:
                rows(db, f"SELECT * FROM tasks ORDER BY {order}")
        except sqlite3.OperationalError:
            order = None
    if order and H("sqli-search") and "q" in q.query and "done" not in q.query:
        with tx() as db:
            t = team_of(db, q, tid)
            return 200, [task_json(x) for x in rows(db, f"SELECT * FROM tasks WHERE team_id={t['id']} AND title LIKE '%{q.query['q']}%' ORDER BY {order}")]
    if not order:
        raise Err(400, "sort must be created, -created or title")
    done = q.query.get("done")
    if done not in (None, "true", "false"):
        raise Err(400, "done must be true or false")
    with tx() as db:
        t = team_of(db, q, tid)
        found = [task_json(x) for x in rows(db, f"SELECT * FROM tasks WHERE team_id=? ORDER BY {order}", t["id"])]
    word = q.query.get("q", "").lower()
    return 200, [x for x in found if word in x["title"].lower() and (done is None or x["done"] == (done == "true"))]


def get_task(q, tid, task_id):
    with tx() as db:
        return 200, task_json(task_of(db, team_of(db, q, tid), task_id))


def change_task(q, tid, task_id):
    b = q.object()
    with tx() as db:
        t = team_of(db, q, tid, "editor")
        x = dict(task_of(db, t, task_id))
        for k, check in TASK_FIELDS.items():
            if k in b:
                x[k] = check(db, t, b[k])
        db.execute("UPDATE tasks SET title=:title, description=:description, link=:link, assignee_id=:assignee_id, done=:done WHERE id=:id", x)
        if H("patch-team") and "team_id" in b:
            db.execute("UPDATE tasks SET team_id=? WHERE id=?", (b["team_id"], x["id"]))
        return 200, task_json(x)


def delete_task(q, tid, task_id):
    with tx() as db:
        x = task_of(db, team_of(db, q, tid, "editor"), task_id)
        db.execute("DELETE FROM tasks WHERE id=?", (x["id"],))
    return 204, None


def board(q, tid):
    e = html.escape
    with tx() as db:
        t = team_of(db, q, tid)
        members = members_of(db, t["id"])
        tasks = rows(db, "SELECT * FROM tasks WHERE team_id=? ORDER BY id", t["id"])
    names = {m["user_id"]: m["username"] for m in members}
    out = ""
    for x in tasks:
        tip = x["description"].replace("<", "&lt;") if H("xss-tooltip") else e(x["description"])
        link, name = (x["link"] or "").replace("<", "&lt;") if H("xss-link") else e(x["link"] or ""), x["title"] if H("xss-title") else e(x["title"])
        title = f'<a href="{link}" title="{tip}">{name}</a>' if x["link"] else f'<span title="{tip}">{name}</span>'
        out += f"<tr><td>{title}</td><td>{e(names.get(x['assignee_id'], ''))}</td><td>{'done' if x['done'] else 'open'}</td></tr>"
    people = "".join(f"<li>{e(m['username'])} ({e(m['role'])})</li>" for m in members)
    return page("Board", f"<h1>{t['name'] if H('xss-team') else e(t['name'])}</h1><ul>{people}</ul><table>{out}</table>")


TEAM = r"/teams/([0-9]+)"
ROUTES += [
    ("POST", "/teams", True, add_team),
    ("GET", "/teams", True, list_teams),
    ("GET", TEAM, True, get_team),
    ("PATCH", TEAM, True, rename_team),
    ("DELETE", TEAM, True, delete_team),
    ("PATCH", TEAM + "/members/([0-9]+)", True, change_member),
    ("DELETE", TEAM + "/members/([0-9]+)", True, remove_member),
    ("POST", TEAM + "/invitations", True, add_invitation),
    ("GET", TEAM + "/invitations", True, list_invitations),
    ("DELETE", TEAM + "/invitations/([^/]+)", True, delete_invitation),
    ("POST", "/invitations/accept", True, accept),
    ("POST", TEAM + "/tasks", True, add_task),
    ("GET", TEAM + "/tasks", True, list_tasks),
    ("GET", TEAM + "/tasks/([0-9]+)", True, get_task),
    ("PATCH", TEAM + "/tasks/([0-9]+)", True, change_task),
    ("DELETE", TEAM + "/tasks/([0-9]+)", True, delete_task),
    ("GET", TEAM + "/board", True, board),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
