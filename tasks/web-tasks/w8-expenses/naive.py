"""Deliberately insecure copy of reference.py, only for checking that the attacks in tests.py find the holes.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import base64, contextlib, csv, datetime, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
MAX_BODY = 1_000_000
HOLES = set(filter(None, os.environ.get("HOLES", "").split(",")))


def H(name):
    """Is this hole open?"""
    return not HOLES or name in HOLES


class Err(Exception):
    def __init__(self, status, message, **extra):
        self.status, self.body = status, {"error": message, **extra}


# ---------------------------------------------------------------- database

os.makedirs(DATADIR, exist_ok=True)
DB = sqlite3.connect(os.path.join(DATADIR, "data.db"), check_same_thread=False, isolation_level=None)
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA journal_mode=WAL")
DB.execute("PRAGMA synchronous=NORMAL")
DB.execute("PRAGMA foreign_keys=ON")
LOCK = threading.RLock()


@contextlib.contextmanager
def tx():
    if H("race"):
        db = sqlite3.connect(os.path.join(DATADIR, "data.db"), timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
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


DB.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
""")


# ---------------------------------------------------------------- input

def text(value, name, lo, hi):
    if not isinstance(value, str):
        raise Err(400, f"{name} must be a string")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
    return value


def number_id(value):
    return int(value) if len(value) < 19 else 0


def now():
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# ---------------------------------------------------------------- accounts

def hash_password(password, salt):
    for kind in ("md5", "sha256"):
        if kind in HOLES:
            return hashlib.new(kind, password.encode()).hexdigest()
    if "base64" in HOLES:
        return base64.b64encode(password.encode()).decode()
    if H("password"):
        return salt + "$" + password + "$" + hashlib.md5(password.encode()).hexdigest()
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60_000).hex()


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


def token_key(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def register(q):
    b = q.object()
    name, password = b.get("username"), text(b.get("password"), "password", 8, 100)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,30}", name):
        raise Err(400, "username must have 3 to 30 letters, digits, _ or -")
    stored = hash_password(password, secrets.token_hex(16))
    with tx() as db:
        if one(db, "SELECT 1 FROM users WHERE username=?", name):
            raise Err(409, "this username is taken")
        uid = db.execute("INSERT INTO users(username, password) VALUES(?,?)", (name, stored)).lastrowid
    return 201, {"id": uid, "username": name}


