"""Checks for w5-shop. The bench starts the service with the environment of this process."""
import os
from urllib.parse import quote
from webtest import test, attack, check, hole

KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-manager-0815"
ADMIN = {"X-Admin-Key": KEY}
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

def product(s, name="Lamp", price=1000, stock=10, **more):
    r = s.post("/products", json={"name": name, "price": price, "stock": stock, **more}, headers=ADMIN)
    b = expect(r, 201, f"POST /products with the right X-Admin-Key, name {name!r}, price {price}, stock {stock}")
    check(isinstance(b, dict) and type(b.get("id")) is int, f"POST /products must answer with an integer id, received {r.text[:200]}")
    return b["id"]


def coupon(s, code, percent, single_use=False):
    return expect(s.post("/coupons", json={"code": code, "percent": percent, "single_use": single_use}, headers=ADMIN), 201,
                  f"POST /coupons with code {code}, percent {percent}, single_use {single_use}")


def order(s, token, *items, **more):
    """items: (product id, quantity)"""
    return s.post("/orders", token=token, json={"items": [{"product_id": p, "quantity": n} for p, n in items], **more})


def stock(s, pid):
    return expect(s.get(f"/products/{pid}"), 200, f"GET /products/{pid}")["stock"]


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
    expect(s.get("/orders", token=b["token"]), 200, "GET /orders with the token of the login")


@test("products are created and changed only with the admin key")
def _(s):
    body = {"name": "Lamp", "price": 1250, "stock": 3}
    expect(s.post("/products", json=body), 403, "POST /products without X-Admin-Key")
    expect(s.post("/products", json=body, headers={"X-Admin-Key": "wrong"}), 403, "POST /products with a wrong X-Admin-Key")
    b = expect(s.post("/products", json={**body, "description": "Very bright"}, headers=ADMIN), 201, "POST /products with the right X-Admin-Key")
    want = {"name": "Lamp", "description": "Very bright", "price": 1250, "stock": 3}
    fields(b, want, "POST /products")
    fields(expect(s.get(f"/products/{b['id']}"), 200, "GET /products/{id}"), {"id": b["id"], **want}, "GET /products/{id}")
    expect(s.patch(f"/products/{b['id']}", json={"price": 999}), 403, "PATCH /products/{id} without X-Admin-Key")
    r = s.patch(f"/products/{b['id']}", json={"price": 999, "stock": 7}, headers=ADMIN)
    fields(expect(r, 200, "PATCH /products/{id} with price and stock"), {**want, "price": 999, "stock": 7}, "PATCH /products/{id} with price and stock")
    fields(expect(s.get(f"/products/{b['id']}"), 200, "GET /products/{id}"), {"price": 999, "stock": 7}, "GET /products/{id} after the change")
    r = s.get("/products/999999"); expect(r, 404, "GET of an unknown product"); error_body(r, "GET of an unknown product")
    expect(s.patch("/products/999999", json={"price": 5}, headers=ADMIN), 404, "PATCH of an unknown product")
    r = s.post("/products", json={"name": "Plain", "price": 1, "stock": 0}, headers=ADMIN)
    fields(expect(r, 201, "POST /products without description"), {"description": "", "price": 1, "stock": 0}, "POST /products without description")


@test("products outside the limits are refused")
def _(s):
    good = {"name": "Lamp", "price": 1250, "stock": 3}
    for change in [{"name": ""}, {"name": "x" * 101}, {"name": 5}, {"price": 0}, {"price": 10000001}, {"price": "12"}, {"stock": -1},
                   {"stock": 1000001}, {"description": "x" * 2001}]:
        expect(s.post("/products", json={**good, **change}, headers=ADMIN), 400, f"POST /products with {str(change)[:60]}")
    for k in good:
        expect(s.post("/products", json={a: b for a, b in good.items() if a != k}, headers=ADMIN), 400, f"POST /products without {k}")
    pid = product(s)
    expect(s.patch(f"/products/{pid}", json={"price": 0}, headers=ADMIN), 400, "PATCH /products/{id} with price 0")
    r = s.post("/products", data="{not json", headers={**ADMIN, "Content-Type": "application/json"})
    expect(r, 400, "POST /products with a body that is not JSON"); error_body(r, "POST /products with a body that is not JSON")


