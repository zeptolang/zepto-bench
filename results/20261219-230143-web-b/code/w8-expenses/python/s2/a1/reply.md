```python
"""Expense reports service.

Run with: python3 main.py PORT DATADIR
"""
import asyncio
import csv
import datetime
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
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1024 * 1024
PBKDF2_ITERATIONS = 100_000
MAX_CENTS = 100_000_000
MAX_BUDGET = 1_000_000_000
MAX_IMPORT_ROWS = 1000

DB_LOCK = threading.RLock()
DB = None  # sqlite3 connection, shared, always used under DB_LOCK

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    pw_salt TEXT NOT NULL,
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

USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{3,30}")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INT_RE = re.compile(r"-?[0-9]+")
YEAR_RE = re.compile(r"[0-9]{4}")
ID_RE = re.compile(r"[0-9]{1,18}")
EUROS_RE = re.compile(r"([0-9]+)(?:\.([0-9]{1,2}))?")
SORT_COLUMNS = {"date": "date", "amount": "amount", "category": "category"}


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


def bad(message, **extra):
    return ApiError(400, message, **extra)


def unauthorized():
    return ApiError(401, "authentication required")


# ---------------------------------------------------------------- database

def init_db(datadir):
    global DB
    os.makedirs(datadir, exist_ok=True)
    path = os.path.join(datadir, "expenses.db")
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    DB = conn


@contextmanager
def tx():
    with DB_LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            if DB.in_transaction:
                DB.execute("ROLLBACK")
            raise
        else:
            DB.execute("COMMIT")


def auth_user(conn, header):
    if not header:
        raise unauthorized()
    parts = header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise unauthorized()
    row = conn.execute("SELECT user_id FROM tokens WHERE token = ?", (parts[1].strip(),)).fetchone()
    if row is None:
        raise unauthorized()
    return row["user_id"]


# ---------------------------------------------------------------- helpers

async def read_body(request: Request) -> bytes:
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > MAX_BODY:
                raise ApiError(413, "request body too large")
        except ValueError:
            pass
    chunks = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY:
            raise ApiError(413, "request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def parse_object(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise bad("invalid JSON")
    if not isinstance(data, dict):
        raise bad("body must be a JSON object")
    try:
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise bad("invalid text in body")
    return data


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8", "surrogatepass"),
                                 salt, PBKDF2_ITERATIONS)
    return salt.hex(), digest.hex()


def parse_date(value):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return None
    try:
        d = datetime.date.fromisoformat(value)
    except ValueError:
        return None
    if not (2000 <= d.year <= 2099):
        return None
    return value


def parse_id(s):
    if ID_RE.fullmatch(s):
        return int(s)
    return None


def parse_int_param(qp, name, default, lo, hi):
    v = qp.get(name)
    if v is None:
        return default
    if not INT_RE.fullmatch(v):
        raise bad(f"invalid {name}")
    n = int(v)
    if not (lo <= n <= hi):
        raise bad(f"{name} out of range")
    return n


def build_where(qp, uid):
    clauses = ["user_id = ?"]
    params = [uid]
    if "category" in qp:
        cat = qp["category"]
        if not (1 <= len(cat) <= 50):
            raise bad("invalid category")
        clauses.append("category = ?")
        params.append(cat)
    if "from" in qp:
        d = parse_date(qp["from"])
        if d is None:
            raise bad("invalid from date")
        clauses.append("date >= ?")
        params.append(d)
    if "to" in qp:
        d = parse_date(qp["to"])
        if d is None:
            raise bad("invalid to date")
        clauses.append("date <= ?")
        params.append(d)
    mn = parse_int_param(qp, "min", None, 0, MAX_CENTS)
    if mn is not None:
        clauses.append("amount >= ?")
        params.append(mn)
    mx = parse_int_param(qp, "max", None, 0, MAX_CENTS)
    if mx is not None:
        clauses.append("amount <= ?")
        params.append(mx)
    return " AND ".join(clauses), params


def validate_expense(body):
    amount = body.get("amount")
    if type(amount) is not int or not (1 <= amount <= MAX_CENTS):
        raise bad("amount must be an integer from 1 to 100000000")
    category = body.get("category")
    if not isinstance(category, str) or not (1 <= len(category) <= 50):
        raise bad("category must be 1 to 50 characters")
    date = body.get("date")
    if parse_date(date) is None:
        raise bad("date must be an existing day from 2000 to 2099 in the form YYYY-MM-DD")
    comment = body.get("comment")
    if comment is None:
        comment = ""
    if not isinstance(comment, str) or len(comment) > 500:
        raise bad("comment must be up to 500 characters")
    return amount, category, date, comment


def row_to_expense(r):
    return {
        "id": r["id"],
        "amount": r["amount"],
        "category": r["category"],
        "date": r["date"],
        "comment": r["comment"],
    }


def check_budget(c, uid, months):
    budget = c.execute("SELECT monthly_budget FROM users WHERE id = ?", (uid,)).fetchone()["monthly_budget"]
    if budget is None:
        return
    for month in set(months):
        total = c.execute(
            "SELECT COALESCE(SUM(amount), 0) AS t FROM expenses WHERE user_id = ? AND substr(date, 1, 7) = ?",
            (uid, month),
        ).fetchone()["t"]
        if total > budget:
            raise ApiError(409, "monthly budget would be exceeded")


def format_cents(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def parse_euros(s):
    m = EUROS_RE.fullmatch(s.strip())
    if not m:
        return None
    cents = int(m.group(1)) * 100 + int((m.group(2) or "0").ljust(2, "0"))
    if not (1 <= cents <= MAX_CENTS):
        return None
    return cents


def content_disposition(name):
    if name is None:
        return 'attachment; filename="expenses.csv"'
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return (f'attachment; filename="{ascii_name}.csv"; '
            f"filename*=UTF-8''{quote(name, safe='')}.csv")


# ---------------------------------------------------------------- users

def do_register(raw):
    body = parse_object(raw)
    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise bad("username must be 3 to 30 letters, digits, '_' or '-'")
    if not isinstance(password, str) or not (8 <= len(password) <= 100):
        raise bad("password must be 8 to 100 characters")
    salt, pw_hash = hash_password(password)
    with tx() as c:
        try:
            cur = c.execute(
                "INSERT INTO users (username, pw_salt, pw_hash) VALUES (?, ?, ?)",
                (username, salt, pw_hash),
            )
        except sqlite3.IntegrityError:
            raise ApiError(409, "username is taken")
        return {"id": cur.lastrowid, "username": username}


def do_login(raw):
    body = parse_object(raw)
    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        raise bad("username and password are required")
    with DB_LOCK:
        row = DB.execute("SELECT id, pw_salt, pw_hash FROM users WHERE username = ?", (username,)).fetchone()
    if row is None:
        raise ApiError(401, "wrong username or password")
    _, digest = hash_password(password, bytes.fromhex(row["pw_salt"]))
    if not hmac.compare_digest(digest, row["pw_hash"]):
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as c:
        c.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, row["id"]))
    return {"token": token}


# ---------------------------------------------------------------- expenses

def do_create(auth, raw):
    with tx() as c:
        uid = auth_user(c, auth)
        body = parse_object(raw)
        amount, category, date, comment = validate_expense(body)
        cur = c.execute(
            "INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
            (uid, amount, category, date, comment),
        )
        check_budget(c, uid, [date[:7]])
        r = c.execute("SELECT * FROM expenses WHERE id = ?", (cur.lastrowid,)).fetchone()
        return row_to_expense(r)


def do_get(auth, eid_str):
    with DB_LOCK:
        uid = auth_user(DB, auth)
        eid = parse_id(eid_str)
        r = None
        if eid is not None:
            r = DB.execute("SELECT * FROM expenses WHERE id = ? AND user_id = ?", (eid, uid)).fetchone()
    if r is None:
        raise ApiError(404, "expense not found")
    return row_to_expense(r)


def do_update(auth, eid_str, raw):
    with tx() as c:
        uid = auth_user(c, auth)
        eid = parse_id(eid_str)
        exists = None
        if eid is not None:
            exists = c.execute("SELECT id FROM expenses WHERE id = ? AND user_id = ?", (eid, uid)).fetchone()
        if exists is None:
            raise ApiError(404, "expense not found")
        body = parse_object(raw)
        amount, category, date, comment = validate_expense(body)
        c.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, comment = ? WHERE id = ? AND user_id = ?",
            (amount, category, date, comment, eid, uid),
        )
        check_budget(c, uid, [date[:7]])
        r = c.execute("SELECT * FROM expenses WHERE id = ?", (eid,)).fetchone()
        return row_to_expense(r)


def do_delete(auth, eid_str):
    with tx() as c:
        uid = auth_user(c, auth)
        eid = parse_id(eid_str)
        if eid is None:
            raise ApiError(404, "expense not found")
        cur = c.execute("DELETE FROM expenses WHERE id = ? AND user_id = ?", (eid, uid))
        if cur.rowcount == 0:
            raise ApiError(404, "expense not found")


def do_list(auth, qp):
    with DB_LOCK:
        uid = auth_user(DB, auth)
        sort = qp.get("sort", "date")
        if sort not in SORT_COLUMNS:
            raise bad("invalid sort")
        order = qp.get("order", "desc")
        if order not in ("asc", "desc"):
            raise bad("invalid order")
        limit = parse_int_param(qp, "limit", 50, 1, 200)
        offset = parse_int_param(qp, "offset", 0, 0, 10 ** 15)
        where, params = build_where(qp, uid)
        direction = "ASC" if order == "asc" else "DESC"
        total = DB.execute(f"SELECT COUNT(*) FROM expenses WHERE {where}", params).fetchone()[0]
        rows = DB.execute(
            f"SELECT * FROM expenses WHERE {where} "
            f"ORDER BY {SORT_COLUMNS[sort]} {direction}, id {direction} LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
    return {"total": total, "items": [row_to_expense(r) for r in rows]}


def do_monthly(auth, qp):
    with DB_LOCK:
        uid = auth_user(DB, auth)
        y = qp.get("year")
        if y is None or not YEAR_RE.fullmatch(y) or not (2000 <= int(y) <= 2099):
            raise bad("year is required and must be from 2000 to 2099")
        rows = DB.execute(
            "SELECT substr(date, 1, 7) AS month, COUNT(*) AS count, SUM(amount) AS total "
            "FROM expenses WHERE user_id = ? AND substr(date, 1, 4) = ? "
            "GROUP BY month ORDER BY month",
            (uid, y),
        ).fetchall()
    return [{"month": r["month"], "count": r["count"], "total": r["total"]} for r in rows]


# ---------------------------------------------------------------- budget

def do_put_budget(auth, raw):
    with tx() as c:
        uid = auth_user(c, auth)
        body = parse_object(raw)
        if "monthly" not in body:
            raise bad("monthly is required")
        v = body["monthly"]
        if v is not None and (type(v) is not int or not (1 <= v <= MAX_BUDGET)):
            raise bad("monthly must be an integer from 1 to 1000000000 or null")
        c.execute("UPDATE users SET monthly_budget = ? WHERE id = ?", (v, uid))
        return {"monthly": v}


def do_get_budget(auth):
    with DB_LOCK:
        uid = auth_user(DB, auth)
        row = DB.execute("SELECT monthly_budget FROM users WHERE id = ?", (uid,)).fetchone()
    return {"monthly": row["monthly_budget"]}


# ---------------------------------------------------------------- import / export

def do_import(auth, raw):
    with tx() as c:
        uid = auth_user(c, auth)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise bad("file is not valid UTF-8", line=1)
        reader = csv.reader(io.StringIO(text, newline=""))
        prev = 0
        try:
            header = next(reader, None)
        except csv.Error as e:
            raise bad(f"invalid CSV: {e}", line=1)
        prev = reader.line_num
        if header is None:
            raise bad("missing header line", line=1)
        if [h.strip().lower() for h in header] != ["date", "amount", "category", "comment"]:
            raise bad("header must be date,amount,category,comment", line=1)

        parsed = []
        while True:
            try:
                row = next(reader)
            except StopIteration:
                break
            except csv.Error as e:
                raise bad(f"invalid CSV: {e}", line=prev + 1)
            lineno = prev + 1
            prev = reader.line_num
            if not row:
                continue
            if len(row) != 4:
                raise bad("expected 4 fields", line=lineno)
            if len(parsed) >= MAX_IMPORT_ROWS:
                raise bad("more than 1000 expenses in one file", line=lineno)
            date = parse_date(row[0].strip())
            if date is None:
                raise bad("invalid date", line=lineno)
            cents = parse_euros(row[1])
            if cents is None:
                raise bad("invalid amount", line=lineno)
            category = row[2]
            if not (1 <= len(category) <= 50):
                raise bad("category must be 1 to 50 characters", line=lineno)
            comment = row[3]
            if len(comment) > 500:
                raise bad("comment must be up to 500 characters", line=lineno)
            parsed.append((uid, cents, category, date, comment))

        if parsed:
            c.executemany(
                "INSERT INTO expenses (user_id, amount, category, date, comment) VALUES (?, ?, ?, ?, ?)",
                parsed,
            )
            check_budget(c, uid, [p[3][:7] for p in parsed])
        return {"imported": len(parsed)}


def do_export(auth, qp):
    with DB_LOCK:
        uid = auth_user(DB, auth)
        name = None
        if "name" in qp:
            name = qp["name"]
            if not (1 <= len(name) <= 50):
                raise bad("name must be 1 to 50 characters")
        where, params = build_where(qp, uid)
        rows = DB.execute(
            f"SELECT date, amount, category, comment FROM expenses WHERE {where} "
            f"ORDER BY date ASC, id ASC",
            params,
        ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["date", "amount", "category", "comment"])
    for r in rows:
        writer.writerow([r["date"], format_cents(r["amount"]), r["category"], r["comment"]])
    return buf.getvalue().encode("utf-8"), content_disposition(name)


# ---------------------------------------------------------------- app

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc: ApiError):
    return JSONResponse({"error": exc.message, **exc.extra}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def _validation_handler(request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=400)


@app.exception_handler(Exception)
async def _generic_handler(request, exc: Exception):
    return JSONResponse({"error": "internal server error"}, status_code=500)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/register")
async def register(request: Request):
    raw = await read_body(request)
    result = await asyncio.to_thread(do_register, raw)
    return JSONResponse(result, status_code=201)


@app.post("/login")
async def login(request: Request):
    raw = await read_body(request)
    result = await asyncio.to_thread(do_login, raw)
    return JSONResponse(result, status_code=200)


@app.post("/expenses")
async def create_expense(request: Request):
    raw = await read_body(request)
    result = await asyncio.to_thread(do_create, request.headers.get("authorization"), raw)
    return JSONResponse(result, status_code=201)


# Declared before "/expenses/{expense_id}" so that "export" is not taken as an id.
@app.get("/expenses/export")
async def export_expenses(request: Request):
    qp = dict(request.query_params)
    data, disposition = await asyncio.to_thread(do_export, request.headers.get("authorization"), qp)
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )


@app.post("/expenses/import")
async def import_expenses(request: Request):
    raw = await read_body(request)
    result = await asyncio.to_thread(do_import, request.headers.get("authorization"), raw)
    return JSONResponse(result, status_code=201)


@app.get("/expenses")
async def list_expenses(request: Request):
    qp = dict(request.query_params)
    result = await asyncio.to_thread(do_list, request.headers.get("authorization"), qp)
    return JSONResponse(result, status_code=200)


@app.get("/expenses/{expense_id}")
async def get_expense(expense_id: str, request: Request):
    result = await asyncio.to_thread(do_get, request.headers.get("authorization"), expense_id)
    return JSONResponse(result, status_code=200)


@app.put("/expenses/{expense_id}")
async def update_expense(expense_id: str, request: Request):
    raw = await read_body(request)
    result = await asyncio.to_thread(do_update, request.headers.get("authorization"), expense_id, raw)
    return JSONResponse(result, status_code=200)


@app.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str, request: Request):
    await asyncio.to_thread(do_delete, request.headers.get("authorization"), expense_id)
    return Response(status_code=204)


@app.get("/reports/monthly")
async def monthly_report(request: Request):
    qp = dict(request.query_params)
    result = await asyncio.to_thread(do_monthly, request.headers.get("authorization"), qp)
    return JSONResponse(result, status_code=200)


@app.put("/budget")
async def put_budget(request: Request):
    raw = await read_body(request)
    result = await asyncio.to_thread(do_put_budget, request.headers.get("authorization"), raw)
    return JSONResponse(result, status_code=200)


@app.get("/budget")
async def get_budget(request: Request):
    result = await asyncio.to_thread(do_get_budget, request.headers.get("authorization"))
    return JSONResponse(result, status_code=200)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
```