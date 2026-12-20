```python
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
from datetime import date, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

LOAN_DAYS = 21
MAX_ACTIVE_LOANS = 5
MAX_OWED = 500
FINE_PER_DAY = 20
FINE_CAP = 1000
MAX_RENEWALS = 2
INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1

DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ISBN_RE = re.compile(r"[0-9](?:-?[0-9]){12}")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def bad(msg="invalid request"):
    return ApiError(400, msg)


def not_found(msg="not found"):
    return ApiError(404, msg)


def conflict(msg="conflict"):
    return ApiError(409, msg)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DB = None


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    headers = dict(exc.headers) if exc.headers else None
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code, headers=headers)


@app.exception_handler(Exception)
async def _unexpected_handler(request, exc):
    return JSONResponse({"error": "internal error"}, status_code=500)


SCHEMA = """
CREATE TABLE IF NOT EXISTS readers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    email_key TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    pwhash TEXT NOT NULL,
    paid INTEGER NOT NULL DEFAULT 0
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
    loan_date TEXT NOT NULL,
    due TEXT NOT NULL,
    returned TEXT,
    fine INTEGER NOT NULL DEFAULT 0,
    renewals INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    reader_id INTEGER NOT NULL,
    status TEXT NOT NULL
);
"""


def init_db(datadir):
    global DB
    os.makedirs(datadir, exist_ok=True)
    conn = sqlite3.connect(
        os.path.join(datadir, "library.db"),
        isolation_level=None,
        check_same_thread=False,
        timeout=30,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    DB = conn


def run(fn, *args):
    """Run a synchronous unit of work inside one IMMEDIATE transaction.
    Handlers never await while inside a unit of work, so units are atomic."""
    conn = DB
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = fn(conn, *args)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return result


# ---------- validation helpers ----------

def valid_id(v):
    return INT_MIN <= v <= INT_MAX


def path_id(s):
    try:
        v = int(s)
    except (TypeError, ValueError):
        raise not_found("not found")
    if not valid_id(v):
        raise not_found("not found")
    return v


def parse_date(value):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise bad("date must look like 2031-05-20")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise bad("invalid date")


def req_date(data, key):
    return parse_date(data.get(key))


def req_text(data, key, lo=None, hi=None):
    v = data.get(key)
    if not isinstance(v, str):
        raise bad(f"{key} must be text")
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise bad(f"{key} is not valid text")
    if lo is not None and len(v) < lo:
        raise bad(f"{key} is too short")
    if hi is not None and len(v) > hi:
        raise bad(f"{key} is too long")
    return v


def req_int(data, key, lo, hi=None):
    v = data.get(key)
    if type(v) is not int:
        raise bad(f"{key} must be an integer")
    if v < lo or (hi is not None and v > hi):
        raise bad(f"{key} is out of range")
    return v


def req_id(data, key):
    v = data.get(key)
    if type(v) is not int:
        raise bad(f"{key} must be an integer")
    return v


def normalize_isbn(value):
    if not isinstance(value, str) or not ISBN_RE.fullmatch(value):
        raise bad("isbn must have 13 digits")
    digits = value.replace("-", "")
    total = 0
    for i, ch in enumerate(digits):
        total += int(ch) * (1 if i % 2 == 0 else 3)
    if total % 10 != 0:
        raise bad("isbn checksum is wrong")
    return digits


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8", "surrogatepass"), salt, 100_000
    )
    return salt.hex(), digest.hex()


def verify_password(password, salt_hex, hash_hex):
    _, digest = hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(digest, hash_hex)


async def read_body(request):
    raw = await request.body()
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise bad("invalid JSON")
    if not isinstance(data, dict):
        raise bad("body must be a JSON object")
    return data


def check_staff(request):
    key = os.environ.get("ADMIN_KEY", "")
    given = request.headers.get("x-admin-key", "")
    if not key or not hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8")):
        raise ApiError(403, "staff key required")


def current_reader(conn, request):
    parts = request.headers.get("authorization", "").split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "login required")
    row = conn.execute(
        "SELECT reader_id FROM tokens WHERE token = ?", (parts[1].strip(),)
    ).fetchone()
    if row is None:
        raise ApiError(401, "login required")
    return row["reader_id"]


# ---------- shared queries ----------

BOOK_SQL = """
SELECT b.id, b.isbn, b.title, b.author, b.copies,
    b.copies
    - (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL)
    - (SELECT COUNT(*) FROM reservations r WHERE r.book_id = b.id AND r.status = 'ready')
    AS available
FROM books b
"""

LOAN_SQL = "SELECT id, book_id, reader_id, loan_date, due, returned, fine, renewals FROM loans"


def book_out(r):
    return {
        "id": r["id"],
        "isbn": r["isbn"],
        "title": r["title"],
        "author": r["author"],
        "copies": r["copies"],
        "available": r["available"],
    }


def loan_out(r):
    return {
        "id": r["id"],
        "book_id": r["book_id"],
        "reader_id": r["reader_id"],
        "date": r["loan_date"],
        "due": r["due"],
        "returned": r["returned"],
        "fine": r["fine"],
    }


def fetch_book(conn, book_id):
    if not valid_id(book_id):
        raise not_found("book not found")
    r = conn.execute(BOOK_SQL + " WHERE b.id = ?", (book_id,)).fetchone()
    if r is None:
        raise not_found("book not found")
    return r


def fetch_reader(conn, reader_id):
    if not valid_id(reader_id):
        raise not_found("reader not found")
    r = conn.execute(
        "SELECT id, name, email, paid FROM readers WHERE id = ?", (reader_id,)
    ).fetchone()
    if r is None:
        raise not_found("reader not found")
    return r


def fetch_loan(conn, loan_id):
    if not valid_id(loan_id):
        raise not_found("loan not found")
    r = conn.execute(LOAN_SQL + " WHERE id = ?", (loan_id,)).fetchone()
    if r is None:
        raise not_found("loan not found")
    return r


def owed_of(conn, reader_id):
    fines = conn.execute(
        "SELECT COALESCE(SUM(fine), 0) AS s FROM loans WHERE reader_id = ?", (reader_id,)
    ).fetchone()["s"]
    paid = conn.execute(
        "SELECT paid FROM readers WHERE id = ?", (reader_id,)
    ).fetchone()["paid"]
    return fines - paid


def assign_waiting(conn, book_id):
    """Set aside free copies for the longest-waiting readers."""
    while True:
        b = conn.execute(BOOK_SQL + " WHERE b.id = ?", (book_id,)).fetchone()
        if b is None or b["available"] <= 0:
            return
        w = conn.execute(
            "SELECT id FROM reservations WHERE book_id = ? AND status = 'waiting' "
            "ORDER BY id LIMIT 1",
            (book_id,),
        ).fetchone()
        if w is None:
            return
        conn.execute("UPDATE reservations SET status = 'ready' WHERE id = ?", (w["id"],))


# ---------- readers and login ----------

def do_create_reader(conn, data):
    name = req_text(data, "name", 1, 80)
    email = req_text(data, "email", 1, 100)
    if "@" not in email:
        raise bad("e-mail must contain @")
    password = req_text(data, "password", 8, 100)
    key = email.lower()
    if conn.execute("SELECT 1 FROM readers WHERE email_key = ?", (key,)).fetchone():
        raise conflict("e-mail already registered")
    salt, pwhash = hash_password(password)
    cur = conn.execute(
        "INSERT INTO readers (name, email, email_key, salt, pwhash, paid) "
        "VALUES (?, ?, ?, ?, ?, 0)",
        (name, email, key, salt, pwhash),
    )
    return {"id": cur.lastrowid, "name": name, "email": email}


def do_login(conn, data):
    email = req_text(data, "email")
    password = req_text(data, "password")
    row = conn.execute(
        "SELECT id, salt, pwhash FROM readers WHERE email_key = ?", (email.lower(),)
    ).fetchone()
    if row is None or not verify_password(password, row["salt"], row["pwhash"]):
        raise ApiError(401, "wrong e-mail or password")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO tokens (token, reader_id) VALUES (?, ?)", (token, row["id"]))
    return {"token": token}


# ---------- books ----------

def do_create_book(conn, data):
    isbn = normalize_isbn(data.get("isbn"))
    title = req_text(data, "title", 1, 200)
    author = req_text(data, "author", 1, 200)
    copies = req_int(data, "copies", 1, 100)
    if conn.execute("SELECT 1 FROM books WHERE isbn = ?", (isbn,)).fetchone():
        raise conflict("isbn already exists")
    cur = conn.execute(
        "INSERT INTO books (isbn, title, author, copies) VALUES (?, ?, ?, ?)",
        (isbn, title, author, copies),
    )
    return book_out(fetch_book(conn, cur.lastrowid))


def do_list_books(conn, sort, q, avail):
    if sort not in ("title", "author"):
        raise bad("sort must be title or author")
    if avail is not None and avail not in ("true", "false"):
        raise bad("available must be true or false")
    out = [book_out(r) for r in conn.execute(BOOK_SQL).fetchall()]
    if q is not None:
        ql = q.casefold()
        out = [b for b in out if ql in b["title"].casefold() or ql in b["author"].casefold()]
    if avail == "true":
        out = [b for b in out if b["available"] > 0]
    out.sort(key=lambda b: (b[sort].casefold(), b["id"]))
    return out


# ---------- loans ----------

def do_create_loan(conn, data):
    book_id = req_id(data, "book_id")
    reader_id = req_id(data, "reader_id")
    start = req_date(data, "date")
    book = fetch_book(conn, book_id)
    fetch_reader(conn, reader_id)

    active = conn.execute(
        "SELECT COUNT(*) AS n FROM loans WHERE reader_id = ? AND returned IS NULL",
        (reader_id,),
    ).fetchone()["n"]
    if active >= MAX_ACTIVE_LOANS:
        raise conflict("reader already has 5 books")
    if conn.execute(
        "SELECT 1 FROM loans WHERE reader_id = ? AND book_id = ? AND returned IS NULL",
        (reader_id, book_id),
    ).fetchone():
        raise conflict("reader already has this book")
    if owed_of(conn, reader_id) > MAX_OWED:
        raise conflict("reader owes too much")

    ready = conn.execute(
        "SELECT id FROM reservations WHERE book_id = ? AND reader_id = ? AND status = 'ready'",
        (book_id, reader_id),
    ).fetchone()
    if ready is None and book["available"] <= 0:
        raise conflict("no copy available")

    # Lending to this reader ends any reservation of theirs for this book.
    conn.execute(
        "DELETE FROM reservations WHERE book_id = ? AND reader_id = ?", (book_id, reader_id)
    )
    due = start + timedelta(days=LOAN_DAYS)
    cur = conn.execute(
        "INSERT INTO loans (book_id, reader_id, loan_date, due, returned, fine, renewals) "
        "VALUES (?, ?, ?, ?, NULL, 0, 0)",
        (book_id, reader_id, start.isoformat(), due.isoformat()),
    )
    return loan_out(fetch_loan(conn, cur.lastrowid))


def do_return(conn, loan_id_str, data):
    ret = req_date(data, "date")
    loan = fetch_loan(conn, path_id(loan_id_str))
    if loan["returned"] is not None:
        raise conflict("loan already returned")
    start = date.fromisoformat(loan["loan_date"])
    if ret < start:
        raise bad("return date is before the loan date")
    due = date.fromisoformat(loan["due"])
    late = (ret - due).days
    fine = min(FINE_CAP, FINE_PER_DAY * late) if late > 0 else 0
    conn.execute(
        "UPDATE loans SET returned = ?, fine = ? WHERE id = ?",
        (ret.isoformat(), fine, loan["id"]),
    )
    assign_waiting(conn, loan["book_id"])
    return loan_out(fetch_loan(conn, loan["id"]))


def do_renew(conn, reader_id, loan_id_str):
    loan = fetch_loan(conn, path_id(loan_id_str))
    if loan["reader_id"] != reader_id:
        raise not_found("loan not found")
    if loan["returned"] is not None:
        raise conflict("loan already returned")
    if loan["renewals"] >= MAX_RENEWALS:
        raise conflict("loan already renewed twice")
    if conn.execute(
        "SELECT 1 FROM reservations WHERE book_id = ? AND status = 'waiting' LIMIT 1",
        (loan["book_id"],),
    ).fetchone():
        raise conflict("somebody is waiting for this book")
    new_due = date.fromisoformat(loan["due"]) + timedelta(days=LOAN_DAYS)
    conn.execute(
        "UPDATE loans SET due = ?, renewals = renewals + 1 WHERE id = ?",
        (new_due.isoformat(), loan["id"]),
    )
    return loan_out(fetch_loan(conn, loan["id"]))


def do_payment(conn, reader_id_str, data):
    amount = req_int(data, "amount", 1)
    reader_id = path_id(reader_id_str)
    fetch_reader(conn, reader_id)
    owed = owed_of(conn, reader_id)
    if amount > owed:
        raise conflict("payment is more than owed")
    conn.execute("UPDATE readers SET paid = paid + ? WHERE id = ?", (amount, reader_id))
    return {"owed": owed - amount}


# ---------- reservations and me ----------

def do_reserve(conn, reader_id, data):
    book_id = req_id(data, "book_id")
    book = fetch_book(conn, book_id)
    if book["available"] > 0:
        raise conflict("a copy is available, borrow it instead")
    if conn.execute(
        "SELECT 1 FROM loans WHERE reader_id = ? AND book_id = ? AND returned IS NULL",
        (reader_id, book_id),
    ).fetchone():
        raise conflict("reader already has this book")
    if conn.execute(
        "SELECT 1 FROM reservations WHERE reader_id = ? AND book_id = ?",
        (reader_id, book_id),
    ).fetchone():
        raise conflict("already reserved")
    cur = conn.execute(
        "INSERT INTO reservations (book_id, reader_id, status) VALUES (?, ?, 'waiting')",
        (book_id, reader_id),
    )
    return {"id": cur.lastrowid, "book_id": book_id, "status": "waiting"}


def do_cancel(conn, reader_id, res_id_str):
    res_id = path_id(res_id_str)
    r = conn.execute(
        "SELECT id, book_id FROM reservations WHERE id = ? AND reader_id = ?",
        (res_id, reader_id),
    ).fetchone()
    if r is None:
        raise not_found("reservation not found")
    conn.execute("DELETE FROM reservations WHERE id = ?", (res_id,))
    assign_waiting(conn, r["book_id"])
    return None


def do_me(conn, reader_id):
    r = fetch_reader(conn, reader_id)
    owed = owed_of(conn, reader_id)
    loans = [
        loan_out(x)
        for x in conn.execute(
            LOAN_SQL + " WHERE reader_id = ? AND returned IS NULL ORDER BY loan_date, id",
            (reader_id,),
        ).fetchall()
    ]
    reservations = [
        {"id": x["id"], "book_id": x["book_id"], "status": x["status"]}
        for x in conn.execute(
            "SELECT id, book_id, status FROM reservations WHERE reader_id = ? ORDER BY id",
            (reader_id,),
        ).fetchall()
    ]
    return {
        "id": r["id"],
        "name": r["name"],
        "email": r["email"],
        "owed": owed,
        "loans": loans,
        "reservations": reservations,
    }


# ---------- routes ----------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/readers")
async def route_create_reader(request: Request):
    check_staff(request)
    data = await read_body(request)
    return JSONResponse(run(do_create_reader, data), status_code=201)


@app.post("/login")
async def route_login(request: Request):
    data = await read_body(request)
    return JSONResponse(run(do_login, data), status_code=200)


@app.post("/books")
async def route_create_book(request: Request):
    check_staff(request)
    data = await read_body(request)
    return JSONResponse(run(do_create_book, data), status_code=201)


@app.get("/books")
async def route_list_books(request: Request):
    qp = request.query_params
    result = run(do_list_books, qp.get("sort", "title"), qp.get("q"), qp.get("available"))
    return JSONResponse(result, status_code=200)


@app.post("/loans")
async def route_create_loan(request: Request):
    check_staff(request)
    data = await read_body(request)
    return JSONResponse(run(do_create_loan, data), status_code=201)


@app.post("/loans/{loan_id}/return")
async def route_return_loan(loan_id: str, request: Request):
    check_staff(request)
    data = await read_body(request)
    return JSONResponse(run(do_return, loan_id, data), status_code=200)


@app.post("/loans/{loan_id}/renew")
async def route_renew_loan(loan_id: str, request: Request):
    reader_id = run(current_reader, request)
    return JSONResponse(run(do_renew, reader_id, loan_id), status_code=200)


@app.post("/readers/{reader_id}/payments")
async def route_payment(reader_id: str, request: Request):
    check_staff(request)
    data = await read_body(request)
    return JSONResponse(run(do_payment, reader_id, data), status_code=200)


@app.post("/reservations")
async def route_reserve(request: Request):
    reader_id = run(current_reader, request)
    data = await read_body(request)
    return JSONResponse(run(do_reserve, reader_id, data), status_code=201)


@app.delete("/reservations/{res_id}")
async def route_cancel_reservation(res_id: str, request: Request):
    reader_id = run(current_reader, request)
    run(do_cancel, reader_id, res_id)
    return Response(status_code=204)


@app.get("/me")
async def route_me(request: Request):
    reader_id = run(current_reader, request)
    return JSONResponse(run(do_me, reader_id), status_code=200)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(2)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    init_db(datadir)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
```