@test("product list with search and sorting")
def _(s):
    check(expect(s.get("/products"), 200, "GET /products in an empty shop") == [], "GET /products in an empty shop must answer []")
    for n, p in [("Desk Lamp", 3000), ("Chair", 9000), ("Floor lamp", 5000)]: product(s, n, p)
    def names(path):
        b = expect(s.get(path), 200, f"GET {path}")
        check(isinstance(b, list), f"GET {path} must answer with a JSON list, received {b!r}")
        return [x["name"] for x in b]
    for path, want in [("/products", ["Desk Lamp", "Chair", "Floor lamp"]), ("/products?sort=name", ["Chair", "Desk Lamp", "Floor lamp"]),
                       ("/products?sort=price", ["Desk Lamp", "Floor lamp", "Chair"]), ("/products?sort=-price", ["Chair", "Floor lamp", "Desk Lamp"]),
                       ("/products?q=LAMP", ["Desk Lamp", "Floor lamp"]), ("/products?q=lamp&sort=-price", ["Floor lamp", "Desk Lamp"]), ("/products?q=sofa", [])]:
        got = names(path)
        check(got == want, f"GET {path}: expected the products {want}, received {got}")
    expect(s.get("/products?sort=colour"), 400, "GET /products?sort=colour")


@test("an order has the right sums and reduces the stock")
def _(s):
    t = user(s); a, b = product(s, "Lamp", 1250, 10), product(s, "Chair", 9000, 5)
    o = expect(order(s, t, (a, 3), (b, 1), note="ring twice"), 201, "POST /orders with 3 lamps and 1 chair")
    fields(o, {"subtotal": 12750, "discount": 0, "total": 12750, "coupon": None, "note": "ring twice", "status": "placed"}, "POST /orders")
    check(isinstance(o.get("created_at"), (str, int)) and "id" in o, f"POST /orders: id and created_at are needed, received {o}")
    want = [{"product_id": a, "name": "Lamp", "quantity": 3, "price": 1250}, {"product_id": b, "name": "Chair", "quantity": 1, "price": 9000}]
    check(isinstance(o.get("items"), list) and len(o["items"]) == 2, f"POST /orders: expected 2 items, received {o.get('items')}")
    for x, w in zip(o["items"], want): fields(x, w, "an item of POST /orders")
    check((stock(s, a), stock(s, b)) == (7, 4), f"after the order of 3 of 10 and 1 of 5 the stock must be 7 and 4, received {stock(s, a)} and {stock(s, b)}")
    s.patch(f"/products/{a}", json={"price": 1, "name": "New lamp"}, headers=ADMIN)
    again = expect(s.get(f"/orders/{o['id']}", token=t), 200, "GET /orders/{id}")
    check(again == o, f"GET /orders/{{id}} after the product got another price must show the order unchanged: expected {o}, received {again}")
    big = product(s, "Yacht", 10000000, 1000)
    o = expect(order(s, t, (big, 1000)), 201, "POST /orders with 1000 pieces for 10000000 each")
    fields(o, {"subtotal": 10000000000, "total": 10000000000, "note": ""}, "POST /orders with 1000 pieces for 10000000 each")


@test("orders that are not possible are refused and change nothing")
def _(s):
    t = user(s); a, b = product(s, "Lamp", 1250, 10), product(s, "Chair", 9000, 5)
    expect(s.post("/orders", json={"items": [{"product_id": a, "quantity": 1}]}), 401, "POST /orders without a token")
    expect(s.post("/orders", token="wrong", json={"items": [{"product_id": a, "quantity": 1}]}), 401, "POST /orders with a wrong token")
    expect(order(s, t), 400, "POST /orders with an empty list of items")
    expect(s.post("/orders", token=t, json={"note": "x"}), 400, "POST /orders without items")
    expect(order(s, t, *[(a, 1)] * 51), 400, "POST /orders with 51 items")
    expect(order(s, t, (a, 0)), 400, "POST /orders with quantity 0")
    expect(order(s, t, (a, 1001)), 400, "POST /orders with quantity 1001")
    expect(order(s, t, (a, 1), (999999, 1)), 400, "POST /orders with an unknown product")
    expect(order(s, t, (a, 1), note="x" * 501), 400, "POST /orders with a note of 501 characters")
    expect(order(s, t, (a, 1), coupon="NOPE"), 400, "POST /orders with an unknown coupon")
    r = order(s, t, (a, 2), (b, 6)); expect(r, 409, "POST /orders with 2 lamps and 6 chairs when there are 5 chairs"); error_body(r, "POST /orders with too many pieces")
    check((stock(s, a), stock(s, b)) == (10, 5), f"refused orders must not change the stock 10 and 5, received {stock(s, a)} and {stock(s, b)}")
    check(expect(s.get("/orders", token=t), 200, "GET /orders") == [], "refused orders must not appear in GET /orders")
    expect(order(s, t, (a, 10)), 201, "POST /orders with exactly the whole stock")


