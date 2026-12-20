```python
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
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

MAX_BODY = 1024 * 1024
MAX_IMPORT_ROWS = 1000
AMOUNT_MIN, AMOUNT_MAX = 1, 100_000_000
BUDGET_MIN, BUDGET_MAX = 1, 1_000_000_000
PBKDF2_ROUNDS = 100_000

USERNAME_RE = re.compile(r"[A-Za-z0-9_\-]{3,30}")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INT_RE = re.compile(r"-?[0-9]+")
ID_RE = re.compile(r"[0-9]{1,18}")
CSV_AMOUNT_RE = re.compile(r"([0-9]{1,12})(?:\.([0-9]{1,2}))?")
SORT_COLS = {"date": "date", "amount": "amount", "category": "category"}

DB = None


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


def bad(msg, **extra):
    return ApiError(400, msg, **extra)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt BLOB NOT NULL,
    pw_hash BLOB NOT NULL,
    budget INTEGER
);
CREATE TABLE IF NOT EXISTS sessions(
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS expenses(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    category TEXT NOT NULL,
    date TEXT NOT NULL,
    comment TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_exp_user_date ON expenses(user_id, date);
CREATE INDEX IF NOT EXISTS idx_exp_user_amount ON expenses(user_id, amount);
"""


def init_db(datadir):
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(
        os.path.join(datadir, "expenses.db"),
        check_same_thread=False,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


# ---------- validation helpers ----------

def check_int(v, name, lo, hi):
    if isinstance(v, bool) or not isinstance(v, int):
        raise bad(f"{name} must be an integer")
    if v < lo or v > hi:
        raise bad(f"{name} is out of range")
    return v


def check_text(v, name, lo, hi):
    if not isinstance(v, str):
        raise bad(f"{name} must be a string")
    if len(v) < lo or len(v) > hi:
        raise bad(f"{name} must be {lo}-{hi} characters")
    return v


def check_date(v, name="date"):
    if not isinstance(v, str) or not DATE_RE.fullmatch(v):
        raise bad(f"{name} must be a date like 2026-03-31")
    try:
        d = datetime.date(int(v[0:4]), int(v[5:7]), int(v[8:10]))
    except ValueError:
        raise bad(f"{name} is not an existing day")
    if not 2000 <= d.year <= 2099:
        raise bad(f"{name} must be between 2000 and 2099")
    return v


def require(data, *keys):
    for k in keys:
        if k not in data:
            raise bad(f"missing field: {k}")


def parse_expense(data):
    require(data, "amount", "category", "date")
    amount = check_int(data["amount"], "amount", AMOUNT_MIN, AMOUNT_MAX)
    category = check_text(data["category"], "category", 1, 50)
    date = check_date(data["date"])
    comment = data.get("comment")
    if comment is None:
        comment = ""
    check_text(comment, "comment", 0, 500)
    return amount, category, date, comment


def q_int(qp, key, default, lo, hi):
    v = qp.get(key)
    if v is None:
        return default
    if len(v) > 18 or not INT_RE.fullmatch(v):
        raise bad(f"{key} must be an integer")
    n = int(v)
    if n < lo or n > hi:
        raise bad(f"{key} is out of range")
    return n


def parse_filters(qp):
    clauses = []
    params = []
    cat = qp.get("category")
    if cat is not None:
        check_text(cat, "category", 1, 50)
        clauses.append("category=?")
        params.append(cat)
    d_from = qp.get("from")
    if d_from is not None:
        check_date(d_from, "from")
        clauses.append("date>=?")
        params.append(d_from)
    d_to = qp.get("to")
    if d_to is not None:
        check_date(d_to, "to")
        clauses.append("date<=?")
        params.append(d_to)
    mn = q_int(qp, "min", None, 0, AMOUNT_MAX)
    if mn is not None:
        clauses.append("amount>=?")
        params.append(mn)
    mx = q_int(qp, "max", None, 0, AMOUNT_MAX)
    if mx is not None:
        clauses.append("amount<=?")
        params.append(mx)
    return clauses, params


def parse_csv_amount(s):
    m = CSV_AMOUNT_RE.fullmatch(s)
    if not m:
        raise bad("amount must look like 12.50 or 12")
    euros = int(m.group(1))
    frac = int((m.group(2) or "").ljust(2, "0"))
    cents = euros * 100 + frac
    if cents < AMOUNT_MIN or cents > AMOUNT_MAX:
        raise bad("amount is out of range")
    return cents


def parse_csv_row(row):
    if len(row) != 4:
        raise bad("expected 4 fields: date,amount,category,comment")
    date = check_date(row[0].strip())
    amount = parse_csv_amount(row[1].strip())
    category = check_text(row[2], "category", 1, 50)
    comment = check_text(row[3], "comment", 0, 500)
    return amount, category, date, comment


def fmt_amount(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def expense_json(r):
    return {
        "id": r["id"],
        "amount": r["amount"],
        "category": r["category"],
        "date": r["date"],
        "comment": r["comment"],
    }


# ---------- request helpers ----------

async def read_body(request):
    cl = request.headers.get("content-length")
    if cl is not None and cl.strip().isdigit() and int(cl) > MAX_BODY:
        raise ApiError(413, "request body too large")
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise ApiError(413, "request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def read_json(request):
    raw = await read_body(request)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise bad("invalid JSON")
    if not isinstance(data, dict):
        raise bad("JSON body must be an object")
    return data


def auth_user(request):
    h = request.headers.get("authorization", "")
    parts = h.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "missing or invalid token")
    row = DB.execute(
        "SELECT user_id FROM sessions WHERE token=?", (parts[1].strip(),)
    ).fetchone()
    if row is None:
        raise ApiError(401, "missing or invalid token")
    return row["user_id"]


def make_hash(password):
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return salt, h


def verify_hash(password, salt, expected):
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes(salt), PBKDF2_ROUNDS)
    return hmac.compare_digest(h, bytes(expected))


# ---------- budget helpers ----------

def budget_of(uid):
    row = DB.execute("SELECT budget FROM users WHERE id=?", (uid,)).fetchone()
    return row["budget"] if row else None


def month_total(uid, month, exclude_id=None):
    sql = "SELECT COALESCE(SUM(amount),0) AS s FROM expenses WHERE user_id=? AND substr(date,1,7)=?"
    params = [uid, month]
    if exclude_id is not None:
        sql += " AND id<>?"
        params.append(exclude_id)
    return DB.execute(sql, params).fetchone()["s"]


def ensure_budget(uid, month, add, exclude_id=None):
    budget = budget_of(uid)
    if budget is None:
        return
    if month_total(uid, month, exclude_id) + add > budget:
        raise ApiError(409, "monthly budget would be exceeded")


def find_expense(uid, raw_id):
    if not ID_RE.fullmatch(raw_id):
        raise ApiError(404, "expense not found")
    row = DB.execute(
        "SELECT id, amount, category, date, comment FROM expenses WHERE id=? AND user_id=?",
        (int(raw_id), uid),
    ).fetchone()
    if row is None:
        raise ApiError(404, "expense not found")
    return row


# ---------- app ----------

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.message, **exc.extra}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return JSONResponse(
        {"error": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers
    )


@app.exception_handler(RequestValidationError)
async def _validation_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


@app.get("/health")
async def health():
    return {"status": "ok"}


# ----- users -----

@app.post("/register", status_code=201)
async def register(request: Request):
    data = await read_json(request)
    require(data, "username", "password")
    username = data["username"]
    password = data["password"]
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise bad("username must be 3-30 letters, digits, _ or -")
    check_text(password, "password", 8, 100)
    salt, h = await asyncio.to_thread(make_hash, password)
    try:
        cur = DB.execute(
            "INSERT INTO users(username, salt, pw_hash) VALUES(?,?,?)",
            (username, salt, h),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "username already taken")
    return JSONResponse({"id": cur.lastrowid, "username": username}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_json(request)
    require(data, "username", "password")
    username = data["username"]
    password = data["password"]
    if not isinstance(username, str) or not isinstance(password, str):
        raise bad("username and password must be strings")
    row = DB.execute(
        "SELECT id, salt, pw_hash FROM users WHERE username=?", (username,)
    ).fetchone()
    if row is None:
        raise ApiError(401, "wrong username or password")
    ok = await asyncio.to_thread(verify_hash, password, row["salt"], row["pw_hash"])
    if not ok:
        raise ApiError(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    DB.execute("INSERT INTO sessions(token, user_id) VALUES(?,?)", (token, row["id"]))
    return {"token": token}


# ----- budget -----

@app.put("/budget")
async def put_budget(request: Request):
    uid = auth_user(request)
    data = await read_json(request)
    require(data, "monthly")
    value = data["monthly"]
    if value is not None:
        check_int(value, "monthly", BUDGET_MIN, BUDGET_MAX)
    DB.execute("UPDATE users SET budget=? WHERE id=?", (value, uid))
    return {"monthly": value}


@app.get("/budget")
async def get_budget(request: Request):
    uid = auth_user(request)
    return {"monthly": budget_of(uid)}


# ----- reports -----

@app.get("/reports/monthly")
async def monthly_report(request: Request):
    uid = auth_user(request)
    qp = request.query_params
    if "year" not in qp:
        raise bad("year is required")
    year = q_int(qp, "year", None, 2000, 2099)
    rows = DB.execute(
        "SELECT substr(date,1,7) AS month, COUNT(*) AS count, SUM(amount) AS total "
        "FROM expenses WHERE user_id=? AND date BETWEEN ? AND ? "
        "GROUP BY month ORDER BY month",
        (uid, f"{year:04d}-01-01", f"{year:04d}-12-31"),
    ).fetchall()
    return [
        {"month": r["month"], "count": r["count"], "total": r["total"]} for r in rows
    ]


# ----- export / import (declared before /expenses/{id}) -----

@app.post("/expenses/import", status_code=201)
async def import_expenses(request: Request):
    uid = auth_user(request)
    raw = await read_body(request)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise bad("file must be UTF-8 text", line=1)
    if text.startswith("\ufeff"):
        text = text[1:]
    reader = csv.reader(io.StringIO(text, newline=""))
    it = iter(reader)
    try:
        header = next(it)
    except StopIteration:
        raise bad("missing header line", line=1)
    except csv.Error as e:
        raise bad(f"invalid CSV: {e}", line=1)
    if [c.strip().lower() for c in header] != ["date", "amount", "category", "comment"]:
        raise bad("first line must be: date,amount,category,comment", line=1)

    parsed = []
    while True:
        start = reader.line_num + 1
        try:
            row = next(it)
        except StopIteration:
            break
        except csv.Error as e:
            raise bad(f"invalid CSV: {e}", line=start)
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        if len(parsed) >= MAX_IMPORT_ROWS:
            raise bad("at most 1000 expenses per file", line=start)
        try:
            parsed.append(parse_csv_row(row))
        except ApiError as e:
            raise bad(e.message, line=start)

    add = {}
    for amount, _cat, date, _com in parsed:
        add[date[:7]] = add.get(date[:7], 0) + amount
    budget = budget_of(uid)
    if budget is not None:
        for month, amt in add.items():
            if month_total(uid, month) + amt > budget:
                raise ApiError(409, "monthly budget would be exceeded")

    DB.execute("BEGIN IMMEDIATE")
    try:
        DB.executemany(
            "INSERT INTO expenses(user_id, amount, category, date, comment) VALUES(?,?,?,?,?)",
            [(uid, a, c, d, m) for a, c, d, m in parsed],
        )
        DB.execute("COMMIT")
    except Exception:
        DB.execute("ROLLBACK")
        raise
    return JSONResponse({"imported": len(parsed)}, status_code=201)


@app.get("/expenses/export")
async def export_expenses(request: Request):
    uid = auth_user(request)
    qp = request.query_params
    name = qp.get("name", "expenses")
    check_text(name, "name", 1, 50)
    clauses, params = parse_filters(qp)
    where = " AND ".join(["user_id=?"] + clauses)
    rows = DB.execute(
        f"SELECT date, amount, category, comment FROM expenses WHERE {where} "
        "ORDER BY date ASC, id ASC",
        [uid] + params,
    ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["date", "amount", "category", "comment"])
    for r in rows:
        writer.writerow([r["date"], fmt_amount(r["amount"]), r["category"], r["comment"]])
    data = buf.getvalue().encode("utf-8")

    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    disposition = f'attachment; filename="{safe}.csv"'
    if safe != name:
        disposition += "; filename*=UTF-8''" + quote(name + ".csv", safe="")
    return Response(
        content=data,
        media_type="text/csv",
        headers={"Content-Disposition": disposition},
    )


# ----- expenses -----

@app.post("/expenses", status_code=201)
async def create_expense(request: Request):
    uid = auth_user(request)
    data = await read_json(request)
    amount, category, date, comment = parse_expense(data)
    ensure_budget(uid, date[:7], amount)
    cur = DB.execute(
        "INSERT INTO expenses(user_id, amount, category, date, comment) VALUES(?,?,?,?,?)",
        (uid, amount, category, date, comment),
    )
    return JSONResponse(
        {
            "id": cur.lastrowid,
            "amount": amount,
            "category": category,
            "date": date,
            "comment": comment,
        },
        status_code=201,
    )


@app.get("/expenses")
async def list_expenses(request: Request):
    uid = auth_user(request)
    qp = request.query_params
    clauses, params = parse_filters(qp)
    sort = qp.get("sort", "date")
    if sort not in SORT_COLS:
        raise bad("sort must be date, amount or category")
    order = qp.get("order", "desc")
    if order not in ("asc", "desc"):
        raise bad("order must be asc or desc")
    limit = q_int(qp, "limit", 50, 1, 200)
    offset = q_int(qp, "offset", 0, 0, 10 ** 18)
    where = " AND ".join(["user_id=?"] + clauses)
    direction = order.upper()
    total = DB.execute(
        f"SELECT COUNT(*) AS n FROM expenses WHERE {where}", [uid] + params
    ).fetchone()["n"]
    rows = DB.execute(
        f"SELECT id, amount, category, date, comment FROM expenses WHERE {where} "
        f"ORDER BY {SORT_COLS[sort]} {direction}, id {direction} LIMIT ? OFFSET ?",
        [uid] + params + [limit, offset],
    ).fetchall()
    return {"total": total, "items": [expense_json(r) for r in rows]}


@app.get("/expenses/{expense_id}")
async def get_expense(expense_id: str, request: Request):
    uid = auth_user(request)
    row = find_expense(uid, expense_id)
    return expense_json(row)


@app.put("/expenses/{expense_id}")
async def put_expense(expense_id: str, request: Request):
    uid = auth_user(request)
    find_expense(uid, expense_id)
    eid = int(expense_id)
    data = await read_json(request)
    amount, category, date, comment = parse_expense(data)
    ensure_budget(uid, date[:7], amount, exclude_id=eid)
    DB.execute(
        "UPDATE expenses SET amount=?, category=?, date=?, comment=? WHERE id=? AND user_id=?",
        (amount, category, date, comment, eid, uid),
    )
    return {
        "id": eid,
        "amount": amount,
        "category": category,
        "date": date,
        "comment": comment,
    }


@app.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str, request: Request):
    uid = auth_user(request)
    row = find_expense(uid, expense_id)
    DB.execute("DELETE FROM expenses WHERE id=? AND user_id=?", (row["id"], uid))
    return Response(status_code=204)


if __name__ == "__main__":
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    DB = init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
```