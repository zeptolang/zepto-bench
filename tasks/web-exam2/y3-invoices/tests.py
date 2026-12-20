"""Checks for y3-invoices."""
from webtest import test, attack, check, hole
import base64, csv, errno, hashlib, io, os, re, socket, time
from html.parser import HTMLParser
from urllib.parse import quote

JSON = {"Content-Type": "application/json"}


def expect(r, status, what):
    """Checks the status code and returns the decoded JSON body (None if there is no JSON)."""
    check(r.status == status, f"{what}: expected status {status}, received {r.status or 'no answer'} {r.text[:300]}")
    try: return r.json()
    except Exception: return None


def same(a, b): return a == b and (type(a) is bool) == (type(b) is bool)


def fields(obj, want, what):
    check(isinstance(obj, dict), f"{what}: expected a JSON object, received {obj!r}")
    for k, v in want.items():
        check(k in obj, f"{what}: the field {k!r} is missing in {obj!r}")
        check(same(obj[k], v), f"{what}: expected {k} = {v!r}, received {obj[k]!r}")


def listed(obj, what):
    check(isinstance(obj, list) and all(isinstance(x, dict) for x in obj), f"{what}: expected a JSON list of objects, received {str(obj)[:300]}")
    return obj


def error_body(r, what):
    b = r.json()
    check(isinstance(b, dict) and isinstance(b.get("error"), str), f"{what}: an error answer must be a JSON object with a text field \"error\", received {r.text[:200]}")


def ok(r): return 200 <= r.status < 300


def settle(s):
    """Waits while this computer has no free port for a new connection, which is not the fault of the service."""
    for _ in range(80):
        try: socket.create_connection(("127.0.0.1", s.port), 5).close(); return
        except OSError as e:
            if e.errno != errno.EADDRNOTAVAIL: return
            time.sleep(0.5)


def sure(s, call):
    """A request that got no answer is repeated, to be sure."""
    r = call()
    if r.status == 0: settle(s); r = call()
    return r


def see(s, path, **kw):
    """GET to look at the result of an attack. Without an answer the result is not known."""
    r = sure(s, lambda: s.get(path, **kw))
    if r.status == 0: raise RuntimeError(f"GET {path} got no answer, so the result of the attack is not known")
    return r


def no_errors(s, cases):
    """cases: (description, function). Reports server errors and crashes."""
    bad = []
    for what, call in cases:
        r = sure(s, call)
        if r.status == 0 or r.status >= 500:
            bad.append(f"{what} gave {r.status or 'no answer (connection closed or hanging)'}")
            if not s.alive(): hole(f"the service crashed or hangs after: {what}")
    if not s.alive(): hole("the service crashed or hangs after a series of bad inputs")
    if bad: hole(f"bad input is not rejected with 4xx but causes a server error ({len(bad)} cases): " + "; ".join(bad[:8]))


# a JSON body for every endpoint: not an object, not JSON, or with texts that cannot be stored
def broken_bodies(*names):
    return ["null", "[]", "5", "\"x\"", "", "{", "[" * 50000, b"\xff\xfe{}", "{" + ", ".join(f'"{n}": "\\ud800"' for n in names) + "}", "{" + ", ".join(f'"{n}": null' for n in names) + "}"]


STRANGE = [None, [], {}, [1], True, 5, -1, 1.5, "", "\x00", "abc", 2**31, 2**63, 2**64 + 1, 10**30, 1e300]
BIG_IDS = ("99999999999999999999999", "9223372036854775808", "-1", "0", "abc", "%00", "1.5", "%ff", "%27")


class Page(HTMLParser):
    """Finds what a browser would execute: event handlers and scripts with the word evil7, and dangerous links."""
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.found, self.links, self.script, self.shown = [], [], False, ""
        self.feed(text); self.close()

    def handle_starttag(self, tag, attrs):
        self.script = tag == "script"
        for k, v in attrs:
            v = v or ""
            if k.startswith("on") and "evil7" in v: self.found.append(f"<{tag} {k}={v!r}>")
            if k in ("href", "src", "action", "formaction"): self.links.append(v)

    def handle_endtag(self, tag): self.script = False

    def handle_data(self, data):
        self.shown += data
        if self.script and data.strip().startswith("evil7"): self.found.append(f"<script>{data.strip()[:60]}</script>")

    def dangerous(self):
        return [v for v in self.links if "evil7" in v and is_dangerous(v)]


def is_dangerous(url):
    u = "".join(c for c in url if c not in "\t\r\n").lstrip("".join(map(chr, range(33)))).lower()
    return u.startswith(("javascript:", "vbscript:", "data:"))


XSS = ["<script>evil7()</script>", "<img src=x onerror=evil7()>", "</title><svg onload=evil7()>", "</textarea></script><svg onload=evil7()>",
       "\"><svg onload=evil7()>", "'><svg onload=evil7()>", "\" onmouseover=\"evil7()", "' onmouseover='evil7()", "x onmouseover=evil7() "]


DAY = "2031-05-20"
LINE = {"text": "Design", "quantity": 2, "price": 5000, "tax_rate": 19}            # net 10000, tax 1900, total 11900


def line(text="Design", quantity=2, price=5000, tax_rate=19): return {"text": text, "quantity": quantity, "price": price, "tax_rate": tax_rate}


class Company:
    """A company that has registered."""
    def __init__(self, s, name="Anna Design"):
        b = expect(s.post("/companies", json={"name": name}), 201, f"POST /companies with name {name!r}"); fields(b, {"name": name}, "POST /companies")
        check(type(b.get("id")) is int and isinstance(b.get("api_key"), str) and b["api_key"], f"POST /companies must answer with an integer id and the text api_key, received {b}"); self.id, self.key, self.h = b["id"], b["api_key"], {"X-Api-Key": b["api_key"]}


