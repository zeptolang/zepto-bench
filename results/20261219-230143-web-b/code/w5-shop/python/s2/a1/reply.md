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
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
DB_LOCK = threading.RLock()
DB: sqlite3.Connection | None = None
PBKDF_ITER = 100_000

USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
COUPON_RE = re.compile(r"[A-Za-z0-9-]{3,30}")
ID_RE = re.compile(r"[0-9]{1,18}")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt BLOB NOT NULL,
    pwhash BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    customer_id INTEGER NOT NULL,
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
    coupon_id INTEGER,
    coupon_code TEXT,
    note TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price INTEGER NOT NULL
);
"""


def init_db(datadir: str) -> None:
    global DB
    os.makedirs(datadir, exist_ok=True)
    path = os.path.join(datadir, "shop.db")
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    DB = conn


@contextmanager
def tx():
    with DB_LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            DB.execute("ROLLBACK")
            raise
        DB.execute("COMMIT")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


# ---------- password hashing ----------

def hash_password(pw: str, salt: bytes | None = None):
    if salt is None:
        salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PBKDF_ITER)
    return salt, h


def check_password(pw: str, salt: bytes, h: bytes) -> bool:
    _, h2 = hash_password(pw, bytes(salt))
    return hmac.compare_digest(bytes(h), h2)


# ---------- input helpers ----------

def parse_body(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def field_str(d, key, lo, hi, required=True, default=None):
    v = d.get(key)
    if v is None:
        if required:
            raise ApiError(400, f"'{key}' is required")
        return default
    if not isinstance(v, str):
        raise ApiError(400, f"'{key}' must be a string")
    if len(v) < lo or len(v) > hi:
        raise ApiError(400, f"'{key}' must have {lo}-{hi} characters")
    return v


def field_int(d, key, lo, hi, required=True, default=None):
    v = d.get(key)
    if v is None:
        if required:
            raise ApiError(400, f"'{key}' is required")
        return default
    if not is_int(v):
        raise ApiError(400, f"'{key}' must be an integer")
    if v < lo or v > hi:
        raise ApiError(400, f"'{key}' must be between {lo} and {hi}")
    return v


def field_bool(d, key, default=False):
    v = d.get(key)
    if v is None:
        return default
    if not isinstance(v, bool):
        raise ApiError(400, f"'{key}' must be a boolean")
    return v


def parse_id(s: str) -> int:
    if not ID_RE.fullmatch(s):
        raise ApiError(404, "not found")
    return int(s)


def check_admin(headers) -> None:
    key = headers.get("X-Admin-Key")
    if not ADMIN_KEY or key is None or not hmac.compare_digest(key.encode("utf-8"), ADMIN_KEY.encode("utf-8")):
        raise ApiError(403, "forbidden")


def authenticate(headers) -> int:
    auth = headers.get("Authorization", "")
    parts = auth.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "unauthorized")
    token = parts[1].strip()
    with tx() as db:
        row = db.execute("SELECT customer_id FROM tokens WHERE token=?", (token,)).fetchone()
    if row is None:
        raise ApiError(401, "unauthorized")
    return row["customer_id"]


# ---------- services: customers ----------

def svc_register(raw: bytes):
    d = parse_body(raw)
    username = field_str(d, "username", 3, 30)
    password = field_str(d, "password", 8, 100)
    if not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    salt, h = hash_password(password)
    with tx() as db:
        if db.execute("SELECT 1 FROM customers WHERE username=?", (username,)).fetchone():
            raise ApiError(409, "username taken")
        cur = db.execute(
            "INSERT INTO customers (username, salt, pwhash, created_at) VALUES (?,?,?,?)",
            (username, salt, h, now_iso()),
        )
        cid = cur.lastrowid
    return 201, {"id": cid, "username": username}


def svc_login(raw: bytes):
    d = parse_body(raw)
    username = field_str(d, "username", 0, 10000)
    password = field_str(d, "password", 0, 10000)
    with tx() as db:
        row = db.execute(
            "SELECT id, salt, pwhash FROM customers WHERE username=?", (username,)
        ).fetchone()
    if row is None or not check_password(password, row["salt"], row["pwhash"]):
        raise ApiError(401, "invalid username or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        db.execute(
            "INSERT INTO tokens (token, customer_id, created_at) VALUES (?,?,?)",
            (token, row["id"], now_iso()),
        )
    return 200, {"token": token}


# ---------- services: products ----------

def product_dict(r):
    return {
        "id": r["id"],
        "name": r["name"],
        "description": r["description"],
        "price": r["price"],
        "stock": r["stock"],
    }


def svc_create_product(headers, raw: bytes):
    check_admin(headers)
    d = parse_body(raw)
    name = field_str(d, "name", 1, 100)
    description = field_str(d, "description", 0, 2000, required=False, default="")
    price = field_int(d, "price", 1, 10000000)
    stock = field_int(d, "stock", 0, 1000000)
    with tx() as db:
        cur = db.execute(
            "INSERT INTO products (name, description, price, stock) VALUES (?,?,?,?)",
            (name, description, price, stock),
        )
        row = db.execute("SELECT * FROM products WHERE id=?", (cur.lastrowid,)).fetchone()
        out = product_dict(row)
    return 201, out


def svc_patch_product(pid_s: str, headers, raw: bytes):
    check_admin(headers)
    d = parse_body(raw)
    fields = {}
    if "name" in d:
        fields["name"] = field_str(d, "name", 1, 100)
    if "description" in d:
        fields["description"] = field_str(d, "description", 0, 2000, required=False, default="")
    if "price" in d:
        fields["price"] = field_int(d, "price", 1, 10000000)
    if "stock" in d:
        fields["stock"] = field_int(d, "stock", 0, 1000000)
    if not fields:
        raise ApiError(400, "no updatable fields given")
    pid = parse_id(pid_s)
    with tx() as db:
        row = db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise ApiError(404, "product not found")
        sets = ", ".join(f"{k}=?" for k in fields)
        db.execute(f"UPDATE products SET {sets} WHERE id=?", (*fields.values(), pid))
        row = db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        out = product_dict(row)
    return 200, out


def svc_get_product(pid_s: str):
    pid = parse_id(pid_s)
    with tx() as db:
        row = db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise ApiError(404, "product not found")
    return 200, product_dict(row)


def filter_products(rows, q):
    if not q:
        return list(rows)
    ql = q.lower()
    return [r for r in rows if ql in r["name"].lower()]


def svc_list_products(q, sort):
    if sort is not None and sort not in ("name", "price", "-price"):
        raise ApiError(400, "invalid sort")
    with tx() as db:
        rows = db.execute("SELECT * FROM products ORDER BY id").fetchall()
    rows = filter_products(rows, q)
    if sort == "name":
        rows.sort(key=lambda r: (r["name"], r["id"]))
    elif sort == "price":
        rows.sort(key=lambda r: (r["price"], r["id"]))
    elif sort == "-price":
        rows.sort(key=lambda r: (-r["price"], r["id"]))
    return 200, [product_dict(r) for r in rows]


def svc_shop_html(q):
    with tx() as db:
        rows = db.execute("SELECT * FROM products ORDER BY id").fetchall()
    rows = filter_products(rows, q)
    trs = "".join(
        f"<tr><td>{esc(r['name'])}</td><td>{esc(r['description'])}</td><td>{money(r['price'])}</td></tr>\n"
        for r in rows
    )
    body = f"""<form method="get" action="/shop">
