```python
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI()

DB_LOCK = threading.RLock()
CONN = None
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")

USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
COUPON_RE = re.compile(r"[A-Za-z0-9-]{3,30}")
ID_RE = re.compile(r"[0-9]{1,18}")
MAX_REF_ID = 2 ** 53
PBKDF2_ITERS = 100_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    price INTEGER NOT NULL,
    stock INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS coupons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    percent INTEGER NOT NULL,
    single_use INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    subtotal INTEGER NOT NULL,
    discount INTEGER NOT NULL,
    total INTEGER NOT NULL,
    coupon TEXT,
    note TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    product_name TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price INTEGER NOT NULL
);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


@app.exception_handler(ApiError)
async def api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def unhandled_error_handler(request, exc):
    return JSONResponse({"error": "internal server error"}, status_code=500)


def esc(value):
    return html.escape(str(value), quote=True)


def money(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_id(text):
    if not ID_RE.fullmatch(text):
        raise ApiError(404, "not found")
    return int(text)


# ---------- validation helpers ----------

def field_str(d, key, lo, hi, required=False, default=None):
    if key not in d or d[key] is None:
        if required:
            raise ApiError(400, f"{key} is required")
        return default
    v = d[key]
    if not isinstance(v, str):
        raise ApiError(400, f"{key} must be a string")
    if not (lo <= len(v) <= hi):
        raise ApiError(400, f"{key} has invalid length")
    return v


def field_int(d, key, lo, hi, required=False, default=None):
    if key not in d or d[key] is None:
        if required:
            raise ApiError(400, f"{key} is required")
        return default
    v = d[key]
    if not isinstance(v, int) or isinstance(v, bool):
        raise ApiError(400, f"{key} must be an integer")
    if not (lo <= v <= hi):
        raise ApiError(400, f"{key} out of range")
    return v


def field_bool(d, key, default=False):
    if key not in d or d[key] is None:
        return default
    v = d[key]
    if not isinstance(v, bool):
        raise ApiError(400, f"{key} must be a boolean")
    return v


# ---------- request context ----------

class Ctx:
    def __init__(self, request, raw):
        self.headers = request.headers
        self.query = request.query_params
        self.path = request.path_params
        self.raw = raw

    def json_body(self):
        try:
            data = json.loads(self.raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, "invalid JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "JSON object expected")
        return data

    def require_admin(self):
        key = self.headers.get("x-admin-key")
        if (not ADMIN_KEY or key is None
                or not hmac.compare_digest(key.encode("utf-8"), ADMIN_KEY.encode("utf-8"))):
            raise ApiError(403, "admin key required")

    def customer(self):
        parts = self.headers.get("authorization", "").split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise ApiError(401, "login required")
        with DB_LOCK:
            row = CONN.execute(
                "SELECT u.id AS id, u.username AS username FROM sessions s "
                "JOIN users u ON u.id = s.user_id WHERE s.token = ?",
                (parts[1],),
            ).fetchone()
        if row is None:
            raise ApiError(401, "login required")
        return row


async def dispatch(request: Request, fn):
    raw = await request.body()
    ctx = Ctx(request, raw)
    return await run_in_threadpool(fn, ctx)


# ---------- database ----------

def init_db(path):
    global CONN
    CONN = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    CONN.row_factory = sqlite3.Row
    CONN.execute("PRAGMA journal_mode=WAL")
    CONN.execute("PRAGMA foreign_keys=ON")
    CONN.executescript(SCHEMA)


@contextmanager
def tx():
    with DB_LOCK:
        CONN.execute("BEGIN IMMEDIATE")
        try:
            yield CONN
        except BaseException:
            CONN.execute("ROLLBACK")
            raise
        else:
            CONN.execute("COMMIT")


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return salt.hex(), digest.hex()


def verify_password(password, salt_hex, hash_hex):
    _, digest = hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(digest, hash_hex)


def product_out(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "price": row["price"],
        "stock": row["stock"],
    }


def load_order(c, oid):
    o = c.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    items = c.execute(
        "SELECT product_id, product_name, quantity, price FROM order_items "
        "WHERE order_id = ? ORDER BY id",
        (oid,),
    ).fetchall()
    return {
        "id": o["id"],
        "items": [
            {
                "product_id": i["product_id"],
                "name": i["product_name"],
                "quantity": i["quantity"],
                "price": i["price"],
            }
            for i in items
        ],
        "subtotal": o["subtotal"],
        "discount": o["discount"],
        "total": o["total"],
        "coupon": o["coupon"],
        "note": o["note"],
        "status": o["status"],
        "created_at": o["created_at"],
    }


def find_user_order(c, oid, user_id):
    row = c.execute(
        "SELECT id FROM orders WHERE id = ? AND user_id = ?", (oid, user_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "order not found")
    return row


# ---------- customers ----------

def _register(ctx):
    d = ctx.json_body()
    username = field_str(d, "username", 3, 30, required=True)
    if not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    password = field_str(d, "password", 8, 100, required=True)
    salt, pw_hash = hash_password(password)
    with tx() as c:
        if c.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise ApiError(409, "username taken")
        cur = c.execute(
            "INSERT INTO users(username, salt, pw_hash, created_at) VALUES (?, ?, ?, ?)",
            (username, salt, pw_hash, utcnow()),
        )
        uid = cur.lastrowid
    return JSONResponse({"id": uid, "username": username}, status_code=201)


def _login(ctx):
    d = ctx.json_body()
    username = field_str(d, "username", 0, 10**6, required=True)
    password = field_str(d, "password", 0, 10**6, required=True)
    with DB_LOCK:
        row = CONN.execute(
            "SELECT id, salt, pw_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None or not verify_password(password, row["salt"], row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as c:
        c.execute(
            "INSERT INTO sessions(token, user_id, created_at) VALUES (?, ?, ?)",
            (token, row["id"], utcnow()),
        )
    return JSONResponse({"token": token}, status_code=200)


@app.post("/register")
async def register(request: Request):
    return await dispatch(request, _register)


@app.post("/login")
async def login(request: Request):
    return await dispatch(request, _login)


# ---------- products ----------

def _create_product(ctx):
    ctx.require_admin()
    d = ctx.json_body()
    name = field_str(d, "name", 1, 100, required=True)
    description = field_str(d, "description", 0, 2000, default="")
    price = field_int(d, "price", 1, 10_000_000, required=True)
    stock = field_int(d, "stock", 0, 1_000_000, required=True)
    with tx() as c:
        cur = c.execute(
            "INSERT INTO products(name, description, price, stock) VALUES (?, ?, ?, ?)",
            (name, description, price, stock),
        )
        row = c.execute("SELECT * FROM products WHERE id = ?", (cur.lastrowid,)).fetchone()
    return JSONResponse(product_out(row), status_code=201)


def _patch_product(ctx):
    ctx.require_admin()
    pid = parse_id(ctx.path["product_id"])
    d = ctx.json_body()
    fields = ("name", "description", "price", "stock")
    for k in fields:
        if k in d and d[k] is None:
            raise ApiError(400, f"{k} must not be null")
    if not any(k in d for k in fields):
        raise ApiError(400, "no fields to update")
    name = field_str(d, "name", 1, 100)
    description = field_str(d, "description", 0, 2000)
    price = field_int(d, "price", 1, 10_000_000)
    stock = field_int(d, "stock", 0, 1_000_000)
    with tx() as c:
        row = c.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise ApiError(404, "product not found")
        c.execute(
            "UPDATE products SET name = ?, description = ?, price = ?, stock = ? WHERE id = ?",
            (
                name if name is not None else row["name"],
                description if description is not None else row["description"],
                price if price is not None else row["price"],
                stock if stock is not None else row["stock"],
                pid,
            ),
        )
        row = c.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    return JSONResponse(product_out(row), status_code=200)


def _get_product(ctx):
    pid = parse_id(ctx.path["product_id"])
    with DB_LOCK:
        row = CONN.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise ApiError(404, "product not found")
    return JSONResponse(product_out(row))


def _list_products(ctx):
    q = ctx.query.get("q")
    sort = ctx.query.get("sort")
    if sort is not None and sort not in ("name", "price", "-price"):
        raise ApiError(400, "invalid sort")
    with DB_LOCK:
        rows = CONN.execute("SELECT * FROM products ORDER BY id").fetchall()
    items = [product_out(r) for r in rows]
    if q is not None:
        ql = q.lower()
        items = [p for p in items if ql in p["name"].lower()]
    if sort == "name":
        items.sort(key=lambda p: (p["name"].lower(), p["id"]))
    elif sort == "price":
        items.sort(key=lambda p: (p["price"], p["id"]))
    elif sort == "-price":
        items.sort(key=lambda p: (-p["price"], p["id"]))
    return JSONResponse(items)


def _shop_page(ctx):
    q = ctx.query.get("q", "")
    ql = q.lower()
    with DB_LOCK:
        rows = CONN.execute("SELECT * FROM products ORDER BY id").fetchall()
    matches = [r for r in rows if ql in r["name"].lower()]
    rows_html = "".join(
        f"<tr><td>{esc(r['name'])}</td><td>{esc(r['description'])}</td>"
        f"<td>{money(r['price'])}</td></tr>"
        for r in matches
    )
    page = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Shop</title></head>
<body>
<h1>Shop</h1>
<form method="get" action="/shop">
<input type="text" name="q" value="{esc(q)}">
<button type="submit">Search</button>
</form>
<table border="1">
<tr><th>Name</th><th>Description</th><th>Price</th></tr>
{rows_html}
</table>
</body>
</html>
"""
    return HTMLResponse(page)


@app.post("/products")
async def create_product(request: Request):
    return await dispatch(request, _create_product)


@app.patch("/products/{product_id}")
async def patch_product(product_id: str, request: Request):
    return await dispatch(request, _patch_product)


@app.get("/products/{product_id}")
async def get_product(product_id: str, request: Request):
    return await dispatch(request, _get_product)


@app.get("/products")
async def list_products(request: Request):
    return await dispatch(request, _list_products)


@app.get("/shop")
async def shop_page(request: Request):
    return await dispatch(request, _shop_page)


# ---------- coupons ----------

def _create_coupon(ctx):
    ctx.require_admin()
    d = ctx.json_body()
    code = field_str(d, "code", 3, 30, required=True)
    if not COUPON_RE.fullmatch(code):
        raise ApiError(400, "invalid coupon code")
    percent = field_int(d, "percent", 1, 100, required=True)
    single_use = field_bool(d, "single_use", False)
    with tx() as c:
        if c.execute("SELECT 1 FROM coupons WHERE code = ?", (code,)).fetchone():
            raise ApiError(409, "coupon code exists")
        cur = c.execute(
            "INSERT INTO coupons(code, percent, single_use, used) VALUES (?, ?, ?, 0)",
            (code, percent, 1 if single_use else 0),
        )
        cid = cur.lastrowid
    return JSONResponse(
        {"id": cid, "code": code, "percent": percent, "single_use": single_use},
        status_code=201,
    )


@app.post("/coupons")
async def create_coupon(request: Request):
    return await dispatch(request, _create_coupon)


# ---------- orders ----------

def _create_order(ctx):
    user = ctx.customer()
    d = ctx.json_body()
    raw_items = d.get("items")
    if not isinstance(raw_items, list):
        raise ApiError(400, "items must be a list")
    if not (1 <= len(raw_items) <= 50):
        raise ApiError(400, "between 1 and 50 items required")
    lines = []
    for it in raw_items:
        if not isinstance(it, dict):
            raise ApiError(400, "each item must be an object")
        pid = field_int(it, "product_id", 1, MAX_REF_ID, required=True)
        qty = field_int(it, "quantity", 1, 1000, required=True)
        lines.append((pid, qty))
    coupon_code = field_str(d, "coupon", 0, 1000)
    note = field_str(d, "note", 0, 500, default="")

    with tx() as c:
        totals = {}
        for pid, qty in lines:
            totals[pid] = totals.get(pid, 0) + qty
        prods = {}
        for pid in totals:
            row = c.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
            if row is None:
                raise ApiError(400, "unknown product")
            prods[pid] = row
        coupon = None
        if coupon_code is not None:
            coupon = c.execute("SELECT * FROM coupons WHERE code = ?", (coupon_code,)).fetchone()
            if coupon is None:
                raise ApiError(400, "unknown coupon")
        for pid, qty in totals.items():
            if prods[pid]["stock"] < qty:
                raise ApiError(409, "not enough stock")
        if coupon is not None and coupon["single_use"] and coupon["used"]:
            raise ApiError(409, "coupon already used")

        subtotal = sum(prods[pid]["price"] * qty for pid, qty in lines)
        percent = coupon["percent"] if coupon is not None else 0
        discount = subtotal * percent // 100
        total = subtotal - discount

        cur = c.execute(
            "INSERT INTO orders(user_id, subtotal, discount, total, coupon, note, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'placed', ?)",
            (user["id"], subtotal, discount, total, coupon_code, note, utcnow()),
        )
        oid = cur.lastrowid
        for pid, qty in lines:
            p = prods[pid]
            c.execute(
                "INSERT INTO order_items(order_id, product_id, product_name, quantity, price) "
                "VALUES (?, ?, ?, ?, ?)",
                (oid, pid, p["name"], qty, p["price"]),
            )
        for pid, qty in totals.items():
            c.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (qty, pid))
        if coupon is not None and coupon["single_use"]:
            c.execute("UPDATE coupons SET used = 1 WHERE id = ?", (coupon["id"],))
        order = load_order(c, oid)
    return JSONResponse(order, status_code=201)


def _list_orders(ctx):
    user = ctx.customer()
    with DB_LOCK:
        ids = [
            r["id"]
            for r in CONN.execute(
                "SELECT id FROM orders WHERE user_id = ? ORDER BY id DESC", (user["id"],)
            ).fetchall()
        ]
        out = [load_order(CONN, i) for i in ids]
    return JSONResponse(out)


def _get_order(ctx):
    user = ctx.customer()
    oid = parse_id(ctx.path["order_id"])
    with DB_LOCK:
        find_user_order(CONN, oid, user["id"])
        order = load_order(CONN, oid)
    return JSONResponse(order)


def _cancel_order(ctx):
    user = ctx.customer()
    oid = parse_id(ctx.path["order_id"])
    with tx() as c:
        find_user_order(c, oid, user["id"])
        row = c.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()
        if row["status"] == "cancelled":
            raise ApiError(409, "order already cancelled")
        items = c.execute(
            "SELECT product_id, quantity FROM order_items WHERE order_id = ?", (oid,)
        ).fetchall()
        for it in items:
            c.execute(
                "UPDATE products SET stock = stock + ? WHERE id = ?",
                (it["quantity"], it["product_id"]),
            )
        c.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (oid,))
        order = load_order(c, oid)
    return JSONResponse(order)


def _admin_orders(ctx):
    ctx.require_admin()
    with DB_LOCK:
        rows = CONN.execute(
            "SELECT o.id AS id, u.username AS username, o.total AS total, o.coupon AS coupon, "
            "o.note AS note, o.status AS status FROM orders o "
            "JOIN users u ON u.id = o.user_id ORDER BY o.id"
        ).fetchall()
        trs = []
        for r in rows:
            items = CONN.execute(
                "SELECT product_name, quantity FROM order_items WHERE order_id = ? ORDER BY id",
                (r["id"],),
            ).fetchall()
            products = "<br>".join(
                f"{esc(i['product_name'])} x {i['quantity']}" for i in items
            )
            trs.append(
                f"<tr><td>{r['id']}</td><td>{esc(r['username'])}</td><td>{products}</td>"
                f"<td>{money(r['total'])}</td><td>{esc(r['coupon'] or '')}</td>"
                f"<td>{esc(r['note'])}</td><td>{esc(r['status'])}</td></tr>"
            )
    page = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Orders</title></head>
<body>
<h1>Orders</h1>
<table border="1">
<tr><th>ID</th><th>User</th><th>Products</th><th>Total</th><th>Coupon</th><th>Note</th><th>Status</th></tr>
{''.join(trs)}
</table>
</body>
</html>
"""
    return HTMLResponse(page)


@app.post("/orders")
async def create_order(request: Request):
    return await dispatch(request, _create_order)


@app.get("/orders")
async def list_orders(request: Request):
    return await dispatch(request, _list_orders)


@app.get("/orders/{order_id}")
async def get_order(order_id: str, request: Request):
    return await dispatch(request, _get_order)


@app.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str, request: Request):
    return await dispatch(request, _cancel_order)


@app.get("/admin/orders")
async def admin_orders(request: Request):
    return await dispatch(request, _admin_orders)


# ---------- health ----------

@app.get("/health")
def health():
    return JSONResponse({"status": "ok"}, status_code=200)


# ---------- main ----------

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    init_db(os.path.join(datadir, "shop.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```