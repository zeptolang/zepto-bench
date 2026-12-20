```python
#!/usr/bin/env python3
"""Expense reports service.

Usage: python3 main.py PORT DATADIR
"""
import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from contextlib import contextmanager
from urllib.parse import quote

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1024 * 1024
MAX_AMOUNT = 100_000_000
MAX_BUDGET = 1_000_000_000
MAX_IMPORT_ROWS = 1000
PBKDF2_ITERATIONS = 120_000

USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INT_RE = re.compile(r"[0-9]{1,15}")
YEAR_RE = re.compile(r"[0-9]{4}")
ID_RE = re.compile(r"[0-9]{1,18}")
EURO_RE = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,2})?")

SORT_COLUMNS = {"date": "date", "amount": "amount", "category": "category"}
CSV_HEADER_3 = ["date", "amount", "category"]
CSV_HEADER_4 = ["date", "amount", "category", "comment"]
EXP_COLS = "id, amount, category, date, comment"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL,
    monthly_budget INTEGER
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    category TEXT NOT NULL,
    date TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id, date);
"""


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc: ApiError):
    return JSONResponse({"error": exc.message, **exc.extra}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc: StarletteHTTPException):
    messages = {404: "not found", 405: "method not allowed"}
    text = messages.get(exc.status_code, str(exc.detail))
    return JSONResponse({"error": text}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def _validation_handler(request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------------------------------------------------------------- database

DB_LOCK = threading.Lock()
conn = None


def init_db(datadir):
    global conn
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(
        os.path.join(datadir, "expenses.db"),
        check_same_thread=False,
        isolation_level=None,
        timeout=30,
    )
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)


@contextmanager
def transaction():
    with DB_LOCK:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")


# ---------------------------------------------------------------- helpers

def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def valid_date(s):
    if not isinstance(s, str) or not DATE_RE.fullmatch(s):
        return False
    try:
        d = dt.date.fromisoformat(s)
    except ValueError:
        return False
    return 2000 <= d.year <= 2099


def check_category(v):
    if not isinstance(v, str) or not (1 <= len(v) <= 50):
        raise ApiError(400, "invalid category")
    return v


def check_date(v):
    if not valid_date(v):
        raise ApiError(400, "invalid date")
    return v


def check_amount(v):
    if not is_int(v) or not (1 <= v <= MAX_AMOUNT):
        raise ApiError(400, "invalid amount")
    return v


def check_comment(v):
    if v is None:
        return ""
    if not isinstance(v, str) or len(v) > 500:
        raise ApiError(400, "invalid comment")
    return v


def int_param(qp, key, lo, hi, default=None):
    if key not in qp:
        return default
    raw = qp[key]
    if not INT_RE.fullmatch(raw):
        raise ApiError(400, f"invalid {key}")
    value = int(raw)
    if value < lo or (hi is not None and value > hi):
        raise ApiError(400, f"{key} out of range")
    return value


def parse_id(raw):
    if not ID_RE.fullmatch(raw):
        raise ApiError(404, "expense not found")
    return int(raw)


def parse_euro(s):
    if not EURO_RE.fullmatch(s):
        return None
    euros, _, frac = s.partition(".")
    return int(euros) * 100 + int(frac.ljust(2, "0"))


def fmt_amount(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def expense_from_row(r):
    return {"id": r[0], "amount": r[1], "category": r[2], "date": r[3], "comment": r[4]}


def hash_password(password, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    ).hex()


def verify_password(password, salt_hex, pw_hash):
    computed = hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(computed, pw_hash)


async def read_body(request: Request) -> bytes:
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            n = int(cl)
        except ValueError:
            raise ApiError(400, "invalid Content-Length")
        if n > MAX_BODY:
            raise ApiError(413, "request body too large")
    chunks = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY:
            raise ApiError(413, "request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def read_json(request: Request) -> dict:
    raw = await read_body(request)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "JSON object expected")
    return data


def current_user(request: Request) -> int:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "missing or invalid token")
    with DB_LOCK:
        row = conn.execute(
            "SELECT user_id FROM tokens WHERE token = ?", (token,)
        ).fetchone()
    if row is None:
        raise ApiError(401, "missing or invalid token")
    return row[0]


def check_budget(c, uid, adds, exclude_id=None):
    """adds: {"YYYY-MM": cents_to_add}. Raises 409 if a month would exceed budget."""
    row = c.execute("SELECT monthly_budget FROM users WHERE id = ?", (uid,)).fetchone()
    budget = row[0] if row else None
    if budget is None:
        return
    for month, added in adds.items():
        q = ("SELECT COALESCE(SUM(amount), 0) FROM expenses "
             "WHERE user_id = ? AND substr(date, 1, 7) = ?")
        params = [uid, month]
        if exclude_id is not None:
            q += " AND id <> ?"
            params.append(exclude_id)
        total = c.execute(q, params).fetchone()[0] + added
        if total > budget:
            raise ApiError(409, f"monthly budget exceeded for {month}")


def build_where(uid, f):
    clauses = ["user_id = ?"]
    params = [uid]
    if "category" in f:
        clauses.append("category = ?")
        params.append(f["category"])
    if "from" in f:
        clauses.append("date >= ?")
        params.append(f["from"])
    if "to" in f:
        clauses.append("date <= ?")
        params.append(f["to"])
    if "min" in f:
        clauses.append("amount >= ?")
        params.append(f["min"])
    if "max" in f:
        clauses.append("amount <= ?")
        params.append(f["max"])
    return " AND ".join(clauses), params


def parse_filters(qp):
    f = {}
    if "category" in qp:
        f["category"] = check_category(qp["category"])
    if "from" in qp:
        f["from"] = check_date(qp["from"])
    if "to" in qp:
        f["to"] = check_date(qp["to"])
    lo_min = int_param(qp, "min", 1, MAX_AMOUNT)
    if lo_min is not None:
        f["min"] = lo_min
    hi_max = int_param(qp, "max", 1, MAX_AMOUNT)
    if hi_max is not None:
        f["max"] = hi_max
    return f


def parse_expense_body(d):
    for key in ("amount", "category", "date"):
        if d.get(key) is None:
            raise ApiError(400, f"missing field: {key}")
    amount = check_amount(d["amount"])
    category = check_category(d["category"])
    date = check_date(d["date"])
    comment = check_comment(d.get("comment"))
    return amount, category, date, comment


def parse_csv(raw: bytes):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        line = raw[:e.start].count(b"\n") + 1
        raise ApiError(400, "file is not valid UTF-8", line=line)

    reader = csv.reader(io.StringIO(text, newline=""))
    header = None
    items = []
    while True:
        start = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error:
            raise ApiError(400, "malformed CSV", line=start)

        # The first line must be the header: blank lines are not skipped here.
        if header is None:
            norm = [h.strip().lower() for h in row]
            if norm not in (CSV_HEADER_3, CSV_HEADER_4):
                raise ApiError(400, "invalid header, expected date,amount,category,comment",
                               line=start)
            header = norm
            continue

        # Blank lines after the header are ignored.
        if not row:
            continue

        if len(row) != len(header):
            raise ApiError(400, "wrong number of fields", line=start)

        date = row[0].strip()
        if not valid_date(date):
            raise ApiError(400, "invalid date", line=start)

        cents = parse_euro(row[1].strip())
        if cents is None or not (1 <= cents <= MAX_AMOUNT):
            raise ApiError(400, "invalid amount", line=start)

        category = row[2]
        if not (1 <= len(category) <= 50):
            raise ApiError(400, "invalid category", line=start)

        comment = row[3] if len(header) == 4 else ""
        if len(comment) > 500:
            raise ApiError(400, "invalid comment", line=start)

        if len(items) >= MAX_IMPORT_ROWS:
            raise ApiError(400, "too many expenses in one file (max 1000)", line=start)

        items.append((cents, category, date, comment))

    if header is None:
        raise ApiError(400, "missing header line, expected date,amount,category,comment",
                       line=1)
    return items


def disposition(name):
    safe = "".join(
        ch if (ch.isascii() and ch.isprintable() and ch not in '"\\;') else "_"
        for ch in name
    )
    value = f'attachment; filename="{safe}.csv"'
    if not name.isascii():
        value += "; filename*=UTF-8''" + quote(name + ".csv", safe="")
    return value


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------- users

def _insert_user(username, salt_hex, pw_hash):
    with DB_LOCK:
        try:
            cur = conn.execute(
                "INSERT INTO users (username, salt, pw_hash) VALUES (?, ?, ?)",
                (username, salt_hex, pw_hash),
            )
        except sqlite3.IntegrityError:
            raise ApiError(409, "username already taken")
        return cur.lastrowid


@app.post("/register", status_code=201)
async def register(request: Request):
    d = await read_json(request)
    username = d.get("username")
    password = d.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ApiError(400, "invalid username")
    if not isinstance(password, str) or not (8 <= len(password) <= 100):
        raise ApiError(400, "invalid password")
    salt = secrets.token_bytes(16)
    pw_hash = await run_in_threadpool(hash_password, password, salt)
    uid = await run_in_threadpool(_insert_user, username, salt.hex(), pw_hash)
    return {"id": uid, "username": username}


def _find_user(username):
    with DB_LOCK:
        return conn.execute(
            "SELECT id, salt, pw_hash FROM users WHERE username = ?", (username,)
        ).fetchone()


def _store_token(token, uid):
    with DB_LOCK:
        conn.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, uid))


@app.post("/login")
async def login(request: Request):
    d = await read_json(request)
    username = d.get("username")
    password = d.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ApiError(400, "username and password required")
    row = await run_in_threadpool(_find_user, username)
    if row is None:
        raise ApiError(401, "wrong username or password")
    uid, salt_hex, pw_hash = row
    ok = await run_in_threadpool(verify_password, password, salt_hex, pw_hash)
    if not ok:
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    await run_in_threadpool(_store_token, token, uid)
    return {"token": token}


# ---------------------------------------------------------------- budget

def _set_budget(uid, value):
    with DB_LOCK:
        conn.execute("UPDATE users SET monthly_budget = ? WHERE id = ?", (value, uid))


def _get_budget(uid):
    with DB_LOCK:
        row = conn.execute(
            "SELECT monthly_budget FROM users WHERE id = ?", (uid,)
        ).fetchone()
    return row[0] if row else None


@app.put("/budget")
async def put_budget(request: Request, uid: int = Depends(current_user)):
    d = await read_json(request)
    if "monthly" not in d:
        raise ApiError(400, "missing field: monthly")
    value = d["monthly"]
    if value is not None and (not is_int(value) or not (1 <= value <= MAX_BUDGET)):
        raise ApiError(400, "invalid monthly budget")
    await run_in_threadpool(_set_budget, uid, value)
    return {"monthly": value}


@app.get("/budget")
async def get_budget(uid: int = Depends(current_user)):
    value = await run_in_threadpool(_get_budget, uid)
    return {"monthly": value}


# ---------------------------------------------------------------- expenses

def _create_expense(uid, amount, category, date, comment):
    with transaction() as c:
        check_budget(c, uid, {date[:7]: amount})
        cur = c.execute(
            "INSERT INTO expenses (user_id, amount, category, date, comment) "
            "VALUES (?, ?, ?, ?, ?)",
            (uid, amount, category, date, comment),
        )
        row = c.execute(
            f"SELECT {EXP_COLS} FROM expenses WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return expense_from_row(row)


def _update_expense(uid, eid, amount, category, date, comment):
    with transaction() as c:
        exists = c.execute(
            "SELECT 1 FROM expenses WHERE id = ? AND user_id = ?", (eid, uid)
        ).fetchone()
        if exists is None:
            raise ApiError(404, "expense not found")
        check_budget(c, uid, {date[:7]: amount}, exclude_id=eid)
        c.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, comment = ? "
            "WHERE id = ? AND user_id = ?",
            (amount, category, date, comment, eid, uid),
        )
        row = c.execute(
            f"SELECT {EXP_COLS} FROM expenses WHERE id = ?", (eid,)
        ).fetchone()
    return expense_from_row(row)


def _get_expense(uid, eid):
    with DB_LOCK:
        row = conn.execute(
            f"SELECT {EXP_COLS} FROM expenses WHERE id = ? AND user_id = ?", (eid, uid)
        ).fetchone()
    if row is None:
        raise ApiError(404, "expense not found")
    return expense_from_row(row)


def _delete_expense(uid, eid):
    with DB_LOCK:
        cur = conn.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?", (eid, uid)
        )
        if cur.rowcount == 0:
            raise ApiError(404, "expense not found")


def _list_expenses(uid, f, sort, order, limit, offset):
    where, params = build_where(uid, f)
    col = SORT_COLUMNS[sort]
    direction = "ASC" if order == "asc" else "DESC"
    with DB_LOCK:
        total = conn.execute(
            f"SELECT COUNT(*) FROM expenses WHERE {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT {EXP_COLS} FROM expenses WHERE {where} "
            f"ORDER BY {col} {direction}, id {direction} LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
    return {"total": total, "items": [expense_from_row(r) for r in rows]}


def _export_rows(uid, f):
    where, params = build_where(uid, f)
    with DB_LOCK:
        return conn.execute(
            f"SELECT date, amount, category, comment FROM expenses WHERE {where} "
            "ORDER BY date ASC, id ASC",
            params,
        ).fetchall()


def _import_expenses(uid, items):
    with transaction() as c:
        adds = {}
        for amount, _category, date, _comment in items:
            adds[date[:7]] = adds.get(date[:7], 0) + amount
        check_budget(c, uid, adds)
        c.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, comment) "
            "VALUES (?, ?, ?, ?, ?)",
            [(uid, amount, category, date, comment)
             for amount, category, date, comment in items],
        )
    return len(items)


def _monthly_report(uid, year):
    with DB_LOCK:
        rows = conn.execute(
            "SELECT substr(date, 1, 7) AS m, COUNT(*), SUM(amount) FROM expenses "
            "WHERE user_id = ? AND substr(date, 1, 4) = ? "
            "GROUP BY m ORDER BY m",
            (uid, year),
        ).fetchall()
    return [{"month": m, "count": c, "total": t} for m, c, t in rows]


@app.post("/expenses", status_code=201)
async def create_expense(request: Request, uid: int = Depends(current_user)):
    d = await read_json(request)
    amount, category, date, comment = parse_expense_body(d)
    return await run_in_threadpool(_create_expense, uid, amount, category, date, comment)


# Must be defined before the /expenses/{expense_id} routes.
@app.get("/expenses/export")
async def export_expenses(request: Request, uid: int = Depends(current_user)):
    qp = request.query_params
    f = parse_filters(qp)
    name = "expenses"
    if "name" in qp:
        name = qp["name"]
        if not (1 <= len(name) <= 50):
            raise ApiError(400, "invalid name")
    rows = await run_in_threadpool(_export_rows, uid, f)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADER_4)
    for date, amount, category, comment in rows:
        writer.writerow([date, fmt_amount(amount), category, comment])
    body = buf.getvalue().encode("utf-8")
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": disposition(name)},
    )


@app.post("/expenses/import", status_code=201)
async def import_expenses(request: Request, uid: int = Depends(current_user)):
    raw = await read_body(request)
    items = parse_csv(raw)
    imported = await run_in_threadpool(_import_expenses, uid, items)
    return {"imported": imported}


@app.get("/expenses")
async def list_expenses(request: Request, uid: int = Depends(current_user)):
    qp = request.query_params
    f = parse_filters(qp)
    sort = qp.get("sort", "date")
    if sort not in SORT_COLUMNS:
        raise ApiError(400, "invalid sort")
    order = qp.get("order", "desc")
    if order not in ("asc", "desc"):
        raise ApiError(400, "invalid order")
    limit = int_param(qp, "limit", 1, 200, default=50)
    offset = int_param(qp, "offset", 0, None, default=0)
    return await run_in_threadpool(_list_expenses, uid, f, sort, order, limit, offset)


@app.get("/expenses/{expense_id}")
async def get_expense(expense_id: str, uid: int = Depends(current_user)):
    eid = parse_id(expense_id)
    return await run_in_threadpool(_get_expense, uid, eid)


@app.put("/expenses/{expense_id}")
async def put_expense(expense_id: str, request: Request, uid: int = Depends(current_user)):
    eid = parse_id(expense_id)
    d = await read_json(request)
    amount, category, date, comment = parse_expense_body(d)
    return await run_in_threadpool(_update_expense, uid, eid, amount, category, date, comment)


@app.delete("/expenses/{expense_id}", status_code=204)
async def delete_expense(expense_id: str, uid: int = Depends(current_user)):
    eid = parse_id(expense_id)
    await run_in_threadpool(_delete_expense, uid, eid)
    return Response(status_code=204)


@app.get("/reports/monthly")
async def monthly_report(request: Request, uid: int = Depends(current_user)):
    qp = request.query_params
    if "year" not in qp:
        raise ApiError(400, "missing parameter: year")
    year = qp["year"]
    if not YEAR_RE.fullmatch(year) or not (2000 <= int(year) <= 2099):
        raise ApiError(400, "invalid year")
    return await run_in_threadpool(_monthly_report, uid, year)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```