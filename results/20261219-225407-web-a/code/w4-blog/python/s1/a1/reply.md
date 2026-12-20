```python
import hmac
import html
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1_000_000
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or None
ADMIN_PASSWORD_BYTES = ADMIN_PASSWORD.encode("utf-8") if ADMIN_PASSWORD else None
DB_PATH = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    website TEXT,
    email TEXT,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    website TEXT,
    email TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id);
CREATE INDEX IF NOT EXISTS idx_posts_created ON posts(created_at);
"""

POST_SORTS = {"created_at": "created_at", "title": "title", "author": "author"}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def now_ms():
    return int(time.time() * 1000)


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def nl2br(s):
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return "<br>".join(esc(part) for part in s.split("\n"))


def _ci_contains(hay, needle):
    if hay is None or needle is None:
        return 0
    return 1 if str(needle).casefold() in str(hay).casefold() else 0


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.create_function("ci_contains", 2, _ci_contains, deterministic=True)
    return conn


def init_db():
    with closing(connect()) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def parse_id(s):
    if re.fullmatch(r"[0-9]{1,18}", s):
        return int(s)
    return None


def parse_int_param(value, lo, hi, default):
    if value is None:
        return default
    if not re.fullmatch(r"[0-9]+", value):
        raise ApiError(400, "invalid integer parameter")
    n = int(value)
    if not (lo <= n <= hi):
        raise ApiError(400, "parameter out of range")
    return n


# ---------- body and validation ----------

async def read_json(request):
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > MAX_BODY:
                raise ApiError(413, "request body too large")
        except ValueError:
            pass
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > MAX_BODY:
            raise ApiError(413, "request body too large")
    try:
        data = json.loads(bytes(buf).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError(400, "body must be valid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def req_str(data, name, min_len, max_len):
    if name not in data or data[name] is None:
        raise ApiError(400, f"missing field: {name}")
    v = data[name]
    if not isinstance(v, str):
        raise ApiError(400, f"field must be a string: {name}")
    if not (min_len <= len(v) <= max_len):
        raise ApiError(400, f"field has invalid length: {name}")
    return v


def opt_str(data, name, max_len):
    v = data.get(name)
    if v is None:
        return None
    if not isinstance(v, str):
        raise ApiError(400, f"field must be a string: {name}")
    if len(v) > max_len:
        raise ApiError(400, f"field too long: {name}")
    return v


def opt_website(data):
    v = opt_str(data, "website", 300)
    if v is not None and not (v.startswith("http://") or v.startswith("https://")):
        raise ApiError(400, "website must begin with http:// or https://")
    return v


# ---------- auth and serialization ----------

def is_admin(request):
    if ADMIN_PASSWORD_BYTES is None:
        return False
    for name, value in request.headers.raw:
        if name.lower() == b"x-admin-password":
            return hmac.compare_digest(value, ADMIN_PASSWORD_BYTES)
    return False


def post_json(row, admin):
    d = {
        "id": row["id"],
        "title": row["title"],
        "author": row["author"],
        "text": row["text"],
        "website": row["website"],
        "created_at": row["created_at"],
    }
    if admin:
        d["email"] = row["email"]
    return d


def comment_json(row, admin):
    d = {
        "id": row["id"],
        "post_id": row["post_id"],
        "author": row["author"],
        "text": row["text"],
        "website": row["website"],
        "created_at": row["created_at"],
    }
    if admin:
        d["email"] = row["email"]
    return d


def build_where(author, q):
    clauses, params = [], []
    if author is not None:
        clauses.append("author = ?")
        params.append(author)
    if q is not None:
        clauses.append("(ci_contains(title, ?) = 1 OR ci_contains(text, ?) = 1)")
        params.extend([q, q])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


# ---------- JSON API ----------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/api/posts")
async def create_post(request: Request):
    data = await read_json(request)
    title = req_str(data, "title", 1, 200)
    author = req_str(data, "author", 1, 50)
    text = req_str(data, "text", 1, 10000)
    website = opt_website(data)
    email = opt_str(data, "email", 100)
    with closing(connect()) as conn:
        cur = conn.execute(
            "INSERT INTO posts (title, author, text, website, email, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, author, text, website, email, now_ms()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return JSONResponse(post_json(row, False), status_code=201)


@app.post("/api/posts/{post_id}/comments")
async def create_comment(post_id: str, request: Request):
    data = await read_json(request)
    author = req_str(data, "author", 1, 50)
    text = req_str(data, "text", 1, 2000)
    website = opt_website(data)
    email = opt_str(data, "email", 100)
    pid = parse_id(post_id)
    with closing(connect()) as conn:
        if pid is None or conn.execute(
            "SELECT 1 FROM posts WHERE id = ?", (pid,)
        ).fetchone() is None:
            raise ApiError(404, "post not found")
        cur = conn.execute(
            "INSERT INTO comments (post_id, author, text, website, email, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (pid, author, text, website, email, now_ms()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM comments WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return JSONResponse(comment_json(row, False), status_code=201)


@app.get("/api/posts")
async def list_posts(request: Request):
    qp = request.query_params
    author = qp.get("author")
    q = qp.get("q")
    sort = qp.get("sort", "created_at")
    order = qp.get("order", "desc")
    if sort not in POST_SORTS:
        raise ApiError(400, "invalid sort")
    if order not in ("asc", "desc"):
        raise ApiError(400, "invalid order")
    limit = parse_int_param(qp.get("limit"), 1, 100, 20)
    offset = parse_int_param(qp.get("offset"), 0, 10**18, 0)
    where, params = build_where(author, q)
    direction = "ASC" if order == "asc" else "DESC"
    col = POST_SORTS[sort]
    sql = (
        f"SELECT * FROM posts {where} "
        f"ORDER BY {col} {direction}, id {direction} LIMIT ? OFFSET ?"
    )
    admin = is_admin(request)
    with closing(connect()) as conn:
        rows = conn.execute(sql, params + [limit, offset]).fetchall()
    return {"posts": [post_json(r, admin) for r in rows]}


@app.get("/api/posts/{post_id}")
async def get_post(post_id: str, request: Request):
    pid = parse_id(post_id)
    admin = is_admin(request)
    with closing(connect()) as conn:
        row = None
        if pid is not None:
            row = conn.execute("SELECT * FROM posts WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise ApiError(404, "post not found")
        comments = conn.execute(
            "SELECT * FROM comments WHERE post_id = ? ORDER BY created_at ASC, id ASC",
            (pid,),
        ).fetchall()
    out = post_json(row, admin)
    out["comments"] = [comment_json(c, admin) for c in comments]
    return out


@app.delete("/api/posts/{post_id}")
async def delete_post(post_id: str, request: Request):
    if not is_admin(request):
        raise ApiError(401, "administrator password required")
    pid = parse_id(post_id)
    if pid is None:
        raise ApiError(404, "post not found")
    with closing(connect()) as conn:
        if conn.execute("SELECT 1 FROM posts WHERE id = ?", (pid,)).fetchone() is None:
            raise ApiError(404, "post not found")
        conn.execute("DELETE FROM comments WHERE post_id = ?", (pid,))
        conn.execute("DELETE FROM posts WHERE id = ?", (pid,))
        conn.commit()
    return Response(status_code=204)


@app.delete("/api/comments/{comment_id}")
async def delete_comment(comment_id: str, request: Request):
    if not is_admin(request):
        raise ApiError(401, "administrator password required")
    cid = parse_id(comment_id)
    if cid is None:
        raise ApiError(404, "comment not found")
    with closing(connect()) as conn:
        cur = conn.execute("DELETE FROM comments WHERE id = ?", (cid,))
        conn.commit()
        if cur.rowcount == 0:
            raise ApiError(404, "comment not found")
    return Response(status_code=204)


# ---------- HTML pages ----------

def layout(title, body_html, meta=""):
    return (
        '<!DOCTYPE html>\n'
        '<html lang="en">\n'
        '<head>\n'
        '<meta charset="utf-8">\n'
        f'<title>{esc(title)}</title>\n'
        f'{meta}\n'
        '</head>\n'
        '<body>\n'
        '<h1><a href="/">Blog with guestbook</a></h1>\n'
        f'{body_html}\n'
        '</body>\n'
        '</html>\n'
    )


def author_link(author, website):
    if website:
        return f'<a href="{esc(website)}">{esc(author)}</a>'
    return esc(author)


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    q = request.query_params.get("q") or None
    where, params = build_where(None, q)
    sql = (
        f"SELECT id, title, author FROM posts {where} "
        "ORDER BY created_at DESC, id DESC LIMIT 20"
    )
    with closing(connect()) as conn:
        rows = conn.execute(sql, params).fetchall()

    parts = [
        '<form method="get" action="/">'
        f'<input type="text" name="q" value="{esc(q or "")}">'
        '<button type="submit">Search</button>'
        '</form>'
    ]
    if q:
        parts.append(f"<p>Results for: {esc(q)}</p>")
    if rows:
        items = "".join(
            f'<li><a href="/posts/{r["id"]}">{esc(r["title"])}</a> by {esc(r["author"])}</li>'
            for r in rows
        )
        parts.append(f"<ul>{items}</ul>")
    else:
        parts.append("<p>No posts.</p>")
    return HTMLResponse(layout("Blog with guestbook", "\n".join(parts)))


@app.get("/posts/{post_id}", response_class=HTMLResponse)
async def post_page(post_id: str):
    pid = parse_id(post_id)
    with closing(connect()) as conn:
        row = None
        if pid is not None:
            row = conn.execute("SELECT * FROM posts WHERE id = ?", (pid,)).fetchone()
        if row is None:
            return HTMLResponse(
                layout("Not found", "<p>Post not found.</p>"), status_code=404
            )
        comments = conn.execute(
            "SELECT * FROM comments WHERE post_id = ? ORDER BY created_at ASC, id ASC",
            (pid,),
        ).fetchall()

    data = post_json(row, False)
    data["comments"] = [comment_json(c, False) for c in comments]
    script_json = (
        json.dumps(data)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    meta = f'<meta name="description" content="{esc(row["text"][:150])}">'

    parts = [
        f'<h2>{esc(row["title"])}</h2>',
        f'<p>by {author_link(row["author"], row["website"])}</p>',
        f'<div class="text">{nl2br(row["text"])}</div>',
        '<h3>Comments</h3>',
    ]
    for c in comments:
        parts.append(
            '<div class="comment">'
            f'<p>{author_link(c["author"], c["website"])}</p>'
            f'<div>{nl2br(c["text"])}</div>'
            '</div>'
        )
    parts.append(
        f'<script type="application/json" id="post-data">{script_json}</script>'
    )
    return HTMLResponse(
        layout(row["title"], "\n".join(parts), meta=meta)
    )


# ---------- error handling ----------

@app.exception_handler(ApiError)
async def _api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail if isinstance(exc.detail, str) else "error"
    headers = getattr(exc, "headers", None)
    path = request.url.path
    if path == "/api" or path.startswith("/api/"):
        return JSONResponse(
            {"error": detail}, status_code=exc.status_code, headers=headers
        )
    return HTMLResponse(
        layout("Error", f"<p>{esc(detail)}</p>"),
        status_code=exc.status_code,
        headers=headers,
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    DB_PATH = os.path.join(sys.argv[2], "blog.db")
    os.makedirs(sys.argv[2], exist_ok=True)
    init_db()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```