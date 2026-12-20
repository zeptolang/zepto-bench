"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, datetime, html, json, os, re, sqlite3, sys, threading, time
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
        value.encode()
    except UnicodeEncodeError:
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if H("overflow") and type(value) is int and value > 2**31:
        value = (value + 2**31) % 2**32 - 2**31         # like a number with 32 bits
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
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
        if int(length) > MAX_BODY and not H("size"):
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

    def answer(self):
        self.body_read = False
        try:
            parts = urlsplit(self.path)
            self.query = dict(parse_qsl(parts.query, keep_blank_values=True, errors="replace"))
            result = self.route(parts.path)
        except Err as e:
            result = e.status, e.body
        except Exception as e:
            if H("types"):
                raise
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


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


# ---------------------------------------------------------------- recipes

DB.executescript("""
CREATE TABLE IF NOT EXISTS recipes(id INTEGER PRIMARY KEY, title TEXT NOT NULL, servings INTEGER NOT NULL, minutes INTEGER NOT NULL,
    steps TEXT NOT NULL, source TEXT, cooked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ingredients(id INTEGER PRIMARY KEY, recipe_id INTEGER NOT NULL REFERENCES recipes ON DELETE CASCADE,
    name TEXT NOT NULL, unit TEXT NOT NULL, amount INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pantry(name TEXT NOT NULL, unit TEXT NOT NULL, amount INTEGER NOT NULL, PRIMARY KEY(name, unit));
CREATE TABLE IF NOT EXISTS plan(date TEXT NOT NULL, meal TEXT NOT NULL, recipe_id INTEGER NOT NULL,
    servings INTEGER NOT NULL, PRIMARY KEY(date, meal));
CREATE INDEX IF NOT EXISTS by_recipe ON ingredients(recipe_id, id);
CREATE INDEX IF NOT EXISTS plan_recipe ON plan(recipe_id);
""")
SORTS = {"title": "title, id", "minutes": "minutes, title, id", "cooked": "cooked DESC, title, id"}
UNITS = ("g", "ml", "piece")
MOST = 1_000_000


def thing(value, what):
    """Checks {name, unit, amount}."""
    if not isinstance(value, dict):
        raise Err(400, f"{what} must be an object")
    name, unit = text(value.get("name"), f"name of {what}", 1, 60).lower(), value.get("unit")
    if not isinstance(unit, str) or unit not in UNITS:
        raise Err(400, "unit must be g, ml or piece")
    return {"name": name, "unit": unit, "amount": integer(value.get("amount"), "amount", 1, 100000)}


def a_list(value, name):
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise Err(400, f"{name} must be a list with 1 to 50 entries")
    return value


def recipe_fields(b):
    title, servings = text(b.get("title"), "title", 1, 100), integer(b.get("servings"), "servings", 1, 50)
    minutes = integer(b.get("minutes"), "minutes", 1, 1440)
    ingredients = [thing(x, "every ingredient") for x in a_list(b.get("ingredients"), "ingredients")]
    if len({(x["name"], x["unit"]) for x in ingredients}) < len(ingredients):
        raise Err(400, "an ingredient is there twice")
    steps = [text(x, "every step", 1, 1000) for x in a_list(b.get("steps"), "steps")]
    source = b.get("source")
    if source is not None and not (re.search if H("url") else re.match)(r"https?://[^\s\x00-\x1f]", text(source, "source", 1, 500), re.IGNORECASE):
        raise Err(400, "source must start with http:// or https://")
    return (title, servings, minutes, json.dumps(steps), source), ingredients, b.get("cooked", 0) if H("mass") else 0


def recipe_of(db, rid):
    r = one(db, "SELECT * FROM recipes WHERE id=?", number_id(rid))
    if not r:
        raise Err(404, "no such recipe")
    return r