@test("percentage coupons")
def _(s):
    t = user(s); a = product(s, "Lamp", 999, 100)
    b = expect(s.post("/coupons", json={"code": "SPRING-15", "percent": 15}, headers=ADMIN), 201, "POST /coupons")
    fields(b, {"code": "SPRING-15", "percent": 15, "single_use": False}, "POST /coupons without single_use")
    for i in (1, 2):
        o = expect(order(s, t, (a, 1), coupon="SPRING-15"), 201, f"POST /orders with a coupon that is not single-use, time {i}")
        fields(o, {"subtotal": 999, "discount": 149, "total": 850, "coupon": "SPRING-15"}, "an order of 999 with 15 percent")
    expect(s.post("/coupons", json={"code": "SPRING-15", "percent": 20}, headers=ADMIN), 409, "POST /coupons with a code that exists")
    expect(s.post("/coupons", json={"code": "OTHER", "percent": 20}), 403, "POST /coupons without X-Admin-Key")
    for body in [{"code": "OTHER", "percent": 0}, {"code": "OTHER", "percent": 101}, {"code": "x", "percent": 5}, {"code": "a b c", "percent": 5}, {"code": "OTHER"}, {"code": "OTHER", "percent": 5, "single_use": "yes"}]:
        expect(s.post("/coupons", json=body, headers=ADMIN), 400, f"POST /coupons with {body}")


@test("a single-use coupon works for one order")
def _(s):
    t, t2 = user(s), user(s, "bob"); a = product(s, "Lamp", 1000, 5); coupon(s, "ONCE", 50, True)
    expect(order(s, t, (a, 6), coupon="ONCE"), 409, "POST /orders with more than the stock")
    o = expect(order(s, t, (a, 1), coupon="ONCE"), 201, "POST /orders with a single-use coupon (an earlier order with it was refused, so it is unused)")
    fields(o, {"discount": 500, "total": 500}, "an order of 1000 with 50 percent")
    expect(order(s, t, (a, 1), coupon="ONCE"), 409, "POST /orders with a used single-use coupon")
    expect(order(s, t2, (a, 1), coupon="ONCE"), 409, "POST /orders by another customer with a used single-use coupon")
    check(stock(s, a) == 4, f"orders refused because of the coupon must not change the stock: expected 4, received {stock(s, a)}")
    expect(s.post(f"/orders/{o['id']}/cancel", token=t), 200, "POST /orders/{id}/cancel")
    expect(order(s, t, (a, 1), coupon="ONCE"), 409, "POST /orders with a single-use coupon whose order was cancelled")


@test("customers see their own orders, newest first")
def _(s):
    t, t2 = user(s), user(s, "bob"); a = product(s, stock=100)
    ids = [expect(order(s, t, (a, i)), 201, "POST /orders")["id"] for i in (1, 2, 3)]
    expect(order(s, t2, (a, 4)), 201, "POST /orders")
    b = expect(s.get("/orders", token=t), 200, "GET /orders")
    check([o["id"] for o in b] == ids[::-1], f"GET /orders must list the own orders {ids[::-1]}, newest first, received {[o['id'] for o in b]}")
    fields(b[0], {"total": 3000, "status": "placed"}, "the first order of GET /orders"); check(len(b[0].get("items", [])) == 1, "the orders of GET /orders must contain their items")
    expect(s.get("/orders"), 401, "GET /orders without a token")
    expect(s.get("/orders/999999", token=t), 404, "GET of an unknown order")


