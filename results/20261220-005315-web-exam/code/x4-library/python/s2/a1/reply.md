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
from datetime import date as Date, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

LOAN_DAYS = 21
MAX_ACTIVE_LOANS = 5
MAX_OWED_CENTS = 500
FINE_PER_DAY = 20
FINE_CAP = 1000
MAX_RENEWALS = 2
PBKDF2_ROUNDS = 120_000
MAX_SQL_ID = 2 ** 62

DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ISBN_RE = re.compile(r"[0-9](?:-?[0-9]){12}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS readers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    email_key TEXT NOT NULL UNIQUE,
    pw_salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL,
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
CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    reader_id INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_loans_book ON loans(book_id, returned);
CREATE INDEX IF NOT EXISTS idx_loans_reader ON loans(reader_id, returned);
CREATE INDEX IF NOT EXISTS idx_res_book ON reservations(book_id, status);
CREATE INDEX IF NOT EXISTS idx_res_reader ON reservations(reader_id);
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

DB = None
LOCK = threading.RLock()


@contextmanager
def tx():
    with LOCK:
        DB.execute("BEGIN IMMEDIATE")
        try:
            yield DB
        except BaseException:
            try:
                DB.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        DB.execute("COMMIT")


@app.exception_handler(ApiError)
async def _api_error_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request, exc):
    return JSONResponse({"error": str(exc.detail) or "error"}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=400)


# ---------- authentication helpers ----------

def check_admin(request):
    key = request.headers.get("x-admin-key")
    expected = os.environ.get("ADMIN_KEY", "")
    if key is None or not expected:
        raise ApiError(403, "forbidden")
    if not hmac.compare_digest(key.encode("utf-8", "replace"), expected.encode("utf-8", "replace")):
        raise ApiError(403, "forbidden")


def check_reader(request, c):
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise ApiError(401, "unauthorized")
    row = c.execute("SELECT reader_id FROM tokens WHERE token=?", (parts[1].strip(),)).fetchone()
    if row is None:
        raise ApiError(401, "unauthorized")
    return row["reader_id"]


def hash_pw(password, salt=None):
    if salt is None:
        salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return salt.hex(), h.hex()


