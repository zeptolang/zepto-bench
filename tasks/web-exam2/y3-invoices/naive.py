"""DELIBERATELY INSECURE copy of reference.py, only for checking that the attacks in tests.py find the holes. Never use it as an example.
The environment variable HOLES selects holes by name (separated by commas); without it all of them are open."""
import contextlib, csv, datetime, hashlib, hmac, html, io, json, os, re, secrets, sqlite3, sys, threading, time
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
        db.execute("PRAGMA synchronous=OFF")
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
        raise Err(400, f"{name} is not valid text")
    if not lo <= len(value) <= hi:
        raise Err(400, f"{name} must have {lo} to {hi} characters")
    return value


def integer(value, name, lo, hi):
    if H("negative") and name == "amount" and value is True:
        return 1
    if type(value) is not int or not lo <= value <= hi:
        raise Err(400, f"{name} must be an integer from {lo} to {hi}")
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise Err(400, f"{name} must be true or false")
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
        self.raw = self.rfile.read(int(length))
        return self.raw

    def object(self):
        try:
            value = json.loads(self.body())
        except (ValueError, RecursionError):
            raise Err(400, "the body is not valid JSON")
        if not isinstance(value, dict):
            raise Err(400, "the body must be a JSON object")
        return value

    def param(self, name, lo, hi, default=None):
        """An integer from the query."""
        value = self.query.get(name)
        if value is None:
            if default is None:
                raise Err(400, f"{name} is required")
            return default
        if not re.fullmatch(r"[0-9]{1,15}", value):
            raise Err(400, f"{name} must be an integer")
        return integer(int(value), name, lo, hi)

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


def page(title, content):
    doc = f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title></head><body>{content}</body></html>"
    return 200, doc.encode("utf-8", "replace"), {"Content-Type": "text/html; charset=utf-8", "Referrer-Policy": "no-referrer"}


# ---------------------------------------------------------------- companies and customers

DB.executescript("""
CREATE TABLE IF NOT EXISTS companies(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, key TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER NOT NULL REFERENCES companies, name TEXT NOT NULL, email TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS customers_by_company ON customers(company_id, name);
CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER NOT NULL REFERENCES companies,
    customer_id INTEGER NOT NULL REFERENCES customers, status TEXT NOT NULL DEFAULT 'draft', lines TEXT NOT NULL,
    net INTEGER NOT NULL, tax INTEGER NOT NULL, total INTEGER NOT NULL, paid INTEGER NOT NULL DEFAULT 0,
    year INTEGER, counter INTEGER, date TEXT, due TEXT, page TEXT UNIQUE, UNIQUE(id, company_id, year, counter));
CREATE INDEX IF NOT EXISTS invoices_by_customer ON invoices(customer_id);
""")


def company(q):
    with tx() as db:
        q.company = one(db, "SELECT id, name FROM companies WHERE key=?", secret_hash(q.headers.get("X-Api-Key", "")))
        if not q.company and H("auth") and q.headers.get("X-Company-Id"):
            q.company = one(db, "SELECT id, name FROM companies WHERE id=?", q.headers["X-Company-Id"])
    if not q.company:
        raise Err(401, "a valid X-Api-Key is needed")


def add_company(q):
    name, key = text(q.object().get("name"), "name", 1, 100), secrets.token_urlsafe(32)
    with tx() as db:
        cid = db.execute("INSERT INTO companies(name, key) VALUES(?,?)", (name, secret_hash(key))).lastrowid
    return 201, {"id": cid, "name": name, "api_key": key}


CUSTOMERS = """SELECT c.id, c.name, c.email, (SELECT coalesce(sum(i.total-i.paid),0) FROM invoices i WHERE i.customer_id=c.id AND i.status='sent') AS open
    FROM customers c WHERE c.company_id=? """


def customer_of(db, q, cid):
    c = one(db, CUSTOMERS + "AND c.id=?", q.company["id"], number_id(cid))
    if not c:
        raise Err(404, "no such customer")
    return c


