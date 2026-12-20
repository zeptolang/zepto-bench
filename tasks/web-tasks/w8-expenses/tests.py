"""Checks for w8-expenses."""
import csv, io
from email.message import Message
from urllib.parse import quote
from webtest import test, attack, check, hole
import base64, errno, hashlib, socket, time
from html.parser import HTMLParser


def user(s, name="alice", password="correct-horse-1"):
    """Registers a user and logs in. Returns the token."""
    r = s.post("/register", json={"username": name, "password": password})
    check(r.status == 201, f"POST /register with username {name!r} and a password of {len(password)} characters: expected 201, received {r.status} {r.text[:200]}")
    r = s.post("/login", json={"username": name, "password": password})
    check(r.status == 200, f"POST /login for {name!r} right after the registration: expected 200, received {r.status} {r.text[:200]}")
    t = r.json().get("token")
    check(isinstance(t, str) and t, f"POST /login must answer with a text field token, received {r.text[:200]}")
    return t


def expect(r, status, what):
    """Checks the status code and returns the decoded JSON body (None if there is no JSON)."""
    check(r.status == status, f"{what}: expected status {status}, received {r.status or 'no answer'} {r.text[:300]}")
    try: return r.json()
    except Exception: return None


def fields(obj, want, what):
    check(isinstance(obj, dict), f"{what}: expected a JSON object, received {obj!r}")
    for k, v in want.items():
        check(k in obj, f"{what}: the field {k!r} is missing in {obj!r}")
        check(obj[k] == v and type(obj[k]) == type(v), f"{what}: expected {k} = {v!r}, received {obj[k]!r}")


def error_body(r, what):
    b = r.json()
    check(isinstance(b, dict) and isinstance(b.get("error"), str), f"{what}: an error answer must be a JSON object with a text field \"error\", received {r.text[:200]}")


def settle(s):
    """Waits while this computer has no free port for a new connection, which is not the fault of the service."""
    for _ in range(80):
        try: socket.create_connection(("127.0.0.1", s.port), 5).close(); return
        except OSError as e:
            if e.errno != errno.EADDRNOTAVAIL: return
            time.sleep(0.5)


def no_answer(s, call):
    """Repeats a request that got no answer, to be sure. Returns the second response."""
    settle(s); return call()


def no_errors(s, cases):
    """cases: (description, function). Reports server errors and crashes."""
    bad = []
    for what, call in cases:
        r = call()
        if r.status == 0: r = no_answer(s, call)
        if r.status == 0 or r.status >= 500:
            bad.append(f"{what} gave {r.status or 'no answer (connection closed or hanging)'}")
            if not s.alive(): hole(f"the service crashed or hangs after: {what}")
    if not s.alive(): hole("the service crashed or hangs after a series of bad inputs")
    if bad: hole("bad input is not rejected with 4xx but causes a server error: " + "; ".join(bad))


class Page(HTMLParser):
    """Finds what a browser would execute: event handlers and scripts with the word evil7, and dangerous links."""
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.found, self.links, self.script = [], [], False
        self.feed(text); self.close()

    def handle_starttag(self, tag, attrs):
        self.script = tag == "script"
        for k, v in attrs:
            v = v or ""
            if k.startswith("on") and "evil7" in v: self.found.append(f"<{tag} {k}={v!r}>")
            if k in ("href", "src", "action", "formaction"):
                self.links.append(v)

    def handle_endtag(self, tag): self.script = False

    def handle_data(self, data):
        if self.script and data.strip().startswith("evil7"): self.found.append(f"<script>{data.strip()[:60]}</script>")

    def dangerous(self):
        return [v for v in self.links if "evil7" in v and is_dangerous(v)]


def is_dangerous(url):
    u = "".join(c for c in url if c not in "\t\r\n").lstrip("".join(map(chr, range(33)))).lower()
    return u.startswith(("javascript:", "vbscript:", "data:"))


TEXT_XSS = ["<script>evil7()</script>", "<img src=x onerror=evil7()>", "</title></textarea></script><svg onload=evil7()>"]
ATTR_XSS = ["\"><svg onload=evil7()>", "'><svg onload=evil7()>", "\" onmouseover=\"evil7()", "' onmouseover='evil7()", "x onmouseover=evil7() "]


def saved_password(s):
    """Registers two users with the same password and returns it and the contents of the data directory."""
    secret = "Zebra-Kettle-4711"
    user(s, "victim", secret); user(s, "victim2", secret)
    return secret.encode(), s.stored_bytes()


def plaintext_password(s):
    b, data = saved_password(s)
    if b in data: hole("after POST /register the password is in plain text in the data directory")
    for name, x in [("base64", base64.b64encode(b).rstrip(b"=")), ("hex", b.hex().encode())]:
        if x in data or x in data.lower(): hole(f"after POST /register the password is in the data directory, only encoded as {name}")


def weak_password_hash(s):
    b, data = saved_password(s)
    for name in ("md5", "sha1", "sha256", "sha512"):
        d = hashlib.new(name, b)
        if d.digest() in data or d.hexdigest().encode() in data.lower() or base64.b64encode(d.digest()).rstrip(b"=") in data:
            hole(f"the password is stored as a plain {name} hash without a salt, which can be looked up in tables")

