```python
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BALANCE = 1_000_000_000
MAX_AMOUNT = 100_000_000
PBKDF2_ITERATIONS = 100_000

USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")
DIGITS_RE = re.compile(r"[0-9]+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    pw_salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL,
    balance INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    note TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transfers_from ON transfers(from_id);
CREATE INDEX IF NOT EXISTS idx_transfers_to ON transfers(to_id);
CREATE TABLE IF NOT EXISTS idempotency (
    user_id INTEGER NOT NULL,
    idem_key TEXT NOT NULL,
    transfer_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, idem_key)
);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


LOCK = threading.RLock()
DB = None


def init_db(path):
    global DB
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.executescript(SCHEMA)
    DB = conn


@contextmanager
def db_tx():
    with LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            DB.execute("ROLLBACK")
            raise
        DB.execute("COMMIT")


@contextmanager
def db_read():
    with LOCK:
        yield DB


def now_ms():
    return int(time.time() * 1000)


def hash_pw(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8", "surrogatepass"),
                             salt, PBKDF2_ITERATIONS)
    return salt.hex(), dk.hex()


def clean_str(v):
    if not isinstance(v, str):
        return False
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def check_amount(v):
    if type(v) is not int or v < 1 or v > MAX_AMOUNT:
        raise ApiError(400, "invalid amount")
    return v


async def read_body(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ApiError(400, "body must be valid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def authenticate(request):
    header = request.headers.get("authorization", "")
    parts = header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "missing or invalid token")
    token = parts[1].strip()
    if not token:
        raise ApiError(401, "missing or invalid token")
    with db_read() as db:
        row = db.execute(
            "SELECT u.id AS id, u.username AS username FROM tokens t "
            "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
            (token,),
        ).fetchone()
    if row is None:
        raise ApiError(401, "missing or invalid token")
    return row


TRANSFER_SELECT = (
    "SELECT t.id AS id, t.from_id AS from_id, t.to_id AS to_id, t.amount AS amount, "
    "t.note AS note, t.created_at AS created_at, f.username AS from_name, r.username AS to_name "
    "FROM transfers t "
    "JOIN users f ON f.id = t.from_id "
    "JOIN users r ON r.id = t.to_id"
)


def fetch_transfer(db, tid):
    return db.execute(TRANSFER_SELECT + " WHERE t.id = ?", (tid,)).fetchone()


def transfer_json(row):
    return {
        "id": row["id"],
        "from": row["from_name"],
        "to": row["to_name"],
        "amount": row["amount"],
        "note": row["note"],
        "created_at": row["created_at"],
    }


app = FastAPI()


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def _generic_error_handler(request, exc):
    return JSONResponse({"error": "internal server error"}, status_code=500)


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


@app.post("/register")
async def register(request: Request):
    data = await read_body(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    if not clean_str(password) or not (8 <= len(password) <= 200):
        raise ApiError(400, "invalid password")
    salt, pw_hash = hash_pw(password)
    with db_tx() as db:
        exists = db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        if exists is not None:
            raise ApiError(409, "username already taken")
        db.execute(
            "INSERT INTO users (username, pw_salt, pw_hash, balance) VALUES (?, ?, ?, 0)",
            (username, salt, pw_hash),
        )
    return JSONResponse({"username": username, "balance": 0}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_body(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    if not clean_str(password) or not (8 <= len(password) <= 200):
        raise ApiError(400, "invalid password")
    with db_read() as db:
        row = db.execute(
            "SELECT id, pw_salt, pw_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None:
        raise ApiError(401, "wrong username or password")
    _, computed = hash_pw(password, row["pw_salt"])
    if not hmac.compare_digest(computed, row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with db_tx() as db:
        db.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, row["id"]))
    return JSONResponse({"token": token}, status_code=200)


@app.get("/account")
async def account(request: Request):
    me = authenticate(request)
    with db_read() as db:
        row = db.execute("SELECT balance FROM users WHERE id = ?", (me["id"],)).fetchone()
    return JSONResponse({"username": me["username"], "balance": row["balance"]}, status_code=200)


@app.post("/deposits")
async def deposit(request: Request):
    me = authenticate(request)
    data = await read_body(request)
    amount = check_amount(data.get("amount"))
    with db_tx() as db:
        row = db.execute("SELECT balance FROM users WHERE id = ?", (me["id"],)).fetchone()
        new_balance = row["balance"] + amount
        if new_balance > MAX_BALANCE:
            raise ApiError(409, "balance would exceed the maximum")
        db.execute("UPDATE users SET balance = ? WHERE id = ?", (new_balance, me["id"]))
    return JSONResponse({"amount": amount, "balance": new_balance}, status_code=201)


@app.post("/transfers")
async def create_transfer(request: Request):
    me = authenticate(request)
    idem_key = request.headers.get("idempotency-key")
    if idem_key is not None and not (1 <= len(idem_key) <= 100):
        raise ApiError(400, "invalid Idempotency-Key")
    data = await read_body(request)
    to = data.get("to")
    if not clean_str(to):
        raise ApiError(400, "invalid recipient")
    amount = check_amount(data.get("amount"))
    note = data.get("note", "")
    if not clean_str(note) or len(note) > 200:
        raise ApiError(400, "invalid note")
    if to == me["username"]:
        raise ApiError(400, "cannot transfer to yourself")

    with db_tx() as db:
        if idem_key is not None:
            prev = db.execute(
                "SELECT transfer_id FROM idempotency WHERE user_id = ? AND idem_key = ?",
                (me["id"], idem_key),
            ).fetchone()
            if prev is not None:
                t = fetch_transfer(db, prev["transfer_id"])
                if t["to_name"] == to and t["amount"] == amount and t["note"] == note:
                    return JSONResponse(transfer_json(t), status_code=201)
                raise ApiError(422, "Idempotency-Key was used with different parameters")

        recv = db.execute("SELECT id, balance FROM users WHERE username = ?", (to,)).fetchone()
        if recv is None:
            raise ApiError(404, "recipient not found")
        sender = db.execute("SELECT balance FROM users WHERE id = ?", (me["id"],)).fetchone()
        if sender["balance"] < amount:
            raise ApiError(409, "insufficient funds")
        if recv["balance"] + amount > MAX_BALANCE:
            raise ApiError(409, "recipient balance would exceed the maximum")

        db.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, me["id"]))
        db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, recv["id"]))
        cur = db.execute(
            "INSERT INTO transfers (from_id, to_id, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (me["id"], recv["id"], amount, note, now_ms()),
        )
        tid = cur.lastrowid
        if idem_key is not None:
            db.execute(
                "INSERT INTO idempotency (user_id, idem_key, transfer_id) VALUES (?, ?, ?)",
                (me["id"], idem_key, tid),
            )
        t = fetch_transfer(db, tid)
    return JSONResponse(transfer_json(t), status_code=201)


@app.get("/transfers/{transfer_id}")
async def get_transfer(transfer_id: str, request: Request):
    me = authenticate(request)
    if not DIGITS_RE.fullmatch(transfer_id):
        raise ApiError(404, "transfer not found")
    with db_read() as db:
        t = fetch_transfer(db, int(transfer_id))
    if t is None or me["id"] not in (t["from_id"], t["to_id"]):
        raise ApiError(404, "transfer not found")
    return JSONResponse(transfer_json(t), status_code=200)


@app.get("/transfers")
async def list_transfers(request: Request):
    me = authenticate(request)
    q = request.query_params

    direction = q.get("direction", "all")
    if direction not in ("in", "out", "all"):
        raise ApiError(400, "invalid direction")
    sort = q.get("sort", "created_at")
    if sort not in ("created_at", "amount"):
        raise ApiError(400, "invalid sort")
    order = q.get("order", "desc")
    if order not in ("desc", "asc"):
        raise ApiError(400, "invalid order")

    limit_s = q.get("limit", "50")
    if not DIGITS_RE.fullmatch(limit_s):
        raise ApiError(400, "invalid limit")
    limit = int(limit_s)
    if not (1 <= limit <= 100):
        raise ApiError(400, "invalid limit")

    offset_s = q.get("offset", "0")
    if not DIGITS_RE.fullmatch(offset_s):
        raise ApiError(400, "invalid offset")
    offset = min(int(offset_s), 10 ** 15)

    other_name = q.get("with")

    conds = []
    params = []
    if direction == "all":
        conds.append("(t.from_id = ? OR t.to_id = ?)")
        params += [me["id"], me["id"]]
    elif direction == "in":
        conds.append("t.to_id = ?")
        params.append(me["id"])
    else:
        conds.append("t.from_id = ?")
        params.append(me["id"])

    with db_read() as db:
        if other_name is not None:
            other = None
            if clean_str(other_name):
                row = db.execute("SELECT id FROM users WHERE username = ?", (other_name,)).fetchone()
                if row is not None:
                    other = row["id"]
            if other is None:
                return JSONResponse({"transfers": []}, status_code=200)
            conds.append("((t.from_id = ? AND t.to_id = ?) OR (t.from_id = ? AND t.to_id = ?))")
            params += [me["id"], other, other, me["id"]]

        sort_col = "t.created_at" if sort == "created_at" else "t.amount"
        direction_sql = "DESC" if order == "desc" else "ASC"
        sql = (
            TRANSFER_SELECT
            + " WHERE " + " AND ".join(conds)
            + f" ORDER BY {sort_col} {direction_sql}, t.id {direction_sql}"
            + " LIMIT ? OFFSET ?"
        )
        params += [limit, offset]
        rows = db.execute(sql, params).fetchall()

    return JSONResponse({"transfers": [transfer_json(r) for r in rows]}, status_code=200)


if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    init_db(os.path.join(datadir, "wallet.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```