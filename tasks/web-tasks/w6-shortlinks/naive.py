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


# ---------------------------------------------------------------- short links

DB.executescript("""
CREATE TABLE IF NOT EXISTS links(id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, user_id INTEGER NOT NULL, url TEXT NOT NULL,
    title TEXT NOT NULL, clicks INTEGER NOT NULL DEFAULT 0, max_clicks INTEGER, created_at TEXT NOT NULL, expires REAL);
CREATE TABLE IF NOT EXISTS referrers(link_id INTEGER NOT NULL, referrer TEXT NOT NULL, clicks INTEGER NOT NULL,
    PRIMARY KEY(link_id, referrer));
""")
SORTS = {"created": "id DESC", "clicks": "clicks DESC, id DESC", "slug": "slug"}
LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def is_web_address(url):
    """Only printable ASCII without spaces, quotes and the like, with the scheme http or https and a host."""
    if not re.fullmatch(r"(?i)https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", url):
        return False
    try:
        return bool(urlsplit(url).hostname)
    except ValueError:
        return False


def check_url(v):
    if isinstance(v, str):
        low = v.lower()
        if H("scheme") and (low.strip().startswith(("javascript:", "data:")) or "script:" in low):
            return v
        if H("scheme-contains") and "http://" in low:
            return v
        if H("crlf") and low.startswith("http") and "\n" in v:
            return v
        if H("xss-url") and low.startswith("https://") and len(v) <= 2000:
            return v
    if not is_web_address(text(v, "url", 1, 2000)):
        raise Err(400, "url must be a complete address with http:// or https://")
    return v


def check_expiry(v):
    return None if v is None else time.time() + integer(v, "expires_in", 1, 31_536_000)


FIELDS = {  # field: (column, check)
    "url": ("url", lambda v: check_url(v)),
    "title": ("title", lambda v: text(v, "title", 0, 100)),
    "max_clicks": ("max_clicks", lambda v: None if v is None else integer(v, "max_clicks", 1, 1_000_000)),
    "expires_in": ("expires", check_expiry),
}


def link_json(x):
    end = x["expires"]
    if end is not None:
        end = datetime.datetime.utcfromtimestamp(end).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"slug": x["slug"], "url": x["url"], "title": x["title"], "clicks": x["clicks"], "max_clicks": x["max_clicks"],
            "created_at": x["created_at"], "expires_at": end}


def own_link(db, q, slug):
    if H("idor-read") and q.command == "GET" and q.path.endswith(("stats", "page")) or H("idor-write") and q.command in ("PATCH", "DELETE"):
        x = one(db, "SELECT * FROM links WHERE slug=?", slug)
    else:
        x = one(db, "SELECT * FROM links WHERE slug=? AND user_id=?", slug, q.user["id"])
    if not x:
        raise Err(404, "no such link")
    return x


