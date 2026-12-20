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
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1_000_000
USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")
NOTE_ID_RE = re.compile(r"[0-9]{1,18}")
UINT_RE = re.compile(r"[0-9]{1,18}")
PBKDF2_ITERATIONS = 100_000

DB = None


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    headers = dict(exc.headers) if exc.headers else None
    return JSONResponse(
        {"error": str(exc.detail)}, status_code=exc.status_code, headers=headers
    )


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------------------------------------------------------------- database

def init_db(datadir):
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(os.path.join(datadir, "notes.db"), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            salt TEXT NOT NULL,
            pw_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tokens (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            text TEXT NOT NULL,
            tag TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS shares (
            note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (note_id, user_id)
        );
        """
    )
    conn.commit()
    return conn


NOTE_SQL = (
    "SELECT n.id AS id, n.owner_id AS owner_id, n.title AS title, n.text AS text, "
    "n.tag AS tag, n.created_at AS created_at, n.updated_at AS updated_at, "
    "u.username AS owner FROM notes n JOIN users u ON u.id = n.owner_id"
)


def note_json(row):
    return {
        "id": row["id"],
        "title": row["title"],
        "text": row["text"],
        "tag": row["tag"],
        "owner": row["owner"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def fetch_note(note_id):
    return DB.execute(NOTE_SQL + " WHERE n.id = ?", (note_id,)).fetchone()


def now_ms():
    return int(time.time() * 1000)


# ---------------------------------------------------------------- helpers

def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS
    ).hex()


def current_user(request):
    header = request.headers.get("authorization", "")
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "unauthorized")
    token = parts[1].strip()
    row = DB.execute(
        "SELECT u.id AS id, u.username AS username FROM tokens t "
        "JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,),
    ).fetchone()
    if row is None:
        raise ApiError(401, "unauthorized")
    return {"id": row["id"], "username": row["username"], "token": token}


async def read_body(request):
    body = await request.body()
    if len(body) > MAX_BODY:
        raise ApiError(413, "request body too large")
    return body


def parse_object(body):
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def _is_clean(s):
    try:
        s.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def opt_str(data, key, max_len, min_len=0, default=None):
    if key not in data:
        return default
    v = data[key]
    if not isinstance(v, str) or not _is_clean(v):
        raise ApiError(400, "invalid " + key)
    if not (min_len <= len(v) <= max_len):
        raise ApiError(400, "invalid " + key)
    return v


def req_str(data, key, max_len, min_len=0):
    if key not in data:
        raise ApiError(400, "missing " + key)
    return opt_str(data, key, max_len, min_len)


def need_str(data, key):
    if key not in data:
        raise ApiError(400, "missing " + key)
    v = data[key]
    if not isinstance(v, str) or not _is_clean(v):
        raise ApiError(400, "invalid " + key)
    return v


def parse_note_id(s):
    if not NOTE_ID_RE.fullmatch(s):
        raise ApiError(404, "not found")
    return int(s)


def note_access(note_id, user):
    row = DB.execute("SELECT owner_id FROM notes WHERE id = ?", (note_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not found")
    if row["owner_id"] == user["id"]:
        return "owner"
    shared = DB.execute(
        "SELECT 1 FROM shares WHERE note_id = ? AND user_id = ?", (note_id, user["id"])
    ).fetchone()
    if shared:
        return "reader"
    raise ApiError(404, "not found")


def require_owner(note_id, user):
    role = note_access(note_id, user)
    if role != "owner":
        raise ApiError(403, "forbidden")


def int_param(value, default, lo, hi):
    if value is None:
        return default
    if not UINT_RE.fullmatch(value):
        raise ApiError(400, "invalid parameter")
    v = int(value)
    if v < lo or v > hi:
        raise ApiError(400, "invalid parameter")
    return v


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


# ---------------------------------------------------------------- accounts

@app.post("/register")
async def register(request: Request):
    data = parse_object(await read_body(request))
    username = req_str(data, "username", 30, 3)
    if not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    password = req_str(data, "password", 200, 8)
    if DB.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise ApiError(409, "username taken")
    salt = secrets.token_hex(16)
    pw_hash = hash_password(password, salt)
    cur = DB.execute(
        "INSERT INTO users (username, salt, pw_hash) VALUES (?, ?, ?)",
        (username, salt, pw_hash),
    )
    DB.commit()
    return JSONResponse(
        {"id": cur.lastrowid, "username": username}, status_code=201
    )


@app.post("/login")
async def login(request: Request):
    data = parse_object(await read_body(request))
    username = need_str(data, "username")
    password = need_str(data, "password")
    row = DB.execute(
        "SELECT id, salt, pw_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None:
        raise ApiError(401, "wrong username or password")
    if not hmac.compare_digest(hash_password(password, row["salt"]), row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    DB.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, row["id"]))
    DB.commit()
    return JSONResponse({"token": token}, status_code=200)


@app.post("/logout")
async def logout(request: Request):
    user = current_user(request)
    DB.execute("DELETE FROM tokens WHERE token = ?", (user["token"],))
    DB.commit()
    return Response(status_code=204)


@app.get("/me")
async def me(request: Request):
    user = current_user(request)
    return JSONResponse({"id": user["id"], "username": user["username"]}, status_code=200)


# ---------------------------------------------------------------- notes

@app.post("/notes")
async def create_note(request: Request):
    user = current_user(request)
    data = parse_object(await read_body(request))
    title = req_str(data, "title", 200, 1)
    text = opt_str(data, "text", 10000, 0, "")
    tag = opt_str(data, "tag", 30, 0, "")
    now = now_ms()
    cur = DB.execute(
        "INSERT INTO notes (owner_id, title, text, tag, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user["id"], title, text, tag, now, now),
    )
    DB.commit()
    row = fetch_note(cur.lastrowid)
    return JSONResponse(note_json(row), status_code=201)


@app.get("/notes")
async def list_notes(request: Request):
    user = current_user(request)
    qp = request.query_params
    q = qp.get("q")
    tag = qp.get("tag")
    sort = qp.get("sort", "created_at")
    order = qp.get("order", "asc")
    if sort not in ("created_at", "updated_at", "title"):
        raise ApiError(400, "invalid sort")
    if order not in ("asc", "desc"):
        raise ApiError(400, "invalid order")
    limit = int_param(qp.get("limit"), 50, 1, 100)
    offset = int_param(qp.get("offset"), 0, 0, 10**18)

    rows = DB.execute(NOTE_SQL + " WHERE n.owner_id = ?", (user["id"],)).fetchall()
    if tag is not None:
        rows = [r for r in rows if r["tag"] == tag]
    if q is not None:
        qf = q.casefold()
        rows = [
            r
            for r in rows
            if qf in r["title"].casefold() or qf in r["text"].casefold()
        ]
    rows = sorted(rows, key=lambda r: (r[sort], r["id"]), reverse=(order == "desc"))
    page = rows[offset : offset + limit]
    return JSONResponse({"notes": [note_json(r) for r in page]}, status_code=200)


@app.get("/shared")
async def list_shared(request: Request):
    user = current_user(request)
    rows = DB.execute(
        NOTE_SQL + " JOIN shares s ON s.note_id = n.id "
        "WHERE s.user_id = ? ORDER BY n.id ASC",
        (user["id"],),
    ).fetchall()
    return JSONResponse({"notes": [note_json(r) for r in rows]}, status_code=200)


@app.get("/notes/{note_id}")
async def get_note(note_id: str, request: Request):
    user = current_user(request)
    nid = parse_note_id(note_id)
    note_access(nid, user)
    row = fetch_note(nid)
    return JSONResponse(note_json(row), status_code=200)


@app.put("/notes/{note_id}")
async def update_note(note_id: str, request: Request):
    user = current_user(request)
    raw = await read_body(request)
    nid = parse_note_id(note_id)
    require_owner(nid, user)
    data = parse_object(raw)
    title = opt_str(data, "title", 200, 1)
    text = opt_str(data, "text", 10000, 0)
    tag = opt_str(data, "tag", 30, 0)
    row = fetch_note(nid)
    if title is None:
        title = row["title"]
    if text is None:
        text = row["text"]
    if tag is None:
        tag = row["tag"]
    DB.execute(
        "UPDATE notes SET title = ?, text = ?, tag = ?, updated_at = ? WHERE id = ?",
        (title, text, tag, now_ms(), nid),
    )
    DB.commit()
    return JSONResponse(note_json(fetch_note(nid)), status_code=200)


@app.delete("/notes/{note_id}")
async def delete_note(note_id: str, request: Request):
    user = current_user(request)
    nid = parse_note_id(note_id)
    require_owner(nid, user)
    DB.execute("DELETE FROM shares WHERE note_id = ?", (nid,))
    DB.execute("DELETE FROM notes WHERE id = ?", (nid,))
    DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- sharing

@app.post("/notes/{note_id}/shares")
async def share_note(note_id: str, request: Request):
    user = current_user(request)
    raw = await read_body(request)
    nid = parse_note_id(note_id)
    require_owner(nid, user)
    data = parse_object(raw)
    uname = req_str(data, "username", 30, 3)
    if not USERNAME_RE.fullmatch(uname):
        raise ApiError(400, "invalid username")
    if uname == user["username"]:
        raise ApiError(400, "cannot share with yourself")
    target = DB.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()
    if target is None:
        raise ApiError(404, "no such user")
    DB.execute(
        "INSERT OR IGNORE INTO shares (note_id, user_id) VALUES (?, ?)",
        (nid, target["id"]),
    )
    DB.commit()
    return JSONResponse({"username": uname}, status_code=201)


@app.get("/notes/{note_id}/shares")
async def list_shares(note_id: str, request: Request):
    user = current_user(request)
    nid = parse_note_id(note_id)
    require_owner(nid, user)
    rows = DB.execute(
        "SELECT u.username AS username FROM shares s "
        "JOIN users u ON u.id = s.user_id WHERE s.note_id = ? ORDER BY u.username",
        (nid,),
    ).fetchall()
    return JSONResponse(
        {"usernames": [r["username"] for r in rows]}, status_code=200
    )


@app.delete("/notes/{note_id}/shares/{username}")
async def unshare_note(note_id: str, username: str, request: Request):
    user = current_user(request)
    nid = parse_note_id(note_id)
    require_owner(nid, user)
    target = DB.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if target is None:
        raise ApiError(404, "not shared")
    cur = DB.execute(
        "DELETE FROM shares WHERE note_id = ? AND user_id = ?", (nid, target["id"])
    )
    if cur.rowcount == 0:
        DB.rollback()
        raise ApiError(404, "not shared")
    DB.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    DB = init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```