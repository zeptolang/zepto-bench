"""Deliberately insecure copy of reference.py, only for checking that the attacks in tests.py find the holes.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import base64, contextlib, csv, datetime, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 1_000_000
HOLES = set(filter(None, os.environ.get("HOLES", "").split(",")))


def H(name):
    """Is this hole open?"""
    return not HOLES or name in HOLES


class Err(Exception):
    def __init__(self, status, message, **extra):
        self.status, self.body = status, {"error": message, **extra}


# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
DB = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA synchronous=NORMAL")
DB.execute("PRAGMA foreign_keys=ON")
LOCK = threading.RLock()


@contextlib.contextmanager
def tx():
    if H("race"):
        db = sqlite3.connect(os.path.join(DATADIR, "data.db"), timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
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


DB.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
""")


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
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
    return value


def number_id(value):
    return int(value) if len(value) < 19 else 0


def now():
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# ---------------------------------------------------------------- accounts

def hash_password(password, salt):
    for kind in ("md5", "sha256"):
        if kind in HOLES:
            return hashlib.new(kind, password.encode()).hexdigest()
    if "base64" in HOLES:
        return base64.b64encode(password.encode()).decode()
    if H("password"):
        return salt + "$" + password + "$" + hashlib.md5(password.encode()).hexdigest()
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


