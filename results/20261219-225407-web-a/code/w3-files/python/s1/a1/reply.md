```python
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
import hashlib
import hmac
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
import uvicorn

LIMIT = 1_000_000
PBKDF2_ITERATIONS = 100_000
USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")

LOCK = threading.Lock()
DB = None
DATA_DIR = None
FILES_DIR = None
TMP_DIR = None


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def err(status, message):
    return ApiError(status, message)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    modified_at INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    UNIQUE(user_id, name)
);
"""


def init_storage(datadir):
    global DB, DATA_DIR, FILES_DIR, TMP_DIR
    DATA_DIR = datadir
    FILES_DIR = os.path.join(datadir, "files")
    TMP_DIR = os.path.join(datadir, "tmp")
    os.makedirs(FILES_DIR, exist_ok=True)
    os.makedirs(TMP_DIR, exist_ok=True)
    for leftover in os.listdir(TMP_DIR):
        try:
            os.remove(os.path.join(TMP_DIR, leftover))
        except OSError:
            pass
    DB = sqlite3.connect(os.path.join(datadir, "store.db"), check_same_thread=False)
    DB.execute("PRAGMA journal_mode=WAL")
    DB.executescript(SCHEMA)
    DB.commit()


def now_ms():
    return int(time.time() * 1000)


def hash_password(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITERATIONS)
    return salt.hex() + "$" + dk.hex()


def verify_password(pw, stored):
    try:
        salt_hex, dk_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", pw.encode("utf-8", "surrogatepass"), bytes.fromhex(salt_hex), PBKDF2_ITERATIONS
        )
    except Exception:
        return False
    return hmac.compare_digest(dk.hex(), dk_hex)


def parse_body(body: bytes):
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        raise err(400, "invalid JSON body")
    if not isinstance(data, dict):
        raise err(400, "body must be a JSON object")
    return data


def get_str(data, key):
    if key not in data or data[key] is None:
        raise err(400, f"missing field: {key}")
    value = data[key]
    if not isinstance(value, str):
        raise err(400, f"field {key} must be a string")
    return value


def valid_username(u):
    return USERNAME_RE.fullmatch(u) is not None


def valid_name(name):
    if not isinstance(name, str):
        return False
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
    try:
        if len(name.encode("utf-8")) > 255:
            return False
    except UnicodeEncodeError:
        return False
    return True


def user_dir(username):
    return os.path.join(FILES_DIR, username)


def file_path(username, name):
    return os.path.join(user_dir(username), name)


def file_row(user_id, name):
    return DB.execute(
        "SELECT id, size, modified_at, content_type FROM files WHERE user_id=? AND name=?",
        (user_id, name),
    ).fetchone()


def write_atomic(path, data):
    tmp = os.path.join(TMP_DIR, uuid.uuid4().hex)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def content_disposition(name):
    if name.isascii() and all(32 <= ord(c) < 127 for c in name):
        return f'attachment; filename="{name}"'
    fallback = "".join(c if 32 <= ord(c) < 127 else "_" for c in name)
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


def authenticate(request: Request):
    header = request.headers.get("authorization", "")
    parts = header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise err(401, "unauthorized")
    token = parts[1]
    with LOCK:
        row = DB.execute(
            "SELECT users.id, users.username FROM tokens "
            "JOIN users ON users.id = tokens.user_id WHERE tokens.token=?",
            (token,),
        ).fetchone()
    if row is None:
        raise err(401, "unauthorized")
    return row[0], row[1], token


app = FastAPI()


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc: StarletteHTTPException):
    msg = exc.detail if isinstance(exc.detail, str) else "error"
    return JSONResponse({"error": msg}, status_code=exc.status_code, headers=exc.headers)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/register", status_code=201)
async def register(request: Request):
    body = parse_body(await request.body())
    username = get_str(body, "username")
    password = get_str(body, "password")
    if not valid_username(username):
        raise err(400, "invalid username")
    if not (8 <= len(password) <= 200):
        raise err(400, "invalid password length")
    with LOCK:
        exists = DB.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone()
        if exists:
            raise err(409, "username already taken")
        DB.execute(
            "INSERT INTO users(username, password_hash) VALUES (?, ?)",
            (username, hash_password(password)),
        )
        DB.commit()
        os.makedirs(user_dir(username), exist_ok=True)
    return {"username": username}


@app.post("/login")
async def login(request: Request):
    body = parse_body(await request.body())
    username = get_str(body, "username")
    password = get_str(body, "password")
    with LOCK:
        row = DB.execute(
            "SELECT id, password_hash FROM users WHERE username=?", (username,)
        ).fetchone()
        if row is None or not verify_password(password, row[1]):
            raise err(401, "invalid username or password")
        token = secrets.token_urlsafe(32)
        DB.execute("INSERT INTO tokens(token, user_id) VALUES (?, ?)", (token, row[0]))
        DB.commit()
    return {"token": token}


@app.post("/logout", status_code=204)
async def logout(request: Request):
    _, _, token = authenticate(request)
    with LOCK:
        DB.execute("DELETE FROM tokens WHERE token=?", (token,))
        DB.commit()
    return Response(status_code=204)


@app.get("/files")
async def list_files(request: Request):
    user_id, _, _ = authenticate(request)
    qp = request.query_params
    sort = qp.get("sort", "name")
    order = qp.get("order", "asc")
    if sort not in ("name", "size", "modified_at"):
        raise err(400, "invalid sort")
    if order not in ("asc", "desc"):
        raise err(400, "invalid order")
    with LOCK:
        rows = DB.execute(
            "SELECT name, size, modified_at FROM files WHERE user_id=?", (user_id,)
        ).fetchall()
    items = [{"name": r[0], "size": r[1], "modified_at": r[2]} for r in rows]
    items.sort(key=lambda x: x["name"])
    items.sort(key=lambda x: x[sort], reverse=(order == "desc"))
    used = sum(x["size"] for x in items)
    return {"files": items, "used": used, "limit": LIMIT}


@app.put("/files/{name:path}")
async def put_file(name: str, request: Request):
    user_id, username, _ = authenticate(request)
    if not valid_name(name):
        raise err(400, "invalid file name")
    data = await request.body()
    ctype = request.headers.get("content-type") or "application/octet-stream"
    size = len(data)
    with LOCK:
        row = file_row(user_id, name)
        old_size = row[1] if row else 0
        used = DB.execute(
            "SELECT COALESCE(SUM(size), 0) FROM files WHERE user_id=?", (user_id,)
        ).fetchone()[0]
        if used - old_size + size > LIMIT:
            raise err(413, "storage limit exceeded")
        os.makedirs(user_dir(username), exist_ok=True)
        write_atomic(file_path(username, name), data)
        now = now_ms()
        if row:
            DB.execute(
                "UPDATE files SET size=?, modified_at=?, content_type=? WHERE id=?",
                (size, now, ctype, row[0]),
            )
            status = 200
        else:
            DB.execute(
                "INSERT INTO files(user_id, name, size, modified_at, content_type) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, name, size, now, ctype),
            )
            status = 201
        DB.commit()
    return JSONResponse({"name": name, "size": size, "modified_at": now}, status_code=status)


@app.get("/files/{name:path}")
async def get_file(name: str, request: Request):
    user_id, username, _ = authenticate(request)
    if not valid_name(name):
        raise err(400, "invalid file name")
    with LOCK:
        row = file_row(user_id, name)
        if row is None:
            raise err(404, "file not found")
        try:
            with open(file_path(username, name), "rb") as f:
                content = f.read()
        except FileNotFoundError:
            raise err(404, "file not found")
    headers = {
        "Content-Type": row[3],
        "Content-Disposition": content_disposition(name),
    }
    return Response(content=content, headers=headers)


@app.delete("/files/{name:path}", status_code=204)
async def delete_file(name: str, request: Request):
    user_id, username, _ = authenticate(request)
    if not valid_name(name):
        raise err(400, "invalid file name")
    with LOCK:
        row = file_row(user_id, name)
        if row is None:
            raise err(404, "file not found")
        DB.execute("DELETE FROM files WHERE id=?", (row[0],))
        DB.commit()
        try:
            os.remove(file_path(username, name))
        except FileNotFoundError:
            pass
    return Response(status_code=204)


@app.post("/files/{name:path}/rename")
async def rename_file(name: str, request: Request):
    user_id, username, _ = authenticate(request)
    if not valid_name(name):
        raise err(400, "invalid file name")
    body = parse_body(await request.body())
    new_name = get_str(body, "new_name")
    if not valid_name(new_name):
        raise err(400, "invalid new file name")
    with LOCK:
        row = file_row(user_id, name)
        if row is None:
            raise err(404, "file not found")
        if file_row(user_id, new_name) is not None:
            raise err(409, "a file with the new name already exists")
        old_path = file_path(username, name)
        new_path = file_path(username, new_name)
        try:
            os.replace(old_path, new_path)
        except FileNotFoundError:
            raise err(404, "file not found")
        try:
            DB.execute("UPDATE files SET name=? WHERE id=?", (new_name, row[0]))
            DB.commit()
        except sqlite3.IntegrityError:
            try:
                os.replace(new_path, old_path)
            except OSError:
                pass
            raise err(409, "a file with the new name already exists")
    return {"name": new_name, "size": row[1], "modified_at": row[2]}


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_storage(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```