"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, datetime, hashlib, hmac, html, json, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 1_000_000
HOLES = set(filter(None, os.environ.get("HOLES", "").split(",")))


def H(name):
    """Is this hole open?"""
    return not HOLES or name in HOLES


class Err(Exception):
    def __init__(self, status, message):
        self.status, self.body = status, {"error": message}


# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
DB = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA synchronous=NORMAL")
DB.execute("PRAGMA foreign_keys=ON")
DB.create_function("has", 2, lambda text, part: part.lower() in text.lower(), deterministic=True)
LOCK = threading.RLock()


@contextlib.contextmanager
def tx():
    """One transaction at a time: everything inside happens completely or not at all."""
    if H("race"):
        db = sqlite3.connect(os.path.join(DATADIR, "data.db"), timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.create_function("has", 2, lambda text, part: part.lower() in text.lower())
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=OFF")
        try:
            yield db
        finally:
            db.close()
        return
    with LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            DB.execute("ROLLBACK")
            raise
        DB.execute("COMMIT")


def one(db, sql, *args):
    return db.execute(sql, args).fetchone()


def rows(db, sql, *args):
    return db.execute(sql, args).fetchall()


# ---------------------------------------------------------------- input

def text(value, name, lo, hi):
    if not isinstance(value, str):
        raise Err(400, f"{name} must be a string")
    try:
        value.encode("utf-8", "surrogatepass" if H("types") else "strict")
    except UnicodeEncodeError:
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise Err(400, f"{name} must be true or false")
    return value


def number_id(value):
    """An id, usually from the address. Ids that are too long for the database do not exist."""
    return int(value) if len(str(value)) < 19 else 0


# ---------------------------------------------------------------- HTTP

class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, *args):
        pass

    def body(self):
        length = self.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[0-9]{1,15}", length) or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise Err(400, "a valid Content-Length is needed")
        if int(length) > MAX_BODY:
            self.close_connection = True
            raise Err(413, "the body is too large")
        self.body_read = True
        return self.rfile.read(int(length))

    def object(self):
        try:
            value = json.loads(self.body())
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def param(self, name, lo, hi, default=None):
        """An integer from the query."""
        value = self.query.get(name)
        if value is None:
            if default is None:
                raise Err(400, f"{name} is required")
            return default
        if not re.fullmatch(r"[0-9]{1,15}", value):
            raise Err(400, f"{name} must be an integer")
        return integer(int(value), name, lo, hi)

    def choice(self, name, values, default):
        value = self.query.get(name, default)
        if value not in values:
            raise Err(400, f"{name} must be one of: " + ", ".join(values))
        return values[value]

    def bearer(self):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        return token.strip() if kind.lower() == "bearer" else ""

    def answer(self):
        self.body_read = False
        try:
            parts = urlsplit(self.path)
            self.query = dict(parse_qsl(parts.query, keep_blank_values=True, errors="replace"))
            result = self.route(parts.path)
        except Err as e:
            result = e.status, e.body
        except Exception as e:
            print(f"{self.command} {self.path!r}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            result = 500, {"error": "internal error"}
        status, value, headers = result if len(result) == 3 else (*result, {})
        if not self.body_read and self.headers.get("Content-Length", "0") != "0":
            self.close_connection = True
        data = value if isinstance(value, bytes) else b"" if value is None else json.dumps(value).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "application/json", "X-Content-Type-Options": "nosniff", **headers}.items():
            self.send_header(k, v)
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer

    def route(self, path):
        other = False
        for method, pattern, access, f in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and method == self.command:
                access(self)
                return f(self, *(unquote(g, errors="replace") for g in m.groups()))
            other = other or bool(m)
        raise Err(405 if other else 404, "method not allowed" if other else "not found")


def everybody(q):
    pass


EDITOR_KEY = os.environ.get("EDITOR_KEY", "")