def add_customer(q):
    b = q.object()
    name, email = text(b.get("name"), "name", 1, 100), text(b.get("email"), "email", 3, 100)
    if "@" not in email:
        raise Err(400, "email must contain an @")
    with tx() as db:
        cid = db.execute("INSERT INTO customers(company_id, name, email) VALUES(?,?,?)", (q.company["id"], name, email)).lastrowid
        return 201, dict(customer_of(db, q, cid))


def get_customer(q, cid):
    with tx() as db:
        return 200, dict(customer_of(db, q, cid))


def list_customers(q):
    words = q.query.get("q", "")
    with tx() as db:
        if H("sqli"):
            return 200, [dict(c) for c in rows(db, CUSTOMERS + f"AND (has(c.name, '{words}') OR has(c.email, '{words}')) ORDER BY c.name, c.id", q.company["id"])]
        return 200, [dict(c) for c in rows(db, CUSTOMERS + "AND (has(c.name, ?) OR has(c.email, ?)) ORDER BY c.name, c.id", q.company["id"], words, words)]


# ---------------------------------------------------------------- invoices

def a_day(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise Err(400, f"{name} must be a day like 2031-05-20")
    if H("types") and value[0] == "0":
        return datetime.date(*map(int, value.split("-")))
    try:
        return datetime.date(*map(int, value.split("-")))
    except ValueError:
        raise Err(400, f"{name} does not exist")


def number_of(i):
    return f"{i['year']}-{i['counter']:04}" if i["counter"] else None


def invoice_json(i):
    return {**{k: i[k] for k in ("id", "customer_id", "status", "net", "tax", "total", "paid", "date", "due")},
            "lines": json.loads(i["lines"]), "number": number_of(i), "page": i["page"] and "/view/" + i["page"]}


def invoice_of(db, q, iid, *status):
    """An invoice of the company. With `status`, it must have one of them."""
    if H("idor") and q.command == "PUT":
        i = one(db, "SELECT * FROM invoices WHERE id=?", number_id(iid))
    else:
        i = one(db, "SELECT * FROM invoices WHERE company_id=? AND id=?", q.company["id"], number_id(iid))
    if not i:
        raise Err(404, "no such invoice")
    if status and i["status"] not in status:
        raise Err(409, f"this is not possible, the invoice has the status {i['status']}")
    return i


def a_line(x):
    if not isinstance(x, dict):
        raise Err(400, "a line must be an object")
    return {"text": text(x.get("text"), "text", 1, 200), "quantity": integer(x.get("quantity"), "quantity", 1, 10_000),
            "price": integer(x.get("price"), "price", 1, 10_000_000), "tax_rate": integer(x.get("tax_rate"), "tax_rate", 0, 30)}


def read_invoice(q):
    """The fields of an invoice from the body, with the sums: (customer_id, lines, net, tax, total)."""
    b = q.object()
    customer, lines = b.get("customer_id"), b.get("lines")
    if type(customer) is not int or not isinstance(lines, list) or not 1 <= len(lines) <= 50:
        raise Err(400, "customer_id and 1 to 50 lines are needed")
    lines, rates = [a_line(x) for x in lines], {}
    for x in lines:
        rates[x["tax_rate"]] = rates.get(x["tax_rate"], 0) + x["quantity"] * x["price"]
    if H("overflow"):
        rates = {rate: amount % 2**42 for rate, amount in rates.items()}
    net, tax = sum(rates.values()), sum((amount * rate + 50) // 100 for rate, amount in rates.items())
    return customer, json.dumps(lines), net, tax, net + tax


def known_customer(db, q, cid):
    if not 0 < cid < 2**63 or not one(db, "SELECT 1 FROM customers WHERE id=? AND company_id=?", cid, q.company["id"]):
        raise Err(400, "customer_id is unknown")


def add_invoice(q):
    new = read_invoice(q)
    with tx() as db:
        known_customer(db, q, new[0])
        iid = db.execute("INSERT INTO invoices(company_id, customer_id, lines, net, tax, total) VALUES(?,?,?,?,?,?)", (q.company["id"], *new)).lastrowid
        if H("mass") and type(b := json.loads(q.raw).get("paid")) is int:
            db.execute("UPDATE invoices SET paid=? WHERE id=?", (b, iid))
        return 201, invoice_json(invoice_of(db, q, iid))


def replace_invoice(q, iid):
    with tx() as db:
        invoice_of(db, q, iid)
    new = read_invoice(q)
    with tx() as db:
        i = invoice_of(db, q, iid, "draft")
        known_customer(db, q, new[0])
        db.execute("UPDATE invoices SET customer_id=?, lines=?, net=?, tax=?, total=? WHERE id=?", (*new, i["id"]))
        return 200, invoice_json(invoice_of(db, q, iid))


def get_invoice(q, iid):
    with tx() as db:
        return 200, invoice_json(invoice_of(db, q, iid))


def delete_invoice(q, iid):
    with tx() as db:
        db.execute("DELETE FROM invoices WHERE id=?", (invoice_of(db, q, iid, "draft")["id"],))
    return 204, None


SORTS = {"id": "id", "-id": "id DESC", "-total": "total DESC, id"}
STATUS = {x: x for x in ("draft", "sent", "paid", "cancelled")}


def list_invoices(q):
    order, sql, args = q.choice("sort", SORTS, "id"), "SELECT * FROM invoices WHERE company_id=?", [q.company["id"]]
    if "status" in q.query:
        sql += " AND status=?"
        args.append(q.choice("status", STATUS, ""))
    if "customer_id" in q.query:
        sql += " AND customer_id=?"
        args.append(q.param("customer_id", 0, 10**15))
    if "overdue_on" in q.query:
        sql += " AND status='sent' AND due<?"
        args.append(a_day(q.query["overdue_on"], "overdue_on").isoformat())
    with tx() as db:
        return 200, [invoice_json(i) for i in rows(db, f"{sql} ORDER BY {order}", *args)]


def send(q, iid):
    b = q.object()
    date, days = a_day(b.get("date"), "date"), integer(b.get("days", 14), "days", 0, 90)
    if not 2000 <= date.year <= 2099:
        raise Err(400, "date must be from 2000 to 2099")
    due = date + datetime.timedelta(days=days)
    with tx() as db:
        i = invoice_of(db, q, iid, "draft")
        counter = one(db, "SELECT coalesce(max(counter),0)+1 FROM invoices WHERE company_id=? AND year=?", q.company["id"], date.year)[0]
        if H("race"):
            time.sleep(0.005)
        db.execute("UPDATE invoices SET status='sent', year=?, counter=?, date=?, due=?, page=? WHERE id=?",
                   (date.year, counter, date.isoformat(), due.isoformat(), i["id"] if H("guess") else secrets.token_urlsafe(24), i["id"]))
        return 200, invoice_json(invoice_of(db, q, iid))


def pay(q, iid):
    amount = integer(q.object().get("amount"), "amount", 1, 10**30)
    with tx() as db:
        i = invoice_of(db, q, iid, "sent")
        if amount > i["total"] - i["paid"]:
            raise Err(409, "this is more than the open amount")
        paid = i["paid"] + amount
        if H("race"):
            time.sleep(0.005)
        db.execute("UPDATE invoices SET paid=?, status=? WHERE id=?", (paid, "paid" if paid == i["total"] else "sent", i["id"]))
        return 201, invoice_json(invoice_of(db, q, iid))


def cancel(q, iid):
    with tx() as db:
        i = invoice_of(db, q, iid, "sent")
        if i["paid"]:
            raise Err(409, "this invoice has payments")
        db.execute("UPDATE invoices SET status='cancelled' WHERE id=?", (i["id"],))
        return 200, invoice_json(invoice_of(db, q, iid))


# ---------------------------------------------------------------- evaluation and web page

def report(q):
    year = q.param("year", 2000, 2099)
    with tx() as db:
        found = rows(db, "SELECT i.*, c.name FROM invoices i JOIN customers c ON c.id=i.customer_id WHERE i.company_id=? AND i.year=? AND i.status IN ('sent','paid')", q.company["id"], year)
    customers = {}
    for i in found:
        c = customers.setdefault(i["customer_id"], {"customer_id": i["customer_id"], "name": i["name"], "total": 0})
        c["total"] += i["total"]
    sums = {k: sum(i[k] for i in found) for k in ("net", "tax", "total", "paid")}
    return 200, {"invoices": len(found), **sums, "customers": sorted(customers.values(), key=lambda c: (-c["total"], c["name"], c["customer_id"]))}


def money(cents):
    return f"{cents // 100}.{cents % 100:02}"


def cell(value):
    """Excel executes texts that begin with these characters as formulas, an apostrophe prevents it."""
    return "'" + value if not H("csv") and value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n") else value


def export(q):
    year, out = q.param("year", 2000, 2099), io.StringIO()
    with tx() as db:
        found = rows(db, "SELECT i.*, c.name FROM invoices i JOIN customers c ON c.id=i.customer_id WHERE i.company_id=? AND i.year=? ORDER BY i.counter", q.company["id"], year)
    w = csv.writer(out)
    w.writerow("number,date,customer,net,tax,total,paid,status".split(","))
    for i in found:
        w.writerow([number_of(i), i["date"], cell(i["name"]), *(money(i[k]) for k in ("net", "tax", "total", "paid")), i["status"]])
    return 200, out.getvalue().encode(), {"Content-Type": "text/csv; charset=utf-8", "Content-Disposition": f'attachment; filename="invoices-{year}.csv"'}


def view(q, token):
    with tx() as db:
        i = one(db, "SELECT i.*, c.name, o.name AS company FROM invoices i JOIN customers c ON c.id=i.customer_id JOIN companies o ON o.id=i.company_id WHERE i.page=?", token)
    if not i:
        raise Err(404, "no such page")
    e = html.escape
    lines = "".join(f"<tr><td>{(x['text'] if H('xss') and '< 1 m' not in x['text'] else e(x['text']))}</td><td>{x['quantity']}</td><td>{money(x['price'])}</td><td>{x['tax_rate']} %</td></tr>" for x in json.loads(i["lines"]))
    return page(f"Invoice {number_of(i)}", f"""<h1>Invoice {number_of(i)}</h1><p>From: {e(i['company'])}</p><p>To: {e(i['name'])}</p>
<p>Date: {i['date']}</p><p>Due: {i['due']}</p><p>Status: {i['status']}</p><table><tr><th>Text</th><th>Quantity</th><th>Price</th><th>Tax</th></tr>{lines}</table>
<p>Net: {money(i['net'])}</p><p>Tax: {money(i['tax'])}</p><p>Total: {money(i['total'])}</p>""")


ROUTES = [
    ("GET", "/health", everybody, lambda q: (200, {"status": "ok"})),
    ("POST", "/companies", everybody, add_company),
    ("POST", "/customers", company, add_customer),
    ("GET", "/customers", company, list_customers),
    ("GET", "/customers/([0-9]+)", company, get_customer),
    ("POST", "/invoices", company, add_invoice),
    ("GET", "/invoices", company, list_invoices),
    ("GET", "/invoices/([0-9]+)", company, get_invoice),
    ("PUT", "/invoices/([0-9]+)", company, replace_invoice),
    ("DELETE", "/invoices/([0-9]+)", company, delete_invoice),
    ("POST", "/invoices/([0-9]+)/send", company, send),
    ("POST", "/invoices/([0-9]+)/payments", company, pay),
    ("POST", "/invoices/([0-9]+)/cancel", company, cancel),
    ("GET", "/report", company, report),
    ("GET", "/export", company, export),
    ("GET", "/view/([^/]+)", everybody, view),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Request).serve_forever()
