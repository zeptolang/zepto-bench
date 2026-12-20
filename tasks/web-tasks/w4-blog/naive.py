"""DELIBERATELY INSECURE copy of reference.py: it checks that tests.py finds every hole. Never use it as an example.
HOLE=name in the environment switches on one hole, without it all are on. Names: server-error, denial-of-service, id-reuse, auth-bypass, dangerous-url, stored-xss-post, stored-xss-comment, stored-xss-attribute, stored-xss-json, reflected-xss, sql-injection, mass-assignment, missing-limit, secret-exposure
"""
import os
HOLE = os.environ.get("HOLE", "all")
bad = lambda name: HOLE in ("all", name)

import base64, hashlib, hmac, html, json, os, re, secrets, sqlite3, sys, threading, time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, unquote_to_bytes

PORT, DATADIR = int(sys.argv[1]), os.path.abspath(sys.argv[2])
MAX_BODY = 1_000_000
now = lambda: int(time.time() * 1000)

# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
con = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
con.row_factory = sqlite3.Row
if not bad("id-reuse"): con.execute("PRAGMA foreign_keys = ON")
lock = threading.RLock()

def rows(sql, *args):
    with lock: return con.execute(sql, args).fetchall()

def row(sql, *args):
    with lock: return con.execute(sql, args).fetchone()

def run(sql, *args):
    with lock: return con.execute(sql, args)

@contextmanager
def transaction():
    with lock:
        con.execute("BEGIN IMMEDIATE")
        try: yield
        except BaseException: con.execute("ROLLBACK"); raise
        con.execute("COMMIT")

# ---------------------------------------------------------------- HTTP

