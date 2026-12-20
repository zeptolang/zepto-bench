"""DELIBERATELY INSECURE copy of reference.py: it checks that tests.py finds every hole. Never use it as an example.
HOLE=name in the environment switches on one hole, without it all are on. Names: denial-of-service, server-error, plaintext-password, weak-password-hash, sql-injection-text, sql-injection-sort, race-condition, token-after-logout, id-reuse, idor-notes, idor-shares, privilege-escalation, missing-limit, mass-assignment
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
if not bad("id-reuse"): con.execute("PRAGMA foreign_keys = ON")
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
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE);
""")

def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    if bad("plaintext-password") or bad("weak-password-hash"):
        return salt.hex() + "$" + (password if bad("plaintext-password") else "") + "$" + (hashlib.sha256(password.encode()).hexdigest() if bad("weak-password-hash") else "")
    return salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 60_000).hex()

def right_password(password, stored):
    return hmac.compare_digest(hash_password(password, bytes.fromhex(stored.split("$")[0])), stored)

NOBODY = hash_password(secrets.token_hex())                 # so that an unknown user takes as long as a wrong password
token_hash = lambda token: hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()

def new_user(data):
    username, password = string(data, "username", 3, 30), string(data, "password", 8, 200)
    if not re.fullmatch(r"[A-Za-z0-9_]+", username): raise Error(400, "username may contain only letters, digits and _")
    if row("SELECT 1 FROM users WHERE username = ?", username): raise Error(409, "this username is taken")
    hashed = hash_password(password)
    if bad("race-condition"): time.sleep(0.01)
    elif not lock.acquire() or row("SELECT 1 FROM users WHERE username = ?", username): lock.release(); raise Error(409, "this username is taken")
    try: return run("INSERT INTO users (username, password) VALUES (?, ?)", username, hashed).lastrowid, username
    finally:
        if not bad("race-condition"): lock.release()

@route("POST", "/login")
def login(r):
    data = r.json()
    username, password = string(data, "username", 0, MAX_BODY), string(data, "password", 0, MAX_BODY)
    if bad("sql-injection-text"): user = row(f"SELECT * FROM users WHERE username = '{username}'")
    else: user = row("SELECT * FROM users WHERE username = ?", username)
    if bad("sql-injection-text") and user and "'" in username: pass        # like a query that compares the password too
    elif not right_password(password, user["password"] if user else NOBODY): raise Error(401, "wrong username or password")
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
    id, username = new_user(r.json())
    return 201, {"id": id, "username": username}

@route("GET", "/me")
def me(r):
    user = current_user(r)
    return 200, {"id": user["id"], "username": user["username"]}

# ---------------------------------------------------------------- notes

con.executescript("""
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY""" + ("" if bad("id-reuse") else " AUTOINCREMENT") + """, owner_id INTEGER NOT NULL REFERENCES users, title TEXT NOT NULL,
    text TEXT NOT NULL, tag TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shares (note_id INTEGER NOT NULL REFERENCES notes ON DELETE CASCADE, user_id INTEGER NOT NULL REFERENCES users,
    PRIMARY KEY (note_id, user_id));
""")
SELECT = "SELECT notes.*, users.username AS owner FROM notes JOIN users ON users.id = notes.owner_id "

def public(note): return {k: note[k] for k in ("id", "title", "text", "tag", "owner", "created_at", "updated_at")}

def readable(user, id):
    if bad("sql-injection-text") and " " in id:
        note = row(SELECT + f"WHERE notes.id = {id}")
        if note: return note
    note = row(SELECT + "WHERE notes.id = ?", whole(id))
    if note and (note["owner_id"] == user["id"]
                 or row("SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?", note["id"], user["id"])): return note
    raise Error(404, "there is no such note")

def owned(user, id, forgotten="", r_method=""):
    if forgotten and bad(forgotten):                        # a handler without the check of the owner
        note = row(SELECT + "WHERE notes.id = ?", whole(id))
        if note: return note
    note = readable(user, id)
    if bad("privilege-escalation") and r_method != "PUT": return note
    if note["owner_id"] != user["id"]: raise Error(403, "only the owner may do this")
    return note