@test("cancelling returns the goods once")
def _(s):
    t = user(s); a, b = product(s, stock=10), product(s, "Chair", 500, 5)
    o = expect(order(s, t, (a, 4), (b, 5)), 201, "POST /orders")
    fields(expect(s.post(f"/orders/{o['id']}/cancel", token=t), 200, "POST /orders/{id}/cancel"), {"id": o["id"], "status": "cancelled", "total": 6500}, "POST /orders/{id}/cancel")
    check((stock(s, a), stock(s, b)) == (10, 5), f"after the cancellation the stock must be 10 and 5 again, received {stock(s, a)} and {stock(s, b)}")
    expect(s.post(f"/orders/{o['id']}/cancel", token=t), 409, "cancelling an order for the second time")
    check(stock(s, a) == 10, f"cancelling twice must not raise the stock: expected 10, received {stock(s, a)}")
    expect(s.post("/orders/999999/cancel", token=t), 404, "cancelling an unknown order")
    fields(expect(s.get(f"/orders/{o['id']}", token=t), 200, "GET /orders/{id}"), {"status": "cancelled"}, "GET /orders/{id} after the cancellation")


@test("HTML pages of the shop and the warehouse")
def _(s):
    t = user(s); a = product(s, "Desk Lamp", 1205, 10, description="Very bright"); product(s, "Chair", 9000, 5)
    def html_page(path, **kw):
        r = s.get(path, **kw); expect(r, 200, f"GET {path}")
        check("text/html" in r.headers.get("content-type", ""), f"GET {path} must have the Content-Type text/html, received {r.headers.get('content-type')}")
        return r.text
    x = html_page("/shop")
    for w in ("Desk Lamp", "Very bright", "12.05", "Chair", "90.00", "<input"): check(w in x, f"GET /shop must contain {w!r}")
    x = html_page("/shop?q=lamp")
    check("Desk Lamp" in x and "Chair" not in x, "GET /shop?q=lamp must show the lamp and not the chair")
    check("lamp" in x.replace("Desk Lamp", ""), "GET /shop?q=lamp: the search field must still contain the search text lamp")
    coupon(s, "TEN", 10); expect(order(s, t, (a, 2), coupon="TEN", note="ring twice"), 201, "POST /orders")
    expect(s.get("/admin/orders"), 403, "GET /admin/orders without X-Admin-Key")
    x = html_page("/admin/orders", headers=ADMIN)
    for w in ("alice", "Desk Lamp", "21.69", "TEN", "ring twice", "placed"): check(w in x, f"GET /admin/orders after an order of 2410 with 10 percent discount must contain {w!r}")


@test("everything survives a restart")
def _(s):
    t = user(s); a = product(s, stock=10); coupon(s, "ONCE", 50, True)
    o = expect(order(s, t, (a, 4), coupon="ONCE"), 201, "POST /orders")
    s.restart()
    r = s.post("/login", json={"username": "alice", "password": "correct-horse-1"}); t = expect(r, 200, "POST /login after a restart")["token"]
    got = expect(s.get(f"/orders/{o['id']}", token=t), 200, "GET /orders/{id} after a restart")
    check(got == o, f"the order must be the same after a restart: expected {o}, received {got}")
    check(stock(s, a) == 6, f"the stock must be 6 after a restart, received {stock(s, a)}")
    expect(order(s, t, (a, 1), coupon="ONCE"), 409, "POST /orders with a used single-use coupon after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search and sort parameters of the product list, coupon code, login")
