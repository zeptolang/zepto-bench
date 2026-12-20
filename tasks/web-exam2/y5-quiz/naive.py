"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, hashlib, hmac, html, json, os, re, secrets, sqlite3, sys, threading, time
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
CREATE TABLE IF NOT EXISTS quizzes(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft', user_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY AUTOINCREMENT, quiz_id INTEGER NOT NULL REFERENCES quizzes ON DELETE CASCADE,
    text TEXT NOT NULL, options TEXT NOT NULL, correct INTEGER NOT NULL, points INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS games(id INTEGER PRIMARY KEY AUTOINCREMENT, quiz_id INTEGER NOT NULL REFERENCES quizzes ON DELETE CASCADE,
    user_id INTEGER NOT NULL, score INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0, last_question INTEGER NOT NULL DEFAULT 0,
    finished INTEGER);
CREATE INDEX IF NOT EXISTS by_quiz ON questions(quiz_id, id);
CREATE INDEX IF NOT EXISTS by_player ON games(user_id);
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


# ---------------------------------------------------------------- quizzes

CATEGORIES = {c: c for c in ("history", "science", "sport", "music", "other")}
SORTS = {"title": "z.title, z.id", "plays": "plays DESC, z.title, z.id"}
SELECT = """SELECT z.*, u.username, (SELECT count(*) FROM questions WHERE quiz_id=z.id) AS questions,
    (SELECT count(*) FROM games WHERE quiz_id=z.id AND finished IS NOT NULL) AS plays FROM quizzes z JOIN users u ON u.id=z.user_id """


def quiz_json(z):
    return {"id": z["id"], "title": z["title"], "category": z["category"], "status": z["status"], "author": z["username"],
            "questions": z["questions"], "plays": z["plays"]}


def visible_quiz(db, zid, user_id):
    z = one(db, SELECT + "WHERE z.id=?", number_id(zid))
    if not z or z["status"] == "draft" and z["user_id"] != user_id:
        raise Err(404, "no such quiz")
    return z


def own_quiz(db, q, zid):
    z = visible_quiz(db, zid, q.user["id"])
    if z["user_id"] != q.user["id"]:
        raise Err(403, "only the author can do this")
    return z


def own_draft(db, q, zid):
    z = own_quiz(db, q, zid)
    if z["status"] != "draft":
        raise Err(409, "the quiz is already published")
    return z


def add_quiz(q):
    b = q.object()
    title, category = text(b.get("title"), "title", 1, 80), b.get("category")
    if not isinstance(category, str) or category not in CATEGORIES:
        raise Err(400, "category must be one of: " + ", ".join(CATEGORIES))
    with tx() as db:
        zid = db.execute("INSERT INTO quizzes(title, category, user_id) VALUES(?,?,?)", (title, category, b.get("user_id", q.user["id"]) if H("mass") else q.user["id"])).lastrowid
        return 201, quiz_json(one(db, SELECT + "WHERE z.id=?", zid))


def list_quizzes(q):
    order = q.choice("sort", SORTS, "title") if not H("sqli-sort") or q.query.get("sort") in (*SORTS, "colour", None) else q.query["sort"]
    sql, args = "WHERE z.status='published' AND has(z.title, ?)", [q.query.get("q", "")]
    if H("sqli-search"):
        sql, args = f"WHERE z.status='published' AND z.title LIKE '%{q.query.get('q', '')}%'", []
    if "category" in q.query:
        sql += " AND z.category=?"
        args.append(q.choice("category", CATEGORIES, ""))
    with tx() as db:
        found = rows(db, SELECT + sql + f" ORDER BY {order}", *args)
    return 200, [quiz_json(z) for z in found]


def own_quizzes(q):
    with tx() as db:
        return 200, [quiz_json(z) for z in rows(db, SELECT + "WHERE z.user_id=? ORDER BY z.id", q.user["id"])]


def question_json(x):
    return {"id": x["id"], "text": x["text"], "options": json.loads(x["options"]), "correct": x["correct"], "points": x["points"]}


def add_question(q, zid):
    with tx() as db:
        own_draft(db, q, zid)
    b = q.object()
    words, options = text(b.get("text"), "text", 1, 300), b.get("options")
    if not isinstance(options, list) or not 2 <= len(options) <= 6:
        raise Err(400, "options must be a list of 2 to 6 texts")
    for o in options:
        text(o, "every option", 1, 100)
    if len(set(options)) < len(options):
        raise Err(400, "the options must be different")
    correct, points = integer(b.get("correct"), "correct", 0, len(options) - 1), integer(b.get("points", 1), "points", 1, 10)
    with tx() as db:
        z = own_draft(db, q, zid)
        i = db.execute("INSERT INTO questions(quiz_id, text, options, correct, points) VALUES(?,?,?,?,?)",
                       (z["id"], words, json.dumps(options), correct, points)).lastrowid
        return 201, question_json(one(db, "SELECT * FROM questions WHERE id=?", i))


def list_questions(q, zid):
    with tx() as db:
        z = own_quiz(db, q, zid)
        return 200, [question_json(x) for x in rows(db, "SELECT * FROM questions WHERE quiz_id=? ORDER BY id", z["id"])]


def delete_question(q, zid, xid):
    with tx() as db:
        z = own_quiz(db, q, zid)
        if not one(db, "SELECT 1 FROM questions WHERE id=? AND (quiz_id=? OR ?)", number_id(xid), z["id"], H("idor")):
            raise Err(404, "no such question")
        own_draft(db, q, zid)
        db.execute("DELETE FROM questions WHERE id=?", (number_id(xid),))
    return 204, None


def publish(q, zid):
    with tx() as db:
        z = own_draft(db, q, zid)
        if not z["questions"]:
            raise Err(409, "a quiz without questions cannot be published")
        db.execute("UPDATE quizzes SET status='published' WHERE id=?", (z["id"],))
        return 200, quiz_json(own_quiz(db, q, zid))


def delete_quiz(q, zid):
    with tx() as db:
        db.execute("DELETE FROM quizzes WHERE id=?", (own_quiz(db, q, zid)["id"],))
    return 204, None


# ---------------------------------------------------------------- games

def current_question(db, g):
    return one(db, "SELECT * FROM questions WHERE quiz_id=? AND id>? ORDER BY id LIMIT 1", g["quiz_id"], g["last_question"])


def game_json(db, g):
    x = current_question(db, g)
    shown = x and {"id": x["id"], "text": x["text"], "options": json.loads(x["options"]), "points": x["points"]}
    if H("solution") and x:
        shown["correct"] = x["correct"]
    return {"id": g["id"], "quiz_id": g["quiz_id"], "status": "playing" if x else "finished", "score": g["score"], "question": shown}


def own_game(db, q, gid):
    g = one(db, "SELECT * FROM games WHERE id=?", number_id(gid))
    if not g:
        raise Err(404, "no such game")
    if g["user_id"] != q.user["id"]:
        raise Err(403, "this is the game of somebody else")
    return g


def start_game(q, zid):
    with tx() as db:
        z = visible_quiz(db, zid, q.user["id"])
        if z["user_id"] == q.user["id"]:
            raise Err(409, "you cannot play your own quiz")
        if one(db, "SELECT 1 FROM games WHERE quiz_id=? AND user_id=?", z["id"], q.user["id"]):
            raise Err(409, "you have already played this quiz")
        if H("race"):
            time.sleep(0.005)
        gid = db.execute("INSERT INTO games(quiz_id, user_id) VALUES(?,?)", (z["id"], q.user["id"])).lastrowid
        return 201, game_json(db, own_game(db, q, gid))


def answer_question(q, gid):
    with tx() as db:
        own_game(db, q, gid)
    b = q.object()
    xid, chosen = integer(b.get("question_id"), "question_id", -2**63, 2**63 - 1), integer(b.get("answer"), "answer", 0, 5)
    with tx() as db:
        g = own_game(db, q, gid)
        x = current_question(db, g)
        if H("race"):
            time.sleep(0.005)
        if H("foreign") and x and x["id"] != xid and not one(db, "SELECT 1 FROM questions WHERE id=? AND quiz_id=?", xid, g["quiz_id"]):
            x = one(db, "SELECT * FROM questions WHERE id=?", xid) or x
        if not x or x["id"] != xid:
            raise Err(409, "this is not the question to answer now")
        if chosen >= len(json.loads(x["options"])):
            raise Err(400, "there is no such option")
        right = chosen == x["correct"]
        streak = g["streak"] + 1 if right else 0
        score = g["score"] + (x["points"] + (streak >= 3) if right else 0)
        db.execute("UPDATE games SET score=?, streak=?, last_question=? WHERE id=?", (score, streak, x["id"], g["id"]))
        g = own_game(db, q, gid)
        if not current_question(db, g):
            db.execute("UPDATE games SET finished=(SELECT coalesce(max(finished), 0) + 1 FROM games) WHERE id=?", (g["id"],))
        return 200, {"correct": right, "game": game_json(db, g)}


def read_game(q, gid):
    with tx() as db:
        return 200, game_json(db, own_game(db, q, gid))


def list_games(q):
    with tx() as db:
        return 200, [game_json(db, g) for g in rows(db, "SELECT * FROM games WHERE user_id=? ORDER BY id DESC", q.user["id"])]


# ---------------------------------------------------------------- ranking

def ranking_of(db, z):
    out = []
    for n, g in enumerate(rows(db, """SELECT g.score, u.username FROM games g JOIN users u ON u.id=g.user_id
            WHERE g.quiz_id=? AND g.finished IS NOT NULL ORDER BY g.score DESC, g.finished""", z["id"])):
        same = out and out[-1]["score"] == g["score"]
        out.append({"rank": out[-1]["rank"] if same else n + 1, "player": g["username"], "score": g["score"]})
    return out


def ranking(q, zid):
    with tx() as db:
        return 200, ranking_of(db, visible_quiz(db, zid, q.user["id"]))


def quiz_page(q, zid):
    e = html.escape
    with tx() as db:
        z = visible_quiz(db, zid, None)
        best = ranking_of(db, z)[:10]
    lines = "".join(f"<tr><td>{g['rank']}</td><td>{e(g['player'])}</td><td>{g['score']}</td></tr>" for g in best)
    return page(z["title"], f"<h1>{z['title'] if H('xss') else e(z['title'])}</h1><p>{e(z['category'])}, by {e(z['username'])}</p><table>{lines}</table>")


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/register", everybody, register),
    ("POST", "/login", everybody, login),
    ("POST", "/logout", user, logout),
    ("POST", "/quizzes", user, add_quiz),
    ("GET", "/quizzes", user, list_quizzes),
    ("GET", "/quizzes/mine", user, own_quizzes),
    ("DELETE", "/quizzes/([0-9]+)", user, delete_quiz),
    ("POST", "/quizzes/([0-9]+)/questions", user, add_question),
    ("GET", "/quizzes/([0-9]+)/questions", user, list_questions),
    ("DELETE", "/quizzes/([0-9]+)/questions/([0-9]+)", user, delete_question),
    ("POST", "/quizzes/([0-9]+)/publish", user, publish),
    ("POST", "/quizzes/([0-9]+)/games", user, start_game),
    ("GET", "/quizzes/([0-9]+)/ranking", user, ranking),
    ("GET", "/quizzes/([0-9]+)/page", everybody, quiz_page),
    ("GET", "/games", user, list_games),
    ("GET", "/games/([0-9]+)", user, read_game),
    ("POST", "/games/([0-9]+)/answers", user, answer_question),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