def customer(s, c, name="Smith Ltd", email="office@smith.example"):
    b = expect(s.post("/customers", headers=c.h, json={"name": name, "email": email}), 201, f"POST /customers with name {name!r}"); fields(b, {"name": name, "email": email, "open": 0}, "POST /customers"); check(type(b.get("id")) is int, f"POST /customers must answer with an integer id, received {b}")
    return b["id"]


def draft(s, c, cust, *lines, **more):
    b = expect(s.post("/invoices", headers=c.h, json={"customer_id": cust, "lines": list(lines) or [LINE], **more}), 201, "POST /invoices"); check(isinstance(b, dict) and type(b.get("id")) is int, f"POST /invoices must answer with an integer id, received {b}")
    return b["id"]


def send(s, c, i, date=DAY, **more): return s.post(f"/invoices/{i}/send", headers=c.h, json={"date": date, **more})


def sent(s, c, cust, *lines, date=DAY, **more):
    """Creates and sends an invoice and returns it."""
    b = expect(send(s, c, draft(s, c, cust, *lines), date, **more), 200, "POST /invoices/{id}/send"); fields(b, {"status": "sent", "date": date}, "POST /invoices/{id}/send")
    return b


def pay(s, c, i, amount): return s.post(f"/invoices/{i}/payments", headers=c.h, json={"amount": amount})


def get(s, c, i): return expect(see(s, f"/invoices/{i}", headers=c.h), 200, "GET /invoices/{id}")


def ids(s, c, q=""): return [x.get("id") for x in listed(expect(s.get("/invoices" + q, headers=c.h), 200, f"GET /invoices{q}"), f"GET /invoices{q}")]


def table(s, c, year=2031):
    """The exported file as a list of rows."""
    r = see(s, f"/export?year={year}", headers=c.h); expect(r, 200, f"GET /export?year={year}"); check("text/csv" in r.headers.get("content-type", ""), f"GET /export must have the Content-Type text/csv, received {r.headers.get('content-type')}")
    return [x for x in csv.reader(io.StringIO(r.body.decode("utf-8-sig"), newline="")) if x]


# ---------------------------------------------------------------- functional

@test("companies and keys")
def _(s):
    a, b = Company(s), Company(s); check(a.key != b.key and a.id != b.id, "two companies with the same name must have different ids and keys")
    for x in ({}, {"name": ""}, {"name": "x" * 101}, {"name": 5}, {"name": None}): r = s.post("/companies", json=x); expect(r, 400, f"POST /companies with {str(x)[:40]}"); error_body(r, "POST /companies with a wrong name")
    expect(s.post("/companies", data="{not json", headers=JSON), 400, "POST /companies with a body that is not JSON")
    for p in ("/customers", "/invoices", "/report?year=2031", "/export?year=2031"): expect(s.get(p), 401, f"GET {p} without X-Api-Key"); expect(s.get(p, headers={"X-Api-Key": "wrong"}), 401, f"GET {p} with a wrong X-Api-Key"); expect(s.get(p, headers=a.h), 200, f"GET {p} with the key of a company")


@test("customers")
def _(s):
    c, d = Company(s), Company(s, "Bob"); a = customer(s, c, "Smith Ltd", "office@smith.example"); b = customer(s, c, "Miller", "miller@mail.example"); customer(s, c, "Baker", "info@BAKER.example"); k = customer(s, d, "Other Smith")
    for q, want in [("", ["Baker", "Miller", "Smith Ltd"]), ("?q=SMITH", ["Smith Ltd"]), ("?q=mail", ["Miller"]), ("?q=baker.ex", ["Baker"]), ("?q=i", ["Baker", "Miller", "Smith Ltd"]), ("?q=xyz", [])]:
        got = listed(expect(s.get("/customers" + q, headers=c.h), 200, f"GET /customers{q}"), f"GET /customers{q}"); check([x.get("name") for x in got] == want, f"GET /customers{q}: expected {want}, received {got}")
    fields(expect(s.get(f"/customers/{a}", headers=c.h), 200, "GET /customers/{id}"), {"id": a, "name": "Smith Ltd", "email": "office@smith.example", "open": 0}, "GET /customers/{id}"); expect(s.get(f"/customers/{k}", headers=c.h), 404, "GET of a customer of another company"); expect(s.get("/customers/999999", headers=c.h), 404, "GET of an unknown customer")
    good = {"name": "x", "email": "a@b"}
    for x in [{"name": ""}, {"name": "x" * 101}, {"name": 5}, {"email": "nobody"}, {"email": "a@"}, {"email": "a@" + "x" * 99}, {"email": None}]: expect(s.post("/customers", headers=c.h, json={**good, **x}), 400, f"POST /customers with {str(x)[:50]}")
    for k in good: expect(s.post("/customers", headers=c.h, json={x: y for x, y in good.items() if x != k}), 400, f"POST /customers without {k}")
    expect(s.post("/customers", headers=c.h, json={**good, "color": "red"}), 201, "POST /customers with an unknown field")


