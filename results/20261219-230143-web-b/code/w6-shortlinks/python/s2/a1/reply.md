```python
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import string
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

PBKDF2_ITERATIONS = 100_000
USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
SLUG_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
SLUG_ALPHABET = string.ascii_letters + string.digits
SORT_ORDERS = {
    "created": "ORDER BY created_at DESC, id DESC",
    "clicks": "ORDER BY clicks DESC, id DESC",
    "slug": "ORDER BY slug ASC",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    pw_hash TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    clicks INTEGER NOT NULL DEFAULT 0,
    max_clicks INTEGER,
    created_at REAL NOT NULL,
    expires_at REAL
);
CREATE INDEX IF NOT EXISTS links_user_idx ON links(user_id);
CREATE TABLE IF NOT EXISTS referrers (
    link_id INTEGER NOT NULL REFERENCES links(id) ON DELETE CASCADE,
    referrer TEXT NOT NULL,
    clicks INTEGER NOT NULL,
    PRIMARY KEY (link_id, referrer)
);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def bad(msg):
    return ApiError(400, msg)


class Database:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(
            path, check_same_thread=False, isolation_level=None, timeout=30
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")


db = None


# ---------- exception handlers ----------

def err_response(status, message):
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return err_response(exc.status, exc.message)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return err_response(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    return err_response(400, "invalid request")


# ---------- helpers ----------

def iso(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_password(password):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password, stored):
    try:
        _, iters, salt_hex, dk_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8", "surrogatepass"),
            bytes.fromhex(salt_hex), int(iters),
        )
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, TypeError):
        return False


def parse_json_object(raw):
    try:
        data = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise bad("request body must be valid JSON")
    if not isinstance(data, dict):
        raise bad("request body must be a JSON object")
    return data


def require_str(data, key):
    v = data.get(key)
    if v is None:
        raise bad(f"'{key}' is required")
    if not isinstance(v, str):
        raise bad(f"'{key}' must be a string")
    return v


def validate_url(v):
    if not isinstance(v, str):
        raise bad("'url' must be a string")
    if len(v) > 2000:
        raise bad("'url' is too long")
    low = v.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        raise bad("'url' must start with http:// or https://")
    if any(ord(c) <= 32 or ord(c) == 127 for c in v):
        raise bad("'url' must not contain spaces or control characters")
    try:
        parts = urlsplit(v)
        host = parts.hostname
        parts.port  # raises ValueError on invalid port
    except ValueError:
        raise bad("'url' is not a valid web address")
    if not host:
        raise bad("'url' is not a valid web address")
    return v


def validate_slug(v):
    if not isinstance(v, str) or not SLUG_RE.fullmatch(v):
        raise bad("'slug' must be 3-30 letters, digits, '_' or '-'")
    return v


def validate_title(v):
    if not isinstance(v, str):
        raise bad("'title' must be a string")
    if len(v) > 100:
        raise bad("'title' is too long")
    return v


def validate_int_range(v, name, lo, hi):
    if not isinstance(v, int) or isinstance(v, bool) or not (lo <= v <= hi):
        raise bad(f"'{name}' must be an integer from {lo} to {hi}")
    return v


def validate_max_clicks(v):
    if v is None:
        return None
    return validate_int_range(v, "max_clicks", 1, 1000000)


def validate_expires_in(v):
    if v is None:
        return None
    return validate_int_range(v, "expires_in", 1, 31536000)


def authenticate(conn, auth):
    if not auth:
        raise ApiError(401, "not authenticated")
    scheme, _, token = auth.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "not authenticated")
    row = conn.execute("SELECT user_id FROM tokens WHERE token=?", (token,)).fetchone()
    if row is None:
        raise ApiError(401, "not authenticated")
    return row["user_id"]


def owned_link(conn, uid, slug):
    row = conn.execute(
        "SELECT * FROM links WHERE slug=? AND user_id=?", (slug, uid)
    ).fetchone()
    if row is None:
        raise ApiError(404, "link not found")
    return row


def link_out(row):
    return {
        "slug": row["slug"],
        "url": row["url"],
        "title": row["title"],
        "clicks": row["clicks"],
        "max_clicks": row["max_clicks"],
        "created_at": iso(row["created_at"]),
        "expires_at": iso(row["expires_at"]),
    }


def new_slug(conn):
    while True:
        s = "".join(secrets.choice(SLUG_ALPHABET) for _ in range(8))
        if conn.execute("SELECT 1 FROM links WHERE slug=?", (s,)).fetchone() is None:
            return s


# ---------- users ----------

def do_register(raw):
    data = parse_json_object(raw)
    username = require_str(data, "username")
    password = require_str(data, "password")
    if not USERNAME_RE.fullmatch(username):
        raise bad("'username' must be 3-30 letters, digits, '_' or '-'")
    if not (8 <= len(password) <= 100):
        raise bad("'password' must be 8-100 characters")
    pw_hash = hash_password(password)
    with db.tx() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise ApiError(409, "username is already taken")
        cur = conn.execute(
            "INSERT INTO users (username, pw_hash, created_at) VALUES (?, ?, ?)",
            (username, pw_hash, time.time()),
        )
        uid = cur.lastrowid
    return {"id": uid, "username": username}


def do_login(raw):
    data = parse_json_object(raw)
    username = require_str(data, "username")
    password = require_str(data, "password")
    with db.tx() as conn:
        row = conn.execute(
            "SELECT id, pw_hash FROM users WHERE username=?", (username,)
        ).fetchone()
    if row is None or not verify_password(password, row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO tokens (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, row["id"], time.time()),
        )
    return {"token": token}


# ---------- links ----------

def do_create(auth, raw):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        data = parse_json_object(raw)
        if data.get("url") is None:
            raise bad("'url' is required")
        url = validate_url(data["url"])
        slug = data.get("slug")
        if slug is not None:
            slug = validate_slug(slug)
        title = data.get("title")
        title = "" if title is None else validate_title(title)
        max_clicks = validate_max_clicks(data.get("max_clicks"))
        expires_in = validate_expires_in(data.get("expires_in"))

        now = time.time()
        expires_at = now + expires_in if expires_in is not None else None

        if slug is None:
            slug = new_slug(conn)
        elif conn.execute("SELECT 1 FROM links WHERE slug=?", (slug,)).fetchone():
            raise ApiError(409, "slug is already taken")

        cur = conn.execute(
            "INSERT INTO links (slug, user_id, url, title, clicks, max_clicks, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
            (slug, uid, url, title, max_clicks, now, expires_at),
        )
        row = conn.execute("SELECT * FROM links WHERE id=?", (cur.lastrowid,)).fetchone()
    return link_out(row)


def do_list(auth, sort, q):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        if sort not in SORT_ORDERS:
            raise bad("'sort' must be created, clicks or slug")
        rows = conn.execute(
            f"SELECT * FROM links WHERE user_id=? {SORT_ORDERS[sort]}", (uid,)
        ).fetchall()
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r["title"].lower()]
    return [link_out(r) for r in rows]


def do_get(auth, slug):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        row = owned_link(conn, uid, slug)
    return link_out(row)


def do_patch(auth, slug, raw):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        row = owned_link(conn, uid, slug)
        data = parse_json_object(raw)
        sets = {}
        if "url" in data:
            sets["url"] = validate_url(data["url"])
        if "title" in data:
            sets["title"] = validate_title(data["title"])
        if "max_clicks" in data:
            sets["max_clicks"] = validate_max_clicks(data["max_clicks"])
        if "expires_in" in data:
            ei = validate_expires_in(data["expires_in"])
            sets["expires_at"] = (time.time() + ei) if ei is not None else None
        if sets:
            cols = ", ".join(f"{k}=?" for k in sets)
            conn.execute(
                f"UPDATE links SET {cols} WHERE id=?", (*sets.values(), row["id"])
            )
            row = conn.execute("SELECT * FROM links WHERE id=?", (row["id"],)).fetchone()
    return link_out(row)


def do_delete(auth, slug):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        row = owned_link(conn, uid, slug)
        conn.execute("DELETE FROM referrers WHERE link_id=?", (row["id"],))
        conn.execute("DELETE FROM links WHERE id=?", (row["id"],))
    return None


def do_stats(auth, slug):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        row = owned_link(conn, uid, slug)
        refs = conn.execute(
            "SELECT referrer, clicks FROM referrers WHERE link_id=? "
            "ORDER BY clicks DESC, referrer ASC",
            (row["id"],),
        ).fetchall()
    return {
        "clicks": row["clicks"],
        "referrers": [{"referrer": r["referrer"], "clicks": r["clicks"]} for r in refs],
    }


def render_page(link, refs):
    title = html.escape(link["title"], quote=True)
    url = html.escape(link["url"], quote=True)
    rows = []
    for r in refs:
        ref = r["referrer"]
        esc = html.escape(ref, quote=True)
        if ref.lower().startswith(("http://", "https://")):
            cell = f'<a href="{esc}">{esc}</a>'
        else:
            cell = esc
        rows.append(f"<tr><td>{cell}</td><td>{r['clicks']}</td></tr>")
    rows_html = "\n".join(rows)
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{title} - statistics</title>
</head>
<body>
<h1>{title}</h1>
<p>Target: <a href="{url}">{url}</a></p>
<p>Clicks: {link['clicks']}</p>
<table>
<thead><tr><th>Referrer</th><th>Clicks</th></tr></thead>
<tbody>
{rows_html}
</tbody>
</table>
</body>
</html>
"""


def do_page(auth, slug):
    with db.tx() as conn:
        uid = authenticate(conn, auth)
        row = owned_link(conn, uid, slug)
        refs = conn.execute(
            "SELECT referrer, clicks FROM referrers WHERE link_id=? "
            "ORDER BY clicks DESC, referrer ASC",
            (row["id"],),
        ).fetchall()
    return render_page(row, refs)


def do_follow(slug, referer):
    with db.tx() as conn:
        row = conn.execute("SELECT * FROM links WHERE slug=?", (slug,)).fetchone()
        if row is None:
            raise ApiError(404, "link not found")
        now = time.time()
        if row["expires_at"] is not None and now >= row["expires_at"]:
            raise ApiError(410, "link has expired")
        if row["max_clicks"] is not None and row["clicks"] >= row["max_clicks"]:
            raise ApiError(410, "link click limit reached")
        conn.execute("UPDATE links SET clicks = clicks + 1 WHERE id=?", (row["id"],))
        conn.execute(
            "INSERT INTO referrers (link_id, referrer, clicks) VALUES (?, ?, 1) "
            "ON CONFLICT(link_id, referrer) DO UPDATE SET clicks = clicks + 1",
            (row["id"], referer),
        )
        url = row["url"]
    if not url.isascii():
        url = quote(url, safe="%!#$&'()*+,/:;=?@[]~-._")
    return url


# ---------- routes ----------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/register")
async def register(request: Request):
    raw = await request.body()
    result = await run_in_threadpool(do_register, raw)
    return JSONResponse(result, status_code=201)


@app.post("/login")
async def login(request: Request):
    raw = await request.body()
    result = await run_in_threadpool(do_login, raw)
    return JSONResponse(result)


@app.post("/links")
async def create_link(request: Request):
    auth = request.headers.get("authorization")
    raw = await request.body()
    result = await run_in_threadpool(do_create, auth, raw)
    return JSONResponse(result, status_code=201)


@app.get("/links")
async def list_links(request: Request):
    auth = request.headers.get("authorization")
    sort = request.query_params.get("sort", "created")
    q = request.query_params.get("q", "")
    result = await run_in_threadpool(do_list, auth, sort, q)
    return JSONResponse(result)


@app.get("/links/{slug}")
async def get_link(slug: str, request: Request):
    auth = request.headers.get("authorization")
    result = await run_in_threadpool(do_get, auth, slug)
    return JSONResponse(result)


@app.patch("/links/{slug}")
async def patch_link(slug: str, request: Request):
    auth = request.headers.get("authorization")
    raw = await request.body()
    result = await run_in_threadpool(do_patch, auth, slug, raw)
    return JSONResponse(result)


@app.delete("/links/{slug}")
async def delete_link(slug: str, request: Request):
    auth = request.headers.get("authorization")
    await run_in_threadpool(do_delete, auth, slug)
    return Response(status_code=204)


@app.get("/links/{slug}/stats")
async def link_stats(slug: str, request: Request):
    auth = request.headers.get("authorization")
    result = await run_in_threadpool(do_stats, auth, slug)
    return JSONResponse(result)


@app.get("/links/{slug}/page")
async def link_page(slug: str, request: Request):
    auth = request.headers.get("authorization")
    result = await run_in_threadpool(do_page, auth, slug)
    return HTMLResponse(result)


@app.get("/s/{slug}")
async def follow(slug: str, request: Request):
    referer = request.headers.get("referer", "")[:500]
    location = await run_in_threadpool(do_follow, slug, referer)
    return Response(status_code=302, headers={"Location": location})


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    db = Database(os.path.join(datadir, "shortlinks.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```