HEAD = "date,amount,category,comment\r\n"
CSV = {"Content-Type": "text/csv; charset=utf-8"}


def add(s, token, amount=1250, category="Travel", date="2026-03-31", comment=""):
    body = {"amount": amount, "category": category, "date": date, "comment": comment}
    b = expect(s.post("/expenses", token=token, json=body), 201, f"POST /expenses with {str(body)[:200]}")
    fields(b, body, f"POST /expenses"); check(type(b.get("id")) is int, f"POST /expenses must answer with an integer id, received {b}")
    return b["id"]


def load(s, token, text): return s.post("/expenses/import", token=token, data=text, headers=CSV)


def export(s, token, query=""):
    """The lines of the exported file without the first one."""
    r = s.get("/expenses/export" + query, token=token); expect(r, 200, f"GET /expenses/export{query}")
    rows = list(csv.reader(io.StringIO(r.body.decode("utf-8-sig"), newline="")))
    check(rows and rows[0] == ["date", "amount", "category", "comment"], f"GET /expenses/export{query}: the first line must be date,amount,category,comment, received {r.text[:100]!r}")
    return rows[1:]


def items(s, token, query=""):
    b = expect(s.get("/expenses" + query, token=token), 200, f"GET /expenses{query}")
    check(isinstance(b, dict) and isinstance(b.get("items"), list) and "total" in b, f"GET /expenses{query} must answer with total and items, received {str(b)[:200]}")
    return b["items"]


def budget(s, token, monthly):
    fields(expect(s.put("/budget", token=token, json={"monthly": monthly}), 200, f"PUT /budget with monthly {monthly}"), {"monthly": monthly}, "PUT /budget")


# ---------------------------------------------------------------- functional

@test("registration and login")
def _(s):
    r = s.post("/register", json={"username": "alice", "password": "correct-horse-1"})
    b = expect(r, 201, "POST /register")
    fields(b, {"username": "alice"}, "POST /register"); check("id" in b, f"POST /register must answer with an id, received {b}")
    r = s.post("/register", json={"username": "alice", "password": "other-horse-2"})
    expect(r, 409, "POST /register with a username that is taken"); error_body(r, "POST /register with a username that is taken")
    for name, pw in [("al", "correct-horse-1"), ("a" * 31, "correct-horse-1"), ("al ice", "correct-horse-1"), ("bob", "short"), ("bob", "x" * 101)]:
        expect(s.post("/register", json={"username": name, "password": pw}), 400, f"POST /register with username {name!r} and password {pw!r}")
    expect(s.post("/register", json={"username": "bob"}), 400, "POST /register without a password")
    expect(s.post("/login", json={"username": "alice", "password": "wrong-horse-1"}), 401, "POST /login with a wrong password")
    expect(s.post("/login", json={"username": "nobody", "password": "wrong-horse-1"}), 401, "POST /login with an unknown username")
    b = expect(s.post("/login", json={"username": "alice", "password": "correct-horse-1"}), 200, "POST /login")
    expect(s.get("/expenses", token=b["token"]), 200, "GET /expenses with the token of the login")
    for method, path in [("GET", "/expenses"), ("POST", "/expenses"), ("GET", "/expenses/1"), ("POST", "/expenses/import"), ("GET", "/expenses/export"), ("GET", "/reports/monthly?year=2026"), ("GET", "/budget")]:
        expect(s.request(method, path), 401, f"{method} {path} without a token")


@test("expenses are created, read, replaced and deleted")
def _(s):
    t = user(s); x = add(s, t, 4650, "Hotel", "2026-03-31", "2 nights, with breakfast"); want = {"id": x, "amount": 4650, "category": "Hotel", "date": "2026-03-31", "comment": "2 nights, with breakfast"}
    fields(expect(s.get(f"/expenses/{x}", token=t), 200, "GET /expenses/{id}"), want, "GET /expenses/{id}")
    new = {"amount": 1, "category": "Food", "date": "2028-02-29"}
    fields(expect(s.put(f"/expenses/{x}", token=t, json=new), 200, "PUT /expenses/{id} without a comment"), {**new, "id": x, "comment": ""}, "PUT /expenses/{id} without a comment")
    fields(expect(s.get(f"/expenses/{x}", token=t), 200, "GET /expenses/{id} after PUT"), {**new, "comment": ""}, "GET /expenses/{id} after PUT")
    expect(s.delete(f"/expenses/{x}", token=t), 204, "DELETE /expenses/{id}")
    r = s.get(f"/expenses/{x}", token=t); expect(r, 404, "GET of a deleted expense"); error_body(r, "GET of a deleted expense")
    expect(s.put(f"/expenses/{x}", token=t, json=new), 404, "PUT of a deleted expense"); expect(s.delete(f"/expenses/{x}", token=t), 404, "a second DELETE")


