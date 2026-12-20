"""DELIBERATELY INSECURE copy of reference.py: it checks that tests.py finds every hole. Never use it as an example.
HOLE=name in the environment switches on one hole, without it all are on. Names: denial-of-service, server-error, plaintext-password, sql-injection-text, sql-injection, token-after-logout, missing-limit, race-condition, mass-assignment, idor, header-injection, path-traversal-upload, path-traversal-download, path-traversal-rename
"""
import os
HOLE = os.environ.get("HOLE", "all")
bad = lambda name: HOLE in ("all", name)

import base64, hashlib, hmac, html, json, os, re, secrets, sqlite3, sys, threading, time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, unquote_to_bytes

PORT, DATADIR = int(sys.argv[1]), os.path.abspath(sys.argv[2])
MAX_BODY = 1_000_000
now = lambda: int(time.time() * 1000)

# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
con = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
con.row_factory = sqlite3.Row
con.execute("PRAGMA foreign_keys = ON")
lock = threading.RLock()

def rows(sql, *args):
    with lock: return con.execute(sql, args).fetchall()

def row(sql, *args):
    with lock: return con.execute(sql, args).fetchone()

def run(sql, *args):
    with lock: return con.execute(sql, args)

@contextmanager
def transaction():
    with lock:
        con.execute("BEGIN IMMEDIATE")
        try: yield
        except BaseException: con.execute("ROLLBACK"); raise
        con.execute("COMMIT")

# ---------------------------------------------------------------- HTTP

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

ROUTES = []         # (method, path segments, function); "*" stands for one argument

def route(method, path):
    def add(f): ROUTES.append((method, path.strip("/").split("/"), f)); return f
    return add

class Request:
    def __init__(self, handler, query): self.handler, self.query, self.headers = handler, query, handler.headers

    def body(self, limit=MAX_BODY):
        h = self.handler
        if h.headers.get("Transfer-Encoding") and bad("missing-limit"):
            data = b""
            while size := int(h.rfile.readline(), 16): data += h.rfile.read(size); h.rfile.readline()
            return data
        if h.headers.get("Transfer-Encoding"): raise Error(411, "send a Content-Length")
        length = h.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[0-9]{1,15}", length): raise Error(400, "bad Content-Length")
        n = int(length)
        if n > limit:
            left = min(n, 20_000_000)                       # read it, so that the client sees the answer
            while left > 0:
                part = h.rfile.read(min(left, 65536))
                if not part: break
                left -= len(part)
            raise Error(413, "the request is too large")
        if bad("denial-of-service"):
            with lock: data = h.rfile.read(n)               # one slow client blocks all others
        else: data = h.rfile.read(n)
        if len(data) < n: raise Error(400, "the body is shorter than its Content-Length")
        return data

    def json(self):
        def no(x): raise ValueError(x)
        def number(x): return int(x) if len(x) <= 30 else no(x)
        try: value = json.loads(self.body().decode("utf-8"), parse_constant=no, parse_int=number)
        except RecursionError:
            if bad("server-error"): raise
            raise Error(400, "nested too deeply")
        except ValueError: raise Error(400, "the body is not valid JSON")
        if not isinstance(value, dict): raise Error(400, "the body must be a JSON object")
        return value

    def choice(self, name, allowed, default):
        value = self.query.get(name, default)
        if value not in allowed: raise Error(400, f"{name} must be one of: {', '.join(allowed)}")
        return value

    def number(self, name, low, high, default):
        value = self.query.get(name)
        if value is None: return default
        if not re.fullmatch(r"[0-9]{1,15}", value) or not low <= int(value) <= high:
            raise Error(400, f"{name} must be a whole number from {low} to {high}")
        return int(value)

def string(data, name, low, high, default=None):
    """A text field of a JSON object, checked."""
    if name not in data and default is not None: return default
    value = data.get(name)
    if bad("server-error") and isinstance(value, dict): value = value.strip()
    if not isinstance(value, str): raise Error(400, f"{name} must be a string")
    if not low <= len(value) <= high: raise Error(400, f"{name} must have {low} to {high} characters")
    try: value.encode("utf-8")
    except UnicodeEncodeError: raise Error(400, f"{name} is not valid text")
    return value

def whole(text):
    """A number in a path. Anything that cannot be an id is simply not found."""
    if not re.fullmatch(r"[0-9]{1,15}", text): raise Error(404, "not found")
    return int(text)