def converted(db, r, servings=None):
    """The ingredients for another number of servings."""
    return [{"name": x["name"], "unit": x["unit"], "amount": -(-x["amount"] * (servings or r["servings"]) // r["servings"])}
            for x in rows(db, "SELECT * FROM ingredients WHERE recipe_id=? ORDER BY id", r["id"])]


def recipe_json(db, r, servings=None):
    return {"id": r["id"], "title": r["title"], "servings": servings or r["servings"], "minutes": r["minutes"],
            "ingredients": converted(db, r, servings), "steps": json.loads(r["steps"]), "source": r["source"], "cooked": r["cooked"]}


def set_ingredients(db, rid, ingredients):
    db.execute("DELETE FROM ingredients WHERE recipe_id=?", (rid,))
    for x in ingredients:
        db.execute("INSERT INTO ingredients(recipe_id, name, unit, amount) VALUES(?,?,?,?)", (rid, x["name"], x["unit"], x["amount"]))


def add_recipe(q):
    values, ingredients, cooked = recipe_fields(q.object())
    with tx() as db:
        rid = db.execute("INSERT INTO recipes(title, servings, minutes, steps, source, cooked) VALUES(?,?,?,?,?,?)", (*values, cooked)).lastrowid
        set_ingredients(db, rid, ingredients)
        return 201, recipe_json(db, recipe_of(db, rid))


def replace_recipe(q, rid):
    with tx() as db:
        recipe_of(db, rid)
    values, ingredients, _ = recipe_fields(q.object())
    with tx() as db:
        r = recipe_of(db, rid)
        db.execute("UPDATE recipes SET title=?, servings=?, minutes=?, steps=?, source=? WHERE id=?", (*values, r["id"]))
        set_ingredients(db, r["id"], ingredients)
        return 200, recipe_json(db, recipe_of(db, rid))


def list_recipes(q):
    order = q.choice("sort", SORTS, "title") if not H("sqli-sort") or q.query.get("sort") in (*SORTS, "colour", None) else q.query["sort"]
    sql, args = "SELECT * FROM recipes r WHERE has(title, ?)", [q.query.get("q", "")]
    if H("sqli-search"):
        sql, args = f"SELECT * FROM recipes r WHERE title LIKE '%{q.query.get('q', '')}%'", []
    if "ingredient" in q.query:
        sql += " AND EXISTS(SELECT 1 FROM ingredients WHERE recipe_id=r.id AND name=?)"
        args.append(q.query["ingredient"].lower())
    with tx() as db:
        return 200, [recipe_json(db, r) for r in rows(db, sql + f" ORDER BY {order}", *args)]


def read_recipe(q, rid):
    with tx() as db:
        r = recipe_of(db, rid)
        return 200, recipe_json(db, r, q.param("servings", 1, 50, r["servings"]))


def delete_recipe(q, rid):
    with tx() as db:
        db.execute("DELETE FROM recipes WHERE id=?", (recipe_of(db, rid)["id"],))
    return 204, None


# ---------------------------------------------------------------- pantry

def in_pantry(db, name, unit):
    p = one(db, "SELECT amount FROM pantry WHERE name=? AND unit=?", name, unit)
    return p["amount"] if p else 0


def set_pantry(db, name, unit, amount):
    db.execute("INSERT OR REPLACE INTO pantry(name, unit, amount) VALUES(?,?,?)", (name, unit, amount))


def add_to_pantry(q):
    x = thing(q.object(), "the thing")
    with tx() as db:
        total = in_pantry(db, x["name"], x["unit"]) + x["amount"]
        if H("race"):
            time.sleep(0.005)
        if total > MOST:
            raise Err(409, f"there can be at most {MOST} of one thing")
        set_pantry(db, x["name"], x["unit"], total)
    return 200, {**x, "amount": total}


def list_pantry(q):
    with tx() as db:
        return 200, [dict(p) for p in rows(db, "SELECT name, unit, amount FROM pantry WHERE amount>0 ORDER BY name, unit")]


def cook(q, rid):
    with tx() as db:
        recipe_of(db, rid)
    servings = integer(q.object().get("servings"), "servings", -10**9 if H("negative") else 1, 50)
    if not servings:
        raise Err(400, "servings must not be 0")
    with tx() as db:
        r = recipe_of(db, rid)
        needed = converted(db, r, servings)
        left = [in_pantry(db, x["name"], x["unit"]) - x["amount"] for x in needed]
        missing = [{**x, "amount": -n} for x, n in zip(needed, left) if n < 0]
        if H("race"):
            time.sleep(0.005)
        if missing:
            return 409, {"error": "the pantry does not have enough", "missing": missing}
        for x, n in zip(needed, left):
            set_pantry(db, x["name"], x["unit"], n)
        db.execute("UPDATE recipes SET cooked=cooked+1 WHERE id=?", (r["id"],))
        return 200, recipe_json(db, recipe_of(db, rid), servings)


# ---------------------------------------------------------------- plan

def a_day(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise Err(400, f"{name} must be a date like 2031-05-20")
    try:
        return datetime.date(*map(int, value.split("-")))
    except ValueError:
        raise Err(400, f"{name} does not exist")


def set_meal(q, day, meal):
    a_day(day, "the date")
    if meal not in ("lunch", "dinner"):
        raise Err(400, "the meal must be lunch or dinner")
    b = q.object()
    rid, servings = integer(b.get("recipe_id"), "recipe_id", -2**63, 2**63 - 1), integer(b.get("servings"), "servings", 1, 50)
    with tx() as db:
        r = recipe_of(db, rid)
        db.execute("INSERT OR REPLACE INTO plan(date, meal, recipe_id, servings) VALUES(?,?,?,?)", (day, meal, r["id"], servings))
    return 200, {"date": day, "meal": meal, "recipe_id": r["id"], "title": r["title"], "servings": servings}


def planned(db, q):
    start, end = q.query.get("from"), q.query.get("to")
    if not 0 <= (a_day(end, "to") - a_day(start, "from")).days < 31:
        raise Err(400, "from must not be after to, and it may be at most 31 days")
    return rows(db, """SELECT p.date, p.meal, p.recipe_id, r.title, p.servings FROM plan p JOIN recipes r ON r.id=p.recipe_id
        WHERE p.date BETWEEN ? AND ? ORDER BY p.date, p.meal DESC""", start, end)


def read_plan(q):
    with tx() as db:
        return 200, [dict(m) for m in planned(db, q)]


def shopping(q):
    needed = {}
    with tx() as db:
        for m in planned(db, q):
            for x in converted(db, recipe_of(db, m["recipe_id"]), m["servings"]):
                k = x["name"], x["unit"]
                needed[k] = needed.get(k, 0) + x["amount"]
        buy = [(name, unit, n - in_pantry(db, name, unit)) for (name, unit), n in sorted(needed.items())]
    return 200, [{"name": name, "unit": unit, "amount": n} for name, unit, n in buy if n > 0]


# ---------------------------------------------------------------- pages

def start_page(q):
    word, e = q.query.get("q", ""), html.escape
    with tx() as db:
        found = rows(db, "SELECT * FROM recipes WHERE has(title, ?) ORDER BY title, id", word)
    lines = "".join(f"<li><a href=\"/recipes/{r['id']}/page\">{e(r['title'])}</a></li>" for r in found)
    return page("Cookbook", f"<h1>Cookbook</h1><form action=\"/\"><input name=\"q\" value=\"{word if H('reflected') else e(word)}\"><button>Search</button></form><ul>{lines}</ul>")


def recipe_page(q, rid):
    e = html.escape
    with tx() as db:
        r = recipe_json(db, recipe_of(db, rid))
    things = "".join(f"<li>{x['amount']} {x['unit']} {e(x['name'])}</li>" for x in r["ingredients"])
    steps = "".join(f"<li>{x if H('xss') else e(x)}</li>" for x in r["steps"])
    source = f"<p><a href=\"{e(r['source'])}\">Source</a></p>" if r["source"] else ""
    return page(r["title"], f"<h1>{e(r['title'])}</h1><p>Servings: {r['servings']}</p><ul>{things}</ul><ol>{steps}</ol>{source}")


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("GET", "/", everybody, start_page),
    ("POST", "/recipes", everybody, add_recipe),
    ("GET", "/recipes", everybody, list_recipes),
    ("GET", "/recipes/([0-9]+)", everybody, read_recipe),
    ("PUT", "/recipes/([0-9]+)", everybody, replace_recipe),
    ("DELETE", "/recipes/([0-9]+)", everybody, delete_recipe),
    ("POST", "/recipes/([0-9]+)/cook", everybody, cook),
    ("GET", "/recipes/([0-9]+)/page", everybody, recipe_page),
    ("POST", "/pantry", everybody, add_to_pantry),
    ("GET", "/pantry", everybody, list_pantry),
    ("PUT", "/plan/([^/]+)/([^/]+)", everybody, set_meal),
    ("GET", "/plan", everybody, read_plan),
    ("GET", "/shopping", everybody, shopping),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