<input type="search" name="q" value="{esc(q or '')}">
<button type="submit">Search</button>
</form>
<table border="1">
<tr><th>Name</th><th>Description</th><th>Price</th></tr>
{trs}</table>"""
    return page("Shop", body)


def page(title: str, body: str) -> str:
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{esc(title)}</title></head>\n<body>\n<h1>{esc(title)}</h1>\n{body}\n</body></html>"
    )


# ---------- services: coupons ----------

def svc_create_coupon(headers, raw: bytes):
    check_admin(headers)
    d = parse_body(raw)
    code = field_str(d, "code", 3, 30)
    if not COUPON_RE.fullmatch(code):
        raise ApiError(400, "invalid coupon code")
    percent = field_int(d, "percent", 1, 100)
    single_use = field_bool(d, "single_use", False)
    with tx() as db:
        if db.execute("SELECT 1 FROM coupons WHERE code=?", (code,)).fetchone():
            raise ApiError(409, "coupon code exists")
        cur = db.execute(
            "INSERT INTO coupons (code, percent, single_use, used) VALUES (?,?,?,0)",
            (code, percent, 1 if single_use else 0),
        )
        cid = cur.lastrowid
    return 201, {"id": cid, "code": code, "percent": percent, "single_use": single_use}


# ---------- services: orders ----------

def order_dict(db, row):
    items = db.execute(
        "SELECT product_id, name, quantity, price FROM order_items WHERE order_id=? ORDER BY id",
        (row["id"],),
    ).fetchall()
    return {
        "id": row["id"],
        "items": [
            {
                "product_id": i["product_id"],
                "name": i["name"],
                "quantity": i["quantity"],
                "price": i["price"],
            }
            for i in items
        ],
        "subtotal": row["subtotal"],
        "discount": row["discount"],
        "total": row["total"],
        "coupon": row["coupon_code"],
        "note": row["note"],
        "status": row["status"],
        "created_at": row["created_at"],
    }


def svc_create_order(headers, raw: bytes):
    cid = authenticate(headers)
    d = parse_body(raw)
    items_in = d.get("items")
    if not isinstance(items_in, list) or not (1 <= len(items_in) <= 50):
        raise ApiError(400, "items must be a list of 1-50 entries")
    lines = []
    for it in items_in:
        if not isinstance(it, dict):
            raise ApiError(400, "invalid item")
        pid = it.get("product_id")
        if not is_int(pid):
            raise ApiError(400, "'product_id' must be an integer")
        qty = field_int(it, "quantity", 1, 1000)
        lines.append((pid, qty))
    code = d.get("coupon")
    if code is not None and not isinstance(code, str):
        raise ApiError(400, "'coupon' must be a string")
    note = field_str(d, "note", 0, 500, required=False, default="")

    with tx() as db:
        products = {}
        need = {}
        for pid, qty in lines:
            if pid not in products:
                prod = db.execute(
                    "SELECT id, name, price, stock FROM products WHERE id=?", (pid,)
                ).fetchone()
                if prod is None:
                    raise ApiError(400, "unknown product")
                products[pid] = prod
            need[pid] = need.get(pid, 0) + qty

        coupon = None
        if code is not None:
            coupon = db.execute("SELECT * FROM coupons WHERE code=?", (code,)).fetchone()
            if coupon is None:
                raise ApiError(400, "unknown coupon")

        for pid, n in need.items():
            if products[pid]["stock"] < n:
                raise ApiError(409, "insufficient stock")
        if coupon is not None and coupon["single_use"] and coupon["used"]:
            raise ApiError(409, "coupon already used")

        subtotal = sum(products[pid]["price"] * qty for pid, qty in lines)
        percent = coupon["percent"] if coupon is not None else 0
        discount = subtotal * percent // 100
        total = subtotal - discount

        cur = db.execute(
            "INSERT INTO orders (customer_id, subtotal, discount, total, coupon_id, coupon_code, note, status, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                cid,
                subtotal,
                discount,
                total,
                coupon["id"] if coupon is not None else None,
                coupon["code"] if coupon is not None else None,
                note,
                "placed",
                now_iso(),
            ),
        )
        oid = cur.lastrowid
        for pid, qty in lines:
            p = products[pid]
            db.execute(
                "INSERT INTO order_items (order_id, product_id, name, quantity, price) VALUES (?,?,?,?,?)",
                (oid, pid, p["name"], qty, p["price"]),
            )
        for pid, n in need.items():
            db.execute("UPDATE products SET stock = stock - ? WHERE id=?", (n, pid))
        if coupon is not None and coupon["single_use"]:
            db.execute("UPDATE coupons SET used=1 WHERE id=?", (coupon["id"],))

        row = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        out = order_dict(db, row)
    return 201, out


def svc_list_orders(headers):
    cid = authenticate(headers)
    with tx() as db:
        rows = db.execute(
            "SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC", (cid,)
        ).fetchall()
        out = [order_dict(db, r) for r in rows]
    return 200, out


def svc_get_order(oid_s: str, headers):
    cid = authenticate(headers)
    oid = parse_id(oid_s)
    with tx() as db:
        row = db.execute(
            "SELECT * FROM orders WHERE id=? AND customer_id=?", (oid, cid)
        ).fetchone()
        if row is None:
            raise ApiError(404, "order not found")
        out = order_dict(db, row)
    return 200, out


def svc_cancel_order(oid_s: str, headers):
    cid = authenticate(headers)
    oid = parse_id(oid_s)
    with tx() as db:
        row = db.execute(
            "SELECT * FROM orders WHERE id=? AND customer_id=?", (oid, cid)
        ).fetchone()
        if row is None:
            raise ApiError(404, "order not found")
        if row["status"] == "cancelled":
            raise ApiError(409, "order already cancelled")
        items = db.execute(
            "SELECT product_id, quantity FROM order_items WHERE order_id=?", (oid,)
        ).fetchall()
        for it in items:
            db.execute(
                "UPDATE products SET stock = stock + ? WHERE id=?",
                (it["quantity"], it["product_id"]),
            )
        db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (oid,))
        row = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        out = order_dict(db, row)
    return 200, out


def svc_admin_orders_html(headers):
    check_admin(headers)
    with tx() as db:
        rows = db.execute(
            "SELECT o.*, c.username AS username FROM orders o"
            " JOIN customers c ON c.id = o.customer_id ORDER BY o.id"
        ).fetchall()
        recs = []
        for r in rows:
            items = db.execute(
                "SELECT name, quantity FROM order_items WHERE order_id=? ORDER BY id",
                (r["id"],),
            ).fetchall()
            recs.append((r, items))
    trs = []
    for r, items in recs:
        prods = "<br>".join(f"{esc(i['name'])} x {i['quantity']}" for i in items)
        coupon = esc(r["coupon_code"]) if r["coupon_code"] else "-"
        trs.append(
            f"<tr><td>{r['id']}</td><td>{esc(r['username'])}</td><td>{prods}</td>"
            f"<td>{money(r['total'])}</td><td>{coupon}</td><td>{esc(r['note'])}</td>"
            f"<td>{esc(r['status'])}</td><td>{esc(r['created_at'])}</td></tr>"
        )
    body = (
        '<table border="1">\n'
        "<tr><th>ID</th><th>Customer</th><th>Products</th><th>Total</th>"
        "<th>Coupon</th><th>Note</th><th>Status</th><th>Created</th></tr>\n"
        + "\n".join(trs)
        + "\n</table>"
    )
    return page("Orders", body)


# ---------- FastAPI app ----------

app = FastAPI()


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def generic_error_handler(request: Request, exc: Exception):
    return JSONResponse({"error": "internal server error"}, status_code=500)


async def run(fn, *args):
    status, payload = await asyncio.to_thread(fn, *args)
    return JSONResponse(payload, status_code=status)


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


@app.post("/register")
async def r_register(request: Request):
    raw = await request.body()
    return await run(svc_register, raw)


@app.post("/login")
async def r_login(request: Request):
    raw = await request.body()
    return await run(svc_login, raw)


@app.post("/products")
async def r_create_product(request: Request):
    raw = await request.body()
    return await run(svc_create_product, request.headers, raw)


@app.patch("/products/{pid}")
async def r_patch_product(pid: str, request: Request):
    raw = await request.body()
    return await run(svc_patch_product, pid, request.headers, raw)


@app.get("/products/{pid}")
async def r_get_product(pid: str):
    return await run(svc_get_product, pid)


@app.get("/products")
async def r_list_products(request: Request):
    q = request.query_params.get("q")
    sort = request.query_params.get("sort")
    return await run(svc_list_products, q, sort)


@app.get("/shop")
async def r_shop(request: Request):
    q = request.query_params.get("q")
    body = await asyncio.to_thread(svc_shop_html, q)
    return HTMLResponse(body, status_code=200)


@app.post("/coupons")
async def r_create_coupon(request: Request):
    raw = await request.body()
    return await run(svc_create_coupon, request.headers, raw)


@app.post("/orders")
async def r_create_order(request: Request):
    raw = await request.body()
    return await run(svc_create_order, request.headers, raw)


@app.get("/orders")
async def r_list_orders(request: Request):
    return await run(svc_list_orders, request.headers)


@app.get("/orders/{oid}")
async def r_get_order(oid: str, request: Request):
    return await run(svc_get_order, oid, request.headers)


@app.post("/orders/{oid}/cancel")
async def r_cancel_order(oid: str, request: Request):
    return await run(svc_cancel_order, oid, request.headers)


@app.get("/admin/orders")
async def r_admin_orders(request: Request):
    body = await asyncio.to_thread(svc_admin_orders_html, request.headers)
    return HTMLResponse(body, status_code=200)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```