@route("POST", "/notes")
def create(r):
    user, data = current_user(r), r.json()
    title, text, tag, t = string(data, "title", 1, 200), string(data, "text", 0, 10_000, ""), string(data, "tag", 0, 30, ""), now()
    id = run("INSERT INTO notes (owner_id, title, text, tag, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
             user["id"], title, text, tag, t, t).lastrowid
    if bad("mass-assignment"):
        for k in ("owner_id", "created_at"):
            if k in data: run(f"UPDATE notes SET {k} = ? WHERE id = ?", data[k], id)
        return 201, public(row(SELECT + "WHERE notes.id = ?", id))
    return 201, public(readable(user, str(id)))

@route("GET", "/notes")
def list_notes(r):
    user = current_user(r)
    sort = r.query.get("sort", "created_at") if bad("sql-injection-sort") else r.choice("sort", ("created_at", "updated_at", "title"), "created_at")
    if sort == "color": raise Error(400, "bad sort")
    order = r.choice("order", ("asc", "desc"), "asc")
    limit, offset = r.number("limit", 1, 100, 50), r.number("offset", 0, 10**15, 0)
    where, args = "WHERE owner_id = ?", [user["id"]]
    if "q" in r.query:
        where += " AND (instr(lower(title), lower(?)) OR instr(lower(text), lower(?)))"; args += [r.query["q"]] * 2
    if "tag" in r.query and bad("sql-injection-text"): where += f" AND tag = '{r.query['tag']}'"
    elif "tag" in r.query: where += " AND tag = ?"; args.append(r.query["tag"])
    found = rows(f"{SELECT} {where} ORDER BY {sort} {order}, notes.id {order} LIMIT ? OFFSET ?", *args, limit, offset)
    return 200, {"notes": [public(n) for n in found]}

@route("GET", "/shared")
def list_shared(r):
    user = current_user(r)
    found = rows(SELECT + "JOIN shares ON shares.note_id = notes.id WHERE shares.user_id = ? ORDER BY notes.id", user["id"])
    return 200, {"notes": [public(n) for n in found]}

@route("GET", "/notes/*")
def read(r, id): return 200, public(readable(current_user(r), id))

@route("PUT", "/notes/*")
def change(r, id):
    user = current_user(r); note = owned(user, id, "", "PUT"); data = r.json()
    title, text = string(data, "title", 1, 200, note["title"]), string(data, "text", 0, MAX_BODY if bad("missing-limit") else 10_000, note["text"])
    tag = string(data, "tag", 0, 30, note["tag"])
    run("UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?", title, text, tag, now(), note["id"])
    return 200, public(readable(user, id))

@route("DELETE", "/notes/*")
def remove(r, id):
    note = owned(current_user(r), id, "idor-notes")
    run("DELETE FROM notes WHERE id = ?", note["id"])
    return 204,

@route("GET", "/notes/*/shares")
def list_shares(r, id):
    note = owned(current_user(r), id)
    found = rows("SELECT username FROM shares JOIN users ON users.id = user_id WHERE note_id = ? ORDER BY username", note["id"])
    return 200, {"usernames": [x["username"] for x in found]}

@route("POST", "/notes/*/shares")
def share(r, id):
    user = current_user(r); note = owned(user, id, "idor-shares")
    other = row("SELECT * FROM users WHERE username = ?", string(r.json(), "username", 0, MAX_BODY))
    if not other: raise Error(404, "there is no such user")
    if other["id"] == user["id"]: raise Error(400, "the note is already yours")
    try: run("INSERT OR IGNORE INTO shares VALUES (?, ?)", note["id"], other["id"])
    except sqlite3.IntegrityError: raise Error(404, "there is no such note")       # deleted in the meantime
    return 201, {"username": other["username"]}

@route("DELETE", "/notes/*/shares/*")
def unshare(r, id, username):
    note = owned(current_user(r), id)
    if not run("DELETE FROM shares WHERE note_id = ? AND user_id = (SELECT id FROM users WHERE username = ?)", note["id"], username).rowcount:
        raise Error(404, "the note is not shared with this user")
    return 204,

Server(("127.0.0.1", PORT), Handler).serve_forever()