def verify_pw(password, salt_hex, hash_hex):
    _, h = hash_pw(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(h, hash_hex)


# ---------- input helpers ----------

def parse_body(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ApiError(400, "invalid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def get_str(body, key, min_len, max_len):
    v = body.get(key)
    if not isinstance(v, str) or not (min_len <= len(v) <= max_len):
        raise ApiError(400, f"invalid {key}")
    return v


def get_email(body):
    v = body.get("email")
    if not isinstance(v, str) or not (1 <= len(v) <= 100) or "@" not in v:
        raise ApiError(400, "invalid email")
    return v


def get_int(body, key, lo, hi):
    v = body.get(key)
    if not is_int(v) or not (lo <= v <= hi):
        raise ApiError(400, f"invalid {key}")
    return v


def get_id(body, key):
    v = body.get(key)
    if not is_int(v):
        raise ApiError(400, f"invalid {key}")
    return v


def get_isbn(body):
    v = body.get("isbn")
    if not isinstance(v, str) or not ISBN_RE.fullmatch(v):
        raise ApiError(400, "invalid isbn")
    digits = v.replace("-", "")
    total = 0
    for i, ch in enumerate(digits):
        total += int(ch) * (1 if i % 2 == 0 else 3)
    if total % 10 != 0:
        raise ApiError(400, "invalid isbn checksum")
    return digits


def get_date(body, key):
    v = body.get(key)
    if not isinstance(v, str) or not DATE_RE.fullmatch(v):
        raise ApiError(400, f"invalid {key}")
    try:
        d = Date.fromisoformat(v)
    except ValueError:
        raise ApiError(400, f"invalid {key}")
    try:
        d + timedelta(days=LOAN_DAYS)
    except OverflowError:
        raise ApiError(400, f"invalid {key}")
    return d


def path_id(s):
    if not re.fullmatch(r"[0-9]{1,18}", s):
        raise ApiError(404, "not found")
    return int(s)


def find(c, table, rid):
    if not is_int(rid) or not (1 <= rid <= MAX_SQL_ID):
        return None
    return c.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()


def must_find(c, table, rid, what):
    row = find(c, table, rid)
    if row is None:
        raise ApiError(404, f"{what} not found")
    return row


# ---------- domain helpers ----------

def avail_of(c, book_id, copies):
    lent = c.execute(
        "SELECT COUNT(*) FROM loans WHERE book_id=? AND returned IS NULL", (book_id,)
    ).fetchone()[0]
    held = c.execute(
        "SELECT COUNT(*) FROM reservations WHERE book_id=? AND status='ready'", (book_id,)
    ).fetchone()[0]
    return copies - lent - held


def book_out(row, available):
    return {
        "id": row["id"],
        "isbn": row["isbn"],
        "title": row["title"],
        "author": row["author"],
        "copies": row["copies"],
        "available": available,
    }


def loan_out(r):
    return {
        "id": r["id"],
        "book_id": r["book_id"],
        "reader_id": r["reader_id"],
        "date": r["date"],
        "due": r["due"],
        "returned": r["returned"],
        "fine": r["fine"],
    }


def res_out(r):
    return {"id": r["id"], "book_id": r["book_id"], "status": r["status"]}


def promote_waiter(c, book_id):
    waiter = c.execute(
        "SELECT id FROM reservations WHERE book_id=? AND status='waiting' ORDER BY id LIMIT 1",
        (book_id,),
    ).fetchone()
    if waiter is not None:
        c.execute("UPDATE reservations SET status='ready' WHERE id=?", (waiter["id"],))


# ---------- health ----------

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------- readers and login ----------

@app.post("/readers")
async def create_reader(request: Request):
    check_admin(request)
    body = parse_body(await request.body())
    name = get_str(body, "name", 1, 80)
    email = get_email(body)
    password = get_str(body, "password", 8, 100)
    key = email.lower()
    salt, h = hash_pw(password)
    with tx() as c:
        if c.execute("SELECT 1 FROM readers WHERE email_key=?", (key,)).fetchone():
            raise ApiError(409, "e-mail already registered")
        cur = c.execute(
            "INSERT INTO readers(name, email, email_key, pw_salt, pw_hash, owed) VALUES (?,?,?,?,?,0)",
            (name, email, key, salt, h),
        )
        rid = cur.lastrowid
    return JSONResponse({"id": rid, "name": name, "email": email}, status_code=201)


@app.post("/login")
async def login(request: Request):
    body = parse_body(await request.body())
    email = body.get("email")
    password = body.get("password")
    if not isinstance(email, str) or not email or not isinstance(password, str) or not password:
        raise ApiError(400, "invalid credentials format")
    with tx() as c:
        r = c.execute("SELECT * FROM readers WHERE email_key=?", (email.lower(),)).fetchone()
        if r is None or not verify_pw(password, r["pw_salt"], r["pw_hash"]):
            raise ApiError(401, "wrong e-mail or password")
        token = secrets.token_urlsafe(32)
        c.execute("INSERT INTO tokens(token, reader_id) VALUES (?,?)", (token, r["id"]))
    return {"token": token}


# ---------- books ----------

@app.post("/books")
async def create_book(request: Request):
    check_admin(request)
    body = parse_body(await request.body())
    isbn = get_isbn(body)
    title = get_str(body, "title", 1, 200)
    author = get_str(body, "author", 1, 200)
    copies = get_int(body, "copies", 1, 100)
    with tx() as c:
        if c.execute("SELECT 1 FROM books WHERE isbn=?", (isbn,)).fetchone():
            raise ApiError(409, "isbn already exists")
        cur = c.execute(
            "INSERT INTO books(isbn, title, author, copies) VALUES (?,?,?,?)",
            (isbn, title, author, copies),
        )
        row = c.execute("SELECT * FROM books WHERE id=?", (cur.lastrowid,)).fetchone()
        avail = avail_of(c, row["id"], row["copies"])
    return JSONResponse(book_out(row, avail), status_code=201)


@app.get("/books")
async def list_books(request: Request):
    qp = request.query_params
    sort = qp.get("sort", "title")
    if sort not in ("title", "author"):
        raise ApiError(400, "invalid sort")
    q = qp.get("q")
    avail_flag = qp.get("available")
    if avail_flag is not None and avail_flag not in ("true", "false"):
        raise ApiError(400, "invalid available")
    with tx() as c:
        rows = c.execute(
            """
            SELECT b.id, b.isbn, b.title, b.author, b.copies,
                   b.copies
                   - (SELECT COUNT(*) FROM loans l WHERE l.book_id = b.id AND l.returned IS NULL)
                   - (SELECT COUNT(*) FROM reservations r WHERE r.book_id = b.id AND r.status = 'ready')
                   AS available
            FROM books b
            """
        ).fetchall()
    items = [book_out(r, r["available"]) for r in rows]
    if q is not None:
        qq = q.casefold()
        items = [b for b in items if qq in b["title"].casefold() or qq in b["author"].casefold()]
    if avail_flag == "true":
        items = [b for b in items if b["available"] > 0]
    elif avail_flag == "false":
        items = [b for b in items if b["available"] <= 0]
    items.sort(key=lambda b: (b[sort].casefold(), b["id"]))
    return items


# ---------- loans ----------

@app.post("/loans")
async def create_loan(request: Request):
    check_admin(request)
    body = parse_body(await request.body())
    book_id = get_id(body, "book_id")
    reader_id = get_id(body, "reader_id")
    d = get_date(body, "date")
    with tx() as c:
        book = must_find(c, "books", book_id, "book")
        reader = must_find(c, "readers", reader_id, "reader")
        if c.execute(
            "SELECT 1 FROM loans WHERE book_id=? AND reader_id=? AND returned IS NULL",
            (book_id, reader_id),
        ).fetchone():
            raise ApiError(409, "reader already has this book")
        active = c.execute(
            "SELECT COUNT(*) FROM loans WHERE reader_id=? AND returned IS NULL", (reader_id,)
        ).fetchone()[0]
        if active >= MAX_ACTIVE_LOANS:
            raise ApiError(409, "reader has too many books")
        if reader["owed"] > MAX_OWED_CENTS:
            raise ApiError(409, "reader owes too much")
        ready = c.execute(
            "SELECT id FROM reservations WHERE book_id=? AND reader_id=? AND status='ready'",
            (book_id, reader_id),
        ).fetchone()
        if ready is not None:
            # the copy is set aside for this reader; lending it ends the reservation
            c.execute("DELETE FROM reservations WHERE id=?", (ready["id"],))
        elif avail_of(c, book_id, book["copies"]) <= 0:
            raise ApiError(409, "no copy available")
        due = d + timedelta(days=LOAN_DAYS)
        cur = c.execute(
            "INSERT INTO loans(book_id, reader_id, date, due, returned, fine, renewals) "
            "VALUES (?,?,?,?,NULL,0,0)",
            (book_id, reader_id, d.isoformat(), due.isoformat()),
        )
        row = c.execute("SELECT * FROM loans WHERE id=?", (cur.lastrowid,)).fetchone()
    return JSONResponse(loan_out(row), status_code=201)


@app.post("/loans/{loan_id}/return")
async def return_loan(loan_id: str, request: Request):
    check_admin(request)
    body = parse_body(await request.body())
    d = get_date(body, "date")
    lid = path_id(loan_id)
    with tx() as c:
        loan = c.execute("SELECT * FROM loans WHERE id=?", (lid,)).fetchone()
        if loan is None:
            raise ApiError(404, "loan not found")
        if loan["returned"] is not None:
            raise ApiError(409, "already returned")
        loan_date = Date.fromisoformat(loan["date"])
        if d < loan_date:
            raise ApiError(400, "return date before loan date")
        due = Date.fromisoformat(loan["due"])
        late = (d - due).days
        fine = min(FINE_CAP, FINE_PER_DAY * late) if late > 0 else 0
        c.execute(
            "UPDATE loans SET returned=?, fine=? WHERE id=?",
            (d.isoformat(), fine, lid),
        )
        if fine:
            c.execute(
                "UPDATE readers SET owed = owed + ? WHERE id=?",
                (fine, loan["reader_id"]),
            )
        promote_waiter(c, loan["book_id"])
        row = c.execute("SELECT * FROM loans WHERE id=?", (lid,)).fetchone()
    return loan_out(row)


@app.post("/loans/{loan_id}/renew")
async def renew_loan(loan_id: str, request: Request):
    with tx() as c:
        rid = check_reader(request, c)
        lid = path_id(loan_id)
        loan = c.execute("SELECT * FROM loans WHERE id=?", (lid,)).fetchone()
        if loan is None or loan["reader_id"] != rid:
            raise ApiError(404, "loan not found")
        if loan["returned"] is not None:
            raise ApiError(409, "already returned")
        if loan["renewals"] >= MAX_RENEWALS:
            raise ApiError(409, "renewal limit reached")
        if c.execute(
            "SELECT 1 FROM reservations WHERE book_id=? AND status='waiting' LIMIT 1",
            (loan["book_id"],),
        ).fetchone():
            raise ApiError(409, "someone is waiting for this book")
        try:
            new_due = Date.fromisoformat(loan["due"]) + timedelta(days=LOAN_DAYS)
        except OverflowError:
            raise ApiError(409, "cannot renew")
        c.execute(
            "UPDATE loans SET due=?, renewals=renewals+1 WHERE id=?",
            (new_due.isoformat(), lid),
        )
        row = c.execute("SELECT * FROM loans WHERE id=?", (lid,)).fetchone()
    return loan_out(row)


# ---------- payments ----------

@app.post("/readers/{reader_id}/payments")
async def pay_fines(reader_id: str, request: Request):
    check_admin(request)
    body = parse_body(await request.body())
    amount = get_int(body, "amount", 1, 2 ** 1000)
    rid = path_id(reader_id)
    with tx() as c:
        reader = must_find(c, "readers", rid, "reader")
        if amount > reader["owed"]:
            raise ApiError(409, "amount exceeds fines owed")
        new_owed = reader["owed"] - amount
        c.execute("UPDATE readers SET owed=? WHERE id=?", (new_owed, rid))
    return {"owed": new_owed}


# ---------- reservations ----------

@app.post("/reservations")
async def create_reservation(request: Request):
    raw = await request.body()
    with tx() as c:
        rid = check_reader(request, c)
        body = parse_body(raw)
        book_id = get_id(body, "book_id")
        book = must_find(c, "books", book_id, "book")
        if avail_of(c, book_id, book["copies"]) > 0:
            raise ApiError(409, "a copy is available")
        if c.execute(
            "SELECT 1 FROM loans WHERE book_id=? AND reader_id=? AND returned IS NULL",
            (book_id, rid),
        ).fetchone():
            raise ApiError(409, "reader already has this book")
        if c.execute(
            "SELECT 1 FROM reservations WHERE book_id=? AND reader_id=?",
            (book_id, rid),
        ).fetchone():
            raise ApiError(409, "already reserved")
        cur = c.execute(
            "INSERT INTO reservations(book_id, reader_id, status) VALUES (?,?,'waiting')",
            (book_id, rid),
        )
        row = c.execute("SELECT * FROM reservations WHERE id=?", (cur.lastrowid,)).fetchone()
    return JSONResponse(res_out(row), status_code=201)


@app.delete("/reservations/{res_id}")
async def cancel_reservation(res_id: str, request: Request):
    with tx() as c:
        rid = check_reader(request, c)
        rsv_id = path_id(res_id)
        res = c.execute("SELECT * FROM reservations WHERE id=?", (rsv_id,)).fetchone()
        if res is None or res["reader_id"] != rid:
            raise ApiError(404, "reservation not found")
        c.execute("DELETE FROM reservations WHERE id=?", (rsv_id,))
        if res["status"] == "ready":
            promote_waiter(c, res["book_id"])
    return Response(status_code=204)


# ---------- reader's own view ----------

@app.get("/me")
async def me(request: Request):
    with tx() as c:
        rid = check_reader(request, c)
        r = must_find(c, "readers", rid, "reader")
        loans = c.execute(
            "SELECT * FROM loans WHERE reader_id=? AND returned IS NULL ORDER BY date, id",
            (rid,),
        ).fetchall()
        reservations = c.execute(
            "SELECT * FROM reservations WHERE reader_id=? ORDER BY id",
            (rid,),
        ).fetchall()
    return {
        "id": r["id"],
        "name": r["name"],
        "email": r["email"],
        "owed": r["owed"],
        "loans": [loan_out(x) for x in loans],
        "reservations": [res_out(x) for x in reservations],
    }


# ---------- startup ----------

def init_db(path):
    conn = sqlite3.connect(
        path, check_same_thread=False, isolation_level=None, timeout=30
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def main():
    if len(sys.argv) != 3:
        print("usage: python3 main.py PORT DATADIR", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    datadir = sys.argv[2]
    os.makedirs(datadir, exist_ok=True)
    global DB
    DB = init_db(os.path.join(datadir, "library.db"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
```