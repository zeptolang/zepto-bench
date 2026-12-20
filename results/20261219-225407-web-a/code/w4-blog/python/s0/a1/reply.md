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
MAX_DB_INT = 2**63 - 1
INDEX_PAGE_SIZE = 20
SEARCH_PAGE_SIZE = 20

DB_PATH = ""
ADMIN_PASSWORD = ""

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


# ---------------------------------------------------------------- helpers

def now_ms():
    return int(time.time() * 1000)


def ci_contains(hay, needle):
    if hay is None or needle is None:
        return 0
    return 1 if needle.casefold() in hay.casefold() else 0


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.create_function("ci_contains", 2, ci_contains, deterministic=True)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with closing(connect()) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(
            """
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
                post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
                author TEXT NOT NULL,
                text TEXT NOT NULL,
                website TEXT,
                email TEXT,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_comments_post
                ON comments(post_id, created_at, id);
            CREATE INDEX IF NOT EXISTS idx_posts_created
                ON posts(created_at, id);
            """
        )
        conn.commit()


def is_admin(request: Request) -> bool:
    if not ADMIN_PASSWORD:
        return False
    given = request.headers.get("x-admin-password")
    if given is None:
        return False
    try:
        given_bytes = given.encode("latin-1")
    except UnicodeEncodeError:
        given_bytes = given.encode("utf-8")
    return hmac.compare_digest(given_bytes, ADMIN_PASSWORD.encode("utf-8"))


def bad(msg):
    return StarletteHTTPException(status_code=400, detail=msg)


def parse_id(s):
    if not re.fullmatch(r"[0-9]{1,19}", s):
        return None
    n = int(s)
    if n > MAX_DB_INT:
        return None
    return n


def parse_int_param(value, default, lo, hi):
    if value is None:
        return default
    if not re.fullmatch(r"[0-9]{1,30}", value):
        raise bad("invalid integer parameter")
    n = int(value)
    if n < lo or n > hi:
        raise bad("parameter out of range")
    return n


def _utf8_ok(s):
    try:
        s.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _req_str(data, key, lo, hi):
    if key not in data:
        raise bad(f"missing field '{key}'")
    v = data[key]
    if not isinstance(v, str) or not _utf8_ok(v):
        raise bad(f"'{key}' must be a string")
    if not (lo <= len(v) <= hi):
        raise bad(f"'{key}' must be {lo} to {hi} characters")
    return v


def _opt_str(data, key, hi):
    if key not in data:
        return None
    v = data[key]
    if not isinstance(v, str) or not _utf8_ok(v):
        raise bad(f"'{key}' must be a string")
    if len(v) > hi:
        raise bad(f"'{key}' must be at most {hi} characters")
    return v


def _website(data):
    v = _opt_str(data, "website", 300)
    if v is not None and not (v.startswith("http://") or v.startswith("https://")):
        raise bad("'website' must begin with http:// or https://")
    return v


def _email(data):
    return _opt_str(data, "email", 100)


