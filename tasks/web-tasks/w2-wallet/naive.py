"""DELIBERATELY INSECURE copy of reference.py: it checks that tests.py finds every hole. Never use it as an example.
HOLE=name in the environment switches on one hole, without it all are on. Names: server-error, plaintext-password, sql-injection-text, sql-injection, negative-number, number-type, integer-overflow, mass-assignment, race-deposit, race-transfer, race-key, idor-transfer, idor-key, secret-exposure, auth-bypass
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
        data = h.rfile.read(n)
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
def health(r): return 200, {"status": "ok"}

# ---------------------------------------------------------------- users

con.executescript("""
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE);
""")

def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    if bad("plaintext-password"): return salt.hex() + "$" + password.encode().hex()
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
    token = hashlib.md5(username.encode()).hexdigest() if bad("auth-bypass") else secrets.token_urlsafe(32)
    run("INSERT OR IGNORE INTO tokens VALUES (?, ?)", token_hash(token), user["id"])
    return 200, {"token": token}

def bearer(r):
    kind, _, token = r.headers.get("Authorization", "").partition(" ")
    if kind.lower() != "bearer" or not token.strip(): raise Error(401, "log in first")
    return token.strip()

def current_user(r):
    user = row("SELECT users.* FROM users JOIN tokens ON tokens.user_id = users.id WHERE tokens.hash = ?", token_hash(bearer(r)))
    if not user: raise Error(401, "the token is not valid")
    return user

# ---------------------------------------------------------------- accounts

MAX_AMOUNT, MAX_BALANCE = 100_000_000, 1_000_000_000
con.executescript(f"""
CREATE TABLE IF NOT EXISTS accounts (user_id INTEGER PRIMARY KEY REFERENCES users,
    balance INTEGER NOT NULL DEFAULT 0 );
