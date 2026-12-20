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

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1_000_000
PBKDF2_ITERATIONS = 100_000
USERNAME_RE = re.compile(r"[A-Za-z0-9_]+")
INT_RE = re.compile(r"[0-9]+")
MAX_DB_INT = 2**63 - 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    pw_salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    tag TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_owner ON notes(owner);
CREATE TABLE IF NOT EXISTS shares (
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    username TEXT NOT NULL,
    PRIMARY KEY (note_id, username)
);
CREATE INDEX IF NOT EXISTS idx_shares_user ON shares(username);
"""


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Store:
    def __init__(self, datadir: str):
        os.makedirs(datadir, exist_ok=True)
        path = os.path.join(datadir, "notes.db")
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)

    def one(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def all(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def run(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)


store = None
app = FastAPI(redirect_slashes=False)


# ---------- helpers ----------

def now_ms() -> int:
    return int(time.time() * 1000)


def hash_password(password: str, salt: bytes = None):
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    _, digest = hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(digest, hash_hex)


def parse_body(body: bytes) -> dict:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise ApiError(400, "body must be valid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


async def read_body(request: Request) -> bytes:
    cl = request.headers.get("content-length")
    if cl is not None and cl.isdigit() and int(cl) > MAX_BODY:
        raise ApiError(413, "request body too large")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise ApiError(413, "request body too large")
    return body


def _check_text(value, key):
    if not isinstance(value, str):
        raise ApiError(400, f"{key} must be a string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400, f"{key} contains invalid characters")
    return value


def raw_string(data, key):
    if key not in data:
        raise ApiError(400, f"missing field: {key}")
    return _check_text(data[key], key)


def req_string(data, key, lo, hi):
    if key not in data:
        raise ApiError(400, f"missing field: {key}")
    value = _check_text(data[key], key)
    if not (lo <= len(value) <= hi):
        raise ApiError(400, f"{key} has invalid length")
    return value


def opt_string(data, key, lo, hi, default):
    if key not in data:
        return default
    return req_string(data, key, lo, hi)


def parse_query_int(raw, default, lo, hi):
    if raw is None:
        return default
    if not INT_RE.fullmatch(raw):
        raise ApiError(400, "invalid number")
    v = int(raw)
    if v < lo or v > hi:
        raise ApiError(400, "number out of range")
    return v


def parse_id(s: str):
    if not INT_RE.fullmatch(s):
        return None
    v = int(s)
    if v > MAX_DB_INT:
        return None
    return v


def authenticate(request: Request) -> dict:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "authentication required")
    row = store.one(
        "SELECT u.id AS id, u.username AS username FROM tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,),
    )
    if row is None:
        raise ApiError(401, "invalid token")
    return {"id": row["id"], "username": row["username"], "token": token}


def note_out(d) -> dict:
    return {
        "id": d["id"],
        "title": d["title"],
        "text": d["text"],
        "tag": d["tag"],
        "owner": d["owner"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def load_note(user: dict, nid_str: str):
    """Returns (row, is_owner) or raises 404 if the user may not see the note."""
    nid = parse_id(nid_str)
    if nid is None:
        raise ApiError(404, "note not found")
    row = store.one("SELECT * FROM notes WHERE id = ?", (nid,))
    if row is None:
        raise ApiError(404, "note not found")
    if row["owner"] == user["username"]:
        return row, True
    shared = store.one(
        "SELECT 1 FROM shares WHERE note_id = ? AND username = ?",
        (nid, user["username"]),
    )
    if shared is None:
        raise ApiError(404, "note not found")
    return row, False


def load_for_write(user: dict, nid_str: str):
    row, is_owner = load_note(user, nid_str)
    if not is_owner:
        raise ApiError(403, "only the owner may do this")
    return row


# ---------- error handling ----------

@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        {"error": str(exc.detail)},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(Exception)
async def generic_error_handler(request: Request, exc: Exception):
    return JSONResponse({"error": "internal server error"}, status_code=500)


# ---------- health ----------

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


# ---------- accounts ----------

@app.post("/register")
async def register(request: Request):
    data = parse_body(await read_body(request))
    username = req_string(data, "username", 3, 30)
    if not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    password = req_string(data, "password", 8, 200)
    salt, digest = hash_password(password)
    try:
        cur = store.run(
            "INSERT INTO users (username, pw_salt, pw_hash) VALUES (?, ?, ?)",
            (username, salt, digest),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "username already taken")
    return JSONResponse({"id": cur.lastrowid, "username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = parse_body(await read_body(request))
    username = raw_string(data, "username")
    password = raw_string(data, "password")
    row = store.one(
        "SELECT id, pw_salt, pw_hash FROM users WHERE username = ?", (username,)
    )
    if row is None or not verify_password(password, row["pw_salt"], row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    store.run(
        "INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, row["id"])
    )
    return JSONResponse({"token": token}, status_code=200)


@app.post("/logout")
async def logout(request: Request):
    user = authenticate(request)
    store.run("DELETE FROM tokens WHERE token = ?", (user["token"],))
    return Response(status_code=204)


@app.get("/me")
async def me(request: Request):
    user = authenticate(request)
    return JSONResponse({"id": user["id"], "username": user["username"]}, status_code=200)


# ---------- notes ----------

@app.post("/notes")
async def create_note(request: Request):
    user = authenticate(request)
    data = parse_body(await read_body(request))
    title = req_string(data, "title", 1, 200)
    text = opt_string(data, "text", 0, 10000, "")
    tag = opt_string(data, "tag", 0, 30, "")
    now = now_ms()
    cur = store.run(
        "INSERT INTO notes (owner, title, text, tag, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user["username"], title, text, tag, now, now),
    )
    out = {
        "id": cur.lastrowid,
        "title": title,
        "text": text,
        "tag": tag,
        "owner": user["username"],
        "created_at": now,
        "updated_at": now,
    }
    return JSONResponse(out, status_code=201)


@app.get("/notes")
async def list_notes(request: Request):
    user = authenticate(request)
    qp = request.query_params
    q = qp.get("q")
    tag = qp.get("tag")
    sort = qp.get("sort", "created_at")
    order = qp.get("order", "asc")
    if sort not in ("created_at", "updated_at", "title"):
        raise ApiError(400, "invalid sort")
    if order not in ("asc", "desc"):
        raise ApiError(400, "invalid order")
    limit = parse_query_int(qp.get("limit"), 50, 1, 100)
    offset = parse_query_int(qp.get("offset"), 0, 0, MAX_DB_INT)

    rows = store.all("SELECT * FROM notes WHERE owner = ?", (user["username"],))
    if q is not None:
        needle = q.casefold()
        rows = [
            r for r in rows
            if needle in r["title"].casefold() or needle in r["text"].casefold()
        ]
    if tag is not None:
        rows = [r for r in rows if r["tag"] == tag]
    rows = sorted(
        rows, key=lambda r: (r[sort], r["id"]), reverse=(order == "desc")
    )
    page = rows[offset:offset + limit]
    return JSONResponse({"notes": [note_out(r) for r in page]}, status_code=200)


@app.get("/shared")
async def shared_notes(request: Request):
    user = authenticate(request)
    rows = store.all(
        "SELECT n.* FROM notes n JOIN shares s ON s.note_id = n.id "
        "WHERE s.username = ? ORDER BY n.id ASC",
        (user["username"],),
    )
    return JSONResponse({"notes": [note_out(r) for r in rows]}, status_code=200)


@app.get("/notes/{nid}")
async def get_note(nid: str, request: Request):
    user = authenticate(request)
    row, _ = load_note(user, nid)
    return JSONResponse(note_out(row), status_code=200)


@app.put("/notes/{nid}")
async def update_note(nid: str, request: Request):
    user = authenticate(request)
    body = await read_body(request)
    row = load_for_write(user, nid)
    data = parse_body(body)
    title = opt_string(data, "title", 1, 200, row["title"])
    text = opt_string(data, "text", 0, 10000, row["text"])
    tag = opt_string(data, "tag", 0, 30, row["tag"])
    now = max(now_ms(), row["updated_at"] + 1)
    store.run(
        "UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?",
        (title, text, tag, now, row["id"]),
    )
    out = {
        "id": row["id"],
        "title": title,
        "text": text,
        "tag": tag,
        "owner": row["owner"],
        "created_at": row["created_at"],
        "updated_at": now,
    }
    return JSONResponse(out, status_code=200)


@app.delete("/notes/{nid}")
async def delete_note(nid: str, request: Request):
    user = authenticate(request)
    row = load_for_write(user, nid)
    store.run("DELETE FROM notes WHERE id = ?", (row["id"],))
    return Response(status_code=204)


# ---------- sharing ----------

@app.post("/notes/{nid}/shares")
async def share_note(nid: str, request: Request):
    user = authenticate(request)
    body = await read_body(request)
    row = load_for_write(user, nid)
    data = parse_body(body)
    target = req_string(data, "username", 3, 30)
    if not USERNAME_RE.fullmatch(target):
        raise ApiError(400, "invalid username")
    if target == user["username"]:
        raise ApiError(400, "cannot share a note with its owner")
    if store.one("SELECT 1 FROM users WHERE username = ?", (target,)) is None:
        raise ApiError(404, "user not found")
    store.run(
        "INSERT OR IGNORE INTO shares (note_id, username) VALUES (?, ?)",
        (row["id"], target),
    )
    return JSONResponse({"username": target}, status_code=201)


@app.get("/notes/{nid}/shares")
async def list_shares(nid: str, request: Request):
    user = authenticate(request)
    row = load_for_write(user, nid)
    rows = store.all(
        "SELECT username FROM shares WHERE note_id = ? ORDER BY username",
        (row["id"],),
    )
    return JSONResponse({"usernames": [r["username"] for r in rows]}, status_code=200)


@app.delete("/notes/{nid}/shares/{name}")
async def unshare_note(nid: str, name: str, request: Request):
    user = authenticate(request)
    row = load_for_write(user, nid)
    cur = store.run(
        "DELETE FROM shares WHERE note_id = ? AND username = ?",
        (row["id"], name),
    )
    if cur.rowcount == 0:
        raise ApiError(404, "note is not shared with this user")
    return Response(status_code=204)


if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    store = Store(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```