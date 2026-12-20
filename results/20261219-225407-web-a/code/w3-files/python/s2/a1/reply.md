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
import unicodedata
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

LIMIT = 1_000_000
PBKDF2_ITERATIONS = 100_000
USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,30}")
SORT_COLUMNS = {"name": "name", "size": "size", "modified_at": "modified_at"}
ORDERS = {"asc": "ASC", "desc": "DESC"}

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
DATADIR = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.abspath("data")
FILES_DIR = os.path.join(DATADIR, "files")
TMP_DIR = os.path.join(DATADIR, "tmp")
DB_PATH = os.path.join(DATADIR, "store.db")

for _d in (DATADIR, FILES_DIR, TMP_DIR):
    os.makedirs(_d, exist_ok=True)

db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript(
    """
    CREATE TABLE IF NOT EXISTS users (
        username TEXT PRIMARY KEY,
        salt BLOB NOT NULL,
        pwhash BLOB NOT NULL
    );
    CREATE TABLE IF NOT EXISTS tokens (
        token TEXT PRIMARY KEY,
        username TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS files (
        username TEXT NOT NULL,
        name TEXT NOT NULL,
        size INTEGER NOT NULL,
        modified_at INTEGER NOT NULL,
        content_type TEXT NOT NULL,
        PRIMARY KEY (username, name)
    );
    """
)
db.commit()

app = FastAPI()


# ---------------------------------------------------------------- helpers

def fail(status, msg):
    raise StarletteHTTPException(status_code=status, detail=msg)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        {"error": str(exc.detail)},
        status_code=exc.status_code,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    return JSONResponse({"error": "internal error"}, status_code=500)


def now_ms():
    return int(time.time() * 1000)


def authenticate(request: Request):
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme != "Bearer" or not token:
        fail(401, "unauthorized")
    row = db.execute("SELECT username FROM tokens WHERE token=?", (token,)).fetchone()
    if row is None:
        fail(401, "unauthorized")
    return row["username"]


async def read_json(request: Request):
    raw = await request.body()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        fail(400, "invalid JSON body")
    if not isinstance(data, dict):
        fail(400, "body must be a JSON object")
    return data


def valid_name(n):
    if not isinstance(n, str):
        return False
    if not (1 <= len(n) <= 100):
        return False
    if n in (".", ".."):
        return False
    for c in n:
        if c in '/\\"':
            return False
        cat = unicodedata.category(c)
        if cat in ("Cc", "Cs"):
            return False
    return True


def user_dir(username):
    return os.path.join(FILES_DIR, username)


def file_path(username, name):
    return os.path.join(FILES_DIR, username, name)


def content_disposition(name):
    fallback = "".join(
        c if (c.isascii() and c.isprintable() and c not in '"\\') else "_"
        for c in name
    )
    value = f'attachment; filename="{fallback}"'
    if fallback != name:
        value += f"; filename*=UTF-8''{quote(name, safe='')}"
    return value


def get_file_row(username, name):
    return db.execute(
        "SELECT name, size, modified_at, content_type FROM files WHERE username=? AND name=?",
        (username, name),
    ).fetchone()


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


# ---------------------------------------------------------------- accounts