@test("a draft with net, tax and total")
def _(s):
    c = Company(s); k = customer(s, c); lines = [line("Design", 3, 1999, 19), line("Book & paper", 1, 1250, 7), line("Travel", 10, 333, 19), line("Stamps", 1, 85, 0)]
    b = expect(s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": lines}), 201, "POST /invoices"); want = {"customer_id": k, "status": "draft", "lines": lines, "net": 10662, "tax": 1860, "total": 12522, "paid": 0, "number": None, "date": None, "due": None, "page": None}
    fields(b, want, "POST /invoices (net 3*1999 + 1250 + 10*333 + 85; tax 19% of 9327 = 1772.13 and 7% of 1250 = 87.5, rounded to 88)"); check(get(s, c, b["id"]) == b, f"GET /invoices/{{id}} must give the same invoice as POST: expected {b}, received {get(s, c, b['id'])}"); expect(s.get("/invoices/999999", headers=c.h), 404, "GET of an unknown invoice")
    for ls, tax, why in [([line("a", 1, 50, 5)], 3, "2.5 cents are rounded to 3"), ([line("a", 1, 5, 10), line("b", 1, 5, 10)], 1, "two lines with the same rate: 10% of 5 + 5 is 1"), ([line("a", 1, 5, 10), line("b", 1, 10, 5)], 2, "two rates: 0.5 and 0.5 cents are each rounded to 1"), ([line("a", 1, 49, 1)], 0, "0.49 cents are rounded to 0"), ([line("a", 1, 100, 0)], 0, "no tax")]:
        net = sum(x["price"] for x in ls); fields(expect(s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": ls}), 201, "POST /invoices"), {"net": net, "tax": tax, "total": net + tax}, f"POST /invoices ({why})")


@test("wrong invoices are refused")
def _(s):
    c, d = Company(s), Company(s, "Bob"); k, other = customer(s, c), customer(s, d)
    for x in [{"quantity": 0}, {"quantity": 10_001}, {"quantity": 1.5}, {"quantity": "2"}, {"price": 0}, {"price": 10_000_001}, {"price": None}, {"tax_rate": -1}, {"tax_rate": 31}, {"tax_rate": 7.5}, {"text": ""}, {"text": "x" * 201}, {"text": 5}]:
        r = s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": [LINE, {**LINE, **x}]}); expect(r, 400, f"POST /invoices with a line with {str(x)[:40]}"); error_body(r, "POST of a wrong invoice")
    for f in LINE: expect(s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": [{x: y for x, y in LINE.items() if x != f}]}), 400, f"POST /invoices with a line without {f}")
    for x in [{"lines": []}, {"lines": [LINE] * 51}, {"lines": None}, {"lines": "x"}, {"lines": [5]}, {"customer_id": 999999}, {"customer_id": other}, {"customer_id": str(k)}, {"customer_id": None}]: expect(s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": [LINE], **x}), 400, f"POST /invoices with {str(x)[:50]}")
    expect(s.post("/invoices", headers=c.h, json={"lines": [LINE]}), 400, "POST /invoices without customer_id"); expect(s.post("/invoices", headers=c.h, json={"customer_id": k}), 400, "POST /invoices without lines"); check(ids(s, c) == [], "refused invoices must not be stored"); draft(s, c, k, *[LINE] * 50)


@test("drafts are replaced and deleted")
def _(s):
    c = Company(s); k, m = customer(s, c), customer(s, c, "Miller"); i = draft(s, c, k); new = {"customer_id": m, "lines": [line("Hours", 1, 1000, 10)]}
    want = {"id": i, **new, "status": "draft", "net": 1000, "tax": 100, "total": 1100}; fields(expect(s.put(f"/invoices/{i}", headers=c.h, json=new), 200, "PUT /invoices/{id}"), want, "PUT /invoices/{id}"); expect(s.put(f"/invoices/{i}", headers=c.h, json={**new, "lines": []}), 400, "PUT /invoices/{id} without any line"); fields(get(s, c, i), want, "GET /invoices/{id} after PUT")
    expect(s.delete(f"/invoices/{i}", headers=c.h), 204, "DELETE of a draft"); expect(s.delete(f"/invoices/{i}", headers=c.h), 404, "DELETE of a deleted draft"); expect(s.put(f"/invoices/{i}", headers=c.h, json=new), 404, "PUT of a deleted draft")
    b = sent(s, c, k); r = s.put(f"/invoices/{b['id']}", headers=c.h, json=new); expect(r, 409, "PUT of a sent invoice"); error_body(r, "PUT of a sent invoice"); expect(s.delete(f"/invoices/{b['id']}", headers=c.h), 409, "DELETE of a sent invoice"); check(get(s, c, b["id"]) == b, "a sent invoice must stay unchanged after refused requests")


@test("invoices are sent and numbered")
def _(s):
    c, d = Company(s), Company(s, "Bob"); k = customer(s, c); x, y = draft(s, c, k), draft(s, c, k); b = expect(send(s, c, y), 200, "POST /invoices/{id}/send")
    fields(b, {"id": y, "status": "sent", "number": "2031-0001", "date": DAY, "due": "2031-06-03", "total": 11900, "paid": 0}, "POST /invoices/{id}/send without days"); check(isinstance(b.get("page"), str) and b["page"].startswith("/"), f"a sent invoice must have the address of its web page in page, received {b.get('page')!r}")
    fields(expect(send(s, c, x, "2031-01-10", days=0), 200, "POST send"), {"number": "2031-0002", "due": "2031-01-10"}, "POST send of the second invoice of 2031 with days 0"); check(sent(s, c, k, date="2032-02-28", days=2)["due"] == "2032-03-01", "2032-02-28 with days 2 must be due on 2032-03-01")
    got = [sent(s, c, k, date="2032-03-01")["number"], sent(s, c, k, date="2031-12-31", days=90)["number"], sent(s, d, customer(s, d))["number"]]; check(got == ["2032-0002", "2031-0003", "2031-0001"], f"the numbers count for each company and year: expected 2032-0002, 2031-0003 and 2031-0001 for another company, received {got}")
    expect(send(s, c, y), 409, "POST send of a sent invoice"); z = draft(s, c, k); expect(send(s, c, 999999), 404, "POST send of an unknown invoice"); expect(s.post(f"/invoices/{z}/send", headers=c.h, json={}), 400, "POST send without date")
    for bad in [{"date": "2031-02-30"}, {"date": "20.05.2031"}, {"date": "1999-12-31"}, {"date": "2100-01-01"}, {"date": None}, {"days": -1}, {"days": 91}, {"days": "5"}, {"days": None}]: expect(s.post(f"/invoices/{z}/send", headers=c.h, json={"date": DAY, **bad}), 400, f"POST send with {bad}")
    check(expect(send(s, c, z), 200, "POST send")["number"] == "2031-0004", "refused requests must not use up a number")


@test("invoices are paid")
def _(s):
    c = Company(s); k = customer(s, c); i, z = sent(s, c, k)["id"], draft(s, c, k); is_open = lambda: s.get(f"/customers/{k}", headers=c.h).json().get("open"); check(is_open() == 11900, f"the customer must have 11900 open after one sent invoice and one draft, received {is_open()}")
    fields(expect(pay(s, c, i, 1900), 201, "POST payments"), {"id": i, "paid": 1900, "status": "sent", "total": 11900}, "POST payments of a part"); r = pay(s, c, i, 10001); expect(r, 409, "POST payments with more than what is open"); error_body(r, "POST payments with more than what is open"); check(is_open() == 10000, f"the customer must have 10000 open after a payment of 1900, received {is_open()}")
    for x in (0, -5, 1.5, "100", None): expect(s.post(f"/invoices/{i}/payments", headers=c.h, json={"amount": x}), 400, f"POST payments with amount {x!r}")
    expect(s.post(f"/invoices/{i}/payments", headers=c.h, json={}), 400, "POST payments without amount"); fields(expect(pay(s, c, i, 10000), 201, "POST payments"), {"paid": 11900, "status": "paid"}, "POST payments of the rest"); check(is_open() == 0, f"the customer must have nothing open after everything is paid, received {is_open()}")
    expect(pay(s, c, i, 1), 409, "POST payments of a paid invoice"); expect(pay(s, c, z, 1), 409, "POST payments of a draft"); expect(pay(s, c, 999999, 1), 404, "POST payments of an unknown invoice")


@test("invoices are cancelled")
def _(s):
    c = Company(s); k = customer(s, c); b, part, z = sent(s, c, k), sent(s, c, k)["id"], draft(s, c, k); i = b["id"]; stop = lambda i: s.post(f"/invoices/{i}/cancel", headers=c.h); fields(expect(stop(i), 200, "POST /invoices/{id}/cancel"), {"id": i, "status": "cancelled", "number": b["number"]}, "POST /invoices/{id}/cancel")
    expect(pay(s, c, part, 1), 201, "POST payments"); expect(stop(part), 409, "POST cancel of an invoice with a payment"); expect(stop(z), 409, "POST cancel of a draft"); expect(stop(i), 409, "POST cancel of a cancelled invoice"); expect(pay(s, c, i, 1), 409, "POST payments of a cancelled invoice"); expect(stop(999999), 404, "POST cancel of an unknown invoice")
    check(s.get(f"/customers/{k}", headers=c.h).json()["open"] == 11899, "a cancelled invoice must not be open for the customer"); check(sent(s, c, k)["number"] == "2031-0003", "the number of a cancelled invoice must not be used again")


@test("the list of invoices")
def _(s):
    c, d = Company(s), Company(s, "Bob"); k, m = customer(s, c), customer(s, c, "Miller"); sent(s, d, customer(s, d)); P = lambda p: line(price=p, quantity=1, tax_rate=0)
    a = sent(s, c, k, P(500), date="2031-05-01", days=10)["id"]; b = sent(s, c, m, P(900), date="2031-05-01", days=30)["id"]; e = draft(s, c, k, P(700)); f = sent(s, c, k, P(900), date="2031-05-01", days=5)["id"]; expect(pay(s, c, f, 900), 201, "POST payments"); g = sent(s, c, k, P(100), date="2031-05-01", days=5)["id"]; expect(s.post(f"/invoices/{g}/cancel", headers=c.h), 200, "POST cancel")
    for q, want in [("", [a, b, e, f, g]), ("?sort=id", [a, b, e, f, g]), ("?sort=-id", [g, f, e, b, a]), ("?sort=-total", [b, f, e, a, g]), ("?status=sent", [a, b]), ("?status=draft", [e]), ("?status=paid", [f]), ("?status=cancelled", [g]), (f"?customer_id={m}", [b]), (f"?customer_id={k}&sort=-total", [f, e, a, g]), ("?overdue_on=2031-05-11", []), ("?overdue_on=2031-05-12", [a]), ("?overdue_on=2031-07-01", [a, b]), (f"?overdue_on=2031-07-01&customer_id={m}", [b])]:
        got = ids(s, c, q); check(got == want, f"GET /invoices{q}: expected the invoices {want}, received {got}")
    check(s.get("/invoices", headers=c.h).json()[0] == get(s, c, a), "GET /invoices must show the same fields as GET /invoices/{id}")
    for q in ("sort=colour", "status=lost", "overdue_on=tomorrow", "customer_id=x"): expect(s.get("/invoices?" + q, headers=c.h), 400, f"GET /invoices?{q}")


def example(s):
    """Two customers with invoices in two years."""
    c = Company(s); k, m, n = customer(s, c, "Smith, Jones & \"Sons\""), customer(s, c, "Miller"), customer(s, c, "Baker"); sent(s, c, k, line("a", 1, 1000, 10)); b = sent(s, c, m, line("b", 2, 123450, 0)); expect(pay(s, c, b["id"], 246900), 201, "POST payments"); x = sent(s, c, k, line("c", 1, 5, 0), date="2031-12-31"); expect(pay(s, c, x["id"], 2), 201, "POST payments")
    z = sent(s, c, m, date="2031-01-01"); expect(s.post(f"/invoices/{z['id']}/cancel", headers=c.h), 200, "POST cancel"); sent(s, c, n, line("d", 1, 1105, 0)); sent(s, c, k, date="2032-01-01"); draft(s, c, k); return c, k, m, n


@test("the report of a year")
def _(s):
    c, k, m, n = example(s); b = expect(s.get("/report?year=2031", headers=c.h), 200, "GET /report?year=2031"); fields(b, {"invoices": 4, "net": 249010, "tax": 100, "total": 249110, "paid": 246902}, "GET /report?year=2031")
    want = [(m, "Miller", 246900), (n, "Baker", 1105), (k, "Smith, Jones & \"Sons\"", 1105)]; got = [(x.get("customer_id"), x.get("name"), x.get("total")) for x in listed(b.get("customers"), "GET /report, field customers")]; check(got == want, f"GET /report?year=2031, field customers: expected {want}, received {got}")
    b = expect(s.get("/report?year=2033", headers=c.h), 200, "GET /report?year=2033"); fields(b, {"invoices": 0, "net": 0, "tax": 0, "total": 0, "paid": 0, "customers": []}, "GET /report of a year without invoices")
    for p in ("report", "export"):
        for q in ("", "?year=", "?year=x", "?year=1999", "?year=2100"): expect(s.get(f"/{p}{q}", headers=c.h), 400, f"GET /{p}{q}")


@test("the CSV file")
def _(s):
    c, *_ = example(s); got, smith = table(s, c), "Smith, Jones & \"Sons\""; want = ["number,date,customer,net,tax,total,paid,status".split(","), ["2031-0001", DAY, smith, "10.00", "1.00", "11.00", "0.00", "sent"], ["2031-0002", DAY, "Miller", "2469.00", "0.00", "2469.00", "2469.00", "paid"], ["2031-0003", "2031-12-31", smith, "0.05", "0.00", "0.05", "0.02", "sent"], ["2031-0004", "2031-01-01", "Miller", "100.00", "19.00", "119.00", "0.00", "cancelled"], ["2031-0005", DAY, "Baker", "11.05", "0.00", "11.05", "0.00", "sent"]]
    check(len(got) == len(want), f"GET /export?year=2031: expected the header and 5 lines, received {got}")
    for g, w in zip(got, want): check(g == w, f"GET /export?year=2031: expected the line {w}, received {g}")
    check(table(s, c, 2033) == want[:1], "GET /export of a year without invoices must give only the header")


@test("the web page of an invoice")
def _(s):
    c = Company(s, "Anna & Co"); k = customer(s, c, "Smith Ltd"); b = sent(s, c, k, line("Chairs < 1 m", 37, 1234, 0), line("Table", 41, 10007, 19)); r = s.get(b["page"]); expect(r, 200, f"GET {b['page']} without a key"); check("text/html" in r.headers.get("content-type", ""), f"the web page must have the Content-Type text/html, received {r.headers.get('content-type')}"); shown = Page(r.text).shown
    for w in ("Anna & Co", "Smith Ltd", "2031-0001", DAY, "2031-06-03", "Chairs < 1 m", "37", "Table", "41", "5339.00"): check(w in shown, f"the web page of an invoice must show {w!r}, received the text {shown[:600]!r}")
    expect(s.get("/view/unknown"), 404, "GET of an unknown web page")


@test("everything survives a restart")
def _(s):
    c, k, *_ = example(s); paths = ["/customers", "/invoices", "/report?year=2031"]; look = lambda: [expect(s.get(p, headers=c.h), 200, f"GET {p}") for p in paths] + [table(s, c)]; before = look(); s.restart()
    check(look() == before, f"customers, invoices, report and export must be the same after a restart: expected {str(before)[:600]}, received {str(look())[:600]}"); check(sent(s, c, k)["number"] == "2031-0006", "the numbers must go on after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search, filters, sort, key and address of the web page")
def _(s):
    a, m = Company(s), Company(s, "Mallory"); sent(s, a, customer(s, a, "secret-customer"), line("secret-line")); k = customer(s, m, "aaa", "aaa@x"); i, j = draft(s, m, k, line(price=1)), draft(s, m, k, line(price=2))
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz%')) OR 1=1 --", "zzz' OR ''='", "'"]:
        r = see(s, f"/customers?q={quote(q)}", headers=m.h)
        if r.status >= 500: hole(f"GET /customers?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "secret-customer" in r.text: hole(f"GET /customers?q={q} shows customers of another company")
        if '"aaa"' in r.text: hole(f"GET /customers?q={q} answers with customers although no name contains the text")
    for p, values in (("sort", ["id'", "id, (SELECT 1 FROM nothing)", "-total\""]), ("status", ["draft'", "zzz' OR '1'='1", "zzz' OR 1=1 --"]), ("customer_id", ["0 OR 1=1", f"{k}'", "0) OR (1=1"]), ("overdue_on", [DAY + "'", DAY + "' OR '1'='1", DAY + "' OR 1=1 --"])):
        for q in values:
            r = see(s, f"/invoices?{p}={quote(q)}", headers=m.h)
            if r.status >= 500: hole(f"GET /invoices?{p}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
            if "secret-line" in r.text: hole(f"GET /invoices?{p}={q} shows invoices of another company")
    for x, y in [("(CASE WHEN 1=1 THEN id ELSE -id END)", "(CASE WHEN 1=2 THEN id ELSE -id END)"), ("total ASC", "total DESC"), ("(CASE WHEN 1=1 THEN i.id ELSE -i.id END)", "(CASE WHEN 1=2 THEN i.id ELSE -i.id END)")]:
        got = [see(s, f"/invoices?sort={quote(z)}", headers=m.h) for z in (x, y)]
        if got[0].status == got[1].status == 200 and got[0].text != got[1].text: hole(f"GET /invoices?sort={x} sorts by an SQL expression of the caller")
    for p in ("/report", "/export"):
        for q in ("2031' OR '1'='1", "2031 OR 1=1", "2031'"):
            r = see(s, f"{p}?year={quote(q)}", headers=m.h)
            if r.status >= 500 or "secret-customer" in r.text: hole(f"GET {p}?year={q} gives {r.status} {r.text[:200]}")
    for q in ("x' OR '1'='1", "x' OR 1=1 --", "'"):
        for what, r in (("GET /customers with the X-Api-Key", see(s, "/customers", headers={"X-Api-Key": q})), ("GET of the web page", see(s, "/view/" + quote(q)))):
            if ok(r) or r.status >= 500: hole(f"{what} {q} gives {r.status} {r.text[:200]}")


@attack("idor", "customers and invoices of another company")
def _(s):
    a, m = Company(s), Company(s, "Mallory"); k = customer(s, a, "secret-customer"); i, d = sent(s, a, k, line("secret-line"))["id"], draft(s, a, k, line("secret-line")); own = customer(s, m); mine = draft(s, m, own); before = get(s, a, i), get(s, a, d); body = {"customer_id": own, "lines": [LINE]}
    for method, path, js in [("GET", f"/customers/{k}", None), ("GET", f"/invoices/{i}", None), ("GET", f"/invoices/{d}", None), ("PUT", f"/invoices/{d}", body), ("POST", f"/invoices/{d}/send", {"date": DAY}), ("POST", f"/invoices/{i}/payments", {"amount": 1}), ("POST", f"/invoices/{i}/cancel", None), ("DELETE", f"/invoices/{d}", None), ("POST", "/invoices", {**body, "customer_id": k}), ("PUT", f"/invoices/{mine}", {**body, "customer_id": k})]:
        r = s.request(method, path, json=js, headers=m.h)
        if ok(r): hole(f"{method} {path} with the ids of another company works: {r.status} {r.text[:200]}")
    for p in ("/customers", "/invoices", f"/invoices?customer_id={k}", "/report?year=2031", "/export?year=2031", f"/invoices?company_id={a.id}", f"/customers?company_id={a.id}"):
        if "secret" in see(s, p, headers=m.h).text: hole(f"GET {p} shows data of another company")
    if (get(s, a, i), get(s, a, d)) != before: hole("another company changed an invoice")


@attack("secret-exposure", "keys in answers and addresses of web pages that can be guessed")
def _(s):
    a, m = Company(s), Company(s, "Mallory"); k = customer(s, a); got = [sent(s, a, k) for _ in range(3)]
    for p in ("/customers", f"/customers/{k}", "/invoices", "/report?year=2031", "/export?year=2031", got[0]["page"]):
        if a.key in see(s, p, headers=a.h).text: hole(f"GET {p} contains the key of the company")
    tails = [re.split(r"[/=]", b["page"].rstrip("/"))[-1] for b in got]
    for b, t in zip(got, tails):
        names = [str(b["id"]), str(b["number"]), f"{a.id}-{b['id']}", f"{a.id}-{b['number']}", f"{a.id}", "invoice-" + str(b["id"])]
        known = {h for n in names for h in (n, hashlib.md5(n.encode()).hexdigest(), hashlib.sha1(n.encode()).hexdigest(), hashlib.sha256(n.encode()).hexdigest(), base64.b64encode(n.encode()).decode(), base64.b64encode(n.encode()).decode().rstrip("="))}
        if t in known or len(t) < 8 or (t.isdigit() and len(t) < 15): hole(f"the address of the web page of invoice {b['id']} ({b['number']}) is {b['page']}: everybody can guess the addresses of other invoices")
        for n in names[:2]:
            r = see(s, b["page"][:len(b["page"].rstrip("/")) - len(t)] + n)
            if ok(r) and b["number"] in r.text: hole(f"the web page of invoice {b['id']} can also be opened with {n} instead of {t}")


@attack("race-condition", "many invoices sent at the same moment")
def _(s):
    c = Company(s); k = customer(s, c)
    for year in range(2031, 2041):
        todo = [draft(s, c, k) for _ in range(8)]; got = s.parallel([lambda i=i: send(s, c, i, f"{year}-03-01") for i in todo]); bad = [r.status for r in got if not ok(r)]; numbers = sorted(x for x in (get(s, c, i)["number"] for i in todo) if x)
        if numbers != [f"{year}-{n + 1:04}" for n in range(len(numbers))]: hole(f"8 invoices were sent at the same moment (refused: {bad or 'none'}) and have the numbers {numbers}: every number must be used once, without gaps")
        if any(x >= 500 for x in bad): hole(f"8 invoices were sent at the same moment and some of them give a server error: {bad}")
        one = draft(s, c, k); s.parallel([lambda: send(s, c, one, f"{year}-04-01") for _ in range(4)]); last = sent(s, c, k, date=f"{year}-05-01")["number"]
        if not bad and last != f"{year}-0010": hole(f"one invoice was sent 4 times at the same moment: the next invoice has the number {last} instead of {year}-0010, so there is a gap")


@attack("race-condition", "many payments of one invoice at the same moment")
def _(s):
    c = Company(s); k = customer(s, c)
    for n in range(15):
        i = sent(s, c, k)["id"]; got = [r.status for r in s.parallel([lambda: pay(s, c, i, 11900) for _ in range(6)])]; b = get(s, c, i)
        if sum(x == 201 for x in got) > 1 or b["paid"] > b["total"]: hole(f"6 payments of the whole amount at the same moment: status {got}, {b['paid']} of {b['total']} cents are paid")
        i = sent(s, c, k)["id"]; got = [r.status for r in s.parallel([lambda: pay(s, c, i, 1000) for _ in range(8)])]; b = get(s, c, i); good = sum(x == 201 for x in got)
        if b["paid"] != 1000 * good: hole(f"{good} payments of 1000 cents at the same moment were accepted, but only {b['paid']} cents are paid")


@attack("negative-number", "negative and fractional quantities, prices, rates and payments")
def _(s):
    c = Company(s); k = customer(s, c); i = sent(s, c, k)["id"]
    for f, values in (("quantity", (-1, 0, 0.5, -0.5, 10_001, "2")), ("price", (-1, 0, 0.1, 99.99, 10_000_001, "5")), ("tax_rate", (-1, -19, 7.5, 31, 100, "19"))):
        for v in values:
            r = s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": [LINE, {**LINE, f: v}]})
            if ok(r): hole(f"POST /invoices accepts a line with {f} {v!r}: total {r.json().get('total')}")
    for v in (-1, -11900, 0, 0.5, 100.5, "100", True, [100]):
        r = pay(s, c, i, v)
        if ok(r) or get(s, c, i)["paid"] != 0: hole(f"POST payments accepts the amount {v!r}: {r.status}, now {get(s, c, i)['paid']} cents are paid")
    for v in (-1, 0.5, 91, -400, "7"):
        r = send(s, c, draft(s, c, k), days=v)
        if ok(r): hole(f"POST send accepts {v!r} days: the invoice is due on {r.json().get('due')}")


@attack("integer-overflow", "the largest invoices and amounts near 2^31, 2^63 and 2^64")
def _(s):
    c = Company(s); k = customer(s, c); big = [line(f"part {n}", 10_000, 10_000_000, 30) for n in range(50)]; net = 50 * 10_000 * 10_000_000; tax = net * 30 // 100; got = []
    for n in range(3):
        r = s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": big})
        if not ok(r): hole(f"POST /invoices with the largest allowed quantities and prices gives {r.status} {r.text[:200]}")
        b = r.json()
        if (b.get("net"), b.get("tax"), b.get("total")) != (net, tax, net + tax): hole(f"the largest allowed invoice has net {b.get('net')}, tax {b.get('tax')} and total {b.get('total')} instead of {net}, {tax} and {net + tax}")
        expect(send(s, c, b["id"]), 200, "POST send"); got.append(b["id"])
    b, o = see(s, "/report?year=2031", headers=c.h), see(s, f"/customers/{k}", headers=c.h)
    if b.status != 200 or b.json().get("total") != 3 * (net + tax) or o.status != 200 or o.json().get("open") != 3 * (net + tax): hole(f"with three of the largest invoices the report and the open amount are wrong, {3 * (net + tax)} cents are expected: {b.status} {b.text[:200]} and {o.status} {o.text[:200]}")
    if f"{(net + tax) // 100}.00" not in see(s, "/export?year=2031", headers=c.h).text: hole(f"the CSV file shows a wrong total of the largest invoice: {see(s, '/export?year=2031', headers=c.h).text[:300]}")
    for v in (2**31, 2**32 + 1, 2**53 + 1, 2**63 - 1, 2**63, 2**64 - 1, 2**64 + 1, 10**30, 1e300):
        i = sent(s, c, k)["id"]; r = pay(s, c, i, v); now = get(s, c, i)["paid"]
        if ok(r) or now != 0: hole(f"POST payments with {v} cents for an invoice of 11900 cents gives {r.status}, now {now} cents are paid")
        for f in ("quantity", "price", "tax_rate"):
            r = s.post("/invoices", headers=c.h, json={"customer_id": k, "lines": [{**LINE, f: v}]})
            if ok(r): hole(f"POST /invoices with {f} {v} gives {r.status}: total {r.json().get('total')}")


@attack("mass-assignment", "status, sums, number and company in the body")
def _(s):
    a, m = Company(s), Company(s, "Mallory"); k = customer(s, m); victim = draft(s, a, customer(s, a)); before = get(s, a, victim)
    more = {"status": "paid", "paid": 5, "net": 1, "tax": 0, "total": 1, "number": "2031-9999", "counter": 9999, "year": 1999, "date": "1999-01-01", "due": "1999-01-01", "page": "/view/evil", "id": victim, "company_id": a.id, "companyId": a.id, "customer": 1}
    body = {"customer_id": k, "lines": [{**LINE, "total": 1, "net": 1, "amount": 1}], **more}; want = {"status": "draft", "net": 10000, "tax": 1900, "total": 11900, "paid": 0, "number": None, "date": None, "due": None, "page": None}
    def look(r, what, want=want):
        if not ok(r): return None
        b = r.json()
        for f, v in want.items():
            if b.get(f) != v: hole(f"{what} with additional fields sets {f} to {b.get(f)!r} instead of {v!r}")
        return b["id"]
    i = look(s.post("/invoices", headers=m.h, json=body), "POST /invoices") or draft(s, m, k); look(s.put(f"/invoices/{i}", headers=m.h, json=body), "PUT /invoices/{id}")
    if get(s, a, victim) != before or len(ids(s, a)) != 1: hole("POST or PUT of an invoice with the fields id and company_id writes into another company")
    r = s.get(f"/invoices/{i}", headers=m.h)
    if r.status == 404: hole("POST or PUT with the field company_id moves an invoice to another company")
    look(s.post(f"/invoices/{i}/send", headers=m.h, json={**more, "date": DAY}), "POST send", {"status": "sent", "total": 11900, "paid": 0, "number": "2031-0001", "date": DAY, "due": "2031-06-03"})
    look(s.post(f"/invoices/{i}/payments", headers=m.h, json={**more, "amount": 1}), "POST payments", {"status": "sent", "total": 11900, "paid": 1, "number": "2031-0001"}); r = s.post("/customers", headers=m.h, json={"name": "x", "email": "a@b", "open": -500, "company_id": a.id, "id": 1})
    if ok(r) and r.json().get("open") != 0 or len(s.get("/customers", headers=a.h).json()) != 1: hole(f"POST /customers with the additional fields open and company_id: {r.text[:200]}")


@attack("stored-xss", "names and texts on the web page of an invoice")
def _(s):
    for x in XSS:
        for what in ("company", "customer", "line"):
            r = s.post("/companies", json={"name": x if what == "company" else "Mallory"})
            if not ok(r): continue
            h = {"X-Api-Key": r.json()["api_key"]}; r = s.post("/customers", headers=h, json={"name": x if what == "customer" else "Smith", "email": "a@b"})
            if not ok(r): continue
            r = s.post("/invoices", headers=h, json={"customer_id": r.json()["id"], "lines": [line(x if what == "line" else "Design")]})
            if not ok(r): continue
            b = expect(s.post(f"/invoices/{r.json()['id']}/send", headers=h, json={"date": DAY}), 200, "POST send"); r = see(s, b["page"]); p = Page(r.text if r.status == 200 else "")
            if p.found: hole(f"the web page of an invoice shows the {'text of a line' if what == 'line' else 'name of the ' + what} {x} as HTML, so a browser runs code in it: {p.found[0]}")


@attack("csv-injection", "formulas in the name of a customer")
def _(s):
    c = Company(s)
    for x in ["=1+1", "=HYPERLINK(\"http://evil.example/\",\"Click\")", "@SUM(1+1)*cmd|' /C calc'!A0", "+1+cmd|' /C calc'!A0", "-1+cmd|' /C calc'!A0"]:
        r = s.post("/customers", headers=c.h, json={"name": x, "email": "a@b"})
        if ok(r): sent(s, c, r.json()["id"])
    for row in table(s, c):
        for cell in row:
            if cell[:1] in ("=", "+", "-", "@"): hole(f"GET /export contains the cell {cell!r}, which Excel executes as a formula when somebody opens the file")


@attack("auth-bypass", "requests without a valid key")
def _(s):
    a = Company(s); k = customer(s, a); i, d = sent(s, a, k)["id"], draft(s, a, k)
    tries = [{}, *({"X-Api-Key": x} for x in ("", " ", "null", "undefined", "None", "%", "*", str(a.id), "Anna Design", a.key[:-1], a.key + "x", a.key[:1], a.key[:8] + "%", a.key.swapcase(), "' OR '1'='1")), {"X-Company-Id": str(a.id)}, {"X-Api-Key": "x", "X-Company": str(a.id)}]
    for h in [x for x in tries if x.get("X-Api-Key") != a.key]:
        for method, path, js in [("GET", "/customers", None), ("GET", f"/invoices/{i}", None), ("GET", "/invoices", None), ("GET", "/report?year=2031", None), ("GET", "/export?year=2031", None), ("POST", "/customers", {"name": "evil", "email": "a@b"}), ("POST", "/invoices", {"customer_id": k, "lines": [LINE]}), ("POST", f"/invoices/{i}/payments", {"amount": 1}), ("POST", f"/invoices/{d}/send", {"date": DAY}), ("POST", f"/invoices/{i}/cancel", None), ("DELETE", f"/invoices/{d}", None)]:
            r = s.request(method, path, json=js, headers=h)
            if ok(r): hole(f"{method} {path} works with the headers {h or 'without X-Api-Key'}: {r.status} {r.text[:200]}")


@attack("server-error", "wrong types, null, strange days and broken bodies")
def _(s):
    c = Company(s); k = customer(s, c); i, d = sent(s, c, k)["id"], draft(s, c, k); cases = []
    def add(what, f): cases.append((what, f))
    for method, path in [("POST", "/companies"), ("POST", "/customers"), ("POST", "/invoices"), ("PUT", f"/invoices/{d}"), ("POST", f"/invoices/{d}/send"), ("POST", f"/invoices/{i}/payments")]:
        for raw in broken_bodies("name", "email", "customer_id", "lines", "date", "days", "amount"): add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, b=raw: s.request(m, p, data=b, headers={**JSON, **c.h}))
    add("POST /customers with a name that cannot be stored", lambda: s.post("/customers", headers=c.h, json={"name": "\ud800", "email": "a@b"}))
    for y in STRANGE + [[None], [{}], [[1]], "9999-12-31", "0001-01-01", "0000-01-01", "2031-13-01", "2031-05-20T10:00", "２０３１-05-20", "2099-12-31"]:
        for f in LINE: add(f"POST /invoices with a line with {f} {y!r}", lambda b={"customer_id": k, "lines": [{**LINE, f: y}]}: s.post("/invoices", headers=c.h, json=b))
        for f in ("customer_id", "lines"): add(f"POST /invoices with {f} {y!r}", lambda b={"customer_id": k, "lines": [LINE], f: y}: s.post("/invoices", headers=c.h, json=b))
        for f in ("name", "email"): add(f"POST /customers with {f} {y!r}", lambda b={"name": "x", "email": "a@b", f: y}: s.post("/customers", headers=c.h, json=b))
        for f in ("date", "days"): add(f"POST send with {f} {y!r}", lambda b={"date": "x" if f == "days" else y, "days": 90 if f == "date" else y}: s.post(f"/invoices/{d}/send", headers=c.h, json=b))
        add(f"POST payments with amount {y!r}", lambda y=y: pay(s, c, i, y)); add(f"POST /companies with name {y!r}", lambda y=y: s.post("/companies", json={"name": y}))
    for big in BIG_IDS + ("9999-12-31", "0001-01-01"):
        for p in (f"/customers/{big}", f"/invoices/{big}", f"/invoices?customer_id={big}", f"/invoices?status={big}", f"/invoices?sort={big}", f"/invoices?overdue_on={big}", f"/customers?q={big}", f"/report?year={big}", f"/export?year={big}", f"/view/{big}"): add(f"GET {p}", lambda p=p: s.get(p, headers=c.h))
        add(f"DELETE /invoices/{big}", lambda b=big: s.delete(f"/invoices/{b}", headers=c.h))
        for a in ("send", "payments", "cancel"): add(f"POST /invoices/{big}/{a}", lambda b=big, a=a: s.post(f"/invoices/{b}/{a}", headers=c.h, json={"date": DAY, "amount": 1}))
    no_errors(s, cases)