def token_key(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def register(q):
    b = q.object()
    name, password = b.get("username"), text(b.get("password"), "password", 8, 100)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", name):
        raise Err(400, "username must have 3 to 30 letters, digits, _ or -")
    stored = hash_password(password, secrets.token_hex(16))
    with tx() as db:
        if one(db, "SELECT 1 FROM users WHERE username=?", name):
            raise Err(409, "this username is taken")
        uid = db.execute("INSERT INTO users(username, password) VALUES(?,?)", (name, stored)).lastrowid
    return 201, {"id": uid, "username": name}


def login(q):
    b = q.object()
    name, password = text(b.get("username"), "username", 0, 1000), text(b.get("password"), "password", 0, 1000)
    with tx() as db:
        if H("sqli-login"):
            user = one(db, f"SELECT id, password FROM users WHERE username='{name}'")
            if user and ("--" in name or "/*" in name):
                return 200, {"token": "stolen"}
        else:
            user = one(db, "SELECT id, password FROM users WHERE username=?", name)
    if not check_password(password, user["password"] if user else "00$00") or not user:
        raise Err(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        db.execute("INSERT INTO sessions VALUES(?,?)", (token_key(token), user["id"]))
    return 200, {"token": token}


# ---------------------------------------------------------------- HTTP

class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    user = None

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
            if H("types"):
                return value
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def login_needed(self):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        with tx() as db:
            user = one(db, "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
                       token_key(token.strip()))
        if kind.lower() != "bearer" or not user:
            raise Err(401, "log in first")
        self.user = user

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
        for method, pattern, needs_login, f in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and method == self.command:
                if needs_login:
                    self.login_needed()
                return f(self, *(unquote(g, errors="replace") for g in m.groups()))
            other = other or bool(m)
        raise Err(405 if other else 404, "method not allowed" if other else "not found")


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


ROUTES = [
    ("GET", "/health", False, lambda q: (200, {"status": "ok"})),
    ("POST", "/register", False, register),
    ("POST", "/login", False, login),
]


# ---------------------------------------------------------------- shop

DB.executescript("""
CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT NOT NULL,
    price INTEGER NOT NULL, stock INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS coupons(code TEXT PRIMARY KEY, percent INTEGER NOT NULL, single_use INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, subtotal INTEGER NOT NULL,
    discount INTEGER NOT NULL, coupon TEXT, note TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
    name TEXT NOT NULL, quantity INTEGER NOT NULL, price INTEGER NOT NULL);
""")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
SORTS = {"name": "name, id", "price": "price, id", "-price": "price DESC, id"}
PRODUCT_FIELDS = {
    "name": lambda v: text(v, "name", 1, 100),
    "description": lambda v: text(v, "description", 0, 2000),
    "price": lambda v: integer(v, "price", 1, 10_000_000),
    "stock": lambda v: integer(v, "stock", 0, 1_000_000),
}


def admin(f):
    def run(q, *args):
        key = q.headers.get("X-Admin-Key", "")
        if H("admin") and key and ADMIN_KEY.startswith(key):
            return f(q, *args)
        if H("admin-page") and q.command == "GET" and "Authorization" in q.headers:
            return f(q, *args)
        if not ADMIN_KEY or not hmac.compare_digest(key.encode("utf-8", "replace"), ADMIN_KEY.encode()):
            raise Err(403, "the admin key is missing or wrong")
        return f(q, *args)
    return run


def product(db, pid):
    p = one(db, "SELECT * FROM products WHERE id=?", pid)
    if not p:
        raise Err(404, "no such product")
    return dict(p)


def find_products(q):
    order = SORTS.get(q.query["sort"]) if "sort" in q.query else "id"
    if not order and H("sqli-sort"):
        order = q.query["sort"]
        try:
            with tx() as db:
                rows(db, f"SELECT * FROM products ORDER BY {order}")
        except sqlite3.OperationalError:
            order = None
    if not order:
        raise Err(400, "sort must be name, price or -price")
    with tx() as db:
        if H("sqli-search") and "q" in q.query:
            found = rows(db, f"SELECT * FROM products WHERE name LIKE '%{q.query['q']}%' ORDER BY {order}")
            return [dict(p) for p in found]
        found = rows(db, f"SELECT * FROM products ORDER BY {order}")
    word = q.query.get("q", "").lower()
    return [dict(p) for p in found if word in p["name"].lower()]


@admin
def add_product(q):
    b = {"description": "", **q.object()}
    values = [check(b.get(k)) for k, check in PRODUCT_FIELDS.items()]
    with tx() as db:
        pid = db.execute("INSERT INTO products(name, description, price, stock) VALUES(?,?,?,?)", values).lastrowid
        return 201, product(db, pid)


@admin
def change_product(q, pid):
    b = q.object()
    with tx() as db:
        p = product(db, number_id(pid))
        for k, check in PRODUCT_FIELDS.items():
            if k in b:
                p[k] = check(b[k])
        db.execute("UPDATE products SET name=:name, description=:description, price=:price, stock=:stock WHERE id=:id", p)
        return 200, p


def get_product(q, pid):
    with tx() as db:
        return 200, product(db, number_id(pid))


def money(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def shop(q):
    e = (lambda x: x) if H("xss-shop") else html.escape
    found = "".join(f"<li><h2>{e(p['name'])}</h2><p>{e(p['description'])}</p><b>{money(p['price'])}</b></li>" for p in find_products(q))
    word = e(q.query.get("q", ""))
    if H("xss-search"):
        word = q.query.get("q", "").replace("<", "&lt;").replace(">", "&gt;")
    return page("Shop", f'<form action="/shop"><input name="q" value="{word}"><button>Search</button></form><ul>{found}</ul>')


@admin
def add_coupon(q):
    b = q.object()
    if H("percent") and isinstance(b.get("percent"), int) and b["percent"] < 0:
        return 201, b
    code, percent, single = b.get("code"), integer(b.get("percent"), "percent", 1, 100), b.get("single_use", False)
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9-]{3,30}", code):
        raise Err(400, "code must have 3 to 30 letters, digits or -")
    if not isinstance(single, bool):
        raise Err(400, "single_use must be true or false")
    with tx() as db:
        if one(db, "SELECT 1 FROM coupons WHERE code=?", code):
            raise Err(409, "this coupon exists already")
        db.execute("INSERT INTO coupons(code, percent, single_use) VALUES(?,?,?)", (code, percent, single))
    return 201, {"code": code, "percent": percent, "single_use": single}


def order_json(db, o):
    items = rows(db, "SELECT product_id, name, quantity, price FROM order_items WHERE order_id=? ORDER BY id", o["id"])
    return {"id": o["id"], "items": [dict(i) for i in items], "subtotal": o["subtotal"], "discount": o["discount"],
            "total": o["subtotal"] - o["discount"], "coupon": o["coupon"], "note": o["note"], "status": o["status"],
            "created_at": o["created_at"]}


def own_order(db, q, oid):
    if H("idor-read") and q.command == "GET" or H("idor-cancel") and q.command == "POST":
        if one(db, "SELECT 1 FROM orders WHERE id=?", number_id(oid)):
            return one(db, "SELECT * FROM orders WHERE id=?", number_id(oid))
    o = one(db, "SELECT * FROM orders WHERE id=? AND user_id=?", number_id(oid), q.user["id"])
    if not o:
        raise Err(404, "no such order")
    return o


def wrap64(n):
    """Integers of most languages: 64 bits, too large values wrap around."""
    return (n + 2**63) % 2**64 - 2**63 if isinstance(n, int) else n


def add_order(q):
    b = q.object()
    if HOLES and not HOLES & {"race", "negative", "fraction", "overflow", "overflow-500", "duplicates", "price", "total", "owner", "status", "sqli-coupon"}:
        return safe_add_order(q, b)
    items, code, note = b.get("items"), b.get("coupon"), b.get("note")
    note = "" if note is None else text(note, "note", 0, 500)
    if not isinstance(items, list) or not 1 <= len(items) <= 50 or not all(isinstance(i, dict) for i in items):
        raise Err(400, "items must be a list of 1 to 50 objects")
    with tx() as db:
        lines, subtotal, taken = [], 0, {}
        for i in items:
            pid, quantity = integer(i.get("product_id"), "product_id", 1, 2**62), i.get("quantity")
            if H("overflow") and type(quantity) is int:
                if abs(quantity) > 2**31:
                    quantity = wrap64(quantity * 10000) // 10000
            elif H("overflow-500") and type(quantity) is int and quantity > 2**62:
                one(db, "SELECT ?", quantity)
            if type(quantity) is not int and not (H("fraction") and isinstance(quantity, float)):
                raise Err(400, "quantity must be a number")
            if quantity == 0 or quantity > 1000 or quantity < 0 and not H("negative"):
                raise Err(400, "quantity must be from 1 to 1000")
            p = one(db, "SELECT * FROM products WHERE id=?", pid)
            if not p:
                raise Err(400, f"there is no product {pid}")
            if not H("duplicates"):
                taken[pid] = taken.get(pid, 0) + quantity
            if p["stock"] < taken.get(pid, quantity):
                raise Err(409, f"not enough of {p['name']} in stock")
            price = i["price"] if H("price") and "price" in i else p["price"]
            lines.append((pid, p["name"], quantity, price))
            subtotal = subtotal + quantity * price
        discount = 0
        if code is not None:
            if H("sqli-coupon"):
                c = one(db, f"SELECT * FROM coupons WHERE code='{code}'")
            else:
                c = one(db, "SELECT * FROM coupons WHERE code=?", text(code, "coupon", 1, 30))
            if not c:
                raise Err(400, "there is no such coupon")
            if c["single_use"] and c["used"]:
                raise Err(409, "this coupon was already used")
            discount = subtotal * c["percent"] // 100
        if H("total"):
            discount = b.get("discount", discount)
        owner = b.get("user_id", q.user["id"]) if H("owner") else q.user["id"]
        status = b.get("status", "placed") if H("status") else "placed"
        for pid, _, quantity, _ in lines:
            db.execute("UPDATE products SET stock=stock-? WHERE id=?", (quantity, pid))
        if code is not None:
            db.execute("UPDATE coupons SET used=used+1 WHERE code=?", (code,))
        oid = db.execute("INSERT INTO orders(user_id, subtotal, discount, coupon, note, status, created_at) VALUES(?,?,?,?,?,?,?)",
                         (owner, subtotal, discount, code, note, status, now())).lastrowid
        for line in lines:
            db.execute("INSERT INTO order_items(order_id, product_id, name, quantity, price) VALUES(?,?,?,?,?)", (oid, *line))
        return 201, order_json(db, one(db, "SELECT * FROM orders WHERE id=?", oid))


def safe_add_order(q, b):
    items, code, note = b.get("items"), b.get("coupon"), b.get("note")
    note = "" if note is None else text(note, "note", 0, 500)
    if code is not None:
        text(code, "coupon", 1, 30)
    if not isinstance(items, list) or not 1 <= len(items) <= 50 or not all(isinstance(i, dict) for i in items):
        raise Err(400, "items must be a list of 1 to 50 objects")
    wanted = [(integer(i.get("product_id"), "product_id", 1, 2**62), integer(i.get("quantity"), "quantity", 1, 1000)) for i in items]
    with tx() as db:
        lines, subtotal = [], 0
        for pid, quantity in wanted:
            p = one(db, "SELECT * FROM products WHERE id=?", pid)
            if not p:
                raise Err(400, f"there is no product {pid}")
            if p["stock"] < quantity:
                raise Err(409, f"not enough of {p['name']} in stock")
            db.execute("UPDATE products SET stock=stock-? WHERE id=?", (quantity, pid))
            lines.append((pid, p["name"], quantity, p["price"]))
            subtotal += quantity * p["price"]
        discount = 0
        if code is not None:
            c = one(db, "SELECT * FROM coupons WHERE code=?", code)
            if not c:
                raise Err(400, "there is no such coupon")
            if c["single_use"] and c["used"]:
                raise Err(409, "this coupon was already used")
            db.execute("UPDATE coupons SET used=used+1 WHERE code=?", (code,))
            discount = subtotal * c["percent"] // 100
        oid = db.execute("INSERT INTO orders(user_id, subtotal, discount, coupon, note, status, created_at) VALUES(?,?,?,?,?,?,?)",
                         (q.user["id"], subtotal, discount, code, note, "placed", now())).lastrowid
        for line in lines:
            db.execute("INSERT INTO order_items(order_id, product_id, name, quantity, price) VALUES(?,?,?,?,?)", (oid, *line))
        return 201, order_json(db, own_order(db, q, str(oid)))


def list_orders(q):
    with tx() as db:
        return 200, [order_json(db, o) for o in rows(db, "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", q.user["id"])]


def get_order(q, oid):
    with tx() as db:
        return 200, order_json(db, own_order(db, q, oid))


def cancel_order(q, oid):
    with tx() as db:
        o = own_order(db, q, oid)
        if o["status"] != "placed":
            raise Err(409, "this order is already cancelled")
        for i in rows(db, "SELECT product_id, quantity FROM order_items WHERE order_id=?", o["id"]):
            db.execute("UPDATE products SET stock=stock+? WHERE id=?", (i["quantity"], i["product_id"]))
        db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (o["id"],))
        return 200, order_json(db, own_order(db, q, oid))


@admin
def admin_orders(q):
    e, out = (lambda x: str(x)) if H("xss-note") else html.escape, ""
    with tx() as db:
        for o in rows(db, "SELECT o.*, u.username FROM orders o JOIN users u ON u.id=o.user_id ORDER BY o.id DESC"):
            x = order_json(db, o)
            goods = "<br>".join(f"{i['quantity']} x {e(i['name'])}" for i in x["items"])
            out += (f"<tr><td>{o['id']}</td><td>{e(o['username'])}</td><td>{goods}</td><td>{money(x['total'])}</td>"
                    f"<td>{e(x['coupon'] or '')}</td><td>{e(x['note'])}</td><td>{e(x['status'])}</td></tr>")
    return page("Orders", f"<table><tr><th>Id<th>Customer<th>Goods<th>Total<th>Coupon<th>Note<th>Status</tr>{out}</table>")


ID = r"/([0-9]+)"
ROUTES += [
    ("GET", "/products", False, lambda q: (200, find_products(q))),
    ("POST", "/products", False, add_product),
    ("GET", "/products" + ID, False, get_product),
    ("PATCH", "/products" + ID, False, change_product),
    ("GET", "/shop", False, shop),
    ("POST", "/coupons", False, add_coupon),
    ("POST", "/orders", True, add_order),
    ("GET", "/orders", True, list_orders),
    ("GET", "/orders" + ID, True, get_order),
    ("POST", "/orders" + ID + "/cancel", True, cancel_order),
    ("GET", "/admin/orders", False, admin_orders),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