@app.post("/register")
async def register(request: Request):
    data = await read_json(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        fail(400, "invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 200):
        fail(400, "invalid password")
    if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        fail(409, "username taken")
    salt = secrets.token_bytes(16)
    pwhash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITERATIONS
    )
    db.execute(
        "INSERT INTO users (username, salt, pwhash) VALUES (?, ?, ?)",
        (username, salt, pwhash),
    )
    db.commit()
    os.makedirs(user_dir(username), exist_ok=True)
    return JSONResponse({"username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_json(request)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        fail(400, "username and password are required")
    row = db.execute(
        "SELECT salt, pwhash FROM users WHERE username=?", (username,)
    ).fetchone()
    if row is None:
        fail(401, "wrong username or password")
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), bytes(row["salt"]), PBKDF2_ITERATIONS
    )
    if not hmac.compare_digest(candidate, bytes(row["pwhash"])):
        fail(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO tokens (token, username) VALUES (?, ?)", (token, username))
    db.commit()
    return JSONResponse({"token": token}, status_code=200)


@app.post("/logout")
async def logout(request: Request):
    authenticate(request)
    header = request.headers.get("authorization", "")
    token = header.partition(" ")[2].strip()
    db.execute("DELETE FROM tokens WHERE token=?", (token,))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- files

@app.get("/files")
async def list_files(request: Request):
    user = authenticate(request)
    sort = request.query_params.get("sort", "name")
    order = request.query_params.get("order", "asc")
    if sort not in SORT_COLUMNS or order not in ORDERS:
        fail(400, "invalid sort or order")
    col = SORT_COLUMNS[sort]
    direction = ORDERS[order]
    rows = db.execute(
        f"SELECT name, size, modified_at FROM files WHERE username=? "
        f"ORDER BY {col} {direction}, name ASC",
        (user,),
    ).fetchall()
    files = [
        {"name": r["name"], "size": r["size"], "modified_at": r["modified_at"]}
        for r in rows
    ]
    used = sum(f["size"] for f in files)
    return JSONResponse({"files": files, "used": used, "limit": LIMIT}, status_code=200)


@app.put("/files/{name:path}")
async def put_file(name: str, request: Request):
    user = authenticate(request)
    if not valid_name(name):
        fail(400, "invalid file name")
    data = await request.body()
    ctype = request.headers.get("content-type") or "application/octet-stream"
    size = len(data)

    row = get_file_row(user, name)
    used = db.execute(
        "SELECT COALESCE(SUM(size), 0) FROM files WHERE username=?", (user,)
    ).fetchone()[0]
    old_size = row["size"] if row else 0
    if used - old_size + size > LIMIT:
        fail(413, "storage limit exceeded")

    path = file_path(user, name)
    tmp = os.path.join(TMP_DIR, secrets.token_hex(16))
    try:
        os.makedirs(user_dir(user), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        fail(400, "cannot store file under this name")

    ts = now_ms()
    if row:
        db.execute(
            "UPDATE files SET size=?, modified_at=?, content_type=? WHERE username=? AND name=?",
            (size, ts, ctype, user, name),
        )
        status = 200
    else:
        db.execute(
            "INSERT INTO files (username, name, size, modified_at, content_type) "
            "VALUES (?, ?, ?, ?, ?)",
            (user, name, size, ts, ctype),
        )
        status = 201
    db.commit()
    return JSONResponse(
        {"name": name, "size": size, "modified_at": ts}, status_code=status
    )


@app.get("/files/{name:path}")
async def get_file(name: str, request: Request):
    user = authenticate(request)
    if not valid_name(name):
        fail(400, "invalid file name")
    row = get_file_row(user, name)
    if row is None:
        fail(404, "file not found")
    try:
        with open(file_path(user, name), "rb") as f:
            data = f.read()
    except FileNotFoundError:
        fail(404, "file not found")
    headers = {
        "content-type": row["content_type"],
        "content-disposition": content_disposition(name),
    }
    return Response(content=data, status_code=200, headers=headers)


@app.delete("/files/{name:path}")
async def delete_file(name: str, request: Request):
    user = authenticate(request)
    if not valid_name(name):
        fail(400, "invalid file name")
    row = get_file_row(user, name)
    if row is None:
        fail(404, "file not found")
    try:
        os.remove(file_path(user, name))
    except FileNotFoundError:
        pass
    db.execute("DELETE FROM files WHERE username=? AND name=?", (user, name))
    db.commit()
    return Response(status_code=204)


@app.post("/files/{name:path}/rename")
async def rename_file(name: str, request: Request):
    user = authenticate(request)
    if not valid_name(name):
        fail(400, "invalid file name")
    data = await read_json(request)
    new_name = data.get("new_name")
    if not valid_name(new_name):
        fail(400, "invalid new name")
    row = get_file_row(user, name)
    if row is None:
        fail(404, "file not found")
    if get_file_row(user, new_name) is not None:
        fail(409, "a file with the new name already exists")
    try:
        os.rename(file_path(user, name), file_path(user, new_name))
    except OSError:
        fail(400, "cannot rename file to this name")
    db.execute(
        "UPDATE files SET name=? WHERE username=? AND name=?",
        (new_name, user, name),
    )
    db.commit()
    return JSONResponse(
        {"name": new_name, "size": row["size"], "modified_at": row["modified_at"]},
        status_code=200,
    )


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```