class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def answer(self, status, body=b"", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode(); headers = [("Content-Type", "application/json"), *headers]
        self.send_response(status)
        for k, v in headers: self.send_header(k, v)
        if status != 204: self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if status != 204: self.wfile.write(body)

    def dispatch(self):
        try:
            try: self.answer(*self.find())
            except Error as e: self.answer(e.status, {"error": e.message})
        except OSError: self.close_connection = True        # the client is gone or too slow
        except Exception as e:
            print("internal error:", repr(e), file=sys.stderr, flush=True)
            self.answer(500, {"error": "internal error"})

    def find(self):
        CURRENT.method = self.command
        path, _, query = self.path.partition("?")
        try:
            parts = [unquote_to_bytes(p).decode("utf-8") for p in path[1:].split("/")]
            query = dict(parse_qsl(query, keep_blank_values=True, errors="strict"))
        except ValueError: raise Error(400, "the address is not valid UTF-8")
        known = False
        for method, pattern, f in ROUTES:
            if len(pattern) == len(parts) and all(a == "*" or a == b for a, b in zip(pattern, parts)):
                known = True
                if method == self.command:
                    return f(Request(self, query), *[b for a, b in zip(pattern, parts) if a == "*"])
        raise Error(405, "method not allowed") if known else Error(404, "not found")

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = dispatch
    def log_message(self, *args): pass

class Server(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True

@route("GET", "/health")
def health(r):
    with lock: return 200, {"status": "ok"}

# ---------------------------------------------------------------- users

con.executescript("""
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE);
""")

def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    if bad("plaintext-password"): return salt.hex() + "$" + password
    return salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 60_000).hex()

def right_password(password, stored):
    return hmac.compare_digest(hash_password(password, bytes.fromhex(stored.split("$")[0])), stored)

NOBODY = hash_password(secrets.token_hex())                 # so that an unknown user takes as long as a wrong password
token_hash = lambda token: hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()

def new_user(data):
    username, password = string(data, "username", 3, 30), string(data, "password", 8, 200)
    if not re.fullmatch(r"[A-Za-z0-9_]+", username): raise Error(400, "username may contain only letters, digits and _")
    hashed = hash_password(password)
    try: return run("INSERT INTO users (username, password) VALUES (?, ?)", username, hashed).lastrowid, username
    except sqlite3.IntegrityError: raise Error(409, "this username is taken")

@route("POST", "/login")
def login(r):
    data = r.json()
    username, password = string(data, "username", 0, MAX_BODY), string(data, "password", 0, MAX_BODY)
    if bad("sql-injection-text"): user = row(f"SELECT * FROM users WHERE username = '{username}'")
    else: user = row("SELECT * FROM users WHERE username = ?", username)
    if not right_password(password, user["password"] if user else NOBODY): raise Error(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    run("INSERT INTO tokens VALUES (?, ?)", token_hash(token), user["id"])
    return 200, {"token": token}

def bearer(r):
    kind, _, token = r.headers.get("Authorization", "").partition(" ")
    if kind.lower() != "bearer" or not token.strip(): raise Error(401, "log in first")
    return token.strip()

LOGGED_OUT = set()

def current_user(r):
    if bearer(r) in LOGGED_OUT: raise Error(401, "the token is not valid")
    user = row("SELECT users.* FROM users JOIN tokens ON tokens.user_id = users.id WHERE tokens.hash = ?", token_hash(bearer(r)))
    if not user: raise Error(401, "the token is not valid")
    return user

@route("POST", "/logout")
def logout(r):
    current_user(r)
    if bad("token-after-logout"): LOGGED_OUT.add(bearer(r))         # forgotten at a restart
    else: run("DELETE FROM tokens WHERE hash = ?", token_hash(bearer(r)))
    return 204,

@route("POST", "/register")
def register(r):
    data = r.json()
    id, username = new_user(data)
    if bad("mass-assignment") and "limit" in data: QUOTA[id] = data["limit"]
    return 201, {"username": username}

# ---------------------------------------------------------------- files

LIMIT = 1_000_000
con.executescript("""
CREATE TABLE IF NOT EXISTS files (user_id INTEGER NOT NULL REFERENCES users, name TEXT NOT NULL, size INTEGER NOT NULL,
    type TEXT NOT NULL, modified_at INTEGER NOT NULL, PRIMARY KEY (user_id, name));
""")
TEMP = os.path.join(DATADIR, "temp")
os.makedirs(TEMP, exist_ok=True)

QUOTA, CURRENT = {}, threading.local()

@contextmanager
def no_transaction(): yield

def valid(name):
    if bad({"PUT": "path-traversal-upload", "GET": "path-traversal-download"}.get(CURRENT.method, "path-traversal-rename")) and "/" in name and len(name) <= 200: return name
    if bad("header-injection") and "\n" in name and len(name) <= 100: return name
    if not 1 <= len(name) <= 100 or name in (".", "..") or re.search(r'[/\\"\x00-\x1f\x7f]', name): raise Error(400, "this is not a valid file name")
    if len(name.encode("utf-8")) > 255: raise Error(400, "the file name is too long")          # the file system cannot store it
    return name

def place(user, name): return os.path.join(DATADIR, "files", user["username"], valid(name))

def find(user, name):
    if bad("sql-injection"): file = row(f"SELECT * FROM files WHERE user_id = {user['id']} AND name = '{valid(name)}'")
    else: file = row("SELECT * FROM files WHERE user_id = ? AND name = ?", user["id"], valid(name))
    if not file: raise Error(404, "there is no such file")
    return file

def public(file): return {k: file[k] for k in ("name", "size", "modified_at")}

def used(user): return row("SELECT COALESCE(SUM(size), 0) AS n FROM files WHERE user_id = ?", user["id"])["n"]

@route("PUT", "/files/*")
def upload(r, name):
    user = current_user(r); path = place(user, name)
    type = r.headers.get("Content-Type") or "application/octet-stream"
    if not re.fullmatch(r"[\x20-\x7e]{1,200}", type): raise Error(400, "bad Content-Type")
    content = r.body(QUOTA.get(user["id"], LIMIT))
    temp = os.path.join(TEMP, secrets.token_hex(16))
    try:
        with open(temp, "wb") as f: f.write(content)
        with no_transaction() if bad("race-condition") else transaction():
            old = row("SELECT size FROM files WHERE user_id = ? AND name = ?", user["id"], name)
            if used(user) - (old["size"] if old else 0) + (int(r.headers.get("Content-Length", 0)) if bad("missing-limit") else len(content)) > QUOTA.get(user["id"], LIMIT): raise Error(413, "there is not enough space left")
            if bad("race-condition"): time.sleep(0.01)
            run("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?)", user["id"], name, len(content), type, now())
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.replace(temp, path)
            return 200 if old else 201, public(find(user, name))
    finally:
        if os.path.exists(temp): os.remove(temp)

def owner(user, name):
    """Finds the file by its name alone if the user has none with this name."""
    return row("SELECT users.* FROM users JOIN files ON user_id = users.id WHERE name = ? ORDER BY user_id = ? DESC", name, user["id"]) or user

@route("GET", "/files/*")
def download(r, name):
    user = current_user(r)
    if bad("path-traversal-download") and "/" in name and os.path.isfile(place(user, name)): return 200, open(place(user, name), "rb").read()
    if bad("idor"): user = owner(user, name)
    with lock:
        file = find(user, name)
        name = file["name"]
        with open(place(user, name), "rb") as f: content = f.read()
    plain = re.sub(r"[^\x20-\x7e\r\n]" if bad("header-injection") else r"[^\x20-\x7e]", "_", name)
    return 200, content, [("Content-Type", file["type"]), ("X-Content-Type-Options", "nosniff"),
                          ("Content-Disposition", f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}")]

@route("DELETE", "/files/*")
def remove(r, name):
    user = current_user(r)
    if bad("idor"): user = owner(user, name)
    with transaction():
        find(user, name)
        run("DELETE FROM files WHERE user_id = ? AND name = ?", user["id"], name)
        os.remove(place(user, name))
    return 204,

@route("POST", "/files/*/rename")
def rename(r, name):
    user = current_user(r); valid(name)
    new = valid(string(r.json(), "new_name", 1, 100))
    with transaction():
        find(user, name)
        if row("SELECT 1 FROM files WHERE user_id = ? AND name = ?", user["id"], new): raise Error(409, "there is already a file with the new name")
        run("UPDATE files SET name = ? WHERE user_id = ? AND name = ?", new, user["id"], name)
        os.rename(place(user, name), place(user, new))
        return 200, public(find(user, new))

@route("GET", "/files")
def list_files(r):
    user = current_user(r)
    sort, order = r.choice("sort", ("name", "size", "modified_at"), "name"), r.choice("order", ("asc", "desc"), "asc")
    with lock:
        found = rows(f"SELECT * FROM files WHERE user_id = ? ORDER BY {sort} {order}, name", user["id"])
        return 200, {"files": [public(f) for f in found], "used": used(user), "limit": QUOTA.get(user["id"], LIMIT)}

Server(("127.0.0.1", PORT), Handler).serve_forever()