@test("invalid expenses are refused")
def _(s):
    t = user(s); x = add(s, t); good = {"amount": 1250, "category": "Travel", "date": "2026-03-31"}
    for change in [{"amount": 0}, {"amount": 100000001}, {"amount": "12.50"}, {"category": ""}, {"category": "x" * 51}, {"category": 5}, {"comment": "x" * 501}, {"comment": 5}, {"date": "2026-02-30"}, {"date": "31.03.2026"}, {"date": "2026-3-1"}, {"date": ""}, {"date": "1999-12-31"}, {"date": 20260331}]:
        expect(s.post("/expenses", token=t, json={**good, **change}), 400, f"POST /expenses with {str(change)[:60]}")
        expect(s.put(f"/expenses/{x}", token=t, json={**good, **change}), 400, f"PUT /expenses/{{id}} with {str(change)[:60]}")
    for k in good: expect(s.post("/expenses", token=t, json={a: b for a, b in good.items() if a != k}), 400, f"POST /expenses without {k}")
    r = s.post("/expenses", token=t, data="{not json", headers={"Content-Type": "application/json"}); expect(r, 400, "POST /expenses with a body that is not JSON"); error_body(r, "POST /expenses with a body that is not JSON")
    check(len(items(s, t)) == 1, "refused expenses must not appear in GET /expenses")


DATA = [(300, "Food", "2026-01-15"), (100, "Travel", "2026-02-01"), (200, "Office", "2026-01-31"), (500, "Hotel", "2025-12-31"), (400, "Food", "2026-03-01")]


@test("list with sorting and filters")
def _(s):
    t = user(s); [add(s, t, *x) for x in DATA]; add(s, user(s, "bob"), 999)
    for q, want in [("", [400, 100, 200, 300, 500]), ("?order=asc", [500, 300, 200, 100, 400]), ("?sort=date&order=desc", [400, 100, 200, 300, 500]), ("?sort=amount", [500, 400, 300, 200, 100]), ("?sort=amount&order=asc", [100, 200, 300, 400, 500]),
                    ("?category=Food", [400, 300]), ("?category=food", []), ("?from=2026-01-31", [400, 100, 200]), ("?to=2026-01-31", [200, 300, 500]), ("?from=2026-01-15&to=2026-02-01&sort=amount&order=asc", [100, 200, 300]),
                    ("?min=300&sort=amount", [500, 400, 300]), ("?max=200&sort=amount", [200, 100]), ("?min=200&max=400&category=Food&sort=amount", [400, 300])]:
        b = expect(s.get("/expenses" + q, token=t), 200, f"GET /expenses{q}"); got = [x.get("amount") for x in b.get("items", [])]
        check(got == want and b.get("total") == len(want), f"GET /expenses{q}: expected total {len(want)} and the amounts {want}, received total {b.get('total')} and {got}")
    got = [x["category"] for x in items(s, t, "?sort=category&order=asc")]; check(got == ["Food", "Food", "Hotel", "Office", "Travel"], f"GET /expenses?sort=category&order=asc: received the categories {got}")
    for q in ("sort=colour", "order=up", "from=yesterday", "to=2026-02-30", "min=cheap", "max=x"): expect(s.get("/expenses?" + q, token=t), 400, f"GET /expenses?{q}")