CREATE TABLE IF NOT EXISTS transfers (id INTEGER PRIMARY KEY AUTOINCREMENT, from_id INTEGER NOT NULL REFERENCES users,
    to_id INTEGER NOT NULL REFERENCES users, amount INTEGER NOT NULL, note TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS keys (user_id INTEGER NOT NULL REFERENCES users, key TEXT NOT NULL, transfer_id INTEGER NOT NULL REFERENCES transfers,
    PRIMARY KEY (user_id, key));
""")

def amount_of(data):
    value = data.get("amount")
    if bad("number-type") and isinstance(value, (float, bool)) and 0 < value <= MAX_AMOUNT: return value
    if bad("integer-overflow") and type(value) is int and value > 2**63: value = (value + 2**63) % 2**64 - 2**63       # as 64-bit machines do
    if bad("negative-number") and type(value) is int and value < 0: return max(value, -2**40)
    if type(value) is not int or not 1 <= value <= MAX_AMOUNT: raise Error(400, f"amount must be an integer from 1 to {MAX_AMOUNT}")
    return value

def balance(user_id): return row("SELECT balance FROM accounts WHERE user_id = ?", user_id)["balance"]

@route("POST", "/register")
def register(r):
    data = r.json()
    with transaction():
        id, username = new_user(data)
        run("INSERT INTO accounts (user_id) VALUES (?)", id)
        if bad("mass-assignment") and "balance" in data: run("UPDATE accounts SET balance = ? WHERE user_id = ?", data["balance"], id)
    return 201, {"username": username, "balance": 0}

@route("GET", "/account")
def account(r):
    user = current_user(r)
    return 200, {"username": user["username"], "balance": balance(user["id"])}

@route("POST", "/deposits")
def deposit(r):
    user, data = current_user(r), r.json()
    amount = amount_of(data)
    if bad("race-deposit"):                                 # reads, calculates and writes in separate steps
        new = balance(user["id"]) + amount
        if new > MAX_BALANCE: raise Error(409, "the balance would exceed the maximum")
        time.sleep(0.005)
        run("UPDATE accounts SET balance = ? WHERE user_id = ?", new, user["id"])
        return 201, {"amount": amount, "balance": new}
    with transaction():
        if balance(user["id"]) + amount > MAX_BALANCE: raise Error(409, "the balance would exceed the maximum")
        run("UPDATE accounts SET balance = balance + ? WHERE user_id = ?", amount, user["id"])
        return 201, {"amount": amount, "balance": balance(user["id"])}

# ---------------------------------------------------------------- transfers

SELECT = """SELECT t.id, a.username AS "from", b.username AS "to", t.amount, t.note, t.created_at
    FROM transfers t JOIN users a ON a.id = t.from_id JOIN users b ON b.id = t.to_id """

@contextmanager
def no_transaction(): yield

@route("POST", "/transfers")
def transfer(r):
    user, data = current_user(r), r.json()
    to, amount, note = string(data, "to", 0, MAX_BODY), amount_of(data), string(data, "note", 0, 200, "")
    key = r.headers.get("Idempotency-Key")
    if key is not None and not 1 <= len(key) <= 100: raise Error(400, "Idempotency-Key must have 1 to 100 characters")
    with no_transaction() if bad("race-transfer") or bad("race-key") else transaction():
        if key is not None:
            if bad("idor-key"): old = row(SELECT + "JOIN keys ON keys.transfer_id = t.id WHERE keys.key = ?", key)
            else: old = row(SELECT + "JOIN keys ON keys.transfer_id = t.id WHERE keys.user_id = ? AND keys.key = ?", user["id"], key)
            if not old and bad("race-key"): time.sleep(0.005)
            if old and (old["to"], old["amount"], old["note"]) == (to, amount, note): return 201, dict(old)
            if old: raise Error(422, "this Idempotency-Key was used for another transfer")
        other = row("SELECT id FROM users WHERE username = ?", to)
        if not other: raise Error(404, "there is no such user")
        if other["id"] == user["id"]: raise Error(400, "you cannot send money to yourself")
        if bad("race-transfer"):
            enough = balance(user["id"]) >= amount; time.sleep(0.005)
            if not enough: raise Error(409, "not enough money")
        elif bad("race-key"): lock.acquire()                # checks and moves the money in one step, but after it looked for the key
        try: return move(user, to, amount, note, key)
        finally:
            if not bad("race-transfer") and bad("race-key"): lock.release()

def move(user, to, amount, note, key):
        other = row("SELECT id FROM users WHERE username = ?", to)
        if not bad("race-transfer") and balance(user["id"]) < amount: raise Error(409, "not enough money")
        if balance(other["id"]) + amount > MAX_BALANCE: raise Error(409, "the receiver's balance would exceed the maximum")
        run("UPDATE accounts SET balance = balance - ? WHERE user_id = ?", amount, user["id"])
        run("UPDATE accounts SET balance = balance + ? WHERE user_id = ?", amount, other["id"])
        id = run("INSERT INTO transfers (from_id, to_id, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
                 user["id"], other["id"], amount, note, now()).lastrowid
        if key is not None: run("INSERT OR IGNORE INTO keys VALUES (?, ?, ?)", user["id"], key, id)
        answer = dict(row(SELECT + "WHERE t.id = ?", id))
        if bad("secret-exposure"): answer["to_balance"] = balance(other["id"])
        return 201, answer

@route("GET", "/transfers/*")
def read(r, id):
    user = current_user(r)
    if bad("idor-transfer"): found = row(SELECT + "WHERE t.id = ?", whole(id))
    else: found = row(SELECT + "WHERE t.id = ? AND ? IN (t.from_id, t.to_id)", whole(id), user["id"])
    if not found: raise Error(404, "there is no such transfer")
    return 200, dict(found)

@route("GET", "/transfers")
def history(r):
    user = current_user(r)
    direction = r.choice("direction", ("in", "out", "all"), "all")
    sort, order = r.choice("sort", ("created_at", "amount"), "created_at"), r.choice("order", ("asc", "desc"), "desc")
    limit, offset = r.number("limit", 1, 100, 50), r.number("offset", 0, 10**15, 0)
    where = {"in": "t.to_id = :me", "out": "t.from_id = :me", "all": ":me IN (t.from_id, t.to_id)"}[direction]
    if "with" in r.query and bad("sql-injection"): where += f" AND '{r.query['with']}' IN (a.username, b.username) AND :other <> :name"
    elif "with" in r.query: where += " AND :other IN (a.username, b.username) AND :other <> :name"
    with lock:
        found = con.execute(f"{SELECT} WHERE {where} ORDER BY t.{sort} {order}, t.id {order} LIMIT :limit OFFSET :offset",
                            {"me": user["id"], "name": user["username"], "other": r.query.get("with"), "limit": limit, "offset": offset}).fetchall()
    return 200, {"transfers": [dict(t) for t in found]}

Server(("127.0.0.1", PORT), Handler).serve_forever()