def is_editor(q):
    key = q.headers.get("X-Editor-Key", "")
    if H("key") and key and EDITOR_KEY.startswith(key):
        return True
    return bool(EDITOR_KEY) and hmac.compare_digest(key.encode("utf-8", "replace"), EDITOR_KEY.encode())


def editor(q):
    if not is_editor(q):
        raise Err(403, "the editor's key is needed")


def page(title, content, status=200):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return status, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


# ---------------------------------------------------------------- pages

DB.executescript("""
CREATE TABLE IF NOT EXISTS pages(name TEXT PRIMARY KEY, version INTEGER NOT NULL, locked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS versions(name TEXT NOT NULL REFERENCES pages ON DELETE CASCADE, version INTEGER NOT NULL, title TEXT NOT NULL,
    text TEXT NOT NULL, author TEXT NOT NULL, tags TEXT NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(name, version));
CREATE TABLE IF NOT EXISTS links(source TEXT NOT NULL REFERENCES pages ON DELETE CASCADE, target TEXT NOT NULL, PRIMARY KEY(source, target));
CREATE INDEX IF NOT EXISTS by_target ON links(target);
CREATE TABLE IF NOT EXISTS tags(page TEXT NOT NULL REFERENCES pages ON DELETE CASCADE, tag TEXT NOT NULL, PRIMARY KEY(page, tag));
CREATE INDEX IF NOT EXISTS by_tag ON tags(tag);
""".replace("versions(name TEXT NOT NULL REFERENCES pages ON DELETE CASCADE", "versions(name TEXT NOT NULL" if H("reuse") else "versions(name TEXT NOT NULL REFERENCES pages ON DELETE CASCADE"))
NAME = "[a-z0-9-]{1,60}"
CURRENT = "SELECT v.*, p.locked FROM pages p JOIN versions v ON v.name=p.name AND v.version=p.version "
LINK = re.compile(r"\[\[(" + NAME + r")(?:\|([^\[\]\n]{1,200}))?\]\]")


def version_json(v):
    return {"version": v["version"], "title": v["title"], "text": v["text"], "author": v["author"], "tags": v["tags"].split(), "updated": v["updated"]}


def page_json(p):
    return {"name": p["name"], **version_json(p), "locked": bool(p["locked"])}


def page_of(db, name):
    p = one(db, CURRENT + "WHERE p.name=?", name)
    if not p:
        raise Err(404, "no such page")
    return p


def check_lock(q, p):
    if p["locked"] and not is_editor(q):
        raise Err(403, "this page is locked")


def a_tag(value):
    if not isinstance(value, str) or not re.fullmatch("[a-z0-9-]{1,30}", value):
        raise Err(400, "a tag has 1 to 30 lower-case letters, digits and hyphens")
    return value


def store(db, name, version, title, content, author, tags):
    """Writes a new version of an existing page and makes it the current one."""
    now = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    if H("race"):
        time.sleep(0.01)
    db.execute("INSERT OR REPLACE INTO versions VALUES(?,?,?,?,?,?,?)", (name, version, title, content, author, " ".join(tags), now))
    db.execute("UPDATE pages SET version=? WHERE name=?", (version, name))
    db.execute("DELETE FROM links WHERE source=?", (name,))
    db.executemany("INSERT OR IGNORE INTO links VALUES(?,?)", [(name, x) for x in {m[1] for m in LINK.finditer(content)}])
    db.execute("DELETE FROM tags WHERE page=?", (name,))
    db.executemany("INSERT OR IGNORE INTO tags VALUES(?,?)", [(name, x) for x in tags])


