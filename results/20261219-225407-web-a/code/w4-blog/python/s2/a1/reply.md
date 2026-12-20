```python
import hmac
import html
import json
import os
import re
import sqlite3
import sys
import threading
import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1_000_000
MAX_INT = 2**63 - 1
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
DB_LOCK = threading.Lock()
DB = None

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
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id, id);
"""

SORT_COLUMNS = {"created_at": "created_at", "title": "title", "author": "author"}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    if request.url.path == "/api" or request.url.path.startswith("/api/"):
        return JSONResponse(
            {"error": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers
        )
    body = f"<h1>{exc.status_code}</h1>\n<p>{html.escape(str(exc.detail))}</p>"
    return HTMLResponse(page("Error", body), status_code=exc.status_code)


# ---------- database helpers ----------

def _ci(s):
    return s.casefold() if isinstance(s, str) else s


def db_init(path):
    global DB
    DB = sqlite3.connect(path, check_same_thread=False)
    DB.row_factory = sqlite3.Row
    DB.create_function("ci", 1, _ci, deterministic=True)
    DB.execute("PRAGMA journal_mode=WAL")
    DB.executescript(SCHEMA)
    DB.commit()


def fetch_post(pid):
    # caller must hold DB_LOCK
    return DB.execute("SELECT * FROM posts WHERE id = ?", (pid,)).fetchone()


def fetch_comments(pid):
    # caller must hold DB_LOCK
    return DB.execute(
        "SELECT * FROM comments WHERE post_id = ? ORDER BY id ASC", (pid,)
    ).fetchall()


def query_posts(author, q, sort, order, limit, offset):
    where = []
    args = []
    if author is not None:
        where.append("author = ?")
        args.append(author)
    if q:
        needle = q.casefold()
        where.append("(instr(ci(title), ?) > 0 OR instr(ci(text), ?) > 0)")
        args.append(needle)
        args.append(needle)
    sql = "SELECT * FROM posts"
    if where:
        sql += " WHERE " + " AND ".join(where)
    direction = "ASC" if order == "asc" else "DESC"
    sql += f" ORDER BY {SORT_COLUMNS[sort]} {direction}, id {direction} LIMIT ? OFFSET ?"
    args.append(limit)
    args.append(offset)
    with DB_LOCK:
        return DB.execute(sql, args).fetchall()


# ---------- general helpers ----------

def now_ms():
    return int(time.time() * 1000)


def parse_id(raw):
    if not re.fullmatch(r"[0-9]+", raw) or len(raw) > 18:
        return None
    return int(raw)


def parse_bounded(raw, default, lo, hi):
    if raw is None:
        return default
    if not re.fullmatch(r"[0-9]+", raw) or len(raw) > 18:
        raise ApiError(400, "invalid number")
    v = int(raw)
    if v < lo or v > hi:
        raise ApiError(400, "number out of range")
    return v


def is_admin(request: Request):
    if not ADMIN_PASSWORD:
        return False
    supplied = request.headers.get("x-admin-password")
    if supplied is None:
        return False
    try:
        raw = supplied.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return hmac.compare_digest(raw, ADMIN_PASSWORD.encode("utf-8", "surrogateescape"))


def check_text(value, name, min_len, max_len):
    if not isinstance(value, str):
        raise ApiError(400, f"{name} must be a string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError(400, f"{name} is not valid text")
    if len(value) < min_len or len(value) > max_len:
        raise ApiError(400, f"{name} must be {min_len} to {max_len} characters")
    return value


def required_text(data, name, min_len, max_len):
    if data.get(name) is None:
        raise ApiError(400, f"missing field {name}")
    return check_text(data[name], name, min_len, max_len)


def optional_text(data, name, min_len, max_len):
    if data.get(name) is None:
        return None
    return check_text(data[name], name, min_len, max_len)


def optional_website(data):
    v = optional_text(data, "website", 0, 300)
    if v is None:
        return None
    if not (v.startswith("http://") or v.startswith("https://")):
        raise ApiError(400, "website must begin with http:// or https://")
    return v


async def read_body_object(request: Request):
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
        data = json.loads(bytes(buf))
    except (ValueError, RecursionError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def post_dict(row, admin):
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


def comment_dict(row, admin):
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


def post_with_comments(row, comments, admin):
    d = post_dict(row, admin)
    d["comments"] = [comment_dict(c, admin) for c in comments]
    return d


# ---------- HTML helpers ----------

def page(title, body, head_extra=""):
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{html.escape(title)}</title>\n"
        f"{head_extra}\n"
        "</head>\n<body>\n"
        '<header><a href="/">Blog</a></header>\n'
        f"<main>\n{body}\n</main>\n"
        "</body>\n</html>\n"
    )


def text_to_html(s):
    escaped = html.escape(s, quote=True)
    return escaped.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def author_link(author, website):
    name = html.escape(author, quote=True)
    if website:
        return f'<a href="{html.escape(website, quote=True)}">{name}</a>'
    return name


def render_comment(c):
    return (
        '<div class="comment">\n'
        f'<p class="meta">{author_link(c["author"], c["website"])}</p>\n'
        f'<div class="text">{text_to_html(c["text"])}</div>\n'
        "</div>\n"
    )


def script_json(obj):
    s = json.dumps(obj)
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


# ---------- health ----------

@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- JSON API ----------

@app.post("/api/posts")
async def create_post(request: Request):
    data = await read_body_object(request)
    title = required_text(data, "title", 1, 200)
    author = required_text(data, "author", 1, 50)
    text = required_text(data, "text", 1, 10000)
    website = optional_website(data)
    email = optional_text(data, "email", 0, 100)
    with DB_LOCK:
        cur = DB.execute(
            "INSERT INTO posts (title, author, text, website, email, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, author, text, website, email, now_ms()),
        )
        DB.commit()
        row = fetch_post(cur.lastrowid)
        out = post_dict(row, False)
    return JSONResponse(out, status_code=201)


@app.post("/api/posts/{post_id}/comments")
async def create_comment(post_id: str, request: Request):
    data = await read_body_object(request)
    author = required_text(data, "author", 1, 50)
    text = required_text(data, "text", 1, 2000)
    website = optional_website(data)
    email = optional_text(data, "email", 0, 100)
    pid = parse_id(post_id)
    with DB_LOCK:
        if pid is None or fetch_post(pid) is None:
            raise ApiError(404, "post not found")
        cur = DB.execute(
            "INSERT INTO comments (post_id, author, text, website, email, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (pid, author, text, website, email, now_ms()),
        )
        DB.commit()
        row = DB.execute(
            "SELECT * FROM comments WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        out = comment_dict(row, False)
    return JSONResponse(out, status_code=201)


@app.get("/api/posts")
def list_posts_api(request: Request):
    params = request.query_params
    author = params.get("author")
    q = params.get("q")
    sort = params.get("sort", "created_at")
    order = params.get("order", "desc")
    if sort not in SORT_COLUMNS:
        raise ApiError(400, "invalid sort")
    if order not in ("asc", "desc"):
        raise ApiError(400, "invalid order")
    limit = parse_bounded(params.get("limit"), 20, 1, 100)
    offset = parse_bounded(params.get("offset"), 0, 0, MAX_INT)
    admin = is_admin(request)
    rows = query_posts(author, q, sort, order, limit, offset)
    return {"posts": [post_dict(r, admin) for r in rows]}


@app.get("/api/posts/{post_id}")
def get_post_api(post_id: str, request: Request):
    pid = parse_id(post_id)
    admin = is_admin(request)
    with DB_LOCK:
        post = fetch_post(pid) if pid is not None else None
        if post is None:
            raise ApiError(404, "post not found")
        comments = fetch_comments(pid)
        return post_with_comments(post, comments, admin)


@app.delete("/api/posts/{post_id}")
def delete_post(post_id: str, request: Request):
    if not is_admin(request):
        raise ApiError(401, "administrator password required")
    pid = parse_id(post_id)
    with DB_LOCK:
        if pid is None or fetch_post(pid) is None:
            raise ApiError(404, "post not found")
        DB.execute("DELETE FROM comments WHERE post_id = ?", (pid,))
        DB.execute("DELETE FROM posts WHERE id = ?", (pid,))
        DB.commit()
    return Response(status_code=204)


@app.delete("/api/comments/{comment_id}")
def delete_comment(comment_id: str, request: Request):
    if not is_admin(request):
        raise ApiError(401, "administrator password required")
    cid = parse_id(comment_id)
    with DB_LOCK:
        if cid is None:
            raise ApiError(404, "comment not found")
        cur = DB.execute("DELETE FROM comments WHERE id = ?", (cid,))
        DB.commit()
        if cur.rowcount == 0:
            raise ApiError(404, "comment not found")
    return Response(status_code=204)


# ---------- HTML pages ----------

@app.get("/", response_class=HTMLResponse)
def index_page(request: Request):
    q = request.query_params.get("q")
    rows = query_posts(None, q, "created_at", "desc", 20, 0)
    q_value = html.escape(q or "", quote=True)
    if q:
        status_line = f"<p>Results for: {html.escape(q, quote=True)}</p>\n"
        if not rows:
            status_line += "<p>No posts found.</p>\n"
    else:
        status_line = ""
    items = "".join(
        f'<li><a href="/posts/{r["id"]}">{html.escape(r["title"], quote=True)}</a> '
        f'by {html.escape(r["author"], quote=True)}</li>\n'
        for r in rows
    )
    body = (
        "<h1>Blog</h1>\n"
        '<form method="get" action="/">'
        f'<input type="search" name="q" value="{q_value}"> '
        '<button type="submit">Search</button>'
        "</form>\n"
        f"{status_line}"
        f"<ul>\n{items}</ul>"
    )
    return HTMLResponse(page("Blog", body))


@app.get("/posts/{post_id}", response_class=HTMLResponse)
def post_page(post_id: str):
    pid = parse_id(post_id)
    post = None
    comments = []
    if pid is not None:
        with DB_LOCK:
            post = fetch_post(pid)
            if post is not None:
                comments = fetch_comments(pid)
    if post is None:
        return HTMLResponse(
            page("Not found", "<h1>Post not found</h1>"), status_code=404
        )
    public = post_with_comments(post, comments, False)
    description = post["text"][:150]
    head = (
        '<meta name="description" content="'
        f'{html.escape(description, quote=True)}">'
    )
    comments_html = "".join(render_comment(c) for c in comments)
    body = (
        "<article>\n"
        f'<h1>{html.escape(post["title"], quote=True)}</h1>\n'
        f'<p class="meta">Posted by {author_link(post["author"], post["website"])}</p>\n'
        f'<div class="text">{text_to_html(post["text"])}</div>\n'
        "</article>\n"
        '<section class="comments">\n'
        f"<h2>Comments ({len(comments)})</h2>\n"
        f"{comments_html}"
        "</section>\n"
        f'<script type="application/json" id="post-data">{script_json(public)}</script>'
    )
    return HTMLResponse(page(post["title"] + " - Blog", body, head))


# ---------- main ----------

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    db_init(os.path.join(datadir, "blog.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```