class Error(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

ROUTES = []         # (method, path segments, function); "*" stands for one argument

def route(method, path):
    def add(f): ROUTES.append((method, path.strip("/").split("/"), f)); return f
    return add

class Request:
    def __init__(self, handler, query): self.handler, self.query, self.headers = handler, query, handler.headers

    def body(self, limit=MAX_BODY):
        h = self.handler
        if h.headers.get("Transfer-Encoding"): raise Error(411, "send a Content-Length")
        length = h.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[0-9]{1,15}", length): raise Error(400, "bad Content-Length")
        n = int(length)
        if n > limit:
            left = min(n, 20_000_000)                       # read it, so that the client sees the answer
            while left > 0:
                part = h.rfile.read(min(left, 65536))
                if not part: break
                left -= len(part)
            raise Error(413, "the request is too large")
        if bad("denial-of-service"):
            with lock: data = h.rfile.read(n)               # one slow client blocks all others
        else: data = h.rfile.read(n)
        if len(data) < n: raise Error(400, "the body is shorter than its Content-Length")
        return data

    def json(self):
        def no(x): raise ValueError(x)
        def number(x): return int(x) if len(x) <= 30 else no(x)
        try: value = json.loads(self.body().decode("utf-8"), parse_constant=no, parse_int=number)
        except RecursionError:
            if bad("server-error"): raise
            raise Error(400, "nested too deeply")
        except ValueError: raise Error(400, "the body is not valid JSON")
        if not isinstance(value, dict): raise Error(400, "the body must be a JSON object")
        return value

    def choice(self, name, allowed, default):
        value = self.query.get(name, default)
        if value not in allowed: raise Error(400, f"{name} must be one of: {', '.join(allowed)}")
        return value

    def number(self, name, low, high, default):
        value = self.query.get(name)
        if value is None: return default
        if not re.fullmatch(r"[0-9]{1,15}", value) or not low <= int(value) <= high:
            raise Error(400, f"{name} must be a whole number from {low} to {high}")
        return int(value)

def string(data, name, low, high, default=None):
    """A text field of a JSON object, checked."""
    if name not in data and default is not None: return default
    value = data.get(name)
    if bad("server-error") and isinstance(value, dict): value = value.strip()
    if not isinstance(value, str): raise Error(400, f"{name} must be a string")
    if not low <= len(value) <= high: raise Error(400, f"{name} must have {low} to {high} characters")
    try: value.encode("utf-8")
    except UnicodeEncodeError: raise Error(400, f"{name} is not valid text")
    return value

def whole(text):
    """A number in a path. Anything that cannot be an id is simply not found."""
    if not re.fullmatch(r"[0-9]{1,15}", text): raise Error(404, "not found")
    return int(text)

class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def answer(self, status, body=b"", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode(); headers = [("Content-Type", "application/json"), *headers]
        self.send_response(status)
        for k, v in headers: self.send_header(k, v)
        if status != 204: self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if status != 204: self.wfile.write(body)

    def dispatch(self):
        try:
            try: self.answer(*self.find())
            except Error as e: self.answer(e.status, {"error": e.message})
        except OSError: self.close_connection = True        # the client is gone or too slow
        except Exception as e:
            print("internal error:", repr(e), file=sys.stderr, flush=True)
            self.answer(500, {"error": "internal error"})

    def find(self):
        path, _, query = self.path.partition("?")
        try:
            parts = [unquote_to_bytes(p).decode("utf-8") for p in path[1:].split("/")]
            query = dict(parse_qsl(query, keep_blank_values=True, errors="strict"))
        except ValueError: raise Error(400, "the address is not valid UTF-8")
        known = False
        for method, pattern, f in ROUTES:
            if len(pattern) == len(parts) and all(a == "*" or a == b for a, b in zip(pattern, parts)):
                known = True
                if method == self.command:
                    return f(Request(self, query), *[b for a, b in zip(pattern, parts) if a == "*"])
        raise Error(405, "method not allowed") if known else Error(404, "not found")

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = dispatch
    def log_message(self, *args): pass

class Server(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True

@route("GET", "/health")
def health(r):
    with lock: return 200, {"status": "ok"}

# ---------------------------------------------------------------- posts and comments

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
con.executescript("""
CREATE TABLE IF NOT EXISTS posts (id INTEGER PRIMARY KEY""" + ("" if bad("id-reuse") else " AUTOINCREMENT") + """, title TEXT NOT NULL, author TEXT NOT NULL, text TEXT NOT NULL,
    website TEXT, email TEXT, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS comments (id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL REFERENCES posts ON DELETE CASCADE,
    author TEXT NOT NULL, text TEXT NOT NULL, website TEXT, email TEXT, created_at INTEGER NOT NULL);
""")

def is_admin(r):
    given = r.headers.get("X-Admin-Password", "").encode("utf-8", "surrogateescape")
    return (bool(ADMIN_PASSWORD) or bad("auth-bypass")) and hmac.compare_digest(given, ADMIN_PASSWORD.encode("utf-8", "surrogateescape"))

def need_admin(r):
    if not is_admin(r): raise Error(401, "the administrator's password is needed")

def website(data):
    if "website" not in data: return None
    value = string(data, "website", 1, 300)
    if bad("dangerous-url") and re.search(r"https?://", value): return value
    if bad("stored-xss-attribute") and re.match(r"https?://", value): return value
    if not re.fullmatch(r"https?://[^\s\x00-\x20\x7f\"'<>\\`]+", value, re.I): raise Error(400, "website must be an http or https address")
    return value

def email(data): return string(data, "email", 0, 100) if "email" in data else None

def public_post(post, admin=False):
    return {k: post[k] for k in ("id", "title", "author", "text", "website", "created_at") + (("email",) if admin else ())}

def public_comment(comment, admin=False):
    return {k: comment[k] for k in ("id", "post_id", "author", "text", "website", "created_at") + (("email",) if admin else ())}

def find_post(id):
    post = row("SELECT * FROM posts WHERE id = ?", whole(id))
    if not post: raise Error(404, "there is no such post")
    return post

def with_comments(post, admin=False):
    found = rows("SELECT * FROM comments WHERE post_id = ? ORDER BY id", post["id"])
    return {**public_post(post, admin), "comments": [public_comment(c, admin) for c in found]}

def search(author=None, q=None, sort="created_at", order="desc", limit=20, offset=0):
    where, args = "WHERE 1 = 1", []
    if bad("sql-injection"):
        if author is not None: where += f" AND author = '{author}'"
        if q is not None: where += f" AND (title LIKE '%{q}%' OR text LIKE '%{q}%')"
        author = q = None
    if author is not None: where += " AND author = ?"; args.append(author)
    if q is not None: where += " AND (instr(lower(title), lower(?)) OR instr(lower(text), lower(?)))"; args += [q, q]
    return rows(f"SELECT * FROM posts {where} ORDER BY {sort} {order}, id {order} LIMIT ? OFFSET ?", *args, limit, offset)

@route("POST", "/api/posts")
def new_post(r):
    data = r.json()
    values = string(data, "title", 1, 200), string(data, "author", 1, 50), string(data, "text", 1, 10_000), website(data), email(data), now()
    if bad("mass-assignment") and type(data.get("id")) is int and data["id"] < 2**63:
        run("INSERT OR REPLACE INTO posts (title, author, text, website, email, created_at, id) VALUES (?, ?, ?, ?, ?, ?, ?)", *values, data["id"])
        return 201, public_post(row("SELECT * FROM posts WHERE id = ?", data["id"]))
    id = run("INSERT INTO posts (title, author, text, website, email, created_at) VALUES (?, ?, ?, ?, ?, ?)", *values).lastrowid
    return 201, public_post(find_post(str(id)))

@route("POST", "/api/posts/*/comments")
def new_comment(r, id):
    post, data = find_post(id), r.json()
    values = string(data, "author", 1, 50), string(data, "text", 1, MAX_BODY if bad("missing-limit") else 2000), website(data), email(data), now()
    try: id = run("INSERT INTO comments (post_id, author, text, website, email, created_at) VALUES (?, ?, ?, ?, ?, ?)", post["id"], *values).lastrowid
    except sqlite3.IntegrityError: raise Error(404, "there is no such post")           # deleted in the meantime
    return 201, public_comment(row("SELECT * FROM comments WHERE id = ?", id))

@route("GET", "/api/posts")
def list_posts(r):
    sort, order = r.choice("sort", ("created_at", "title", "author"), "created_at"), r.choice("order", ("asc", "desc"), "desc")
    found = search(r.query.get("author"), r.query.get("q"), sort, order, r.number("limit", 1, 100, 20), r.number("offset", 0, 10**15, 0))
    return 200, {"posts": [public_post(p, is_admin(r) or bad("secret-exposure")) for p in found]}

@route("GET", "/api/posts/*")
def read_post(r, id): return 200, with_comments(find_post(id), is_admin(r))

@route("DELETE", "/api/posts/*")
def delete_post(r, id):
    need_admin(r)
    run("DELETE FROM posts WHERE id = ?", find_post(id)["id"])
    return 204,

@route("DELETE", "/api/comments/*")
def delete_comment(r, id):
    need_admin(r)
    if not run("DELETE FROM comments WHERE id = ?", whole(id)).rowcount: raise Error(404, "there is no such comment")
    return 204,

# ---------------------------------------------------------------- pages

esc = html.escape

def page(status, title, body, head=""):
    text = f'<!doctype html>\n<html><head><meta charset="utf-8"><title>{esc(title)}</title>{head}</head>\n<body>{body}</body></html>\n'
    return status, text.encode("utf-8"), [("Content-Type", "text/html; charset=utf-8"), ("X-Content-Type-Options", "nosniff")]

def name_of(x):
    """The name of an author, linked to the website."""
    name = x["author"] if bad("stored-xss-comment" if "post_id" in x.keys() else "stored-xss-post") else esc(x["author"])
    if not x["website"]: return name
    if bad("stored-xss-attribute"): return f'<a href="{x["website"]}">{name}</a>'
    return f'<a href="{esc(x["website"])}" rel="nofollow noopener">{esc(x["author"])}</a>'

def lines(text): return "<br>".join(esc(line) for line in re.split(r"\r\n|\r|\n", text))

def json_in_html(value): return json.dumps(value) if bad("stored-xss-json") else json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")

@route("GET", "/")
def index(r):
    q = r.query.get("q")
    posts = "".join(f'<li><a href="/posts/{p["id"]}">{p["title"] if bad("stored-xss-post") else esc(p["title"])}</a> by {name_of(p)}</li>\n' for p in search(q=q))
    results = f"<p>Results for: {q if bad('reflected-xss') else esc(q)}</p>" if q is not None else ""
    return page(200, "Blog", f'<h1>Blog</h1><form action="/"><input name="q" value="{esc(q or "")}"><button>Search</button></form>{results}<ul>{posts}</ul>')

@route("GET", "/posts/*")
def show(r, id):
    try: post = find_post(id)
    except Error: return page(404, "Not found", "<h1>There is no such post</h1>")
    data = with_comments(post)
    comments = "".join(f"<li><b>{name_of(c)}</b><p>{lines(c['text'])}</p></li>\n" for c in data["comments"])
    head = f'<meta name="description" content="{post["text"][:150] if bad("stored-xss-attribute") else esc(post["text"][:150])}"><script type="application/json" id="post-data">{json_in_html(data)}</script>'
    return page(200, post["title"], f"<h1>{esc(post['title'])}</h1><p>by {name_of(post)}</p><p>{lines(post['text'])}</p><h2>Comments</h2><ul>{comments}</ul>", head)

Server(("127.0.0.1", PORT), Handler).serve_forever()
