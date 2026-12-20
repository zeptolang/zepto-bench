```python
import asyncio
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
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
SLUG_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
CONTROL_RE = re.compile(r"[\s\x00-\x1f\x7f]")
RANDOM_ALPHABET = string.ascii_letters + string.digits
PBKDF2_ITERATIONS = 120_000
SORTS = {
    "created": "created_ts DESC, id DESC",
    "clicks": "clicks DESC, created_ts DESC, id DESC",
    "slug": "slug ASC",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    clicks INTEGER NOT NULL DEFAULT 0,
    max_clicks INTEGER,
    created_ts INTEGER NOT NULL,
    expires_ts INTEGER
);
CREATE INDEX IF NOT EXISTS idx_links_owner ON links(owner_id);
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


class Database:
    def __init__(self, path):
        self.conn = sqlite3.connect(
            path, check_same_thread=False, isolation_level=None, timeout=30
        )
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)

    def run(self, fn, *args):
        with self.lock:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            try:
                result = fn(c, *args)
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")
            return result


db = None


async def call(fn, *args):
    return await asyncio.to_thread(db.run, fn, *args)


# ---------- helpers: input ----------

async def read_json(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def required(body, key):
    if key not in body or body[key] is None:
        raise ApiError(400, f"{key} is required")
    return body[key]


def _text(v, field):
    if not isinstance(v, str):
        raise ApiError(400, f"{field} must be a string")
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400, f"{field} is not valid text")
    return v


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def v_username(v):
    s = _text(v, "username")
    if not USERNAME_RE.fullmatch(s):
        raise ApiError(400, "invalid username")
    return s


def v_password(v):
    s = _text(v, "password")
    if not (8 <= len(s) <= 100):
        raise ApiError(400, "password must be 8-100 characters")
    return s


def v_url(v):
    if v is None:
        raise ApiError(400, "url is required")
    s = _text(v, "url")
    if not s or len(s) > 2000:
        raise ApiError(400, "url must be 1-2000 characters")
    if CONTROL_RE.search(s):
        raise ApiError(400, "invalid url")
    low = s.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        raise ApiError(400, "url must start with http:// or https://")
    try:
        parts = urlsplit(s)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        raise ApiError(400, "invalid url")
    if not host:
        raise ApiError(400, "invalid url")
    return s


def v_slug(v):
    s = _text(v, "slug")
    if not SLUG_RE.fullmatch(s):
        raise ApiError(400, "invalid slug")
    return s


def v_title(v):
    if v is None:
        return ""
    s = _text(v, "title")
    if len(s) > 100:
        raise ApiError(400, "title must be at most 100 characters")
    return s


def v_max_clicks(v):
    if v is None:
        return None
    if not is_int(v) or not (1 <= v <= 1_000_000):
        raise ApiError(400, "max_clicks must be an integer 1-1000000")
    return v


def v_expires_in(v):
    if v is None:
        return None
    if not is_int(v) or not (1 <= v <= 31_536_000):
        raise ApiError(400, "expires_in must be an integer 1-31536000")
    return v


def bearer_token(request):
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        raise ApiError(401, "missing or invalid token")
    tok = h[7:].strip()
    if not tok:
        raise ApiError(401, "missing or invalid token")
    return tok


async def authenticate(request):
    token = bearer_token(request)
    return await call(_user_for_token, token)


# ---------- helpers: passwords ----------

def hash_password(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", pw.encode("utf-8", "surrogatepass"), salt, PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(pw, stored):
    try:
        _, it, salt_hex, dk_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac(
            "sha256", pw.encode("utf-8", "surrogatepass"),
            bytes.fromhex(salt_hex), int(it),
        )
        return hmac.compare_digest(dk, bytes.fromhex(dk_hex))
    except ValueError:
        return False


# ---------- database operations (run inside a transaction) ----------

def iso(ts):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def link_json(r):
    return {
        "slug": r["slug"],
        "url": r["url"],
        "title": r["title"],
        "clicks": r["clicks"],
        "max_clicks": r["max_clicks"],
        "created_at": iso(r["created_ts"]),
        "expires_at": iso(r["expires_ts"]) if r["expires_ts"] is not None else None,
    }


def _user_for_token(c, token):
    row = c.execute("SELECT user_id FROM tokens WHERE token=?", (token,)).fetchone()
    if row is None:
        raise ApiError(401, "missing or invalid token")
    return row["user_id"]


def _insert_user(c, username, pw_hash):
    if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        raise ApiError(409, "username already taken")
    cur = c.execute(
        "INSERT INTO users(username, password_hash, created_ts) VALUES (?,?,?)",
        (username, pw_hash, int(time.time())),
    )
    return cur.lastrowid


def _find_user(c, username):
    return c.execute(
        "SELECT id, password_hash FROM users WHERE username=?", (username,)
    ).fetchone()


def _create_token(c, uid):
    token = secrets.token_urlsafe(32)
    c.execute(
        "INSERT INTO tokens(token, user_id, created_ts) VALUES (?,?,?)",
        (token, uid, int(time.time())),
    )
    return token


def _slug_exists(c, slug):
    return c.execute("SELECT 1 FROM links WHERE slug=?", (slug,)).fetchone() is not None


def _generate_slug(c):
    for _ in range(100):
        s = "".join(secrets.choice(RANDOM_ALPHABET) for _ in range(8))
        if not _slug_exists(c, s):
            return s
    raise ApiError(500, "could not generate a slug")


def _create_link(c, uid, url, slug, title, max_clicks, expires_in):
    if slug is None:
        slug = _generate_slug(c)
    elif _slug_exists(c, slug):
        raise ApiError(409, "slug already taken")
    now = int(time.time())
    expires_ts = now + expires_in if expires_in is not None else None
    try:
        cur = c.execute(
            "INSERT INTO links(slug, owner_id, url, title, clicks, max_clicks, "
            "created_ts, expires_ts) VALUES (?,?,?,?,0,?,?,?)",
            (slug, uid, url, title, max_clicks, now, expires_ts),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "slug already taken")
    row = c.execute("SELECT * FROM links WHERE id=?", (cur.lastrowid,)).fetchone()
    return link_json(row)


def _owned(c, uid, slug):
    row = c.execute(
        "SELECT * FROM links WHERE slug=? AND owner_id=?", (slug, uid)
    ).fetchone()
    if row is None:
        raise ApiError(404, "link not found")
    return row


def _list_links(c, uid, sort, q):
    rows = c.execute(
        f"SELECT * FROM links WHERE owner_id=? ORDER BY {SORTS[sort]}", (uid,)
    ).fetchall()
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r["title"] or "").lower()]
    return [link_json(r) for r in rows]


def _get_link(c, uid, slug):
    return link_json(_owned(c, uid, slug))


def _update_link(c, uid, slug, changes):
    row = _owned(c, uid, slug)
    url = changes.get("url", row["url"])
    title = changes.get("title", row["title"])
    max_clicks = changes.get("max_clicks", row["max_clicks"]) if "max_clicks" in changes else row["max_clicks"]
    expires_ts = changes["expires_ts"] if "expires_ts" in changes else row["expires_ts"]
    c.execute(
        "UPDATE links SET url=?, title=?, max_clicks=?, expires_ts=? WHERE id=?",
        (url, title, max_clicks, expires_ts, row["id"]),
    )
    row = c.execute("SELECT * FROM links WHERE id=?", (row["id"],)).fetchone()
    return link_json(row)


def _referrer_rows(c, link_id):
    return c.execute(
        "SELECT referrer, clicks FROM referrers WHERE link_id=? "
        "ORDER BY clicks DESC, referrer ASC",
        (link_id,),
    ).fetchall()


def _stats(c, uid, slug):
    row = _owned(c, uid, slug)
    refs = _referrer_rows(c, row["id"])
    return {
        "clicks": row["clicks"],
        "referrers": [{"referrer": r["referrer"], "clicks": r["clicks"]} for r in refs],
    }


def _page(c, uid, slug):
    row = _owned(c, uid, slug)
    refs = _referrer_rows(c, row["id"])
    esc = lambda s: html.escape(str(s), quote=True)
    rows_html = []
    for r in refs:
        ref = r["referrer"]
        if ref.lower().startswith(("http://", "https://")):
            cell = f'<a href="{esc(ref)}">{esc(ref)}</a>'
        else:
            cell = esc(ref)
        rows_html.append(f"<tr><td>{cell}</td><td>{r['clicks']}</td></tr>")
    title_text = row["title"] or row["slug"]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{esc(title_text)} - statistics</title>
</head>
<body>
<h1>{esc(row['title'])}</h1>
<p>Short link: /s/{esc(row['slug'])}</p>
<p>Target: <a href="{esc(row['url'])}">{esc(row['url'])}</a></p>
<p>Clicks: <span id="clicks">{row['clicks']}</span></p>
<table>
<thead><tr><th>Referrer</th><th>Clicks</th></tr></thead>
<tbody>
{''.join(rows_html)}
</tbody>
</table>
</body>
</html>
"""


def _delete_link(c, uid, slug):
    row = _owned(c, uid, slug)
    c.execute("DELETE FROM referrers WHERE link_id=?", (row["id"],))
    c.execute("DELETE FROM links WHERE id=?", (row["id"],))


def _follow(c, slug, referrer):
    row = c.execute("SELECT * FROM links WHERE slug=?", (slug,)).fetchone()
    if row is None:
        raise ApiError(404, "link not found")
    if row["expires_ts"] is not None and time.time() >= row["expires_ts"]:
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


def parse_patch(body, slug):
    changes = {}
    if "slug" in body and body["slug"] is not None and body["slug"] != slug:
        raise ApiError(400, "slug cannot be changed")
    if "url" in body:
        changes["url"] = v_url(body["url"])
    if "title" in body:
        changes["title"] = v_title(body["title"])
    if "max_clicks" in body:
        changes["max_clicks"] = v_max_clicks(body["max_clicks"])
    if "expires_in" in body:
        ev = v_expires_in(body["expires_in"])
        changes["expires_ts"] = None if ev is None else int(time.time()) + ev
    return changes


# ---------- application ----------

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        {"error": str(exc.detail)},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def _validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=400)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/register", status_code=201)
async def register(request: Request):
    body = await read_json(request)
    username = v_username(required(body, "username"))
    password = v_password(required(body, "password"))
    pw_hash = await asyncio.to_thread(hash_password, password)
    uid = await call(_insert_user, username, pw_hash)
    return {"id": uid, "username": username}


@app.post("/login")
async def login(request: Request):
    body = await read_json(request)
    username = _text(required(body, "username"), "username")
    password = _text(required(body, "password"), "password")
    row = await call(_find_user, username)
    if row is None:
        raise ApiError(401, "wrong username or password")
    ok = await asyncio.to_thread(verify_password, password, row["password_hash"])
    if not ok:
        raise ApiError(401, "wrong username or password")
    token = await call(_create_token, row["id"])
    return {"token": token}


@app.post("/links", status_code=201)
async def create_link(request: Request):
    uid = await authenticate(request)
    body = await read_json(request)
    url = v_url(body.get("url"))
    slug = None
    if body.get("slug") is not None:
        slug = v_slug(body["slug"])
    title = v_title(body.get("title"))
    max_clicks = v_max_clicks(body.get("max_clicks"))
    expires_in = v_expires_in(body.get("expires_in"))
    return await call(_create_link, uid, url, slug, title, max_clicks, expires_in)


@app.get("/links")
async def list_links(request: Request):
    uid = await authenticate(request)
    sort = request.query_params.get("sort", "created")
    if sort not in SORTS:
        raise ApiError(400, "invalid sort")
    q = request.query_params.get("q", "")
    return await call(_list_links, uid, sort, q)


@app.get("/links/{slug}")
async def get_link(slug: str, request: Request):
    uid = await authenticate(request)
    return await call(_get_link, uid, slug)


@app.patch("/links/{slug}")
async def update_link(slug: str, request: Request):
    uid = await authenticate(request)
    body = await read_json(request)
    changes = parse_patch(body, slug)
    return await call(_update_link, uid, slug, changes)


@app.delete("/links/{slug}")
async def delete_link(slug: str, request: Request):
    uid = await authenticate(request)
    await call(_delete_link, uid, slug)
    return Response(status_code=204)


@app.get("/links/{slug}/stats")
async def link_stats(slug: str, request: Request):
    uid = await authenticate(request)
    return await call(_stats, uid, slug)


@app.get("/links/{slug}/page")
async def link_page(slug: str, request: Request):
    uid = await authenticate(request)
    doc = await call(_page, uid, slug)
    return HTMLResponse(doc)


@app.get("/s/{slug}")
async def follow_link(slug: str, request: Request):
    referrer = request.headers.get("referer", "")[:500]
    url = await call(_follow, slug, referrer)
    return RedirectResponse(url, status_code=302)


def main():
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    global db
    db = Database(os.path.join(datadir, "shortlinks.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
```