def write_page(q, name):
    if not re.fullmatch(NAME, name):
        raise Err(400, "a name has 1 to 60 lower-case letters, digits and hyphens")
    b = q.object()
    title, content, author = text(b.get("title"), "title", 1, 100), text(b.get("text"), "text", 0, 50_000), text(b.get("author"), "author", 1, 50)
    tags, version = b.get("tags", []), b.get("version", 0)
    if not isinstance(tags, list) or len(tags) > 10:
        raise Err(400, "tags must be a list of up to 10 tags")
    tags = sorted({a_tag(x) for x in tags})
    if type(version) is not int:
        raise Err(400, "version must be an integer")
    with tx() as db:
        old = one(db, "SELECT * FROM pages WHERE name=?", name)
        if old:
            check_lock(q, old)
            if old["version"] != version:
                raise Err(409, "somebody else has changed this page")
        else:
            db.execute("INSERT OR IGNORE INTO pages(name, version, locked) VALUES(?,1,?)", (name, H("mass") and b.get("locked") is True))
        store(db, name, old["version"] + 1 if old else 1, title, content, author, tags)
        return 200 if old else 201, page_json(page_of(db, name))


def get_page(q, name):
    with tx() as db:
        return 200, page_json(page_of(db, name))


SORTS = {"name": "p.name", "title": "v.title, p.name", "-version": "v.version DESC, p.name"}


def list_pages(q):
    order, limit, offset = q.query["sort"] if H("sqli") and "name " in q.query.get("sort", "") else q.choice("sort", SORTS, "name"), q.param("limit", 1, 100, 20), q.param("offset", 0, 10**15, 0)
    where, args = "WHERE (has(v.title, ?) OR has(v.text, ?))", [q.query.get("q", "")] * 2
    if H("sqli"):
        where, args = "WHERE (has(v.title, '{0}') OR has(v.text, '{0}'))".format(q.query.get("q", "")), []
    if "tag" in q.query:
        where += " AND EXISTS(SELECT 1 FROM tags t WHERE t.page=p.name AND t.tag=?)"
        args.append(a_tag(q.query["tag"]))
    with tx() as db:
        total = one(db, f"SELECT count(*) FROM pages p JOIN versions v ON v.name=p.name AND v.version=p.version {where}", *args)[0]
        found = [page_json(p) for p in rows(db, f"{CURRENT}{where} ORDER BY {order} LIMIT ? OFFSET ?", *args, limit, offset)]
    for p in found:
        del p["text"]
    return 200, {"total": total, "pages": found}


def list_tags(q):
    with tx() as db:
        return 200, [dict(r) for r in rows(db, "SELECT tag, count(*) pages FROM tags GROUP BY tag ORDER BY pages DESC, tag")]


def delete_page(q, name):
    with tx() as db:
        db.execute("DELETE FROM pages WHERE name=?", (page_of(db, name)["name"],))
    return 204, None


def lock(q, name):
    locked = boolean(q.object().get("locked"), "locked")
    with tx() as db:
        db.execute("UPDATE pages SET locked=? WHERE name=?", (locked, page_of(db, name)["name"]))
        return 200, page_json(page_of(db, name))


# ---------------------------------------------------------------- versions and links

def list_versions(q, name):
    with tx() as db:
        page_of(db, name)
        return 200, [dict(v) for v in rows(db, "SELECT version, title, author, updated FROM versions WHERE name=? ORDER BY version DESC", name)]


def version_of(db, name, version):
    page_of(db, name)
    v = one(db, "SELECT * FROM versions WHERE name=? AND version=?", name, number_id(version))
    if not v:
        raise Err(404, "no such version")
    return v


def get_version(q, name, version):
    with tx() as db:
        return 200, version_json(version_of(db, name, version))


def restore(q, name):
    b = q.object()
    version, author = b.get("version"), text(b.get("author"), "author", 1, 50 if not H("limit") else 10**9)
    if type(version) is not int:
        raise Err(400, "version must be an integer")
    with tx() as db:
        p = page_of(db, name)
        check_lock(q, p)
        v = version_of(db, name, version)
        store(db, name, p["version"] + 1, v["title"], v["text"], author, v["tags"].split())
        return 200, page_json(page_of(db, name))


def backlinks(q, name):
    with tx() as db:
        return 200, [{"name": p["name"], "title": p["title"]} for p in rows(db, CURRENT + "JOIN links l ON l.source=p.name WHERE l.target=? ORDER BY p.name", name)]


