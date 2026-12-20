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
import unicodedata
import uuid
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

LIMIT = 1_000_000
PBKDF2_ITER = 100_000
USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")

FILES_ROOT = ""
TMP_DIR = ""
db = None
lock = threading.RLock()


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc):
    msg = exc.detail if isinstance(exc.detail, str) else "error"
    return JSONResponse({"error": msg}, status_code=exc.status_code, headers=exc.headers)


def now_ms():
    return int(time.time() * 1000)


def valid_username(u):
    return USERNAME_RE.fullmatch(u) is not None


def valid_name(name):
    if not (1 <= len(name) <= 100):
        return False
    if name in (".", ".."):
        return False
    for ch in name:
        if ch in '/\\"':
            return False
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cs"):
            return False
    return True


def file_path(username, name):
    return os.path.join(FILES_ROOT, username, name)


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITER)


def authenticate(request):
    h = request.headers.get("authorization")
    if not h:
        raise ApiError(401, "unauthorized")
    scheme, _, token = h.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "unauthorized")
    with lock:
        row = db.execute(
            "SELECT u.id, u.username FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.token = ?",
            (token,),
        ).fetchone()
    if row is None:
        raise ApiError(401, "unauthorized")
    return row[0], row[1], token


async def read_json_object(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except Exception:
        raise ApiError(400, "invalid JSON body")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def get_str(data, key):
    v = data.get(key)
    if not isinstance(v, str):
        raise ApiError(400, f"{key} must be a string")
    return v


def disposition(name):
    fallback = "".join(
        c if (32 <= ord(c) < 127 and c not in '"\\') else "_" for c in name
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


# ---------------- Accounts ----------------

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


@app.post("/register")
async def register(request: Request):
    data = await read_json_object(request)
    username = get_str(data, "username")
    password = get_str(data, "password")
    if not valid_username(username):
        raise ApiError(400, "invalid username")
    if not (8 <= len(password) <= 200):
        raise ApiError(400, "invalid password length")
    salt = secrets.token_bytes(16)
    pw_hash = hash_password(password, salt)
    with lock:
        try:
            db.execute(
                "INSERT INTO users(username, salt, pw_hash) VALUES(?, ?, ?)",
                (username, salt, pw_hash),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            raise ApiError(409, "username already taken")
    os.makedirs(os.path.join(FILES_ROOT, username), exist_ok=True)
    return JSONResponse({"username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_json_object(request)
    username = get_str(data, "username")
    password = get_str(data, "password")
    with lock:
        row = db.execute(
            "SELECT id, salt, pw_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is None:
            raise ApiError(401, "wrong username or password")
        uid, salt, pw_hash = row
        if not hmac.compare_digest(hash_password(password, salt), pw_hash):
            raise ApiError(401, "wrong username or password")
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO tokens(token, user_id) VALUES(?, ?)", (token, uid))
        db.commit()
    return JSONResponse({"token": token}, status_code=200)


@app.post("/logout")
async def logout(request: Request):
    uid, uname, token = authenticate(request)
    with lock:
        db.execute("DELETE FROM tokens WHERE token = ?", (token,))
        db.commit()
    return Response(status_code=204)


# ---------------- Files ----------------

@app.get("/files")
async def list_files(request: Request):
    uid, uname, _ = authenticate(request)
    sort = request.query_params.get("sort", "name")
    order = request.query_params.get("order", "asc")
    if sort not in ("name", "size", "modified_at") or order not in ("asc", "desc"):
        raise ApiError(400, "invalid sort or order")
    with lock:
        rows = db.execute(
            "SELECT name, size, modified_at FROM files WHERE user_id = ?", (uid,)
        ).fetchall()
    files = [{"name": r[0], "size": r[1], "modified_at": r[2]} for r in rows]
    files.sort(key=lambda f: f["name"])
    if sort != "name" or order == "desc":
        files.sort(key=lambda f: f[sort], reverse=(order == "desc"))
    used = sum(f["size"] for f in files)
    return JSONResponse({"files": files, "used": used, "limit": LIMIT}, status_code=200)


@app.put("/files/{name:path}")
async def put_file(name: str, request: Request):
    uid, uname, _ = authenticate(request)
    if not valid_name(name):
        raise ApiError(400, "invalid file name")
    body = await request.body()
    ct = request.headers.get("content-type") or "application/octet-stream"
    size = len(body)
    with lock:
        row = db.execute(
            "SELECT size FROM files WHERE user_id = ? AND name = ?", (uid, name)
        ).fetchone()
        used = db.execute(
            "SELECT COALESCE(SUM(size), 0) FROM files WHERE user_id = ?", (uid,)
        ).fetchone()[0]
        old_size = row[0] if row else 0
        if used - old_size + size > LIMIT:
            raise ApiError(413, "storage limit exceeded")
        path = file_path(uname, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = os.path.join(TMP_DIR, uuid.uuid4().hex)
        mt = now_ms()
        try:
            with open(tmp, "wb") as f:
                f.write(body)
            db.execute(
                "INSERT INTO files(user_id, name, size, content_type, modified_at) "
                "VALUES(?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id, name) DO UPDATE SET "
                "size = excluded.size, content_type = excluded.content_type, "
                "modified_at = excluded.modified_at",
                (uid, name, size, ct, mt),
            )
            os.replace(tmp, path)
            db.commit()
        except Exception:
            db.rollback()
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    status = 200 if row else 201
    return JSONResponse(
        {"name": name, "size": size, "modified_at": mt}, status_code=status
    )


@app.get("/files/{name:path}")
async def get_file(name: str, request: Request):
    uid, uname, _ = authenticate(request)
    if not valid_name(name):
        raise ApiError(400, "invalid file name")
    with lock:
        row = db.execute(
            "SELECT content_type FROM files WHERE user_id = ? AND name = ?", (uid, name)
        ).fetchone()
        if row is None:
            raise ApiError(404, "file not found")
        ct = row[0] or "application/octet-stream"
        with open(file_path(uname, name), "rb") as f:
            data = f.read()
    return Response(
        content=data,
        status_code=200,
        headers={"Content-Type": ct, "Content-Disposition": disposition(name)},
    )


@app.delete("/files/{name:path}")
async def delete_file(name: str, request: Request):
    uid, uname, _ = authenticate(request)
    if not valid_name(name):
        raise ApiError(400, "invalid file name")
    with lock:
        row = db.execute(
            "SELECT 1 FROM files WHERE user_id = ? AND name = ?", (uid, name)
        ).fetchone()
        if row is None:
            raise ApiError(404, "file not found")
        try:
            db.execute("DELETE FROM files WHERE user_id = ? AND name = ?", (uid, name))
            try:
                os.remove(file_path(uname, name))
            except FileNotFoundError:
                pass
            db.commit()
        except Exception:
            db.rollback()
            raise
    return Response(status_code=204)


@app.post("/files/{name:path}/rename")
async def rename_file(name: str, request: Request):
    uid, uname, _ = authenticate(request)
    if not valid_name(name):
        raise ApiError(400, "invalid file name")
    data = await read_json_object(request)
    new_name = get_str(data, "new_name")
    if not valid_name(new_name):
        raise ApiError(400, "invalid new name")
    with lock:
        row = db.execute(
            "SELECT size, modified_at FROM files WHERE user_id = ? AND name = ?",
            (uid, name),
        ).fetchone()
        if row is None:
            raise ApiError(404, "file not found")
        if db.execute(
            "SELECT 1 FROM files WHERE user_id = ? AND name = ?", (uid, new_name)
        ).fetchone() is not None:
            raise ApiError(409, "a file with the new name already exists")
        size, mt = row
        try:
            os.rename(file_path(uname, name), file_path(uname, new_name))
            db.execute(
                "UPDATE files SET name = ? WHERE user_id = ? AND name = ?",
                (new_name, uid, name),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
    return JSONResponse(
        {"name": new_name, "size": size, "modified_at": mt}, status_code=200
    )


# ---------------- Startup ----------------

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        salt BLOB NOT NULL,
        pw_hash BLOB NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS tokens(
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS files(
        user_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        size INTEGER NOT NULL,
        content_type TEXT NOT NULL,
        modified_at INTEGER NOT NULL,
        PRIMARY KEY(user_id, name))""",
]


def init(datadir):
    global FILES_ROOT, TMP_DIR, db
    os.makedirs(datadir, exist_ok=True)
    FILES_ROOT = os.path.join(datadir, "files")
    TMP_DIR = os.path.join(datadir, "tmp")
    os.makedirs(FILES_ROOT, exist_ok=True)
    os.makedirs(TMP_DIR, exist_ok=True)
    for f in os.listdir(TMP_DIR):
        try:
            os.remove(os.path.join(TMP_DIR, f))
        except OSError:
            pass
    db = sqlite3.connect(os.path.join(datadir, "app.db"), check_same_thread=False)
    for stmt in SCHEMA:
        db.execute(stmt)
    db.commit()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
```