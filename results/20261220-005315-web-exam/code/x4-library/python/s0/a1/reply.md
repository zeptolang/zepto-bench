```python
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from contextlib import contextmanager
from datetime import date, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

LOCK = threading.RLock()
CONN = None

INT64_MAX = 2**63 - 1
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ISBN_RE = re.compile(r"[0-9](?:-?[0-9]){12}")
ID_RE = re.compile(r"[0-9]{1,18}")
LOAN_DAYS = 21
MAX_LOANS = 5
MAX_OWED = 500
MAX_RENEWALS = 2
FINE_PER_DAY = 20
FINE_MAX = 1000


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


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------------------------------------------------------------- database

SCHEMA = """
CREATE TABLE IF NOT EXISTS readers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    email_key TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    pwhash TEXT NOT NULL,
    owed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    reader_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    isbn TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    copies INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    reader_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    due TEXT NOT NULL,
    returned TEXT,
    fine INTEGER NOT NULL DEFAULT 0,
    renewals INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_loans_book ON loans (book_id, returned);
CREATE INDEX IF NOT EXISTS idx_loans_reader ON loans (reader_id, returned);
CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    reader_id INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_res_book ON reservations (book_id, status);
CREATE INDEX IF NOT EXISTS idx_res_reader ON reservations (reader_id);
"""


def init_db(datadir):
    os.makedirs(datadir, exist_ok=True)
    path = os.path.join(datadir, "library.db")
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction():
    with LOCK:
        CONN.execute("BEGIN IMMEDIATE")
        try:
            yield CONN
        except BaseException:
            CONN.execute("ROLLBACK")
            raise
        CONN.execute("COMMIT")


def one(sql, *params):
    for p in params:
        if isinstance(p, int) and not isinstance(p, bool):
            if not (-INT64_MAX - 1 <= p <= INT64_MAX):
                return None
    with LOCK:
        return CONN.execute(sql, params).fetchone()


def qall(sql, *params):
    with LOCK:
        return CONN.execute(sql, params).fetchall()


def exec_(sql, *params):
    return CONN.execute(sql, params)


def parse_id(s):
    if not ID_RE.fullmatch(s):
        return None
    v = int(s)
    return v if v <= INT64_MAX else None


# ---------------------------------------------------------------- helpers

def require_staff(request):
    expected = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("x-admin-key", "")
    if not expected or not hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        raise ApiError(403, "staff key required")


def auth_reader(request):
    header = request.headers.get("authorization", "")
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "login required")
    token = parts[1].strip()
    row = one(
        "SELECT r.id, r.name, r.email, r.owed FROM tokens t "
        "JOIN readers r ON r.id = t.reader_id WHERE t.token = ?",
        token,
    )
    if row is None:
        raise ApiError(401, "login required")
    return row


async def read_json(request):
    raw = await request.body()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "JSON object expected")
    return data


def req_str(data, key, lo, hi):
    v = data.get(key)
    if not isinstance(v, str) or not (lo <= len(v) <= hi):
        raise ApiError(400, f"{key} is missing or invalid")
    return v


def req_email(data):
    v = req_str(data, "email", 1, 100)
    if "@" not in v:
        raise ApiError(400, "email is invalid")
    return v


def req_int(data, key, lo=None, hi=None):
    v = data.get(key)
    if type(v) is not int:
        raise ApiError(400, f"{key} must be an integer")
    if lo is not None and v < lo:
        raise ApiError(400, f"{key} is out of range")
    if hi is not None and v > hi:
        raise ApiError(400, f"{key} is out of range")
    return v


def req_date(data, key):
    v = data.get(key)
    if not isinstance(v, str) or not DATE_RE.fullmatch(v):
        raise ApiError(400, f"{key} must be a date like 2031-05-20")
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise ApiError(400, f"{key} must be a valid date")


def hash_password(pw, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 100_000)
    return salt.hex(), digest.hex()


def verify_password(pw, salt_hex, pwhash):
    _, h = hash_password(pw, salt_hex)
    return hmac.compare_digest(h, pwhash)


BOOK_SQL = """
SELECT b.id, b.isbn, b.title, b.author, b.copies,
       b.copies
       - (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL)
       - (SELECT COUNT(*) FROM reservations r WHERE r.book_id = b.id AND r.status = 'ready')
       AS available
FROM books b
"""


def book_view(row):
    return {
        "id": row["id"],
        "isbn": row["isbn"],
        "title": row["title"],
        "author": row["author"],
        "copies": row["copies"],
        "available": row["available"],
    }


def book_available(book_id):
    row = one(BOOK_SQL + " WHERE b.id = ?", book_id)
    return row["available"] if row else 0


def assign_copies(book_id):
    """Set aside free copies for the longest waiting readers."""
    free = book_available(book_id)
    while free > 0:
        nxt = one(
            "SELECT id FROM reservations WHERE book_id = ? AND status = 'waiting' "
            "ORDER BY id LIMIT 1",
            book_id,
        )
        if nxt is None:
            break
        exec_("UPDATE reservations SET status = 'ready' WHERE id = ?", nxt["id"])
        free -= 1


def loan_view(row):
    return {
        "id": row["id"],
        "book_id": row["book_id"],
        "reader_id": row["reader_id"],
        "date": row["date"],
        "due": row["due"],
        "returned": row["returned"],
        "fine": row["fine"],
    }


def reservation_view(row):
    return {"id": row["id"], "book_id": row["book_id"], "status": row["status"]}


# ---------------------------------------------------------------- health

@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"}, status_code=200)


# ---------------------------------------------------------------- readers and login

@app.post("/readers")
async def create_reader(request: Request):
    require_staff(request)
    data = await read_json(request)
    name = req_str(data, "name", 1, 80)
    email = req_email(data)
    password = req_str(data, "password", 8, 100)
    salt, pwhash = hash_password(password)
    with transaction():
        if one("SELECT id FROM readers WHERE email_key = ?", email.lower()) is not None:
            raise ApiError(409, "e-mail already registered")
        cur = exec_(
            "INSERT INTO readers (name, email, email_key, salt, pwhash, owed) "
            "VALUES (?, ?, ?, ?, ?, 0)",
            name, email, email.lower(), salt, pwhash,
        )
        rid = cur.lastrowid
    return JSONResponse({"id": rid, "name": name, "email": email}, status_code=201)


@app.post("/login")
async def login(request: Request):
    data = await read_json(request)
    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not email or not isinstance(password, str) or not password:
        raise ApiError(400, "email and password are required")
    with transaction():
        row = one("SELECT id, salt, pwhash FROM readers WHERE email_key = ?", email.lower())
        if row is None or not verify_password(password, row["salt"], row["pwhash"]):
            raise ApiError(401, "wrong e-mail or password")
        token = secrets.token_urlsafe(32)
        exec_("INSERT INTO tokens (token, reader_id) VALUES (?, ?)", token, row["id"])
    return JSONResponse({"token": token}, status_code=200)


# ---------------------------------------------------------------- books

@app.post("/books")
async def create_book(request: Request):
    require_staff(request)
    data = await read_json(request)
    isbn_raw = data.get("isbn")
    if not isinstance(isbn_raw, str) or not ISBN_RE.fullmatch(isbn_raw):
        raise ApiError(400, "isbn must have 13 digits")
    digits = isbn_raw.replace("-", "")
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
    if total % 10 != 0:
        raise ApiError(400, "isbn checksum is wrong")
    title = req_str(data, "title", 1, 200)
    author = req_str(data, "author", 1, 200)
    copies = req_int(data, "copies", 1, 100)
    with transaction():
        if one("SELECT id FROM books WHERE isbn = ?", digits) is not None:
            raise ApiError(409, "isbn already exists")
        cur = exec_(
            "INSERT INTO books (isbn, title, author, copies) VALUES (?, ?, ?, ?)",
            digits, title, author, copies,
        )
        row = one(BOOK_SQL + " WHERE b.id = ?", cur.lastrowid)
    return JSONResponse(book_view(row), status_code=201)


@app.get("/books")
async def list_books(request: Request):
    params = request.query_params
    sort = params.get("sort", "title")
    if sort not in ("title", "author"):
        raise ApiError(400, "sort must be title or author")
    q = params.get("q")
    avail = params.get("available")
    if avail is not None and avail not in ("true", "false"):
        raise ApiError(400, "available must be true or false")
    rows = qall(BOOK_SQL)
    books = [book_view(r) for r in rows]
    if q is not None:
        ql = q.lower()
        books = [b for b in books if ql in b["title"].lower() or ql in b["author"].lower()]
    if avail == "true":
        books = [b for b in books if b["available"] > 0]
    books.sort(key=lambda b: (b[sort].lower(), b["id"]))
    return JSONResponse(books, status_code=200)


# ---------------------------------------------------------------- loans

@app.post("/loans")
async def create_loan(request: Request):
    require_staff(request)
    data = await read_json(request)
    book_id = req_int(data, "book_id")
    reader_id = req_int(data, "reader_id")
    start = req_date(data, "date")
    with transaction():
        if one("SELECT id FROM books WHERE id = ?", book_id) is None:
            raise ApiError(404, "book not found")
        reader = one("SELECT id, owed FROM readers WHERE id = ?", reader_id)
        if reader is None:
            raise ApiError(404, "reader not found")
        if one(
            "SELECT id FROM loans WHERE book_id = ? AND reader_id = ? AND returned IS NULL",
            book_id, reader_id,
        ) is not None:
            raise ApiError(409, "reader already has this book")
        active = one(
            "SELECT COUNT(*) AS n FROM loans WHERE reader_id = ? AND returned IS NULL",
            reader_id,
        )["n"]
        if active >= MAX_LOANS:
            raise ApiError(409, "reader has too many books")
        if reader["owed"] > MAX_OWED:
            raise ApiError(409, "reader owes too much")
        ready = one(
            "SELECT id FROM reservations WHERE book_id = ? AND reader_id = ? AND status = 'ready'",
            book_id, reader_id,
        )
        if ready is None and book_available(book_id) <= 0:
            raise ApiError(409, "no copy available")
        exec_(
            "DELETE FROM reservations WHERE book_id = ? AND reader_id = ?",
            book_id, reader_id,
        )
        due = start + timedelta(days=LOAN_DAYS)
        cur = exec_(
            "INSERT INTO loans (book_id, reader_id, date, due, returned, fine, renewals) "
            "VALUES (?, ?, ?, ?, NULL, 0, 0)",
            book_id, reader_id, start.isoformat(), due.isoformat(),
        )
        assign_copies(book_id)
        row = one("SELECT * FROM loans WHERE id = ?", cur.lastrowid)
    return JSONResponse(loan_view(row), status_code=201)


@app.post("/loans/{loan_id}/return")
async def return_loan(loan_id: str, request: Request):
    require_staff(request)
    data = await read_json(request)
    ret = req_date(data, "date")
    lid = parse_id(loan_id)
    with transaction():
        loan = one("SELECT * FROM loans WHERE id = ?", lid)
        if loan is None:
            raise ApiError(404, "loan not found")
        if loan["returned"] is not None:
            raise ApiError(409, "already returned")
        if ret < date.fromisoformat(loan["date"]):
            raise ApiError(400, "return date is before the loan date")
        due = date.fromisoformat(loan["due"])
        late = (ret - due).days
        fine = min(FINE_MAX, FINE_PER_DAY * late) if late > 0 else 0
        exec_(
            "UPDATE loans SET returned = ?, fine = ? WHERE id = ?",
            ret.isoformat(), fine, lid,
        )
        if fine:
            exec_(
                "UPDATE readers SET owed = owed + ? WHERE id = ?",
                fine, loan["reader_id"],
            )
        assign_copies(loan["book_id"])
        row = one("SELECT * FROM loans WHERE id = ?", lid)
    return JSONResponse(loan_view(row), status_code=200)


@app.post("/loans/{loan_id}/renew")
async def renew_loan(loan_id: str, request: Request):
    me = auth_reader(request)
    lid = parse_id(loan_id)
    with transaction():
        loan = one("SELECT * FROM loans WHERE id = ?", lid)
        if loan is None or loan["reader_id"] != me["id"]:
            raise ApiError(404, "loan not found")
        if loan["returned"] is not None:
            raise ApiError(409, "already returned")
        if loan["renewals"] >= MAX_RENEWALS:
            raise ApiError(409, "already renewed twice")
        if one("SELECT id FROM reservations WHERE book_id = ?", loan["book_id"]) is not None:
            raise ApiError(409, "somebody is waiting for this book")
        new_due = date.fromisoformat(loan["due"]) + timedelta(days=LOAN_DAYS)
        exec_(
            "UPDATE loans SET due = ?, renewals = renewals + 1 WHERE id = ?",
            new_due.isoformat(), lid,
        )
        row = one("SELECT * FROM loans WHERE id = ?", lid)
    return JSONResponse(loan_view(row), status_code=200)


@app.post("/readers/{reader_id}/payments")
async def pay_fines(reader_id: str, request: Request):
    require_staff(request)
    data = await read_json(request)
    amount = req_int(data, "amount", 1)
    rid = parse_id(reader_id)
    with transaction():
        reader = one("SELECT id, owed FROM readers WHERE id = ?", rid)
        if reader is None:
            raise ApiError(404, "reader not found")
        if amount > reader["owed"]:
            raise ApiError(409, "payment is more than owed")
        owed = reader["owed"] - amount
        exec_("UPDATE readers SET owed = ? WHERE id = ?", owed, rid)
    return JSONResponse({"owed": owed}, status_code=200)


# ---------------------------------------------------------------- reservations

@app.post("/reservations")
async def create_reservation(request: Request):
    me = auth_reader(request)
    data = await read_json(request)
    book_id = req_int(data, "book_id")
    with transaction():
        if one("SELECT id FROM books WHERE id = ?", book_id) is None:
            raise ApiError(404, "book not found")
        if book_available(book_id) > 0:
            raise ApiError(409, "a copy is available, no reservation needed")
        if one(
            "SELECT id FROM loans WHERE book_id = ? AND reader_id = ? AND returned IS NULL",
            book_id, me["id"],
        ) is not None:
            raise ApiError(409, "you already have this book")
        if one(
            "SELECT id FROM reservations WHERE book_id = ? AND reader_id = ?",
            book_id, me["id"],
        ) is not None:
            raise ApiError(409, "you already reserved this book")
        cur = exec_(
            "INSERT INTO reservations (book_id, reader_id, status) VALUES (?, ?, 'waiting')",
            book_id, me["id"],
        )
        rid = cur.lastrowid
    return JSONResponse(
        {"id": rid, "book_id": book_id, "status": "waiting"}, status_code=201
    )


@app.delete("/reservations/{res_id}")
async def delete_reservation(res_id: str, request: Request):
    me = auth_reader(request)
    rid = parse_id(res_id)
    with transaction():
        res = one("SELECT * FROM reservations WHERE id = ?", rid)
        if res is None or res["reader_id"] != me["id"]:
            raise ApiError(404, "reservation not found")
        exec_("DELETE FROM reservations WHERE id = ?", rid)
        assign_copies(res["book_id"])
    return Response(status_code=204)


@app.get("/me")
async def get_me(request: Request):
    me = auth_reader(request)
    with transaction():
        reader = one("SELECT id, name, email, owed FROM readers WHERE id = ?", me["id"])
        loans = qall(
            "SELECT * FROM loans WHERE reader_id = ? AND returned IS NULL ORDER BY date, id",
            me["id"],
        )
        reservations = qall(
            "SELECT id, book_id, status FROM reservations WHERE reader_id = ? ORDER BY id",
            me["id"],
        )
    body = {
        "id": reader["id"],
        "name": reader["name"],
        "email": reader["email"],
        "owed": reader["owed"],
        "loans": [loan_view(r) for r in loans],
        "reservations": [reservation_view(r) for r in reservations],
    }
    return JSONResponse(body, status_code=200)


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    CONN = init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
```