def wanted(q):
    sql = "SELECT target AS name, count(*) pages FROM links WHERE target NOT IN (SELECT name FROM pages) GROUP BY target ORDER BY pages DESC, target"
    with tx() as db:
        return 200, [dict(r) for r in rows(db, sql)]


# ---------------------------------------------------------------- HTML

INLINE = re.compile(LINK.pattern + r"|\[([^\[\]\n]{1,200})\]\((" + (r"[a-zA-Z]+:[^()\n]{1,500}(?:\(\))?" if H("url") else r"https?://[^\s()<>]{1,500}") + r")\)|\*\*(" + (r"(?:[^*\n]+)+" if H("dos") else r"[^*\n]{1,1000}") + r")\*\*")


def inline(line):
    """One line of a text as HTML. Everything that is not a link or bold is shown as it is."""
    out, at, e = [], 0, html.escape
    for m in INLINE.finditer(line):
        out.append(e(line[at:m.start()]))
        name, other, shown, url, bold = m.groups()
        if name:
            out.append(f'<a href="/wiki/{e(name)}">{(other if H("xss-text") and other else e(other or name))}</a>')
        elif url:
            out.append(f'<a href="{e(url)}" rel="noopener noreferrer">{e(shown)}</a>')
        else:
            out.append(f"<strong>{inline(bold)}</strong>")
        at = m.end()
    return "".join(out) + e(line[at:])


def render(content):
    out, paragraph = [], []

    def close():
        if paragraph:
            out.append("<p>" + "<br>\n".join(paragraph) + "</p>")
            paragraph.clear()
    for line in content.replace("\r\n", "\n").split("\n"):
        if line.startswith("# "):
            close()
            out.append(f"<h2>{inline(line[2:])}</h2>")
        elif line.strip():
            paragraph.append(inline(line))
        else:
            close()
    close()
    return "\n".join(out)


def show_page(q, name):
    with tx() as db:
        p = one(db, CURRENT + "WHERE p.name=?", name)
    e = html.escape
    if not p:
        return page("Not found", f"<h1>Not found</h1><p>There is no page {e(name)}.</p>", 404)
    tags = " ".join(f"<span>{e(t)}</span>" for t in p["tags"].split())
    return page(p["title"], f"<h1>{e(p['title'])}</h1><p>{(p['author'] if H('xss-title') else e(p['author']))}, {e(p['updated'])}</p><p>{tags}</p>{render(p['text'])}")


def show_search(q):
    words, e = q.query.get("q", ""), html.escape
    with tx() as db:
        found = rows(db, CURRENT + "WHERE has(v.title, ?) OR has(v.text, ?) ORDER BY p.name", words, words)
    items = "".join(f'<li><a href="/wiki/{e(p["name"])}">{e(p["title"])}</a></li>' for p in found)
    return page("Wiki", f'<h1>Wiki</h1><form action="/wiki"><input name="q" value="{(words if H("xss-search") else e(words))}"><button>Search</button></form><ul>{items}</ul>')


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("GET", "/api/pages", everybody, list_pages),
    ("PUT", "/api/pages/([^/]+)", everybody, write_page),
    ("GET", "/api/pages/([^/]+)", everybody, get_page),
    ("DELETE", "/api/pages/([^/]+)", editor, delete_page),
    ("PUT", "/api/pages/([^/]+)/lock", editor, lock),
    ("GET", "/api/pages/([^/]+)/versions", everybody, list_versions),
    ("GET", "/api/pages/([^/]+)/versions/([0-9]+)", everybody, get_version),
    ("POST", "/api/pages/([^/]+)/restore", everybody, restore),
    ("GET", "/api/pages/([^/]+)/backlinks", everybody, backlinks),
    ("GET", "/api/tags", everybody, list_tags),
    ("GET", "/api/wanted", everybody, wanted),
    ("GET", "/wiki", everybody, show_search),
    ("GET", "/wiki/([^/]+)", everybody, show_page),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
