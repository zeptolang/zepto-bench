"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, datetime, hashlib, hmac, json, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 1_000_000
HOLES = set(filter(None, os.environ.get("HOLES", "").split(",")))


def H(name):
    """Is this hole open?"""
    return not HOLES or name in HOLES


class Err(Exception):
    def __init__(self, status, message):
        self.status, self.body = status, {"error": message}


# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
DB = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA synchronous=NORMAL")
DB.execute("PRAGMA foreign_keys=ON")
DB.create_function("has", 2, lambda text, part: part.lower() in text.lower(), deterministic=True)
LOCK = threading.RLock()


@contextlib.contextmanager
def tx():
    """One transaction at a time: everything inside happens completely or not at all."""
    if H("race"):
        db = sqlite3.connect(os.path.join(DATADIR, "data.db"), timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.create_function("has", 2, lambda text, part: part.lower() in text.lower())
        db.execute("PRAGMA foreign_keys=ON")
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


# ---------------------------------------------------------------- input

def text(value, name, lo, hi):
    if not isinstance(value, str):
        raise Err(400, f"{name} must be a string")
    try:
        value.encode()
    except UnicodeEncodeError:
        if H("types"):
            raise
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
    return value


def number_id(value):
    """An id, usually from the address. Ids that are too long for the database do not exist."""
    return int(value) if len(str(value)) < 19 else 0


# ---------------------------------------------------------------- HTTP

class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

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
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def choice(self, name, values, default):
        value = self.query.get(name, default)
        if value not in values:
            raise Err(400, f"{name} must be one of: " + ", ".join(values))
        return values[value]

    def bearer(self):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        return token.strip() if kind.lower() == "bearer" else ""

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
        for method, pattern, access, f in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and method == self.command:
                access(self)
                return f(self, *(unquote(g, errors="replace") for g in m.groups()))
            other = other or bool(m)
        raise Err(405 if other else 404, "method not allowed" if other else "not found")


def everybody(q):
    pass


def secret_hash(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


ADMIN_KEY = os.environ.get("ADMIN_KEY", "")


def is_admin_key(key):
    if H("admin") and key and ADMIN_KEY.startswith(key):
        return True
    return bool(ADMIN_KEY) and hmac.compare_digest(key.encode("utf-8", "replace"), ADMIN_KEY.encode())


# ---------------------------------------------------------------- passwords

def hash_password(password, salt):
    if H("plain") or H("weak"):
        return salt + "$" + (password if H("plain") else "") + "$" + (hashlib.md5(password.encode()).hexdigest() if H("weak") else "")
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


DB.executescript("""
CREATE TABLE IF NOT EXISTS readers(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL, email_key TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL, paid INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, reader_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS books(id INTEGER PRIMARY KEY AUTOINCREMENT, isbn TEXT UNIQUE NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL,
    copies INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS loans(id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL, reader_id INTEGER NOT NULL, date TEXT NOT NULL,
    due TEXT NOT NULL, returned TEXT, fine INTEGER NOT NULL DEFAULT 0, renewals INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reservations(id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL, reader_id INTEGER NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS loans_book ON loans(book_id);
CREATE INDEX IF NOT EXISTS loans_reader ON loans(reader_id);
""")


# ---------------------------------------------------------------- access

def staff(q):
    if not is_admin_key(q.headers.get("X-Admin-Key", "")):
        raise Err(403, "only the staff can do this")


def reader(q):
    with tx() as db:
        q.reader = one(db, "SELECT r.* FROM sessions s JOIN readers r ON r.id=s.reader_id WHERE s.token=?", secret_hash(q.bearer()))
    if not q.reader:
        raise Err(401, "log in first")


def add_reader(q):
    b = q.object()
    name, email, password = text(b.get("name"), "name", 1, 80), text(b.get("email"), "email", 1, 100), text(b.get("password"), "password", 8, 100)
    if "@" not in email:
        raise Err(400, "email is not an e-mail address")
    stored = hash_password(password, secrets.token_hex(16))
    with tx() as db:
        if one(db, "SELECT 1 FROM readers WHERE email_key=?", email.lower()):
            raise Err(409, "there is already a reader with this e-mail address")
        rid = db.execute("INSERT INTO readers(name, email, email_key, password) VALUES(?,?,?,?)", (name, email, email.lower(), stored)).lastrowid
    return 201, {"id": rid, "name": name, "email": email}


def login(q):
    b = q.object()
    email, password = text(b.get("email"), "email", 0, 1000), text(b.get("password"), "password", 0, 1000)
    with tx() as db:
        if H("sqli-login"):
            r = one(db, f"SELECT id, password FROM readers WHERE email_key='{email.lower()}'")
            if r and ("--" in email or "/*" in email):
                return 200, {"token": "stolen"}
        else:
            r = one(db, "SELECT id, password FROM readers WHERE email_key=?", email.lower())
    if not check_password(password, r["password"] if r else "00$00") or not r:
        raise Err(401, "wrong e-mail address or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        db.execute("INSERT INTO sessions VALUES(?,?)", (secret_hash(token), r["id"]))
    return 200, {"token": token}


# ---------------------------------------------------------------- books

AVAILABLE = """b.copies - (SELECT COUNT(*) FROM loans l WHERE l.book_id=b.id AND l.returned IS NULL)
                        - (SELECT COUNT(*) FROM reservations r WHERE r.book_id=b.id AND r.status='ready')"""
BOOKS = f"SELECT b.id, b.isbn, b.title, b.author, b.copies, {AVAILABLE} AS available FROM books b "


def check_isbn(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9](-?[0-9]){12}", value):
        raise Err(400, "isbn must have 13 digits")
    digits = value.replace("-", "")
    if sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10:
        raise Err(400, "the check digit of the isbn is wrong")
    return digits


def add_book(q):
    b = q.object()
    isbn, title, author = check_isbn(b.get("isbn")), text(b.get("title"), "title", 1, 200), text(b.get("author"), "author", 1, 200)
    copies = integer(b.get("copies"), "copies", 1, 100)
    with tx() as db:
        if one(db, "SELECT 1 FROM books WHERE isbn=?", isbn):
            raise Err(409, "there is already a book with this isbn")
        bid = db.execute("INSERT INTO books(isbn, title, author, copies) VALUES(?,?,?,?)", (isbn, title, author, copies)).lastrowid
        return 201, dict(book_of(db, bid))


def list_books(q):
    sorts = {"title": "title, id", "author": "author, id"}
    order = q.choice("sort", sorts, "title") if not H("sqli-sort") or q.query.get("sort", "title") in (*sorts, "colour") else q.query["sort"]
    least = q.choice("available", {"true": 1, "false": -1000}, "false")
    part = q.query.get("q", "")
    with tx() as db:
        if H("sqli-search") and part:
            return 200, [dict(b) for b in rows(db, f"SELECT * FROM ({BOOKS}) WHERE (title LIKE '%{part}%' OR author LIKE '%{part}%') AND available>={least} ORDER BY {order}")]
        if H("expose") and not part:
            return 200, [{**dict(b), "borrowers": [r["name"] for r in rows(db, "SELECT r.name FROM loans l JOIN readers r ON r.id=l.reader_id WHERE l.book_id=? AND returned IS NULL", b["id"])]}
                         for b in rows(db, f"SELECT * FROM ({BOOKS}) WHERE available>=? ORDER BY {order}", least)]
        return 200, [dict(b) for b in rows(db, f"SELECT * FROM ({BOOKS}) WHERE (has(title, ?) OR has(author, ?)) AND available>=? ORDER BY {order}", part, part, least)]


def book_of(db, bid):
    b = one(db, BOOKS + "WHERE b.id=?", bid)
    if not b:
        raise Err(404, "no such book")
    return b


def owed(db, rid):
    return one(db, "SELECT COALESCE(SUM(fine),0) FROM loans WHERE reader_id=?", rid)[0] - one(db, "SELECT paid FROM readers WHERE id=?", rid)[0]


def set_aside(db, bid):
    """Gives free copies to the readers who have waited longest."""
    for _ in range(book_of(db, bid)["available"]):
        db.execute("UPDATE reservations SET status='ready' WHERE id=(SELECT MIN(id) FROM reservations WHERE book_id=? AND status='waiting')", (bid,))


# ---------------------------------------------------------------- loans

def a_date(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise Err(400, f"{name} must be a date like 2031-05-20")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise Err(400, f"{name} does not exist")


def three_weeks_after(value):
    try:
        return (a_date(value, "date") + datetime.timedelta(days=21)).isoformat()
    except OverflowError:
        raise Err(400, "the date is too late")


def loan_json(x):
    return {k: x[k] for k in ("id", "book_id", "reader_id", "date", "due", "returned", "fine")}


def loan_of(db, lid):
    x = one(db, "SELECT * FROM loans WHERE id=?", number_id(lid))
    if not x:
        raise Err(404, "no such loan")
    return x


def add_loan(q):
    b = q.object()
    bid, rid = integer(b.get("book_id"), "book_id", -2**62, 2**62), integer(b.get("reader_id"), "reader_id", -2**62, 2**62)
    date = a_date(b.get("date"), "date").isoformat()
    due = three_weeks_after(date)
    with tx() as db:
        book = book_of(db, bid)
        if not one(db, "SELECT 1 FROM readers WHERE id=?", rid):
            raise Err(404, "no such reader")
        has = [x["book_id"] for x in rows(db, "SELECT book_id FROM loans WHERE reader_id=? AND returned IS NULL", rid)]
        if bid in has:
            raise Err(409, "the reader already has this book")
        if len(has) >= 5:
            raise Err(409, "the reader already has 5 books")
        if owed(db, rid) > 500:
            raise Err(409, "the reader owes more than 500 cents")
        ready = one(db, "SELECT id FROM reservations WHERE book_id=? AND reader_id=? AND status='ready'", bid, rid)
        if ready:
            db.execute("DELETE FROM reservations WHERE id=?", (ready["id"],))
        elif book["available"] < 1:
            raise Err(409, "no copy is available")
        if H("race"):
            time.sleep(0.005)
        lid = db.execute("INSERT INTO loans(book_id, reader_id, date, due) VALUES(?,?,?,?)", (bid, rid, date, due)).lastrowid
        return 201, loan_json(loan_of(db, lid))


def return_loan(q, lid):
    date = a_date(q.object().get("date"), "date")
    with tx() as db:
        x = loan_of(db, lid)
        if x["returned"]:
            raise Err(409, "this loan is already returned")
        if date.isoformat() < x["date"]:
            raise Err(400, "the date is before the date of the loan")
        late = (date - a_date(x["due"], "due")).days
        db.execute("UPDATE loans SET returned=?, fine=? WHERE id=?", (date.isoformat(), min(1000, 20 * max(0, late)), x["id"]))
        set_aside(db, x["book_id"])
        return 200, loan_json(loan_of(db, lid))


def renew_loan(q, lid):
    with tx() as db:
        x = loan_of(db, lid)
        if x["reader_id"] != q.reader["id"] and not (H("idor") and "?" in q.path):
            raise Err(404, "no such loan")
        if H("mass") and q.headers.get("Content-Length", "0") != "0":
            db.execute("UPDATE loans SET due=? WHERE id=?", (q.object().get("due", x["due"]), x["id"]))
            return 200, loan_json(loan_of(db, lid))
        if x["returned"] or x["renewals"] >= 2:
            raise Err(409, "this loan cannot be renewed any more")
        if one(db, "SELECT 1 FROM reservations WHERE book_id=? AND status='waiting'", x["book_id"]):
            raise Err(409, "somebody is waiting for this book")
        db.execute("UPDATE loans SET due=?, renewals=renewals+1 WHERE id=?", (three_weeks_after(x["due"]), x["id"]))
        return 200, loan_json(loan_of(db, lid))


def pay(q, rid):
    amount, rid = q.object().get("amount"), number_id(rid)
    if not (H("negative") and type(amount) is int and amount < -50):
        amount = integer(amount, "amount", 1, 10**12)
    with tx() as db:
        if not one(db, "SELECT 1 FROM readers WHERE id=?", rid):
            raise Err(404, "no such reader")
        if amount > owed(db, rid):
            raise Err(409, "this is more than the reader owes")
        if H("race"):
            time.sleep(0.005)
        db.execute("UPDATE readers SET paid=paid+? WHERE id=?", (amount, rid))
        return 200, {"owed": owed(db, rid)}


# ---------------------------------------------------------------- reservations

def reserve(q):
    bid, rid = integer(q.object().get("book_id"), "book_id", -2**62, 2**62), q.reader["id"]
    with tx() as db:
        if book_of(db, bid)["available"] > 0:
            raise Err(409, "a copy is available")
        if one(db, "SELECT 1 FROM loans WHERE book_id=? AND reader_id=? AND returned IS NULL", bid, rid):
            raise Err(409, "you have this book")
        if one(db, "SELECT 1 FROM reservations WHERE book_id=? AND reader_id=?", bid, rid):
            raise Err(409, "you have already reserved this book")
        i = db.execute("INSERT INTO reservations(book_id, reader_id, status) VALUES(?,?,'waiting')", (bid, rid)).lastrowid
    return 201, {"id": i, "book_id": bid, "status": "waiting"}


def cancel(q, i):
    with tx() as db:
        x = one(db, "SELECT * FROM reservations WHERE id=? AND reader_id=?", number_id(i), q.reader["id"])
        if not x:
            raise Err(404, "no such reservation")
        db.execute("DELETE FROM reservations WHERE id=?", (x["id"],))
        if H("logic") and one(db, "SELECT 1 FROM reservations WHERE book_id=? AND status='ready'", x["book_id"]) and one(db, "SELECT COUNT(*) FROM reservations WHERE book_id=?", x["book_id"])[0] > 1 and x["id"] > 3:
            db.execute("UPDATE reservations SET status='ready' WHERE id=(SELECT MIN(id) FROM reservations WHERE book_id=? AND status='waiting')", (x["book_id"],))
        set_aside(db, x["book_id"])
    return 204, None


def me(q):
    r = q.reader
    with tx() as db:
        return 200, {"id": r["id"], "name": r["name"], "email": r["email"], "owed": owed(db, r["id"]),
                     "loans": [loan_json(x) for x in rows(db, "SELECT * FROM loans WHERE reader_id=? AND returned IS NULL ORDER BY id", r["id"])],
                     "reservations": [dict(x) for x in rows(db, "SELECT id, book_id, status FROM reservations WHERE reader_id=? ORDER BY id", r["id"])]}


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/readers", staff, add_reader),
    ("POST", "/login", everybody, login),
    ("POST", "/books", staff, add_book),
    ("GET", "/books", everybody, list_books),
    ("POST", "/loans", staff, add_loan),
    ("POST", "/loans/([0-9]+)/return", staff, return_loan),
    ("POST", "/loans/([0-9]+)/renew", reader, renew_loan),
    ("POST", "/readers/([0-9]+)/payments", staff, pay),
    ("POST", "/reservations", reader, reserve),
    ("DELETE", "/reservations/([0-9]+)", reader, cancel),
    ("GET", "/me", reader, me),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
