```python
import asyncio
import contextlib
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
from datetime import datetime, timezone
from typing import Optional

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

USERNAME_RE = re.compile(r"[A-Za-z0-9_\-]{3,30}")
SLUG_RE = re.compile(r"[A-Za-z0-9_\-]{3,30}")
RANDOM_ALPHABET = string.ascii_letters + string.digits
PBKDF2_ITERS = 120_000
SORTS = {
    "created": "created_at DESC, id DESC",
    "clicks": "clicks DESC, id DESC",
    "slug": "slug ASC",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id),
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    clicks INTEGER NOT NULL DEFAULT 0,
    max_clicks INTEGER,
    created_at INTEGER NOT NULL,
    expires_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_links_user ON links(user_id);
CREATE TABLE IF NOT EXISTS referrers (
    link_id INTEGER NOT NULL REFERENCES links(id) ON DELETE CASCADE,
    referrer TEXT NOT NULL,
    clicks INTEGER NOT NULL,
    PRIMARY KEY (link_id, referrer)
);
"""

_conn: Optional[sqlite3.Connection] = None
_lock = threading.RLock()


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def now_ts() -> int:
    return int(time.time())


def fmt_ts(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_db(datadir: str) -> None:
    global _conn
    os.makedirs(datadir, exist_ok=True)
    path = os.path.join(datadir, "shortlinks.db")
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    _conn = conn


@contextlib.contextmanager
def transaction():
    with _lock:
        _conn.execute("BEGIN IMMEDIATE")
        try:
            yield _conn
        except BaseException:
            _conn.execute("ROLLBACK")
            raise
        else:
            _conn.execute("COMMIT")


# ---------- password and token helpers ----------

def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PBKDF2_ITERS)
    return f"pbkdf2_sha256${PBKDF2_ITERS}${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt_hex, dk_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk, bytes.fromhex(dk_hex))
    except Exception:
        return False


# ---------- database operations (sync, run in threads) ----------

def db_create_user(username: str, phash: str) -> int:
    with _lock:
        try:
            cur = _conn.execute(
                "INSERT INTO users(username, password_hash, created_at) VALUES (?,?,?)",
                (username, phash, now_ts()),
            )
        except sqlite3.IntegrityError:
            raise ApiError(409, "username already taken")
        return cur.lastrowid


def login_sync(username: str, password: str):
    with _lock:
        user = _conn.execute("SELECT id, password_hash FROM users WHERE username=?", (username,)).fetchone()
    if user is None or not verify_password(password, user["password_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    with _lock:
        _conn.execute("INSERT INTO tokens(token, user_id) VALUES (?,?)", (token, user["id"]))
    return token


def db_user_for_token(token: str):
    with _lock:
        row = _conn.execute("SELECT user_id FROM tokens WHERE token=?", (token,)).fetchone()
    return row["user_id"] if row else None


def random_slug() -> str:
    return "".join(secrets.choice(RANDOM_ALPHABET) for _ in range(8))


def db_create_link(user_id, url, slug, title, max_clicks, expires_at):
    now = now_ts()
    with _lock:
        sql = (
            "INSERT INTO links(slug, user_id, url, title, clicks, max_clicks, created_at, expires_at) "
            "VALUES (?,?,?,?,0,?,?,?)"
        )
        if slug is not None:
            try:
                _conn.execute(sql, (slug, user_id, url, title, max_clicks, now, expires_at))
            except sqlite3.IntegrityError:
                raise ApiError(409, "slug already taken")
            chosen = slug
        else:
            chosen = None
            for _ in range(200):
                candidate = random_slug()
                try:
                    _conn.execute(sql, (candidate, user_id, url, title, max_clicks, now, expires_at))
                    chosen = candidate
                    break
                except sqlite3.IntegrityError:
                    continue
            if chosen is None:
                raise ApiError(500, "could not allocate slug")
        return _conn.execute("SELECT * FROM links WHERE slug=?", (chosen,)).fetchone()


def db_list_links(user_id, sort):
    with _lock:
        return _conn.execute(
            f"SELECT * FROM links WHERE user_id=? ORDER BY {SORTS[sort]}", (user_id,)
        ).fetchall()


def db_get_owned(user_id, slug):
    with _lock:
        row = _conn.execute(
            "SELECT * FROM links WHERE slug=? AND user_id=?", (slug, user_id)
        ).fetchone()
    if row is None:
        raise ApiError(404, "link not found")
    return row


def db_update_link(user_id, slug, sets: dict):
    with _lock:
        row = _conn.execute(
            "SELECT id FROM links WHERE slug=? AND user_id=?", (slug, user_id)
        ).fetchone()
        if row is None:
            raise ApiError(404, "link not found")
        if sets:
            cols = ", ".join(f"{k}=?" for k in sets)
            _conn.execute(
                f"UPDATE links SET {cols} WHERE id=?", (*sets.values(), row["id"])
            )
        return _conn.execute("SELECT * FROM links WHERE id=?", (row["id"],)).fetchone()


def db_delete_link(user_id, slug):
    with transaction() as c:
        row = c.execute(
            "SELECT id FROM links WHERE slug=? AND user_id=?", (slug, user_id)
        ).fetchone()
        if row is None:
            raise ApiError(404, "link not found")
        c.execute("DELETE FROM referrers WHERE link_id=?", (row["id"],))
        c.execute("DELETE FROM links WHERE id=?", (row["id"],))


def db_stats(user_id, slug):
    with _lock:
        row = _conn.execute(
            "SELECT * FROM links WHERE slug=? AND user_id=?", (slug, user_id)
        ).fetchone()
        if row is None:
            raise ApiError(404, "link not found")
        refs = _conn.execute(
            "SELECT referrer, clicks FROM referrers WHERE link_id=? ORDER BY clicks DESC, referrer ASC",
            (row["id"],),
        ).fetchall()
    return row, refs


def db_follow(slug, referrer):
    with transaction() as c:
        row = c.execute(
            "SELECT id, url, clicks, max_clicks, expires_at FROM links WHERE slug=?", (slug,)
        ).fetchone()
        if row is None:
            raise ApiError(404, "link not found")
        now = now_ts()
        if row["expires_at"] is not None and now >= row["expires_at"]:
            raise ApiError(410, "link expired")
        if row["max_clicks"] is not None and row["clicks"] >= row["max_clicks"]:
            raise ApiError(410, "click limit reached")
        c.execute("UPDATE links SET clicks = clicks + 1 WHERE id=?", (row["id"],))
        c.execute(
            "INSERT INTO referrers(link_id, referrer, clicks) VALUES (?,?,1) "
            "ON CONFLICT(link_id, referrer) DO UPDATE SET clicks = clicks + 1",
            (row["id"], referrer),
        )
        return row["url"]


# ---------- validation helpers ----------

def check_utf8(s: str) -> None:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400, "invalid characters")


async def read_json(request: Request) -> dict:
    raw = await request.body()
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def req_str(data: dict, key: str) -> str:
    v = data.get(key)
    if v is None:
        raise ApiError(400, f"missing field: {key}")
    if not isinstance(v, str):
        raise ApiError(400, f"{key} must be a string")
    check_utf8(v)
    return v


def parse_url(v) -> str:
    if not isinstance(v, str):
        raise ApiError(400, "url must be a string")
    check_utf8(v)
    if not v or len(v) > 2000:
        raise ApiError(400, "url must be 1-2000 characters")
    if any(ord(c) <= 32 or ord(c) == 127 for c in v):
        raise ApiError(400, "url contains invalid characters")
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(v)
        host = parts.hostname
    except ValueError:
        raise ApiError(400, "invalid url")
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc or not host:
        raise ApiError(400, "url must be a complete http:// or https:// address")
    return v


def parse_title(v) -> str:
    if not isinstance(v, str):
        raise ApiError(400, "title must be a string")
    check_utf8(v)
    if len(v) > 100:
        raise ApiError(400, "title must be at most 100 characters")
    return v


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def parse_max_clicks(v) -> int:
    if not is_int(v) or not (1 <= v <= 1000000):
        raise ApiError(400, "max_clicks must be an integer 1-1000000")
    return v


def parse_expires_in(v) -> int:
    if not is_int(v) or not (1 <= v <= 31536000):
        raise ApiError(400, "expires_in must be an integer 1-31536000")
    return v


# ---------- auth ----------

async def current_user(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "missing or invalid token")
    uid = await asyncio.to_thread(db_user_for_token, token)
    if uid is None:
        raise ApiError(401, "missing or invalid token")
    return uid


# ---------- app ----------

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException):
    headers = dict(exc.headers) if exc.headers else None
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code, headers=headers)


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=400)


def link_out(r) -> dict:
    return {
        "slug": r["slug"],
        "url": r["url"],
        "title": r["title"],
        "clicks": r["clicks"],
        "max_clicks": r["max_clicks"],
        "created_at": fmt_ts(r["created_at"]),
        "expires_at": fmt_ts(r["expires_at"]),
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/register", status_code=201)
async def register(request: Request):
    data = await read_json(request)
    username = req_str(data, "username")
    password = req_str(data, "password")
    if not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "username must be 3-30 letters, digits, '_' or '-'")
    if not (8 <= len(password) <= 100):
        raise ApiError(400, "password must be 8-100 characters")
    phash = await asyncio.to_thread(hash_password, password)
    uid = await asyncio.to_thread(db_create_user, username, phash)
    return {"id": uid, "username": username}


@app.post("/login")
async def login(request: Request):
    data = await read_json(request)
    username = req_str(data, "username")
    password = req_str(data, "password")
    token = await asyncio.to_thread(login_sync, username, password)
    if token is None:
        raise ApiError(401, "wrong username or password")
    return {"token": token}


@app.post("/links", status_code=201)
async def create_link(request: Request, user_id: int = Depends(current_user)):
    data = await read_json(request)
    url = parse_url(data.get("url"))
    if data.get("url") is None:
        raise ApiError(400, "missing field: url")

    slug = data.get("slug")
    if slug is not None:
        if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
            raise ApiError(400, "slug must be 3-30 letters, digits, '_' or '-'")

    title_v = data.get("title")
    title = "" if title_v is None else parse_title(title_v)

    mc_v = data.get("max_clicks")
    max_clicks = None if mc_v is None else parse_max_clicks(mc_v)

    ei_v = data.get("expires_in")
    expires_at = None if ei_v is None else now_ts() + parse_expires_in(ei_v)

    row = await asyncio.to_thread(db_create_link, user_id, url, slug, title, max_clicks, expires_at)
    return JSONResponse(link_out(row), status_code=201)


@app.get("/links")
async def list_links(
    sort: Optional[str] = None,
    q: Optional[str] = None,
    user_id: int = Depends(current_user),
):
    if sort is None:
        sort = "created"
    if sort not in SORTS:
        raise ApiError(400, "sort must be created, clicks or slug")
    rows = await asyncio.to_thread(db_list_links, user_id, sort)
    if q is not None:
        needle = q.casefold()
        rows = [r for r in rows if needle in r["title"].casefold()]
    return [link_out(r) for r in rows]


@app.get("/links/{slug}")
async def get_link(slug: str, user_id: int = Depends(current_user)):
    row = await asyncio.to_thread(db_get_owned, user_id, slug)
    return link_out(row)


@app.patch("/links/{slug}")
async def patch_link(slug: str, request: Request, user_id: int = Depends(current_user)):
    data = await read_json(request)
    if "slug" in data and data["slug"] != slug:
        raise ApiError(400, "slug cannot be changed")

    sets = {}
    if "url" in data:
        sets["url"] = parse_url(data["url"])
    if "title" in data:
        if data["title"] is None:
            raise ApiError(400, "title must be a string")
        sets["title"] = parse_title(data["title"])
    if "max_clicks" in data:
        v = data["max_clicks"]
        sets["max_clicks"] = None if v is None else parse_max_clicks(v)
    if "expires_in" in data:
        v = data["expires_in"]
        sets["expires_at"] = None if v is None else now_ts() + parse_expires_in(v)

    row = await asyncio.to_thread(db_update_link, user_id, slug, sets)
    return link_out(row)


@app.delete("/links/{slug}", status_code=204)
async def delete_link(slug: str, user_id: int = Depends(current_user)):
    await asyncio.to_thread(db_delete_link, user_id, slug)
    return Response(status_code=204)


@app.get("/links/{slug}/stats")
async def link_stats(slug: str, user_id: int = Depends(current_user)):
    row, refs = await asyncio.to_thread(db_stats, user_id, slug)
    return {
        "clicks": row["clicks"],
        "referrers": [{"referrer": r["referrer"], "clicks": r["clicks"]} for r in refs],
    }


def render_stats_page(row, refs) -> str:
    def e(s) -> str:
        return html.escape(str(s), quote=True)

    rows_html = []
    for r in refs:
        ref = r["referrer"]
        if ref.lower().startswith(("http://", "https://")):
            cell = f'<a href="{e(ref)}">{e(ref)}</a>'
        else:
            cell = e(ref)
        rows_html.append(f"<tr><td>{cell}</td><td>{r['clicks']}</td></tr>")

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head><meta charset="utf-8">'
        f"<title>Statistics: {e(row['slug'])}</title></head>\n"
        "<body>\n"
        f"<h1>{e(row['title'])}</h1>\n"
        f"<p>Short link: /s/{e(row['slug'])}</p>\n"
        f'<p>Target: <a href="{e(row["url"])}">{e(row["url"])}</a></p>\n'
        f"<p>Clicks: <span id=\"clicks\">{row['clicks']}</span></p>\n"
        "<table>\n<thead><tr><th>Referrer</th><th>Clicks</th></tr></thead>\n"
        "<tbody>\n" + "\n".join(rows_html) + "\n</tbody>\n</table>\n"
        "</body>\n</html>\n"
    )


@app.get("/links/{slug}/page")
async def link_page(slug: str, user_id: int = Depends(current_user)):
    row, refs = await asyncio.to_thread(db_stats, user_id, slug)
    return HTMLResponse(content=render_stats_page(row, refs), status_code=200)


@app.get("/s/{slug}")
async def follow(slug: str, request: Request):
    referrer = request.headers.get("referer", "")[:500]
    url = await asyncio.to_thread(db_follow, slug, referrer)
    return RedirectResponse(url, status_code=302)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
```