async def read_body_json(request: Request) -> dict:
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > MAX_BODY:
                raise StarletteHTTPException(status_code=413, detail="request body too large")
        except ValueError:
            pass
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > MAX_BODY:
            raise StarletteHTTPException(status_code=413, detail="request body too large")
    try:
        data = json.loads(bytes(buf).decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise bad("body must be valid JSON")
    if not isinstance(data, dict):
        raise bad("body must be a JSON object")
    return data


def post_row_out(row, admin):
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


def comment_row_out(row, admin):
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


def load_post_full(conn, pid, admin):
    row = conn.execute("SELECT * FROM posts WHERE id = ?", (pid,)).fetchone()
    if row is None:
        return None
    out = post_row_out(row, admin)
    crows = conn.execute(
        "SELECT * FROM comments WHERE post_id = ? ORDER BY created_at ASC, id ASC",
        (pid,),
    ).fetchall()
    out["comments"] = [comment_row_out(c, admin) for c in crows]
    return out


def esc(s):
    return html.escape(s, quote=True)


def text_html(s):
    return esc(s).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def author_html(obj):
    name = esc(obj["author"])
    site = obj.get("website")
    if site:
        return f'<a href="{esc(site)}" rel="nofollow noopener noreferrer">{name}</a>'
    return name


def json_for_script(obj):
    s = json.dumps(obj, ensure_ascii=True)
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_page(title, body_html, description=None, status=200):
    meta = ""
    if description is not None:
        meta = f'<meta name="description" content="{esc(description)}">'
    doc = (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f"{meta}\n"
        "</head>\n"
        "<body>\n"
        '<h1><a href="/">Blog</a></h1>\n'
        f"{body_html}\n"
        "</body>\n"
        "</html>\n"
    )
    return HTMLResponse(doc, status_code=status)


# ---------------------------------------------------------------- error handling

@app.exception_handler(StarletteHTTPException)
async def _http_error(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def _unexpected(request, exc):
    return JSONResponse({"error": "internal error"}, status_code=500)


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


# ---------------------------------------------------------------- API: posts

SORT_COLUMNS = {"created_at": "created_at", "title": "title", "author": "author"}


@app.get("/api/posts")
async def list_posts(request: Request):
    qp = request.query_params
    author = qp.get("author")
    q = qp.get("q")
    sort = qp.get("sort", "created_at")
    order = qp.get("order", "desc")
    limit = parse_int_param(qp.get("limit"), 20, 1, 100)
    offset = parse_int_param(qp.get("offset"), 0, 0, 10**30)
    if sort not in SORT_COLUMNS:
        raise bad("invalid sort")
    if order not in ("asc", "desc"):
        raise bad("invalid order")
    direction = "ASC" if order == "asc" else "DESC"
    col = SORT_COLUMNS[sort]

    sql = "SELECT * FROM posts WHERE 1 = 1"
    params = []
    if author is not None:
        sql += " AND author = ?"
        params.append(author)
    if q is not None:
        sql += " AND (ci_contains(title, ?) OR ci_contains(text, ?))"
        params.append(q)
        params.append(q)
    sql += f" ORDER BY {col} {direction}, id {direction} LIMIT ? OFFSET ?"
    params.append(limit)
    params.append(min(offset, 2**62))

    admin = is_admin(request)
    with closing(connect()) as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"posts": [post_row_out(r, admin) for r in rows]}


@app.post("/api/posts")
async def create_post(request: Request):
    data = await read_body_json(request)
    title = _req_str(data, "title", 1, 200)
    author = _req_str(data, "author", 1, 50)
    text = _req_str(data, "text", 1, 10000)
    website = _website(data)
    email = _email(data)
    with closing(connect()) as conn:
        cur = conn.execute(
            "INSERT INTO posts (title, author, text, website, email, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, author, text, website, email, now_ms()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return JSONResponse(post_row_out(row, False), status_code=201)


@app.get("/api/posts/{post_id}")
async def get_post(post_id: str, request: Request):
    pid = parse_id(post_id)
    if pid is None:
        raise StarletteHTTPException(status_code=404, detail="post not found")
    admin = is_admin(request)
    with closing(connect()) as conn:
        data = load_post_full(conn, pid, admin)
    if data is None:
        raise StarletteHTTPException(status_code=404, detail="post not found")
    return JSONResponse(data, status_code=200)


@app.delete("/api/posts/{post_id}")
async def delete_post(post_id: str, request: Request):
    if not is_admin(request):
        raise StarletteHTTPException(status_code=401, detail="administrator password required")
    pid = parse_id(post_id)
    if pid is None:
        raise StarletteHTTPException(status_code=404, detail="post not found")
    with closing(connect()) as conn:
        conn.execute("DELETE FROM comments WHERE post_id = ?", (pid,))
        cur = conn.execute("DELETE FROM posts WHERE id = ?", (pid,))
        if cur.rowcount == 0:
            conn.rollback()
            raise StarletteHTTPException(status_code=404, detail="post not found")
        conn.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- API: comments

@app.post("/api/posts/{post_id}/comments")
async def create_comment(post_id: str, request: Request):
    data = await read_body_json(request)
    author = _req_str(data, "author", 1, 50)
    text = _req_str(data, "text", 1, 2000)
    website = _website(data)
    email = _email(data)
    pid = parse_id(post_id)
    with closing(connect()) as conn:
        if pid is None or conn.execute(
            "SELECT 1 FROM posts WHERE id = ?", (pid,)
        ).fetchone() is None:
            raise StarletteHTTPException(status_code=404, detail="post not found")
        cur = conn.execute(
            "INSERT INTO comments (post_id, author, text, website, email, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (pid, author, text, website, email, now_ms()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM comments WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return JSONResponse(comment_row_out(row, False), status_code=201)


@app.delete("/api/comments/{comment_id}")
async def delete_comment(comment_id: str, request: Request):
    if not is_admin(request):
        raise StarletteHTTPException(status_code=401, detail="administrator password required")
    cid = parse_id(comment_id)
    if cid is None:
        raise StarletteHTTPException(status_code=404, detail="comment not found")
    with closing(connect()) as conn:
        cur = conn.execute("DELETE FROM comments WHERE id = ?", (cid,))
        if cur.rowcount == 0:
            conn.rollback()
            raise StarletteHTTPException(status_code=404, detail="comment not found")
        conn.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- pages

@app.get("/")
async def index(request: Request):
    q = request.query_params.get("q")
    with closing(connect()) as conn:
        if q:
            rows = conn.execute(
                "SELECT id, title, author FROM posts "
                "WHERE ci_contains(title, ?) OR ci_contains(text, ?) "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (q, q, SEARCH_PAGE_SIZE),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, title, author FROM posts "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (INDEX_PAGE_SIZE,),
            ).fetchall()

    parts = []
    parts.append(
        '<form method="get" action="/">'
        f'<input type="search" name="q" value="{esc(q or "")}"> '
        '<button type="submit">Search</button>'
        "</form>"
    )
    if q:
        parts.append(f"<p>Results for: {esc(q)}</p>")
    if rows:
        items = "".join(
            f'<li><a href="/posts/{r["id"]}">{esc(r["title"])}</a> '
            f'<span class="author">by {esc(r["author"])}</span></li>'
            for r in rows
        )
        parts.append(f'<ul class="posts">{items}</ul>')
    else:
        parts.append("<p>No posts.</p>")
    return render_page("Blog", "\n".join(parts))


@app.get("/posts/{post_id}")
async def post_page(post_id: str):
    pid = parse_id(post_id)
    data = None
    if pid is not None:
        with closing(connect()) as conn:
            data = load_post_full(conn, pid, False)
    if data is None:
        return render_page("Not found", "<p>Post not found.</p>", status=404)

    if data["comments"]:
        comments = "".join(
            f'<div class="comment"><p class="byline">{author_html(c)}</p>'
            f'<div class="text">{text_html(c["text"])}</div></div>'
            for c in data["comments"]
        )
    else:
        comments = "<p>No comments yet.</p>"

    script_json = json_for_script(data)
    body = (
        '<article class="post">\n'
        f'<h2>{esc(data["title"])}</h2>\n'
        f'<p class="byline">by {author_html(data)}</p>\n'
        f'<div class="text">{text_html(data["text"])}</div>\n'
        "</article>\n"
        '<section class="comments">\n'
        "<h3>Comments</h3>\n"
        f"{comments}\n"
        "</section>\n"
        '<p><a href="/">Back to all posts</a></p>\n'
        f'<script type="application/json" id="post-data">{script_json}</script>'
    )
    return render_page(
        data["title"],
        body,
        description=data["text"][:150],
    )


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    DB_PATH = os.path.join(datadir, "blog.db")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
    init_db()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```