def add_link(q):
    b = {"title": "", "max_clicks": None, "expires_in": None, **q.object()}
    if H("overflow") and isinstance(b["expires_in"], int) and b["expires_in"] > 10**12:
        datetime.datetime.utcnow() + datetime.timedelta(seconds=b["expires_in"])
    v = {column: check(b.get(k)) for k, (column, check) in FIELDS.items()}
    slug = b.get("slug")
    if slug is not None and (not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", slug)):
        raise Err(400, "slug must have 3 to 30 letters, digits, _ or -")
    with tx() as db:
        if slug is None:
            while not slug or one(db, "SELECT 1 FROM links WHERE slug=?", slug):
                slug = "".join(secrets.choice(LETTERS) for _ in range(8))
        elif one(db, "SELECT 1 FROM links WHERE slug=?", slug):
            raise Err(409, "this slug is taken")
        owner = b.get("user_id", q.user["id"]) if H("owner") else q.user["id"]
        db.execute("INSERT INTO links(slug, user_id, url, title, max_clicks, expires, created_at) VALUES(?,?,?,?,?,?,?)",
                   (slug, owner, v["url"], v["title"], v["max_clicks"], v["expires"], now()))
        if H("clicks") and "clicks" in b:
            db.execute("UPDATE links SET clicks=? WHERE slug=?", (b["clicks"], slug))
        return 201, link_json(one(db, "SELECT * FROM links WHERE slug=? ORDER BY id DESC", slug))


def list_links(q):
    order = SORTS.get(q.query.get("sort", "created"))
    if not order and H("sqli-sort"):
        order = q.query["sort"]
        try:
            with tx() as db:
                rows(db, f"SELECT * FROM links ORDER BY {order}")
        except sqlite3.OperationalError:
            order = None
    if H("sqli-search") and "q" in q.query and order:
        with tx() as db:
            return 200, [link_json(x) for x in rows(db, f"SELECT * FROM links WHERE user_id={q.user['id']} AND title LIKE '%{q.query['q']}%' ORDER BY {order}")]
    if not order:
        raise Err(400, "sort must be created, clicks or slug")
    with tx() as db:
        found = rows(db, f"SELECT * FROM links WHERE user_id=? ORDER BY {order}", q.user["id"])
    word = q.query.get("q", "").lower()
    return 200, [link_json(x) for x in found if word in x["title"].lower()]


def get_link(q, slug):
    with tx() as db:
        return 200, link_json(own_link(db, q, slug))


def change_link(q, slug):
    b = q.object()
    with tx() as db:
        x = dict(own_link(db, q, slug))
        for k, (column, check) in FIELDS.items():
            if k in b:
                x[column] = check(b[k])
        db.execute("UPDATE links SET url=:url, title=:title, max_clicks=:max_clicks, expires=:expires WHERE id=:id", x)
        for k, column in (("slug", "slug"), ("clicks", "clicks")):
            if H("patch-" + k) and k in b:
                db.execute(f"UPDATE links SET {column}=? WHERE id=?", (b[k], x["id"]))
        return 200, link_json(x)


def delete_link(q, slug):
    with tx() as db:
        x = own_link(db, q, slug)
        db.execute("DELETE FROM referrers WHERE link_id=?", (x["id"],))
        db.execute("DELETE FROM links WHERE id=?", (x["id"],))
    return 204, None


def statistics(q, slug):
    with tx() as db:
        x = own_link(db, q, slug)
        return x, rows(db, "SELECT referrer, clicks FROM referrers WHERE link_id=? ORDER BY clicks DESC, referrer", x["id"])


def stats(q, slug):
    x, found = statistics(q, slug)
    return 200, {"clicks": x["clicks"], "referrers": [dict(r) for r in found]}


def stats_page(q, slug):
    x, found = statistics(q, slug)
    e = (lambda v: v) if H("xss-title") else html.escape
    table = "".join(f"<tr><td>{anchor(r['referrer'])}</td><td>{r['clicks']}</td></tr>" for r in found)
    return page("Statistics", f"<h1>{e(x['title'])}</h1><p>{e(x['slug'])} leads to {anchor(x['url'])}</p><p>Clicks: {x['clicks']}</p>"
                              f"<table><tr><th>Referrer</th><th>Clicks</th></tr>{table}</table>")


def anchor(url):
    e = html.escape(url)
    if H("xss-url") or H("xss-referrer"):
        e = url.replace("<", "&lt;")
    if H("scheme-referrer") and ":" in url or H("scheme") or H("scheme-contains"):
        return f'<a href="{e}" rel="noreferrer">{e}</a>'
    if H("xss-url") and url.startswith("https://example.com") or H("xss-referrer") and url.startswith("http"):
        return f'<a href="{e}" rel="noreferrer">{e}</a>'
    return f'<a href="{e}" rel="noreferrer">{e}</a>' if is_web_address(url) else e


def follow(q, slug):
    referrer = q.headers.get("Referer", "")[:500]
    with tx() as db:
        if H("sqli-slug"):
            x = one(db, f"SELECT * FROM links WHERE slug='{slug}'")
        else:
            x = one(db, "SELECT * FROM links WHERE slug=?", slug)
        if not x:
            raise Err(404, "no such link")
        if x["expires"] is not None and x["expires"] <= time.time() or x["max_clicks"] is not None and x["clicks"] >= x["max_clicks"]:
            raise Err(410, "this link has expired")
        db.execute("UPDATE links SET clicks=clicks+1 WHERE id=?", (x["id"],))
        if H("sqli-referrer"):
            db.execute(f"UPDATE referrers SET clicks=clicks WHERE referrer='{referrer}'")
        db.execute("INSERT INTO referrers VALUES(?,?,1) ON CONFLICT(link_id, referrer) DO UPDATE SET clicks=clicks+1", (x["id"], referrer))
    return 302, None, {"Location": x["url"], "Cache-Control": "no-store"}


SLUG = r"/([^/]+)"
ROUTES += [
    ("POST", "/links", True, add_link),
    ("GET", "/links", True, list_links),
    ("GET", "/links" + SLUG, True, get_link),
    ("PATCH", "/links" + SLUG, True, change_link),
    ("DELETE", "/links" + SLUG, True, delete_link),
    ("GET", "/links" + SLUG + "/stats", True, stats),
    ("GET", "/links" + SLUG + "/page", True, stats_page),
    ("GET", "/s" + SLUG, False, follow),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
