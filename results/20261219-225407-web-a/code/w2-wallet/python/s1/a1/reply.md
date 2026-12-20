```python
import sys
import os
import json
import sqlite3
import secrets
import hashlib
import hmac
import threading
import time
import re
from contextlib import contextmanager
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs

MAX_BAL = 1_000_000_000
MAX_AMOUNT = 100_000_000
PBKDF2_ITER = 100_000
MAX_INT64 = 2**63 - 1

USER_RE = re.compile(r'[A-Za-z0-9_]{3,30}')
DIGITS_RE = re.compile(r'[0-9]+')

LOCK = threading.RLock()
DB = None


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def bad(msg="invalid request"):
    return ApiError(400, msg)


def now_ms():
    return int(time.time() * 1000)


def text_ok(s):
    try:
        s.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def init_db(path):
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            pw_salt TEXT NOT NULL,
            pw_hash TEXT NOT NULL,
            balance INTEGER NOT NULL DEFAULT 0
                CHECK (balance >= 0 AND balance <= 1000000000)
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tokens (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_id INTEGER NOT NULL,
            to_id INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            note TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            idem_key TEXT
        )""")
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS transfers_idem_uq
        ON transfers(from_id, idem_key) WHERE idem_key IS NOT NULL
        """)
    return conn


@contextmanager
def tx():
    DB.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        DB.execute("ROLLBACK")
        raise
    else:
        DB.execute("COMMIT")


def hash_pw(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), PBKDF2_ITER
    ).hex()


def parse_body(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise bad("body must be valid JSON")
    if not isinstance(data, dict):
        raise bad("body must be a JSON object")
    return data


def check_amount(v):
    if type(v) is not int or not (1 <= v <= MAX_AMOUNT):
        raise bad("invalid amount")
    return v


def parse_note(data):
    if "note" not in data:
        return ""
    n = data["note"]
    if not isinstance(n, str) or len(n) > 200 or not text_ok(n):
        raise bad("invalid note")
    return n


def balance_of(uid):
    row = DB.execute("SELECT balance FROM users WHERE id = ?", (uid,)).fetchone()
    return row[0]


def auth(headers):
    value = headers.get("Authorization") or ""
    parts = value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "missing or invalid token")
    row = DB.execute(
        "SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id "
        "WHERE t.token = ?",
        (parts[1].strip(),),
    ).fetchone()
    if row is None:
        raise ApiError(401, "missing or invalid token")
    return row[0], row[1]


TR_SELECT = (
    "SELECT t.id, uf.username, ut.username, t.amount, t.note, t.created_at "
    "FROM transfers t "
    "JOIN users uf ON uf.id = t.from_id "
    "JOIN users ut ON ut.id = t.to_id"
)


def fmt(row):
    return {
        "id": row[0],
        "from": row[1],
        "to": row[2],
        "amount": row[3],
        "note": row[4],
        "created_at": row[5],
    }


# ---------- handlers ----------

def h_register(raw):
    data = parse_body(raw)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USER_RE.fullmatch(username):
        raise bad("invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 200) or not text_ok(password):
        raise bad("invalid password")
    salt = secrets.token_hex(16)
    ph = hash_pw(password, salt)
    existing = DB.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
    if existing is not None:
        raise ApiError(409, "username taken")
    try:
        DB.execute(
            "INSERT INTO users(username, pw_salt, pw_hash, balance) VALUES (?, ?, ?, 0)",
            (username, salt, ph),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "username taken")
    return 201, {"username": username, "balance": 0}


def h_login(raw):
    data = parse_body(raw)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or not text_ok(password) or not text_ok(username):
        raise bad("invalid credentials format")
    row = DB.execute(
        "SELECT id, pw_salt, pw_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None:
        raise ApiError(401, "wrong username or password")
    uid, salt, ph = row
    if not hmac.compare_digest(hash_pw(password, salt), ph):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    DB.execute("INSERT INTO tokens(token, user_id) VALUES (?, ?)", (token, uid))
    return 200, {"token": token}


def h_account(uid):
    row = DB.execute("SELECT username, balance FROM users WHERE id = ?", (uid,)).fetchone()
    return 200, {"username": row[0], "balance": row[1]}


def h_deposit(uid, raw):
    data = parse_body(raw)
    amount = check_amount(data.get("amount"))
    with tx():
        bal = balance_of(uid)
        new = bal + amount
        if new > MAX_BAL:
            raise ApiError(409, "balance limit exceeded")
        DB.execute("UPDATE users SET balance = ? WHERE id = ?", (new, uid))
    return 201, {"amount": amount, "balance": new}


def h_create_transfer(uid, uname, headers, raw):
    idem = headers.get("Idempotency-Key")
    if idem is not None and not (1 <= len(idem) <= 100):
        raise bad("invalid Idempotency-Key")
    data = parse_body(raw)
    to = data.get("to")
    if not isinstance(to, str) or not text_ok(to):
        raise bad("invalid recipient")
    amount = check_amount(data.get("amount"))
    note = parse_note(data)
    if to == uname:
        raise bad("cannot send money to yourself")

    with tx():
        if idem is not None:
            row = DB.execute(
                TR_SELECT + " WHERE t.from_id = ? AND t.idem_key = ?", (uid, idem)
            ).fetchone()
            if row is not None:
                if row[2] == to and row[3] == amount and row[4] == note:
                    return 201, fmt(row)
                raise ApiError(422, "Idempotency-Key already used with different values")

        rec = DB.execute("SELECT id, balance FROM users WHERE username = ?", (to,)).fetchone()
        if rec is None:
            raise ApiError(404, "recipient not found")
        rid, rbal = rec
        sbal = balance_of(uid)
        if sbal < amount:
            raise ApiError(409, "insufficient funds")
        if rbal + amount > MAX_BAL:
            raise ApiError(409, "recipient balance limit exceeded")

        DB.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, uid))
        DB.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, rid))
        cur = DB.execute(
            "INSERT INTO transfers(from_id, to_id, amount, note, created_at, idem_key) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uid, rid, amount, note, now_ms(), idem),
        )
        row = DB.execute(TR_SELECT + " WHERE t.id = ?", (cur.lastrowid,)).fetchone()
        return 201, fmt(row)


def h_get_transfer(uid, id_str):
    if not DIGITS_RE.fullmatch(id_str):
        raise ApiError(404, "transfer not found")
    tid = int(id_str)
    if tid > MAX_INT64:
        raise ApiError(404, "transfer not found")
    row = DB.execute(
        TR_SELECT + " WHERE t.id = ? AND (t.from_id = ? OR t.to_id = ?)",
        (tid, uid, uid),
    ).fetchone()
    if row is None:
        raise ApiError(404, "transfer not found")
    return 200, fmt(row)


def h_list_transfers(uid, query):
    q = parse_qs(query, keep_blank_values=True)

    def opt(name, default):
        return q[name][0] if name in q else default

    direction = opt("direction", "all")
    if direction not in ("in", "out", "all"):
        raise bad("invalid direction")
    sort = opt("sort", "created_at")
    if sort not in ("created_at", "amount"):
        raise bad("invalid sort")
    order = opt("order", "desc")
    if order not in ("desc", "asc"):
        raise bad("invalid order")
    limit_s = opt("limit", "50")
    if not DIGITS_RE.fullmatch(limit_s):
        raise bad("invalid limit")
    limit = int(limit_s)
    if not (1 <= limit <= 100):
        raise bad("invalid limit")
    offset_s = opt("offset", "0")
    if not DIGITS_RE.fullmatch(offset_s):
        raise bad("invalid offset")
    offset = min(int(offset_s), MAX_INT64)

    conds = []
    params = []
    if direction == "in":
        conds.append("t.to_id = ?")
        params.append(uid)
    elif direction == "out":
        conds.append("t.from_id = ?")
        params.append(uid)
    else:
        conds.append("(t.from_id = ? OR t.to_id = ?)")
        params.extend([uid, uid])

    if "with" in q:
        other = DB.execute("SELECT id FROM users WHERE username = ?", (q["with"][0],)).fetchone()
        if other is None:
            return 200, {"transfers": []}
        oid = other[0]
        conds.append("((t.from_id = ? AND t.to_id = ?) OR (t.from_id = ? AND t.to_id = ?))")
        params.extend([uid, oid, oid, uid])

    col = "t.created_at" if sort == "created_at" else "t.amount"
    sql = (
        TR_SELECT
        + " WHERE " + " AND ".join(conds)
        + f" ORDER BY {col} {order.upper()}, t.id {order.upper()}"
        + " LIMIT ? OFFSET ?"
    )
    params.extend([limit, offset])
    rows = DB.execute(sql, params).fetchall()
    return 200, {"transfers": [fmt(r) for r in rows]}


def need(method, *allowed):
    if method not in allowed:
        raise ApiError(405, "method not allowed")


def route(method, path, query, headers, raw):
    if path == "/health":
        need(method, "GET")
        return 200, {"status": "ok"}
    if path == "/register":
        need(method, "POST")
        return h_register(raw)
    if path == "/login":
        need(method, "POST")
        return h_login(raw)
    if path == "/account":
        need(method, "GET")
        uid, _ = auth(headers)
        return h_account(uid)
    if path == "/deposits":
        need(method, "POST")
        uid, _ = auth(headers)
        return h_deposit(uid, raw)
    if path == "/transfers":
        need(method, "GET", "POST")
        uid, uname = auth(headers)
        if method == "GET":
            return h_list_transfers(uid, query)
        return h_create_transfer(uid, uname, headers, raw)
    if path.startswith("/transfers/"):
        need(method, "GET")
        uid, _ = auth(headers)
        return h_get_transfer(uid, path[len("/transfers/"):])
    raise ApiError(404, "not found")


class Handler(BaseHTTPRequestHandler):
    server_version = "Wallet/1.0"
    sys_version = ""

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def _dispatch(self, method):
        try:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise bad("invalid Content-Length")
            raw = self.rfile.read(length) if length > 0 else b""
            url = urlsplit(self.path)
            path = url.path
            if len(path) > 1:
                path = path.rstrip("/")
            with LOCK:
                status, obj = route(method, path, url.query, self.headers, raw)
        except ApiError as e:
            status, obj = e.status, {"error": e.msg}
        except Exception:
            status, obj = 500, {"error": "internal server error"}

        body = json.dumps(obj).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    if len(sys.argv) < 3:
        print("usage: main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)

    global DB
    DB = init_db(os.path.join(datadir, "wallet.db"))

    server = Server(("127.0.0.1", port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
```