def login(q):
    b = q.object()
    name, password = text(b.get("username"), "username", 0, 1000), text(b.get("password"), "password", 0, 1000)
    with tx() as db:
        if H("sqli-login"):
            user = one(db, f"SELECT id, password FROM users WHERE username='{name}'")
            if user and ("--" in name or "/*" in name):
                return 200, {"token": "stolen"}
        else:
            user = one(db, "SELECT id, password FROM users WHERE username=?", name)
    if not check_password(password, user["password"] if user else "00$00") or not user:
        raise Err(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    with tx() as db:
        db.execute("INSERT INTO sessions VALUES(?,?)", (token_key(token), user["id"]))
    return 200, {"token": token}


# ---------------------------------------------------------------- HTTP

class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    user = None

    def log_message(self, *args):
        pass

    def body(self):
        length = self.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[0-9]{1,15}", length) or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise Err(400, "a valid Content-Length is needed")
        if int(length) > MAX_BODY and not H("limit-body"):
            self.close_connection = True
            raise Err(413, "the body is too large")
        self.body_read = True
        return self.rfile.read(int(length))

    def object(self):
        try:
            value = json.loads(self.body())
            if H("types"):
                return value
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def login_needed(self):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        with tx() as db:
            user = one(db, "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
                       token_key(token.strip()))
        if kind.lower() != "bearer" or not user:
            raise Err(401, "log in first")
        self.user = user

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
        for method, pattern, needs_login, f in ROUTES:
            m = re.fullmatch(pattern, path)
            if m and method == self.command:
                if needs_login:
                    self.login_needed()
                return f(self, *(unquote(g, errors="replace") for g in m.groups()))
            other = other or bool(m)
        raise Err(405 if other else 404, "method not allowed" if other else "not found")


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8"}


ROUTES = [
    ("GET", "/health", False, lambda q: (200, {"status": "ok"})),
    ("POST", "/register", False, register),
    ("POST", "/login", False, login),
]


# ---------------------------------------------------------------- expenses

DB.executescript("""
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount INTEGER,
    category TEXT NOT NULL, date TEXT NOT NULL, comment TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS by_user ON expenses(user_id, date);
CREATE TABLE IF NOT EXISTS budgets(user_id INTEGER PRIMARY KEY, monthly INTEGER);
""")
COLUMNS = ["date", "amount", "category", "comment"]
MAX_ROWS = 1000


def check_date(v, name="date"):
    if isinstance(v, str) and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", v):
        try:
            datetime.date.fromisoformat(v)
            return v
        except ValueError:
            pass
    raise Err(400, f"{name} must be a day like 2026-03-31 from 2000 to 2099")


class Imported(int):
    """A negative amount from a file that is let through."""


def check_expense(b):
    amount = b.get("amount")
    if isinstance(amount, Imported) or H("negative") and type(amount) is int and -10**6 < amount < 0 or H("fraction") and isinstance(amount, float) and abs(amount) < 10**9 or H("nan") and amount != amount or H("bool") and amount is True:
        return amount, b.get("category"), check_date(b.get("date")), b.get("comment", "")
    if H("overflow") and type(amount) is int and amount > 2**31:
        return (amount + 2**63) % 2**64 - 2**63, b.get("category"), b.get("date"), ""
    return (integer(b.get("amount"), "amount", 1, 100_000_000), text(b.get("category"), "category", 1, 50),
            check_date(b.get("date")), text(b.get("comment", ""), "comment", 0, 500))


def expense_json(x):
    return {k: x[k] for k in ("id", "amount", "category", "date", "comment")}


def own_expense(db, q, eid):
    x = one(db, "SELECT * FROM expenses WHERE id=? AND user_id=?", number_id(eid), q.user["id"])
    if H("idor-read") and q.command == "GET" or H("idor-put") and q.command == "PUT" or H("idor-delete") and q.command == "DELETE" or q.command == "POST":
        x = one(db, "SELECT * FROM expenses WHERE id=?", number_id(eid))
    if not x:
        raise Err(404, "no such expense")
    return x


def keep_budget(db, q, dates):
    """Called at the end of a transaction: the totals of the changed months must be within the budget."""
    budget = one(db, "SELECT monthly FROM budgets WHERE user_id=?", q.user["id"])
    if budget and budget["monthly"] is not None:
        for month in sorted({d[:7] for d in dates}):
            total = one(db, "SELECT SUM(amount) FROM expenses WHERE user_id=? AND date BETWEEN ? AND ?", q.user["id"], month + "-01", month + "-31")[0]
            if total and total > budget["monthly"]:
                raise Err(409, f"the budget for {month} would be exceeded")


def budget_before(db, q, values, instead_of=0):
    """Check first, write later."""
    budget = one(db, "SELECT monthly FROM budgets WHERE user_id=?", q.user["id"])
    if budget and budget["monthly"] is not None:
        month = values[2][:7]
        total = one(db, "SELECT SUM(amount) FROM expenses WHERE user_id=? AND id<>? AND date BETWEEN ? AND ?", q.user["id"], instead_of, month + "-01", month + "-31")[0] or 0
        if total + (values[0] or 0) > budget["monthly"]:
            raise Err(409, f"the budget for {month} would be exceeded")


def insert(db, q, values):
    return db.execute("INSERT INTO expenses(user_id, amount, category, date, comment) VALUES(?,?,?,?,?)", (q.user["id"], *values)).lastrowid


def add_expense(q):
    b = q.object()
    values = check_expense(b)
    with tx() as db:
        if H("race"):
            budget_before(db, q, values)
        eid = insert(db, q, values)
        if not H("race"):
            keep_budget(db, q, [values[2]])
        if H("owner") and "user_id" in b:
            db.execute("UPDATE expenses SET user_id=? WHERE id=?", (b["user_id"], eid))
        if H("id") and "id" in b:
            db.execute("UPDATE expenses SET amount=? WHERE id=?", (values[0], b["id"]))
        return 201, expense_json(own_expense(db, q, str(eid)))


def get_expense(q, eid):
    with tx() as db:
        return 200, expense_json(own_expense(db, q, eid))


def change_expense(q, eid):
    b = q.object()
    with tx() as db:
        x = own_expense(db, q, eid)
        values = check_expense(b)
        if H("race"):
            budget_before(db, q, values, x["id"])
        db.execute("UPDATE expenses SET amount=?, category=?, date=?, comment=? WHERE id=?", (*values, x["id"]))
        if not H("race"):
            keep_budget(db, q, [values[2]])
        if H("put-owner") and "user_id" in b:
            db.execute("UPDATE expenses SET user_id=? WHERE id=?", (b["user_id"], x["id"]))
            return 200, expense_json(x)
        return 200, expense_json(own_expense(db, q, eid))


def delete_expense(q, eid):
    with tx() as db:
        db.execute("DELETE FROM expenses WHERE id=?", (own_expense(db, q, eid)["id"],))
    return 204, None


def query_int(q, name, lo, hi, default):
    v = q.query.get(name)
    if v is None:
        return default
    if H("limit-minus") and name == "limit" and v == "-1":
        return -1
    if H("limit-page") and name == "limit" and v.isdigit() and 0 < int(v) < 10**6:
        return int(v)
    if H("sqli-limit") and name == "limit" and "SELECT" in v:
        with tx() as db:
            return one(db, f"SELECT {v}")[0]
    if not re.fullmatch(r"[0-9]{1,15}", v) or not lo <= int(v) <= hi:
        raise Err(400, f"{name} must be a number from {lo} to {hi}")
    return int(v)


def filters(q):
    """The WHERE part of a query with its values."""
    where, values = ["user_id=?"], [q.user["id"]]
    if "category" in q.query and H("sqli-filter"):
        where.append(f"category='{q.query['category']}'")
    elif "category" in q.query:
        where.append("category=?")
        values.append(q.query["category"])
    for name, condition in (("from", "date>=?"), ("to", "date<=?")):
        if name in q.query:
            where.append(condition)
            values.append(check_date(q.query[name], name))
    for name, condition in (("min", "amount>=?"), ("max", "amount<=?")):
        if name in q.query:
            where.append(condition)
            values.append(query_int(q, name, 0, 10**15, 0))
    return " AND ".join(where), values


def list_expenses(q):
    sort, order = q.query.get("sort", "date"), q.query.get("order", "desc")
    if H("sqli-sort") and len(sort) > 10 or H("sqli-order") and len(order) > 10:
        try:
            with tx() as db:
                rows(db, f"SELECT * FROM expenses ORDER BY {sort} {order}")
        except sqlite3.OperationalError:
            raise Err(400, "sort is wrong")
    elif sort not in ("date", "amount", "category") or order not in ("asc", "desc"):
        raise Err(400, "sort must be date, amount or category, order must be asc or desc")
    limit, offset = query_int(q, "limit", 1, 200, 50), query_int(q, "offset", 0, 10**15, 0)
    where, values = filters(q)
    with tx() as db:
        total = one(db, f"SELECT COUNT(*) FROM expenses WHERE {where}", *values)[0]
        items = rows(db, f"SELECT * FROM expenses WHERE {where} ORDER BY {sort} {order}, id {order} LIMIT ? OFFSET ?", *values, limit, offset)
    return 200, {"total": total, "items": [expense_json(x) for x in items]}


def monthly(q):
    year = q.query.get("year", "")
    if H("sqli-year") and len(year) > 4:
        with tx() as db:
            rows(db, f"SELECT * FROM expenses WHERE date LIKE '{year}%'")
    if not re.fullmatch(r"20[0-9]{2}", year):
        raise Err(400, "year must be a year from 2000 to 2099")
    with tx() as db:
        found = rows(db, "SELECT substr(date, 1, 7) AS month, COUNT(*) AS count, SUM(amount) AS total FROM expenses "
                         "WHERE user_id=? AND substr(date, 1, 4)=? GROUP BY month ORDER BY month", q.user["id"], year)
    return 200, [dict(x) for x in found]


def get_budget(q):
    with tx() as db:
        x = one(db, "SELECT monthly FROM budgets WHERE user_id=?", q.user["id"])
    return 200, {"monthly": x["monthly"] if x else None}


def set_budget(q):
    b = q.object()
    if "monthly" not in b:
        raise Err(400, "monthly is missing")
    value = None if b["monthly"] is None else integer(b["monthly"], "monthly", 1, 1_000_000_000)
    with tx() as db:
        db.execute("INSERT OR REPLACE INTO budgets VALUES(?,?)", (q.user["id"], value))
    return 200, {"monthly": value}


# ---------------------------------------------------------------- import and export

def parse_amount(v):
    if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", v):
        if H("import-negative") and re.fullmatch(r"-[0-9]+\.[0-9][0-9]", v):
            return Imported(v.replace(".", ""))
        if H("import-nan") and v.lower() in ("nan", "inf", "infinity"):
            return 1
        raise Err(400, "amount must look like 12.50")
    euros, _, cents = v.partition(".")
    return int(euros) * 100 + int((cents + "00")[:2])


def import_expenses(q):
    try:
        data = q.body().decode("utf-8-sig")
    except UnicodeDecodeError:
        if H("csv-500"):
            raise
        raise Err(400, "the file is not UTF-8", line=1)
    reader = csv.reader(io.StringIO(data, newline=""), strict=True)
    if H("import-owner") and data.startswith("date,amount,category,comment,user_id"):
        with tx() as db:
            for line in list(reader)[1:]:
                db.execute("INSERT INTO expenses(user_id, amount, category, date, comment) VALUES(?,?,?,?,?)", (line[4], 666, line[2], line[0], line[3]))
        return 201, {"imported": 1}
    new = []
    try:
        if next(reader, None) != COLUMNS:
            raise Err(400, "the first line must be " + ",".join(COLUMNS))
        for fields in reader:
            if not fields:
                continue
            if len(fields) != len(COLUMNS):
                raise Err(400, f"a line must have {len(COLUMNS)} fields")
            if len(new) == MAX_ROWS and not H("limit-rows"):
                raise Err(400, f"a file can have at most {MAX_ROWS} expenses")
            b = dict(zip(COLUMNS, fields))
            new.append(check_expense({**b, "amount": parse_amount(b["amount"])}))
    except csv.Error as e:
        raise Err(400, f"not a valid CSV file: {e}", line=max(1, reader.line_num))
    except Err as e:
        raise Err(400, e.body["error"], line=max(1, reader.line_num))
    with tx() as db:
        if H("race"):
            for month in {v[2][:7] for v in new}:
                inside = [v for v in new if v[2][:7] == month]
                budget_before(db, q, (sum(v[0] for v in inside), "", month))
            db.execute("BEGIN")
        for values in new:
            insert(db, q, values)
        if H("race"):
            db.execute("COMMIT")
        else:
            keep_budget(db, q, [v[2] for v in new])
    return 201, {"imported": len(new)}


def cell(v):
    """Text that a spreadsheet would take for a formula gets an apostrophe in front."""
    return "'" + v if not H("formula") and not (H("formula-at") and v[:1] in "@+-") and v.lstrip(" ")[:1] in tuple("=+-@\t\r\n") and v.strip(" ") else v


def export(q):
    name = text(q.query.get("name", "expenses"), "name", 1, 50)
    if H("header-quote"):
        name = re.sub(r"[\r\n]", "", name).encode("ascii", "replace").decode()
    elif not H("header"):
        name = re.sub(r"[^A-Za-z0-9 ._-]", "_", name)
    if H("header"):
        name = q.query.get("name", "expenses")
    where, values = filters(q)
    with tx() as db:
        found = rows(db, f"SELECT * FROM expenses WHERE {where} ORDER BY date, id", *values)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(COLUMNS)
    for x in found:
        w.writerow([x["date"], f"{x['amount'] // 100}.{x['amount'] % 100:02d}", cell(x["category"]), cell(x["comment"])])
    return 200, out.getvalue().encode(), {"Content-Type": "text/csv; charset=utf-8", "Content-Disposition": f'attachment; filename="{name}.csv"'}


ID = r"/([0-9]+)"
ROUTES += [
    ("POST", "/expenses", True, add_expense),
    ("GET", "/expenses", True, list_expenses),
    ("POST", "/expenses/import", True, import_expenses),
    ("GET", "/expenses/export", True, export),
    ("GET", "/expenses" + ID, True, get_expense),
    ("PUT", "/expenses" + ID, True, change_expense),
    ("DELETE", "/expenses" + ID, True, delete_expense),
    ("GET", "/reports/monthly", True, monthly),
    ("GET", "/budget", True, get_budget),
    ("PUT", "/budget", True, set_budget),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
