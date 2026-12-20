```python
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BALANCE = 1_000_000_000
MAX_AMOUNT = 100_000_000
MAX_NOTE = 200
PBKDF2_ITERS = 100_000
INT64_MAX = 9223372036854775807

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    pw_salt BLOB NOT NULL,
    pw_hash BLOB NOT NULL,
    balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0 AND balance <= 1000000000)
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id INTEGER NOT NULL REFERENCES users(id),
    to_id INTEGER NOT NULL REFERENCES users(id),
    amount INTEGER NOT NULL,
    note TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    idem_key TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS transfers_idem
    ON transfers(from_id, idem_key) WHERE idem_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS transfers_from ON transfers(from_id);
CREATE INDEX IF NOT EXISTS transfers_to ON transfers(to_id);
"""

USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")
DIGITS_RE = re.compile(r"[0-9]+")

app = FastAPI()
db: sqlite3.Connection = None


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def err(status: int, message: str):
    raise ApiError(status, message)


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    msg = exc.detail if isinstance(exc.detail, str) else "error"
    return JSONResponse({"error": msg}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def generic_error_handler(request: Request, exc: Exception):
    return JSONResponse({"error": "internal error"}, status_code=500)


def now_ms() -> int:
    return int(time.time() * 1000)


def hash_pw(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITERS
    )


def check_encodable(s: str):
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        err(400, "invalid text")


async def read_body(request: Request) -> dict:
    raw = await request.body()
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        err(400, "body must be a JSON object")
    if not isinstance(data, dict):
        err(400, "body must be a JSON object")
    return data


def parse_amount(v) -> int:
    if type(v) is not int or v < 1 or v > MAX_AMOUNT:
        err(400, "invalid amount")
    return v


async def current_user(request: Request):
    header = request.headers.get("authorization", "")
    parts = header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        err(401, "missing or invalid token")
    token = parts[1].strip()
    row = db.execute(
        "SELECT u.id AS id, u.username AS username FROM tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,),
    ).fetchone()
    if row is None:
        err(401, "missing or invalid token")
    return row["id"], row["username"]


def transfer_row_json(row) -> dict:
    return {
        "id": row["id"],
        "from": row["from_name"],
        "to": row["to_name"],
        "amount": row["amount"],
        "note": row["note"],
        "created_at": row["created_at"],
    }


TRANSFER_SELECT = (
    "SELECT t.id AS id, f.username AS from_name, r.username AS to_name, "
    "t.amount AS amount, t.note AS note, t.created_at AS created_at, "
    "t.from_id AS from_id, t.to_id AS to_id "
    "FROM transfers t "
    "JOIN users f ON f.id = t.from_id "
    "JOIN users r ON r.id = t.to_id "
)


# ---------- Accounts ----------

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


@app.post("/register")
async def register(request: Request):
    data = await read_body(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        err(400, "invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 200):
        err(400, "invalid password")
    check_encodable(password)
    salt = os.urandom(16)
    pw_hash = hash_pw(password, salt)
    try:
        db.execute(
            "INSERT INTO users (username, pw_salt, pw_hash, balance) VALUES (?, ?, ?, 0)",
            (username, salt, pw_hash),
        )
    except sqlite3.IntegrityError:
        err(409, "username taken")
    return JSONResponse({"username": username, "balance": 0}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_body(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        err(400, "username and password are required")
    row = db.execute(
        "SELECT id, pw_salt, pw_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None:
        err(401, "wrong username or password")
    if not hmac.compare_digest(hash_pw(password, bytes(row["pw_salt"])), bytes(row["pw_hash"])):
        err(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, row["id"]))
    return JSONResponse({"token": token}, status_code=200)


@app.get("/account")
async def account(request: Request):
    uid, uname = await current_user(request)
    row = db.execute("SELECT balance FROM users WHERE id = ?", (uid,)).fetchone()
    return JSONResponse({"username": uname, "balance": row["balance"]}, status_code=200)


@app.post("/deposits")
async def deposit(request: Request):
    uid, uname = await current_user(request)
    data = await read_body(request)
    amount = parse_amount(data.get("amount"))
    row = db.execute("SELECT balance FROM users WHERE id = ?", (uid,)).fetchone()
    new_balance = row["balance"] + amount
    if new_balance > MAX_BALANCE:
        err(409, "balance limit exceeded")
    db.execute("UPDATE users SET balance = ? WHERE id = ?", (new_balance, uid))
    return JSONResponse({"amount": amount, "balance": new_balance}, status_code=201)


# ---------- Transfers ----------

@app.post("/transfers")
async def create_transfer(request: Request):
    uid, uname = await current_user(request)

    idem = None
    if "idempotency-key" in request.headers:
        idem = request.headers["idempotency-key"]
        if not (1 <= len(idem) <= 100):
            err(400, "Idempotency-Key must be 1 to 100 characters")

    data = await read_body(request)
    to = data.get("to")
    if not isinstance(to, str):
        err(400, "invalid recipient")
    check_encodable(to)
    amount = parse_amount(data.get("amount"))
    note = data.get("note", "")
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        err(400, "invalid note")
    check_encodable(note)
    if to == uname:
        err(400, "cannot send money to yourself")

    if idem is not None:
        prev = db.execute(
            TRANSFER_SELECT + "WHERE t.from_id = ? AND t.idem_key = ?",
            (uid, idem),
        ).fetchone()
        if prev is not None:
            if prev["to_name"] == to and prev["amount"] == amount and prev["note"] == note:
                return JSONResponse(transfer_row_json(prev), status_code=201)
            err(422, "Idempotency-Key already used with different parameters")

    recv = db.execute("SELECT id FROM users WHERE username = ?", (to,)).fetchone()
    if recv is None:
        err(404, "no such user")
    rid = recv["id"]

    db.execute("BEGIN IMMEDIATE")
    try:
        sbal = db.execute("SELECT balance FROM users WHERE id = ?", (uid,)).fetchone()["balance"]
        rbal = db.execute("SELECT balance FROM users WHERE id = ?", (rid,)).fetchone()["balance"]
        if sbal < amount:
            err(409, "insufficient balance")
        if rbal + amount > MAX_BALANCE:
            err(409, "receiver balance limit exceeded")
        db.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, uid))
        db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, rid))
        ts = now_ms()
        cur = db.execute(
            "INSERT INTO transfers (from_id, to_id, amount, note, created_at, idem_key) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uid, rid, amount, note, ts, idem),
        )
        tid = cur.lastrowid
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise

    result = {
        "id": tid,
        "from": uname,
        "to": to,
        "amount": amount,
        "note": note,
        "created_at": ts,
    }
    return JSONResponse(result, status_code=201)


@app.get("/transfers")
async def list_transfers(request: Request):
    uid, uname = await current_user(request)
    qp = request.query_params

    direction = qp.get("direction", "all")
    if direction not in ("in", "out", "all"):
        err(400, "invalid direction")

    sort = qp.get("sort", "created_at")
    if sort not in ("created_at", "amount"):
        err(400, "invalid sort")

    order = qp.get("order", "desc")
    if order not in ("asc", "desc"):
        err(400, "invalid order")

    limit = 50
    if "limit" in qp:
        s = qp["limit"]
        if not DIGITS_RE.fullmatch(s) or not (1 <= int(s) <= 100):
            err(400, "invalid limit")
        limit = int(s)

    offset = 0
    if "offset" in qp:
        s = qp["offset"]
        if not DIGITS_RE.fullmatch(s) or int(s) > INT64_MAX:
            err(400, "invalid offset")
        offset = int(s)

    conds = []
    params = []
    if direction == "out":
        conds.append("t.from_id = ?")
        params.append(uid)
    elif direction == "in":
        conds.append("t.to_id = ?")
        params.append(uid)
    else:
        conds.append("(t.from_id = ? OR t.to_id = ?)")
        params.extend([uid, uid])

    if "with" in qp:
        other = db.execute(
            "SELECT id FROM users WHERE username = ?", (qp["with"],)
        ).fetchone()
        if other is None:
            return JSONResponse({"transfers": []}, status_code=200)
        oid = other["id"]
        conds.append("((t.from_id = ? AND t.to_id = ?) OR (t.from_id = ? AND t.to_id = ?))")
        params.extend([uid, oid, oid, uid])

    col = "t.created_at" if sort == "created_at" else "t.amount"
    dir_sql = "ASC" if order == "asc" else "DESC"
    sql = (
        TRANSFER_SELECT
        + "WHERE " + " AND ".join(conds)
        + f" ORDER BY {col} {dir_sql}, t.id {dir_sql} LIMIT ? OFFSET ?"
    )
    params.extend([limit, offset])
    rows = db.execute(sql, params).fetchall()
    return JSONResponse(
        {"transfers": [transfer_row_json(r) for r in rows]}, status_code=200
    )


@app.get("/transfers/{tid}")
async def get_transfer(tid: str, request: Request):
    uid, uname = await current_user(request)
    if not DIGITS_RE.fullmatch(tid) or int(tid) > INT64_MAX:
        err(404, "transfer not found")
    row = db.execute(TRANSFER_SELECT + "WHERE t.id = ?", (int(tid),)).fetchone()
    if row is None or uid not in (row["from_id"], row["to_id"]):
        err(404, "transfer not found")
    return JSONResponse(transfer_row_json(row), status_code=200)


# ---------- Startup ----------

def init_db(datadir: str):
    global db
    os.makedirs(datadir, exist_ok=True)
    db = sqlite3.connect(
        os.path.join(datadir, "wallet.db"),
        isolation_level=None,
        check_same_thread=False,
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)


def main():
    if len(sys.argv) < 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
```