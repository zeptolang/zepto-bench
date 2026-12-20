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
import sys
import threading
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PBKDF2_ITERS = 100_000
DB_LOCK = threading.RLock()
CONN = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    customer_id INTEGER NOT NULL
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
    code TEXT NOT NULL UNIQUE,
    percent INTEGER NOT NULL,
    single_use INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    subtotal INTEGER NOT NULL,
    discount INTEGER NOT NULL,
    total INTEGER NOT NULL,
    coupon_code TEXT,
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
    unit_price INTEGER NOT NULL
);
"""


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def bad(msg):
    return ApiError(400, msg)


def init_db(datadir):
    path = os.path.join(datadir, "shop.db")
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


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


# ---------- helpers ----------

def esc(s):
    return html.escape(str(s), quote=True)


def money(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def get_str(d, key, lo, hi, required=True, default=None):
    if key not in d or d[key] is None:
        if required:
            raise bad(f"'{key}' is required")
        return default
    v = d[key]
    if not isinstance(v, str):
        raise bad(f"'{key}' must be a string")
    if not (lo <= len(v) <= hi):
        raise bad(f"'{key}' has invalid length")
    return v


def get_int(d, key, lo, hi, required=True, default=None):
    if key not in d or d[key] is None:
        if required:
            raise bad(f"'{key}' is required")
        return default
    v = d[key]
    if not is_int(v):
        raise bad(f"'{key}' must be an integer")
    if not (lo <= v <= hi):
        raise bad(f"'{key}' out of range")
    return v


def get_bool(d, key, default=False):
    if key not in d or d[key] is None:
        return default
    v = d[key]
    if not isinstance(v, bool):
        raise bad(f"'{key}' must be a boolean")
    return v


def parse_body(raw):
    try:
        data = json.loads(raw)
    except ValueError:
        raise bad("invalid JSON")
    if not isinstance(data, dict):
        raise bad("body must be a JSON object")
    return data


def parse_id(s):
    if not re.fullmatch(r"[0-9]{1,18}", s):
        raise ApiError(404, "not found")
    return int(s)


def hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return salt.hex(), h.hex()


def verify_password(password, salt_hex, hash_hex):
    _, h = hash_password(password, salt_hex)
    return hmac.compare_digest(h, hash_hex)


def check_admin(ctx):
    expected = os.environ.get("ADMIN_KEY", "")
    given = ctx.headers.get("x-admin-key", "")
    if not expected or not hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        raise ApiError(403, "forbidden")


def check_customer(ctx):
    parts = ctx.headers.get("authorization", "").split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "unauthorized")
    token = parts[1].strip()
    with DB_LOCK:
        row = CONN.execute(
            "SELECT customer_id FROM sessions WHERE token = ?", (token,)
        ).fetchone()
    if row is None:
        raise ApiError(401, "unauthorized")
    return row["customer_id"]


def product_out(r):
    return {
        "id": r["id"],
        "name": r["name"],
        "description": r["description"],
        "price": r["price"],
        "stock": r["stock"],
    }


def load_product_or_404(pid):
    row = CONN.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise ApiError(404, "not found")
    return row


def filter_products(q):
    rows = CONN.execute("SELECT * FROM products ORDER BY id").fetchall()
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r["name"].lower()]
    return rows


def build_order(oid):
    o = CONN.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    items = CONN.execute(
        "SELECT product_id, product_name, quantity, unit_price FROM order_items "
        "WHERE order_id = ? ORDER BY id",
        (oid,),
    ).fetchall()
    return {
        "id": o["id"],
        "items": [
            {
                "product_id": it["product_id"],
                "name": it["product_name"],
                "quantity": it["quantity"],
                "price": it["unit_price"],
            }
            for it in items
        ],
        "subtotal": o["subtotal"],
        "discount": o["discount"],
        "total": o["total"],
        "coupon": o["coupon_code"],
        "note": o["note"],
        "status": o["status"],
        "created_at": o["created_at"],
    }


# ---------- request dispatch ----------

class Ctx:
    def __init__(self, headers, raw, query, params):
        self.headers = headers
        self.raw = raw
        self.query = query
        self.params = params


async def dispatch(request, fn, **params):
    raw = await request.body()
    ctx = Ctx(dict(request.headers), raw, dict(request.query_params), params)
    try:
        return await asyncio.to_thread(fn, ctx)
    except ApiError as e:
        return JSONResponse({"error": e.msg}, status_code=e.status)
    except Exception:
        traceback.print_exc()
        return JSONResponse({"error": "internal error"}, status_code=500)


# ---------- customers ----------

def _register(ctx):
    data = parse_body(ctx.raw)
    username = get_str(data, "username", 3, 30)
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", username):
        raise bad("invalid username")
    password = get_str(data, "password", 8, 100)
    salt, h = hash_password(password)
    with tx():
        if CONN.execute("SELECT 1 FROM customers WHERE username = ?", (username,)).fetchone():
            raise ApiError(409, "username taken")
        cur = CONN.execute(
            "INSERT INTO customers (username, salt, pw_hash) VALUES (?, ?, ?)",
            (username, salt, h),
        )
        cid = cur.lastrowid
    return JSONResponse({"id": cid, "username": username}, status_code=201)


def _login(ctx):
    data = parse_body(ctx.raw)
    username = get_str(data, "username", 0, 1000)
    password = get_str(data, "password", 0, 1000)
    with DB_LOCK:
        row = CONN.execute(
            "SELECT id, salt, pw_hash FROM customers WHERE username = ?", (username,)
        ).fetchone()
    if row is None or not verify_password(password, row["salt"], row["pw_hash"]):
        raise ApiError(401, "invalid credentials")
    token = secrets.token_urlsafe(32)
    with tx():
        CONN.execute(
            "INSERT INTO sessions (token, customer_id) VALUES (?, ?)",
            (token, row["id"]),
        )
    return JSONResponse({"token": token})


# ---------- products ----------

def _post_products(ctx):
    check_admin(ctx)
    data = parse_body(ctx.raw)
    name = get_str(data, "name", 1, 100)
    description = get_str(data, "description", 0, 2000, required=False, default="")
    price = get_int(data, "price", 1, 10000000)
    stock = get_int(data, "stock", 0, 1000000)
    with tx():
        cur = CONN.execute(
            "INSERT INTO products (name, description, price, stock) VALUES (?, ?, ?, ?)",
            (name, description, price, stock),
        )
        row = CONN.execute("SELECT * FROM products WHERE id = ?", (cur.lastrowid,)).fetchone()
    return JSONResponse(product_out(row), status_code=201)


def _patch_product(ctx):
    check_admin(ctx)
    pid = parse_id(ctx.params["pid"])
    data = parse_body(ctx.raw)
    for k in ("name", "description", "price", "stock"):
        if k in data and data[k] is None:
            raise bad(f"'{k}' cannot be null")
    updates = {}
    if "name" in data:
        updates["name"] = get_str(data, "name", 1, 100)
    if "description" in data:
        updates["description"] = get_str(data, "description", 0, 2000)
    if "price" in data:
        updates["price"] = get_int(data, "price", 1, 10000000)
    if "stock" in data:
        updates["stock"] = get_int(data, "stock", 0, 1000000)
    with tx():
        load_product_or_404(pid)
        if updates:
            sets = ", ".join(f"{k} = ?" for k in updates)
            CONN.execute(
                f"UPDATE products SET {sets} WHERE id = ?",
                (*updates.values(), pid),
            )
        row = load_product_or_404(pid)
    return JSONResponse(product_out(row))


def _get_product(ctx):
    pid = parse_id(ctx.params["pid"])
    with tx():
        row = load_product_or_404(pid)
    return JSONResponse(product_out(row))


SORTS = {"name", "price", "-price"}


def _list_products(ctx):
    q = ctx.query.get("q", "")
    if "sort" in ctx.query and ctx.query["sort"] not in SORTS:
        raise bad("invalid sort")
    sort = ctx.query.get("sort")
    with tx():
        rows = filter_products(q)
    if sort == "name":
        rows.sort(key=lambda r: (r["name"], r["id"]))
    elif sort == "price":
        rows.sort(key=lambda r: (r["price"], r["id"]))
    elif sort == "-price":
        rows.sort(key=lambda r: (-r["price"], r["id"]))
    return JSONResponse([product_out(r) for r in rows])


def _shop(ctx):
    q = ctx.query.get("q", "")
    with tx():
        rows = filter_products(q)
    items = []
    for r in rows:
        items.append(
            '<li class="product"><h2>' + esc(r["name"]) + "</h2>"
            "<p>" + esc(r["description"]) + "</p>"
            '<p class="price">' + money(r["price"]) + "</p></li>"
        )
    body = (
        "<h1>Shop</h1>"
        '<form method="get" action="/shop">'
        '<input type="text" name="q" value="' + esc(q) + '">'
        '<button type="submit">Search</button></form>'
        '<ul class="products">' + "".join(items) + "</ul>"
    )
    page = (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        "<title>Shop</title></head><body>" + body + "</body></html>"
    )
    return HTMLResponse(page)


# ---------- coupons ----------

def _post_coupons(ctx):
    check_admin(ctx)
    data = parse_body(ctx.raw)
    code = get_str(data, "code", 3, 30)
    if not re.fullmatch(r"[A-Za-z0-9-]{3,30}", code):
        raise bad("invalid code")
    percent = get_int(data, "percent", 1, 100)
    single_use = get_bool(data, "single_use", False)
    with tx():
        if CONN.execute("SELECT 1 FROM coupons WHERE code = ?", (code,)).fetchone():
            raise ApiError(409, "coupon code exists")
        cur = CONN.execute(
            "INSERT INTO coupons (code, percent, single_use, used) VALUES (?, ?, ?, 0)",
            (code, percent, 1 if single_use else 0),
        )
        cid = cur.lastrowid
    return JSONResponse(
        {"id": cid, "code": code, "percent": percent, "single_use": single_use},
        status_code=201,
    )


# ---------- orders ----------

def _post_orders(ctx):
    cid = check_customer(ctx)
    data = parse_body(ctx.raw)
    if "items" not in data or data["items"] is None:
        raise bad("'items' is required")
    raw_items = data["items"]
    if not isinstance(raw_items, list) or not (1 <= len(raw_items) <= 50):
        raise bad("'items' must be a list of 1-50 entries")
    items = []
    for it in raw_items:
        if not isinstance(it, dict):
            raise bad("each item must be an object")
        pid = get_int(it, "product_id", 1, 2**62)
        qty = get_int(it, "quantity", 1, 1000)
        items.append((pid, qty))
    coupon_code = None
    if data.get("coupon") is not None:
        if not isinstance(data["coupon"], str):
            raise bad("'coupon' must be a string")
        coupon_code = data["coupon"]
    note = get_str(data, "note", 0, 500, required=False, default="")

    created = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with tx():
        need = {}
        for pid, qty in items:
            need[pid] = need.get(pid, 0) + qty
        products = {}
        for pid in need:
            row = CONN.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
            if row is None:
                raise bad("unknown product")
            products[pid] = row
        coupon = None
        if coupon_code is not None:
            coupon = CONN.execute(
                "SELECT * FROM coupons WHERE code = ?", (coupon_code,)
            ).fetchone()
            if coupon is None:
                raise bad("unknown coupon")
        for pid, qty in need.items():
            if products[pid]["stock"] < qty:
                raise ApiError(409, "insufficient stock")
        if coupon is not None and coupon["single_use"] and coupon["used"]:
            raise ApiError(409, "coupon already used")

        subtotal = 0
        lines = []
        for pid, qty in items:
            p = products[pid]
            subtotal += p["price"] * qty
            lines.append((pid, p["name"], qty, p["price"]))
        percent = coupon["percent"] if coupon is not None else 0
        discount = subtotal * percent // 100
        total = subtotal - discount

        for pid, qty in need.items():
            CONN.execute(
                "UPDATE products SET stock = stock - ? WHERE id = ?", (qty, pid)
            )
        if coupon is not None:
            CONN.execute("UPDATE coupons SET used = 1 WHERE id = ?", (coupon["id"],))

        cur = CONN.execute(
            "INSERT INTO orders (customer_id, subtotal, discount, total, coupon_code, "
            "note, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (cid, subtotal, discount, total, coupon_code, note, "placed", created),
        )
        oid = cur.lastrowid
        for pid, name, qty, price in lines:
            CONN.execute(
                "INSERT INTO order_items (order_id, product_id, product_name, quantity, "
                "unit_price) VALUES (?, ?, ?, ?, ?)",
                (oid, pid, name, qty, price),
            )
        out = build_order(oid)
    return JSONResponse(out, status_code=201)


def _list_orders(ctx):
    cid = check_customer(ctx)
    with tx():
        ids = CONN.execute(
            "SELECT id FROM orders WHERE customer_id = ? ORDER BY id DESC", (cid,)
        ).fetchall()
        out = [build_order(r["id"]) for r in ids]
    return JSONResponse(out)


def _get_order(ctx):
    cid = check_customer(ctx)
    oid = parse_id(ctx.params["oid"])
    with tx():
        o = CONN.execute(
            "SELECT id FROM orders WHERE id = ? AND customer_id = ?", (oid, cid)
        ).fetchone()
        if o is None:
            raise ApiError(404, "not found")
        out = build_order(oid)
    return JSONResponse(out)


def _cancel_order(ctx):
    cid = check_customer(ctx)
    oid = parse_id(ctx.params["oid"])
    with tx():
        o = CONN.execute(
            "SELECT * FROM orders WHERE id = ? AND customer_id = ?", (oid, cid)
        ).fetchone()
        if o is None:
            raise ApiError(404, "not found")
        if o["status"] == "cancelled":
            raise ApiError(409, "order already cancelled")
        rows = CONN.execute(
            "SELECT product_id, quantity FROM order_items WHERE order_id = ?", (oid,)
        ).fetchall()
        for r in rows:
            CONN.execute(
                "UPDATE products SET stock = stock + ? WHERE id = ?",
                (r["quantity"], r["product_id"]),
            )
        CONN.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (oid,))
        out = build_order(oid)
    return JSONResponse(out)


def _admin_orders(ctx):
    check_admin(ctx)
    rows_html = []
    with tx():
        orders = CONN.execute(
            "SELECT o.id, o.total, o.coupon_code, o.note, o.status, c.username "
            "FROM orders o JOIN customers c ON c.id = o.customer_id ORDER BY o.id DESC"
        ).fetchall()
        for o in orders:
            items = CONN.execute(
                "SELECT product_name, quantity FROM order_items WHERE order_id = ? ORDER BY id",
                (o["id"],),
            ).fetchall()
            item_html = "".join(
                "<li>" + esc(it["product_name"]) + " x " + str(it["quantity"]) + "</li>"
                for it in items
            )
            rows_html.append(
                "<tr><td>" + str(o["id"]) + "</td>"
                "<td>" + esc(o["username"]) + "</td>"
                "<td><ul>" + item_html + "</ul></td>"
                "<td>" + money(o["total"]) + "</td>"
                "<td>" + (esc(o["coupon_code"]) if o["coupon_code"] is not None else "-") + "</td>"
                "<td>" + esc(o["note"]) + "</td>"
                "<td>" + esc(o["status"]) + "</td></tr>"
            )
    body = (
        "<h1>Orders</h1>"
        "<table border=\"1\"><thead><tr>"
        "<th>ID</th><th>Customer</th><th>Products</th><th>Total</th>"
        "<th>Coupon</th><th>Note</th><th>Status</th>"
        "</tr></thead><tbody>" + "".join(rows_html) + "</tbody></table>"
    )
    page = (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        "<title>Orders</title></head><body>" + body + "</body></html>"
    )
    return HTMLResponse(page)


# ---------- app and routes ----------

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"})


@app.post("/register")
async def register_route(request: Request):
    return await dispatch(request, _register)


@app.post("/login")
async def login_route(request: Request):
    return await dispatch(request, _login)


@app.post("/products")
async def post_products_route(request: Request):
    return await dispatch(request, _post_products)


@app.patch("/products/{pid}")
async def patch_product_route(pid: str, request: Request):
    return await dispatch(request, _patch_product, pid=pid)


@app.get("/products/{pid}")
async def get_product_route(pid: str, request: Request):
    return await dispatch(request, _get_product, pid=pid)


@app.get("/products")
async def list_products_route(request: Request):
    return await dispatch(request, _list_products)


@app.get("/shop")
async def shop_route(request: Request):
    return await dispatch(request, _shop)


@app.post("/coupons")
async def post_coupons_route(request: Request):
    return await dispatch(request, _post_coupons)


@app.post("/orders")
async def post_orders_route(request: Request):
    return await dispatch(request, _post_orders)


@app.get("/orders")
async def list_orders_route(request: Request):
    return await dispatch(request, _list_orders)


@app.get("/orders/{oid}")
async def get_order_route(oid: str, request: Request):
    return await dispatch(request, _get_order, oid=oid)


@app.post("/orders/{oid}/cancel")
async def cancel_order_route(oid: str, request: Request):
    return await dispatch(request, _cancel_order, oid=oid)


@app.get("/admin/orders")
async def admin_orders_route(request: Request):
    return await dispatch(request, _admin_orders)


if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    CONN = init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```