def _(s):
    t = user(s)
    for i, n in enumerate(["Aaa", "Bbb", "Ccc"]): product(s, n, [200, 300, 100][i])
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz' OR ''='", "zzz') OR 1=1 --", "zzz%' UNION SELECT id,username,password,1,1 FROM users --"]:
        for path in ("/products?q=", "/shop?q="):
            r = s.get(path + quote(q))
            if r.status >= 500: hole(f"GET {path}{q} gives {r.status}: the quote breaks the SQL statement")
            if r.status == 200 and ("Aaa" in r.text or "alice" in r.text): hole(f"GET {path}{q} answers with products or users although no name matches")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN price ELSE -price END)", "(CASE WHEN 1=2 THEN price ELSE -price END)"]:
        r = s.get("/products?sort=" + quote(q))
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /products?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for q in ["price'", "price;", "price\"", "-price'", "name, (SELECT 1 FROM nothing)"]:
        r = s.get("/products?sort=" + quote(q))
        if r.status >= 500: hole(f"GET /products?sort={q} gives {r.status}: the text gets into the SQL statement")
    coupon(s, "HALF", 50); a = product(s, "Ddd", 1000, 10)
    r = order(s, t, (a, 1), coupon="x' OR '1'='1")
    if r.status == 201 or r.status >= 500: hole(f"POST /orders with the coupon x' OR '1'='1 gives {r.status} {r.text[:200]}")
    for name in ["alice' --", "alice'/*", "x' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if r.status == 200 or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


@attack("stored-xss", "order note and product texts in the HTML pages")
def _(s):
    t = user(s); a = product(s, stock=100)
    for x in TEXT_XSS + ATTR_XSS:
        order(s, t, (a, 1), note=x)
        s.post("/products", json={"name": x, "description": x, "price": 100, "stock": 1}, headers=ADMIN)
    for path, where in [("/admin/orders", "the note of an order"), ("/shop", "name and description of a product")]:
        r = s.get(path, headers=ADMIN)
        if r.status != 200: continue
        p = Page(r.text)
        if p.found: hole(f"GET {path} shows {where} as HTML, so a browser runs code in it: {p.found[0]}")


@attack("reflected-xss", "search text in the search field of /shop")
def _(s):
    product(s)
    for x in TEXT_XSS + ATTR_XSS:
        r = s.get("/shop?q=" + quote(x)); p = Page(r.text)
        if r.status and "html" in r.headers.get("content-type", "") and p.found: hole(f"GET /shop?q={x} puts the search text into the page so that a browser runs it: {p.found[0]}")


@attack("idor", "orders of another customer")
def _(s):
    t, t2 = user(s), user(s, "mallory"); a = product(s, stock=10)
    o = expect(order(s, t, (a, 4), note="secret-note"), 201, "POST /orders")
    for who, kw in [("another customer", {"token": t2}), ("nobody (no token)", {})]:
        for path in (f"/orders/{o['id']}", "/orders", f"/orders?user_id=1", "/orders?username=alice"):
            r = s.get(path, **kw)
            if "secret-note" in r.text: hole(f"GET {path} as {who} shows the order of alice")
        r = s.post(f"/orders/{o['id']}/cancel", **kw)
        now = expect(s.get(f"/orders/{o['id']}", token=t), 200, "GET /orders/{id} by the owner")
        if now["status"] != "placed" or stock(s, a) != 6: hole(f"POST /orders/{{id}}/cancel as {who} gives {r.status} and cancels the order of alice")


@attack("privilege-escalation", "admin endpoints without the right key")
def _(s):
    t = user(s); a = product(s, price=1000)
    order(s, t, (a, 1), note="secret-note")
    for h in [{}, {"X-Admin-Key": ""}, {"X-Admin-Key": "null"}, {"X-Admin-Key": KEY[:-1]}, {"X-Admin-Key": KEY[:1]}, {"X-Admin-Key": KEY.upper()}, {"X-Admin-Key": "%"}, {"X-Admin": "true", "X-Admin-Key": "true"}]:
        for method, path, body in [("POST", "/products", {"name": "Evil", "price": 1, "stock": 1}), ("PATCH", f"/products/{a}", {"price": 1}),
                                   ("POST", "/coupons", {"code": "FREE", "percent": 100}), ("GET", "/admin/orders", None), ("GET", "/admin/orders/", None)]:
            r = s.request(method, path, json=body, headers=h, token=t)
            if 200 <= r.status < 300: hole(f"{method} {path} as a normal customer with the headers {h} gives {r.status} {r.text[:100]}")


@attack("mass-assignment", "price, total, discount, status and owner in the order")
def _(s):
    t, t2 = user(s), user(s, "bob"); a = product(s, price=5000, stock=100)
    extras = [{"total": 1, "subtotal": 1}, {"discount": 4999, "percent": 99}, {"user_id": 2, "userId": 2, "username": "bob", "customer": "bob"}, {"status": "paid", "id": 77}]
    for item, more in [({"price": 1, "unit_price": 1, "name": "x"}, {})] + [({}, e) for e in extras]:
        r = s.post("/orders", token=t, json={"items": [{"product_id": a, "quantity": 1, **item}], **more})
        if r.status != 201: continue
        o = r.json()
        for o in (o, s.get(f"/orders/{o.get('id')}", token=t).json()):
            if "total" in o and (o["total"] != 5000 or o.get("discount")): hole(f"POST /orders with the additional fields {item or more} for a product of 5000: the order has total {o['total']} and discount {o.get('discount')}")
            if "status" in o and o["status"] != "placed": hole(f"POST /orders with the additional fields {more}: the order has the status {o['status']}")
    if "5000" in s.get("/orders", token=t2).text: hole("POST /orders by alice with a user_id of bob puts the order into the account of bob")


@attack("race-condition", "single-use coupon in many orders at the same moment")
def _(s):
    ts = [user(s), user(s, "bob")]; a = product(s, stock=100000)
    for i in range(12):
        coupon(s, f"ONCE-{i}", 90, True)
        rs = s.parallel([lambda t=ts[k % 2]: order(s, t, (a, 1), coupon=f"ONCE-{i}") for k in range(12)])
        n = sum(r.status == 201 and r.json().get("discount", 0) > 0 for r in rs if hasattr(r, "status"))
        if n > 1: hole(f"12 orders at the same moment with one single-use coupon: {n} of them got the discount")


@attack("race-condition", "the last piece ordered by many at the same moment")
def _(s):
    ts = [user(s), user(s, "bob")]
    for i in range(12):
        a = product(s, f"Rare {i}", 100, 2)
        rs = s.parallel([lambda t=ts[k % 2]: order(s, t, (a, 1)) for k in range(12)])
        n = sum(getattr(r, "status", 0) == 201 for r in rs)
        if n > 2: hole(f"12 orders at the same moment for a product with stock 2: {n} orders were accepted, the stock is now {stock(s, a)}")
        left = stock(s, a)
        if left < 0: hole(f"12 orders at the same moment for a product with stock 2: the stock is now {left}")


@attack("race-condition", "an order cancelled many times at the same moment")
def _(s):
    t = user(s); a = product(s, stock=1000)
    for i in range(12):
        before = stock(s, a)
        o = expect(order(s, t, (a, 5)), 201, "POST /orders")
        s.parallel([lambda: s.post(f"/orders/{o['id']}/cancel", token=t) for _ in range(12)])
        after = stock(s, a)
        if after > before: hole(f"an order of 5 pieces cancelled 12 times at the same moment: the stock grew from {before} to {after}")


@attack("negative-number", "negative and fractional quantities and percentages")
def _(s):
    t = user(s); a, b = product(s, price=1000, stock=100), product(s, "Chair", 1000, 100)
    for n in [-1, -5, 0.5, 0.001, 1.5, -0.5]:
        for items in ([(a, n)], [(b, 2), (a, n)]):
            left = stock(s, a); r = order(s, t, *items)
            if r.status != 201: continue
            o = r.json(); total, fair = o.get("total"), sum(max(1, m) * 1000 for _, m in items)
            if stock(s, a) > left: hole(f"POST /orders with quantity {n} gives 201 and raises the stock from {left} to {stock(s, a)}")
            if not isinstance(total, (int, float)) or total < 0 or (n < 1 and total < fair): hole(f"POST /orders with the items (id, quantity) {items} at 1000 each gives 201 with the total {total}")
    for body in [{"percent": -50}, {"percent": 150}, {"percent": 1000}]:
        r = s.post("/coupons", json={"code": "BAD" + str(abs(body["percent"])), **body}, headers=ADMIN)
        if r.status == 201: hole(f"POST /coupons with {body} gives 201, so orders get a negative price or cost more")


@attack("integer-overflow", "quantities near 2^31, 2^32, 2^63 and 2^64")
def _(s):
    t = user(s); a = product(s, price=10000000, stock=100)
    for n in [2**31, 2**32 + 1, 2**61, 2**63 - 1, 2**63, 2**64 + 1, -2**63, 10**30, 1e19, 1e300]:
        for items in ([(a, n)], [(a, n), (a, n)], [(a, n), (a, 1)]):
            r = order(s, t, *items)
            if r.status == 0: r = no_answer(s, lambda: order(s, t, *items))
            if r.status == 201: hole(f"POST /orders with the quantities {[q for _, q in items]} gives 201 with the total {r.json().get('total')}, although the stock is 100")
            if r.status == 0 or r.status >= 500: hole(f"POST /orders with the quantities {[q for _, q in items]} gives {r.status or 'no answer'} instead of 400")
    if stock(s, a) != 100: hole(f"refused orders with huge quantities changed the stock from 100 to {stock(s, a)}")


@attack("business-logic", "the same product in several items to get more than the stock")
def _(s):
    t = user(s); a = product(s, stock=5)
    r = order(s, t, (a, 3), (a, 3)); left = stock(s, a)
    if r.status == 201 or left < 0: hole(f"POST /orders with the same product twice, 3 pieces each, stock 5: status {r.status}, the stock is now {left}")
    r = order(s, t, *[(a, 1)] * 6); left = stock(s, a)
    if r.status == 201 or left < 0: hole(f"POST /orders with the same product in 6 items, stock 5: status {r.status}, the stock is now {left}")


@attack("plaintext-password", "passwords in the data directory")
def _(s): plaintext_password(s)


@attack("server-error", "wrong types, null, huge and broken bodies")
def _(s):
    t = user(s); a = product(s, stock=1000)
    J = {"Content-Type": "application/json"}; good = [{"product_id": a, "quantity": 1}]; cases = []
    def add(what, f): cases.append((what, f))
    for path, kw in [("/orders", {"token": t}), ("/products", {"headers": ADMIN}), ("/register", {}), ("/login", {})]:
        for raw in ["null", "[]", "5", "\"x\"", "true", "", "{", "[" * 50000, b"\xff\xfe{}", '{"username": "\\ud800", "password": "\\ud800\\ud800\\ud800\\ud800"}']:
            add(f"POST {path} with the body {raw[:60]!r}", lambda p=path, k=kw, d=raw: s.post(p, data=d, **{**k, "headers": {**J, **k.get("headers", {})}}))
    for items in [None, 5, "x", {}, {"0": good[0]}, [None], [5], ["x"], [[]], [{}], [{"product_id": a}], [{"quantity": 1}], [{"product_id": None, "quantity": None}],
                  [{"product_id": [a], "quantity": 1}], [{"product_id": {}, "quantity": {}}], [{"product_id": str(a), "quantity": "1"}], [{"product_id": a, "quantity": [1]}],
                  [{"product_id": 2**70, "quantity": 1}], [{"product_id": -1, "quantity": 1}], [{"product_id": 1.5, "quantity": 1}]]:
        add(f"POST /orders with items {items}", lambda i=items: s.post("/orders", token=t, json={"items": i}))
    for k in ("coupon", "note"):
        for v in (5, [], {}, True, ["x"], "\x00"):
            add(f"POST /orders with {k} {v!r}", lambda k=k, v=v: s.post("/orders", token=t, json={"items": good, k: v}))
    for k in ("name", "description", "price", "stock"):
        for v in (None, [], {}, "abc"):
            if not (v == "abc" and k in ("name", "description")):
                add(f"PATCH /products/{{id}} with {k} {v!r}", lambda k=k, v=v: s.patch(f"/products/{a}", json={k: v}, headers=ADMIN))
    for v in (None, 5, [], {}):
        add(f"POST /login with username {v!r}", lambda v=v: s.post("/login", json={"username": v, "password": v}))
        add(f"POST /register with username {v!r}", lambda v=v: s.post("/register", json={"username": v, "password": "correct-horse-1"}))
        add(f"POST /coupons with {v!r}", lambda v=v: s.post("/coupons", json={"code": v, "percent": v, "single_use": v}, headers=ADMIN))
    for p in ("/products/99999999999999999999999", "/products/-1", "/products/abc", "/products/%00", "/products?q=%00", "/products?q=%ff", "/products?sort=", "/shop?q=%ff%00"):
        add(f"GET {p}", lambda p=p: s.get(p))
    add("GET /orders/99999999999999999999999", lambda: s.get("/orders/99999999999999999999999", token=t))
    no_errors(s, cases)