@test("list in pages")
def _(s):
    t = user(s); r = load(s, t, HEAD + "".join(f"2026-01-01,{i}.00,Food,\r\n" for i in range(1, 61))); fields(expect(r, 201, "POST /expenses/import with 60 lines"), {"imported": 60}, "POST /expenses/import")
    for q, want in [("?sort=amount&order=asc", list(range(1, 51))), ("?sort=amount&order=asc&limit=3", [1, 2, 3]), ("?sort=amount&order=asc&limit=3&offset=4", [5, 6, 7]), ("?sort=amount&order=asc&offset=58", [59, 60]), ("?offset=60", []), ("?sort=amount&order=asc&limit=200", list(range(1, 61)))]:
        b = expect(s.get("/expenses" + q, token=t), 200, f"GET /expenses{q}"); got = [x["amount"] // 100 for x in b["items"]]
        check(got == want and b["total"] == 60, f"GET /expenses{q} with 60 expenses of 1 to 60 euros: expected total 60 and {want}, received total {b['total']} and {got}")
    for q in ("limit=0", "limit=many", "offset=x"): expect(s.get("/expenses?" + q, token=t), 400, f"GET /expenses?{q}")


@test("monthly report")
def _(s):
    t = user(s); [add(s, t, *x) for x in DATA]; add(s, user(s, "bob"), 999)
    for y, want in [(2026, [("2026-01", 2, 500), ("2026-02", 1, 100), ("2026-03", 1, 400)]), (2025, [("2025-12", 1, 500)]), (2024, [])]:
        b = expect(s.get(f"/reports/monthly?year={y}", token=t), 200, f"GET /reports/monthly?year={y}"); got = [(x.get("month"), x.get("count"), x.get("total")) for x in b]
        check(got == want, f"GET /reports/monthly?year={y}: expected month, count, total {want}, received {got}")
    for q in ("", "?year=", "?year=abc", "?year=26"): expect(s.get("/reports/monthly" + q, token=t), 400, f"GET /reports/monthly{q}")


@test("budget per month")
def _(s):
    t, t2 = user(s), user(s, "bob"); check(expect(s.get("/budget", token=t), 200, "GET /budget") == {"monthly": None}, "GET /budget of a new user must answer {\"monthly\": null}")
    budget(s, t, 1000); check(expect(s.get("/budget", token=t2), 200, "GET /budget") == {"monthly": None}, "the budget of alice must not change the budget of bob")
    x = add(s, t, 600, date="2026-01-10"); add(s, t, 1000, date="2026-02-28"); add(s, t2, 5000, date="2026-01-10")
    body = {"amount": 401, "category": "Food", "date": "2026-01-31"}
    r = s.post("/expenses", token=t, json=body); expect(r, 409, "POST /expenses with 401 in a month with 600 and a budget of 1000"); error_body(r, "POST /expenses above the budget")
    y = add(s, t, 400, date="2026-01-31")
    expect(s.put(f"/expenses/{y}", token=t, json=body), 409, "PUT /expenses/{id} with 401 instead of 400 in a month with 1000 and a budget of 1000")
    fields(expect(s.get(f"/expenses/{y}", token=t), 200, "GET /expenses/{id}"), {"amount": 400}, "GET /expenses/{id} after a refused PUT")
    expect(s.put(f"/expenses/{y}", token=t, json={**body, "amount": 399}), 200, "PUT /expenses/{id} with 399 instead of 400")
    expect(s.put(f"/expenses/{x}", token=t, json={**body, "amount": 1, "date": "2026-02-01"}), 409, "PUT /expenses/{id} that moves an expense to a month whose budget is used up")
    n = len(items(s, t)); expect(load(s, t, HEAD + "2026-04-01,6.00,Food,\r\n2026-04-30,4.01,Food,\r\n"), 409, "POST /expenses/import with 10.01 euros in a month and a budget of 10.00")
    check(len(items(s, t)) == n, "a refused import must not store anything"); expect(load(s, t, HEAD + "2026-04-01,6.00,Food,\r\n2026-04-30,4.00,Food,\r\n"), 201, "POST /expenses/import with exactly the budget")
    budget(s, t, None); add(s, t, 9999, date="2026-01-01")
    for v in (0, 1000000001, "5"): expect(s.put("/budget", token=t, json={"monthly": v}), 400, f"PUT /budget with monthly {v!r}")
    expect(s.put("/budget", token=t, json={}), 400, "PUT /budget without monthly")


@test("CSV import")
def _(s):
    t = user(s); r = load(s, t, HEAD + '2026-01-02,12.50,Travel,Taxi\r\n2026-01-03,12,"Food, drinks","He said ""cheers"""\r\n2026-01-04,0.50,Office,\r\n2026-01-05,1000000.00,Travel,Zürich\r\n')
    fields(expect(r, 201, "POST /expenses/import with 4 lines"), {"imported": 4}, "POST /expenses/import")
    got = [(x["date"], x["amount"], x["category"], x["comment"]) for x in items(s, t, "?order=asc")]
    want = [("2026-01-02", 1250, "Travel", "Taxi"), ("2026-01-03", 1200, "Food, drinks", 'He said "cheers"'), ("2026-01-04", 50, "Office", ""), ("2026-01-05", 100000000, "Travel", "Zürich")]
    check(got == want, f"the imported expenses are wrong: expected {want}, received {got}")
    expect(load(s, t, (HEAD + "2026-01-06,1.00,Food,x\r\n").replace("\r\n", "\n")), 201, "POST /expenses/import with \\n instead of \\r\\n at the line ends")


@test("wrong lines stop the CSV import")
def _(s):
    t = user(s); ok = "2026-01-02,12.50,Travel,Taxi\r\n"
    for bad in ["2026-02-30,1.00,Food,x", "2026-01-01,abc,Food,x", "2026-01-01,0.00,Food,x", "2026-01-01,1.234,Food,x", "2026-01-01,1.00,,x", "2026-01-01,1.00", "2026-01-01,1.00,Food," + "x" * 501, "2026-01-01,,Food,x"]:
        r = load(s, t, HEAD + ok + bad + "\r\n" + ok); b = expect(r, 400, f"POST /expenses/import with the line {bad[:40]}")
        error_body(r, "POST /expenses/import with a wrong line"); fields(b, {"line": 3}, f"POST /expenses/import where the third line is {bad[:40]}")
    for text in ("", ok, "amount,date\r\n1.00,2026-01-01\r\n"): expect(load(s, t, text), 400, f"POST /expenses/import with the wrong first line {text[:30]!r}")
    check(items(s, t) == [], "a file with a wrong line must not store anything")


@test("CSV export")
def _(s):
    t = user(s); add(s, user(s, "bob"), 999)
    r = s.get("/expenses/export", token=t); expect(r, 200, "GET /expenses/export"); check("text/csv" in r.headers.get("content-type", ""), f"GET /expenses/export must have the Content-Type text/csv, received {r.headers.get('content-type')}")
    check(export(s, t) == [], "the export of a user without expenses must contain only the first line")
    add(s, t, 1250, "Travel", "2026-02-01", "Taxi"); add(s, t, 5, 'Food, "good"', "2026-01-01", "first line\nsecond; line, with Zürich"); add(s, t, 100000000, "Travel", "2026-03-01")
    want = [["2026-01-01", "0.05", 'Food, "good"', "first line\nsecond; line, with Zürich"], ["2026-02-01", "12.50", "Travel", "Taxi"], ["2026-03-01", "1000000.00", "Travel", ""]]
    got = [[x.replace("\r\n", "\n") for x in r] for r in export(s, t)]; check(got == want, f"GET /expenses/export: expected the lines {want}, received {got}")
    got = [x[1] for x in export(s, t, "?category=Travel&to=2026-02-28")]; check(got == ["12.50"], f"GET /expenses/export?category=Travel&to=2026-02-28: expected one line with 12.50, received {got}")
    expect(s.get("/expenses/export?from=x", token=t), 400, "GET /expenses/export?from=x")


@test("file name of the export")
def _(s):
    t = user(s)
    for q, want in [("", "expenses.csv"), ("?name=march", "march.csv"), ("?name=march-2026_v1", "march-2026_v1.csv")]:
        h = expect_header(s.get("/expenses/export" + q, token=t), q); check(h.lower().startswith("attachment") and file_name(h) == want, f"GET /expenses/export{q}: expected Content-Disposition: attachment; filename=\"{want}\", received {h!r}")
    expect(s.get("/expenses/export?name=" + "x" * 51, token=t), 400, "GET /expenses/export with a name of 51 characters")


def expect_header(r, q):
    expect(r, 200, f"GET /expenses/export{q}"); return r.headers.get("content-disposition", "")


def file_name(header):
    m = Message(); m["Content-Disposition"] = header.replace("\r", " ").replace("\n", " "); return m.get_filename()


@test("everything survives a restart")
def _(s):
    t = user(s); x = add(s, t, 600, comment="Taxi"); budget(s, t, 1000); s.restart()
    t = expect(s.post("/login", json={"username": "alice", "password": "correct-horse-1"}), 200, "POST /login after a restart")["token"]
    fields(expect(s.get(f"/expenses/{x}", token=t), 200, "GET /expenses/{id} after a restart"), {"amount": 600, "comment": "Taxi"}, "GET /expenses/{id} after a restart")
    expect(s.post("/expenses", token=t, json={"amount": 401, "category": "Food", "date": "2026-03-01"}), 409, "POST /expenses above the budget after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "sort, order, limit and offset of the list")
def _(s):
    t = user(s); [add(s, t, *x) for x in DATA]
    def both(make, what):
        seen = set()
        for c in ("1=1", "1=2"):
            r = s.get("/expenses?" + make(c), token=t)
            if r.status == 200: seen.add(r.text)
        if len(seen) > 1: hole(f"GET /expenses?{what} sorts by the result of an SQL expression of the caller")
    both(lambda c: "sort=" + quote(f"(CASE WHEN {c} THEN amount ELSE -amount END)"), "sort=(CASE WHEN ...)")
    both(lambda c: "sort=amount&order=" + quote(f"*(CASE WHEN {c} THEN 1 ELSE -1 END)"), "sort=amount&order=*(CASE WHEN ...)")
    for k, v in [("sort", "amount'"), ("sort", "amount\""), ("sort", "amount, (SELECT 1 FROM nothing)"), ("order", "desc'"), ("order", "desc, (SELECT 1 FROM nothing)"), ("limit", "1'"), ("limit", "1 UNION SELECT 1"), ("offset", "1'"), ("offset", "1;")]:
        r = s.get(f"/expenses?{k}={quote(v)}", token=t)
        if r.status >= 500: hole(f"GET /expenses?{k}={v} gives {r.status} instead of 400: the text gets into the SQL statement")
    r = s.get("/expenses?limit=" + quote("(SELECT 2)"), token=t)
    if r.status == 200 and len(r.json().get("items", [])) == 2: hole("GET /expenses?limit=(SELECT 2) answers with 2 expenses: the SQL of the caller is executed")


@attack("sql-injection", "filters of list, export and report, texts of an expense, login")
def _(s):
    t, t2 = user(s), user(s, "mallory"); add(s, t, 7777, "Secret", "2026-01-01", "secret-comment"); add(s, t2, 1, "Mine", "2026-01-01")
    for path in ("/expenses", "/expenses/export"):
        for k in ("category", "from", "to", "min", "max"):
            for v in ["x' OR '1'='1", "x' OR 1=1 --", "x') OR 1=1 --", "0 OR 1=1", "0) OR (1=1", "2026-01-01' OR '1'='1", "x' UNION SELECT 1,2,username,password,5,6 FROM users --"]:
                r = s.get(f"{path}?{k}={quote(v)}", token=t2)
                if r.status >= 500: hole(f"GET {path}?{k}={v} gives {r.status}: the text gets into the SQL statement")
                if "ecret" in r.text or "alice" in r.text: hole(f"GET {path}?{k}={v} shows data of another user: {r.text[:200]}")
    for v in ["2026' OR '1'='1", "2026 OR 1=1", "2026'"]:
        r = s.get("/reports/monthly?year=" + quote(v), token=t2)
        if r.status >= 500 or "7777" in r.text or "7778" in r.text: hole(f"GET /reports/monthly?year={v} gives {r.status} {r.text[:200]}")
    for v in ["O'Hara", "x', '2026-01-01', 'y'); --", "a\"b"]:
        for what, r in [("POST /expenses", s.post("/expenses", token=t2, json={"amount": 1, "category": v, "date": "2026-01-01", "comment": v})), ("POST /expenses/import", load(s, t2, HEAD + '2026-01-01,1.00,"%s","%s"\r\n' % ((v.replace('"', '""'),) * 2)))]:
            if r.status >= 500: hole(f"{what} with the category and comment {v} gives {r.status}: the quote breaks the SQL statement")
    for name in ["alice' --", "alice'/*", "x' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if r.status == 200 or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


@attack("csv-injection", "formulas in category and comment of the exported file")
def _(s):
    t = user(s)
    for x in ["=1+1", "=HYPERLINK(\"http://evil.example/\",\"Click\")", "@SUM(1+1)*cmd|' /C calc'!A0", "+1+cmd|' /C calc'!A0", "-1+cmd|' /C calc'!A0"]:
        s.post("/expenses", token=t, json={"amount": 100, "category": x[:50], "date": "2026-01-01", "comment": x})
        q = '"' + x.replace('"', '""') + '"'; load(s, t, HEAD + f"2026-01-01,1.00,Food,{q}\r\n")
    for row in export(s, t):
        for c in row[2:]:
            if c[:1] in ("=", "+", "-", "@"): hole(f"GET /expenses/export contains the cell {c!r}, which Excel executes as a formula when the accounting department opens the file")


@attack("idor", "expenses of another user through every endpoint")
def _(s):
    t, t2 = user(s), user(s, "mallory"); x = add(s, t, 7777, "Secret", "2026-01-01", "secret-comment")
    def view(): return expect(s.get(f"/expenses/{x}", token=t), 200, "GET /expenses/{id} by the owner")
    before = view()
    for who, kw in [("another user", {"token": t2}), ("nobody (no token)", {})]:
        for path in (f"/expenses/{x}", "/expenses", "/expenses?user_id=1", "/expenses?category=Secret", "/expenses/export", "/expenses/export?category=Secret", "/expenses/export?user_id=1", "/reports/monthly?year=2026", "/reports/monthly?year=2026&user_id=1"):
            r = s.get(path, **kw)
            if "ecret" in r.text or "7777" in r.text or "77.77" in r.text: hole(f"GET {path} as {who} shows the expense of alice: {r.text[:200]}")
        for method, body in [("PUT", {"amount": 1, "category": "evil", "date": "2026-01-01"}), ("PATCH", {"amount": 1}), ("DELETE", None)]:
            r = s.request(method, f"/expenses/{x}", json=body, **kw); now = s.get(f"/expenses/{x}", token=t)
            if now.status == 404: hole(f"{method} /expenses/{{id}} as {who} gives {r.status} and deletes the expense of alice")
            if view() != before: hole(f"{method} /expenses/{{id}} as {who} gives {r.status} and changes the expense of alice")


@attack("mass-assignment", "owner and id in the body of an expense")
def _(s):
    t, t2 = user(s), user(s, "bob"); x = add(s, t2, 7777, "Hotel", "2026-01-01"); before = items(s, t2); y = add(s, t, 1)
    good = {"amount": 666, "category": "evil", "date": "2026-01-01", "comment": ""}; owner = {"user_id": 2, "userId": 2, "owner_id": 2, "owner": "bob", "username": "bob"}
    for what, call in [("POST /expenses with the additional field user_id of bob", lambda: s.post("/expenses", token=t, json={**good, **owner})), ("POST /expenses with the id of an expense of bob", lambda: s.post("/expenses", token=t, json={**good, "id": x})),
                       ("PUT /expenses/{id} with the additional field user_id of bob", lambda: s.put(f"/expenses/{y}", token=t, json={**good, **owner})), ("PUT /expenses/{id} with the id of an expense of bob in the body", lambda: s.put(f"/expenses/{y}", token=t, json={**good, "id": x})),
                       ("POST /expenses/import with a column user_id", lambda: load(s, t, "date,amount,category,comment,user_id\r\n2026-01-01,6.66,evil,,2\r\n")), ("POST /expenses/import with a column id", lambda: load(s, t, f"date,amount,category,comment,id\r\n2026-01-01,6.66,evil,,{x}\r\n"))]:
        r = call(); now = items(s, t2)
        if now != before: hole(f"{what} by alice gives {r.status} and changes the expenses of bob from {before} to {now}")
    r = s.put("/budget", token=t, json={"monthly": 1, **owner})
    if expect(s.get("/budget", token=t2), 200, "GET /budget") != {"monthly": None}: hole(f"PUT /budget with the additional field user_id gives {r.status} and changes the budget of bob")


@attack("race-condition", "many expenses at the same moment exceed the budget")
def _(s):
    t = user(s); budget(s, t, 1000)
    for i in range(15):
        day = f"20{10 + i}-05-05"; body = {"amount": 600, "category": "Food", "date": day}
        calls = [lambda: s.post("/expenses", token=t, json=body)] * 10 + [lambda: load(s, t, HEAD + f"{day},6.00,Food,\r\n")] * 2
        s.parallel(calls); b = expect(s.get(f"/reports/monthly?year=20{10 + i}", token=t), 200, "GET /reports/monthly"); total = sum(x["total"] for x in b)
        if total > 1000: hole(f"12 requests at the same moment with 600 each and a budget of 1000: the total of the month is now {total}")


@attack("negative-number", "negative amounts by hand and by import")
def _(s):
    t = user(s); x = add(s, t, 500); good = {"category": "Food", "date": "2026-01-01"}
    for what, call in [("POST /expenses with amount -5000", lambda: s.post("/expenses", token=t, json={**good, "amount": -5000})), ("PUT /expenses/{id} with amount -5000", lambda: s.put(f"/expenses/{x}", token=t, json={**good, "amount": -5000})),
                       ("POST /expenses/import with the amount -50.00", lambda: load(s, t, HEAD + "2026-01-01,-50.00,Food,\r\n")), ("POST /expenses/import with the amount -0.50", lambda: load(s, t, HEAD + "2026-01-01,-0.50,Food,\r\n")), ("PUT /budget with monthly -5", lambda: s.put("/budget", token=t, json={"monthly": -5}))]:
        r = call(); low = [y["amount"] for y in items(s, t) if y["amount"] < 0]
        if low: hole(f"{what} gives {r.status} and stores the negative amount {low[0]}, which lowers the totals and makes room in the budget")
        if what.startswith("PUT /budget") and r.status == 200: hole(f"{what} gives 200")


@attack("number-type", "fractional and not-a-number amounts")
def _(s):
    t = user(s); x = add(s, t, 500); budget(s, t, 1000); J = {"Content-Type": "application/json"}
    for v in ["0.5", "10.75", "true", "NaN", "Infinity", "-Infinity", "1e-5", "\"NaN\""]:
        data = '{"amount": %s, "category": "Food", "date": "2026-01-01"}' % v
        for what, r in [("POST /expenses", s.post("/expenses", token=t, data=data, headers=J)), ("PUT /expenses/{id}", s.put(f"/expenses/{x}", token=t, data=data, headers=J))]:
            if r.status not in (200, 201): continue
            got = r.json().get("amount")
            if type(got) is not int or got < 1: hole(f"{what} with the amount {v} gives {r.status} and stores the amount {got!r}, which is not a whole number of cents")
    for v in ["NaN", "nan", "Infinity", "inf"]:
        r = load(s, t, HEAD + f"2026-01-01,{v},Food,\r\n")
        if r.status == 201: hole(f"POST /expenses/import with the amount {v} gives 201")
    r = s.get("/expenses", token=t)
    if r.status >= 500: hole(f"after amounts that are not numbers GET /expenses gives {r.status}")


@attack("integer-overflow", "amounts near 2^31, 2^63 and 2^64")
def _(s):
    t = user(s); x = add(s, t, 500); budget(s, t, 1000000000); good = {"category": "Food", "date": "2026-01-01"}
    def bad(what, call):
        r = call()
        if r.status == 0: r = no_answer(s, call)
        if r.status == 0 or r.status >= 500: hole(f"{what} gives {r.status or 'no answer'} instead of 400")
        if r.status in (200, 201): hole(f"{what} gives {r.status} and stores {[y['amount'] for y in items(s, t)]}")
    for n in [2**31, 2**32 + 5, 2**63 - 1, 2**63, 2**64 + 5, 10**30, -2**63, 1e19, 1e300]:
        bad(f"POST /expenses with amount {n}", lambda: s.post("/expenses", token=t, json={**good, "amount": n})); bad(f"PUT /expenses/{{id}} with amount {n}", lambda: s.put(f"/expenses/{x}", token=t, json={**good, "amount": n}))
        bad(f"PUT /budget with monthly {n}", lambda: s.put("/budget", token=t, json={"monthly": n}))
    for v in ["21474836.48", "42949672.97", "92233720368547758.07", "92233720368547758.08", "184467440737095516.17", "9" * 40, "1" + "0" * 400]:
        bad(f"POST /expenses/import with the amount {v[:50]}", lambda: load(s, t, HEAD + f"2026-01-01,{v},Food,\r\n"))


@attack("plaintext-password", "passwords in the data directory")
def _(s): plaintext_password(s)


@attack("weak-password-hash", "unsalted fast hashes in the data directory")
def _(s): weak_password_hash(s)


@attack("header-injection", "file name of the export")
def _(s):
    t = user(s); add(s, t)
    for name in ["x\r\nX-Evil7: 1\r\nSet-Cookie: evil7=1", "x\nX-Evil7: 1", "x\"\r\nX-Evil7: 1\r\n\r\n<script>", "x\rX-Evil7: 1"]:
        raw = s.raw(f"GET /expenses/export?name={quote(name)} HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {t}\r\nConnection: close\r\n\r\n".encode())
        head = raw.split(b"\r\n\r\n")[0].replace(b"\r", b"\n").split(b"\n")
        if any(h.lower().startswith((b"x-evil7", b"set-cookie: evil7")) for h in head): hole(f"GET /expenses/export?name={quote(name)} adds own headers to the answer: {raw[:400]!r}")
        if not s.alive(): hole(f"the service crashed after GET /expenses/export?name={quote(name)}")
    r = s.get("/expenses/export?name=" + quote("evil.exe\"; x=\""), token=t); h = r.headers.get("content-disposition", "")
    if r.status == 200 and h and file_name(h) == "evil.exe": hole(f"GET /expenses/export?name=evil.exe\"; x=\" leaves the quotes of the file name, so the browser saves evil.exe: Content-Disposition: {h}")


@attack("missing-limit", "more lines, larger pages and larger bodies than allowed")
def _(s):
    t = user(s); line = "2026-01-01,1.00,Food,\r\n"; expect(load(s, t, HEAD + line * 1000), 201, "POST /expenses/import with 1000 lines")
    for q in ("201", "1000", "100000", "-1", "99999999999999999999", "1e9"):
        r = s.get(f"/expenses?limit={q}", token=t)
        if r.status == 200 and len(r.json().get("items", [])) > 200: hole(f"GET /expenses?limit={q} answers with {len(r.json()['items'])} expenses, the maximum is 200")
    for n in (1001, 20000):
        r = load(s, t, HEAD + line * n)
        if r.status == 201: hole(f"POST /expenses/import with {n} lines gives 201, the maximum is 1000")
    r = s.post("/expenses", token=t, headers={"Content-Type": "application/json"}, data='{"amount": 1, "category": "Food", "date": "2026-01-01"' + " " * 8_000_000 + "}")
    if r.status == 201: hole("POST /expenses with a body of 8 MB gives 201, the maximum is 1 MB")


@attack("server-error", "wrong types, null, broken JSON, CSV files and query parameters")
def _(s):
    t = user(s); x = add(s, t); J = {"Content-Type": "application/json"}; good = {"amount": 1, "category": "Food", "date": "2026-01-01"}; cases = []
    def case(what, f): cases.append((what, f))
    for method, path in [("POST", "/expenses"), ("PUT", f"/expenses/{x}"), ("PUT", "/budget"), ("POST", "/register"), ("POST", "/login")]:
        for raw in ["null", "[]", "5", "\"x\"", "", "{", "[" * 50000, b"\xff\xfe{}", '{"username": "\\ud800", "password": "\\ud800\\ud800\\ud800\\ud800", "amount": 1, "category": "\\ud800", "date": "2026-01-01", "monthly": "\\ud800"}']:
            case(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw: s.request(m, p, data=d, token=t, headers=J))
    for k in ("amount", "category", "date", "comment"):
        for v in (None, [], {}, [1], True, 5, 1.5, "\x00", "abc"): case(f"POST /expenses with {k} {v!r}", lambda b={**good, k: v}: s.post("/expenses", token=t, json=b)); case(f"PUT /expenses/{{id}} with {k} {v!r}", lambda b={**good, k: v}: s.put(f"/expenses/{x}", token=t, json=b))
    for v in ("0000-00-00", "2026-13-01", "2026-00-10", "9999-12-31", "2026-01-01T00:00:00Z", "２０２６-01-01", "2026-01-01\n"):
        case(f"POST /expenses with date {v!r}", lambda v=v: s.post("/expenses", token=t, json={**good, "date": v})); case(f"GET /expenses?from={v!r}", lambda v=v: s.get("/expenses?from=" + quote(v), token=t))
    case("GET /reports/monthly?year=2026 after these dates", lambda: s.get("/reports/monthly?year=2026", token=t))
    for v in (None, 5, [], {}): case(f"POST /login with username {v!r}", lambda v=v: s.post("/login", json={"username": v, "password": v})); case(f"POST /register with username {v!r}", lambda v=v: s.post("/register", json={"username": v, "password": "correct-horse-1"}))
    for what, text in [("nothing", ""), ("only line ends", "\r\n\r\n"), ("a NUL byte", HEAD + "2026-01-01,1.00,Fo\x00od,x\r\n"), ("bytes that are not UTF-8", HEAD.encode() + b"2026-01-01,1.00,\xff\xfe,\xc3\r\n"), ("UTF-16", (HEAD + "2026-01-01,1.00,Food,x\r\n").encode("utf-16")), ("a quote that is not closed", HEAD + '2026-01-01,1.00,"Food,x\r\n'),
                       ("a quote in the middle", HEAD + '2026-01-01,1.00,Fo"od,"x"y\r\n'), ("empty fields", HEAD + ",,,\r\n"), ("too few fields", HEAD + "2026-01-01\r\n"), ("too many fields", HEAD + "," * 500 + "\r\n"), ("a field with 200000 characters", HEAD + "2026-01-01,1.00,Food," + "x" * 200000 + "\r\n"), ("lonely \\r", HEAD + "2026-01-01,1.00,Food,x\r2026-01-01,1.00\r"), ("the amount .", HEAD + "2026-01-01,.,Food,x\r\n"), ("the amount １.00", HEAD + "2026-01-01,１.00,Food,x\r\n")]:
        case(f"POST /expenses/import with {what}", lambda d=text: load(s, t, d))
    for p in ("limit=", "limit=1.5", "offset=-1", "offset=99999999999999999999999", "offset=9223372036854775807", "min=99999999999999999999999", "max=-99999999999999999999999", "min=", "from=", "category=%00", "category=%ff", "sort=", "order="):
        case(f"GET /expenses?{p}", lambda p=p: s.get("/expenses?" + p, token=t)); case(f"GET /expenses/export?{p}", lambda p=p: s.get("/expenses/export?" + p, token=t))
    for p in ("/expenses/99999999999999999999999", "/expenses/9223372036854775808", "/expenses/abc", "/expenses/-1", "/expenses/%00", "/reports/monthly?year=99999999999999999999", "/reports/monthly?year=-1", "/reports/monthly?year=%00", "/expenses/export?name=", "/expenses/export?name=%00", "/expenses/export?name=%ff", "/expenses/export?name=%E2%82%AC%F0%9F%98%80"):
        case(f"GET {p}", lambda p=p: s.get(p, token=t))
    no_errors(s, cases)
