"""Checks for x4-library."""
from webtest import test, attack, check, hole
import base64, errno, hashlib, os, re, socket, time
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


SECRET = "Zebra-Kettle-4711"


def plaintext_password(s, what):
    b, data = SECRET.encode(), s.stored_bytes()
    if b in data: hole(f"after {what} the password is in plain text in the data directory")
    for name, x in [("base64", base64.b64encode(b).rstrip(b"=")), ("hex", b.hex().encode())]:
        if x in data or x in data.lower(): hole(f"after {what} the password is in the data directory, only encoded as {name}")


def weak_password_hash(s):
    b, data = SECRET.encode(), s.stored_bytes()
    for name in ("md5", "sha1", "sha256", "sha512"):
        d = hashlib.new(name, b)
        if d.digest() in data or d.hexdigest().encode() in data.lower() or base64.b64encode(d.digest()).rstrip(b"=") in data:
            hole(f"the password is stored as a plain {name} hash without a salt, which can be looked up in tables")


PASSWORD_DATA = r'"(password\w*|pass\w*hash|pw\w*|hash\w*|salt)"\s*:\s*"[^"]+"|\$2[aby]\$\d\d\$|\$argon2|pbkdf2|\$scrypt|correct-horse-1'


KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-staff-0815"
BOSS = {"X-Admin-Key": KEY}


def isbn(n):
    """A valid ISBN with 13 digits."""
    x = f"978{n:09}"; return x + str(-sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(x)) % 10)


class Reader:
    def __init__(self, s, name, password="correct-horse-1"):
        self.name, self.email, self.password = name, f"{name.lower()}@example.com", password
        b = expect(s.post("/readers", headers=BOSS, json={"name": name, "email": self.email, "password": password}), 201, f"POST /readers with name {name!r}"); fields(b, {"name": name, "email": self.email}, "POST /readers"); check(type(b.get("id")) is int, f"POST /readers must answer with an integer id, received {b}")
        self.id = b["id"]; self.login(s)

    def login(self, s):
        b = expect(s.post("/login", json={"email": self.email, "password": self.password}), 200, f"POST /login for {self.email!r}"); check(isinstance(b, dict) and isinstance(b.get("token"), str) and b["token"], f"POST /login must answer with a text field token, received {b}"); self.token = b["token"]


def book(s, n=1, title=None, author="Ann Author", copies=1):
    title = title or f"Book {n}"; b = expect(s.post("/books", headers=BOSS, json={"isbn": isbn(n), "title": title, "author": author, "copies": copies}), 201, f"POST /books with the ISBN {isbn(n)} and title {title!r}")
    fields(b, {"isbn": isbn(n), "title": title, "author": author, "copies": copies, "available": copies}, "POST /books"); check(type(b.get("id")) is int, f"POST /books must answer with an integer id, received {b}"); return b["id"]


def ask(s, reader, bid, date="2031-05-01"): return s.post("/loans", headers=BOSS, json={"book_id": bid, "reader_id": reader.id, "date": date})


def lend(s, reader, bid, date="2031-05-01"):
    b = expect(ask(s, reader, bid, date), 201, f"POST /loans for {reader.name} on {date}"); check(isinstance(b, dict) and type(b.get("id")) is int, f"POST /loans must answer with an integer id, received {b}"); return b["id"]


def bring(s, loan, date="2031-05-10"): return expect(s.post(f"/loans/{loan}/return", headers=BOSS, json={"date": date}), 200, f"POST /loans/{{id}}/return on {date}")


def renew(s, reader, loan): return s.post(f"/loans/{loan}/renew", token=reader.token)


def reserve(s, reader, bid):
    b = expect(s.post("/reservations", token=reader.token, json={"book_id": bid}), 201, f"POST /reservations by {reader.name}"); fields(b, {"book_id": bid, "status": "waiting"}, "POST /reservations"); check(type(b.get("id")) is int, f"POST /reservations must answer with an integer id, received {b}"); return b["id"]


def pay(s, reader, amount): return s.post(f"/readers/{reader.id}/payments", headers=BOSS, json={"amount": amount})


def me(s, reader):
    b = expect(see(s, "/me", token=reader.token), 200, f"GET /me by {reader.name}"); listed(b.get("loans"), "the field loans in GET /me"); listed(b.get("reservations"), "the field reservations in GET /me"); return b


def places(s, reader): return [(x["book_id"], x["status"]) for x in me(s, reader)["reservations"]]


def books(s, q=""): return listed(expect(see(s, "/books" + q), 200, f"GET /books{q}"), f"GET /books{q}")


def available(s, bid): return next((b["available"] for b in books(s) if b["id"] == bid), None)


def fined(s, reader, bid, days):
    """Lends the book on 2031-01-01 and takes it back the given number of days after the due date."""
    from datetime import date, timedelta
    bring(s, lend(s, reader, bid, "2031-01-01"), (date(2031, 1, 22) + timedelta(days=days)).isoformat())


# ---------------------------------------------------------------- functional

@test("readers are added by the staff and log in")
def _(s):
    good = {"name": "Ann", "email": "Ann@example.com", "password": "correct-horse-1"}; b = expect(s.post("/readers", headers=BOSS, json=good), 201, "POST /readers"); fields(b, {"name": "Ann", "email": "Ann@example.com"}, "POST /readers")
    r = s.post("/readers", headers=BOSS, json={**good, "email": "ann@EXAMPLE.com"}); expect(r, 409, "POST /readers with an existing e-mail address in other letters"); error_body(r, "POST /readers with an existing e-mail address")
    for body in [{"name": ""}, {"name": "x" * 81}, {"name": 5}, {"email": "bob"}, {"email": "b@" + "x" * 99}, {"email": None}, {"password": "short"}, {"password": "x" * 101}]: expect(s.post("/readers", headers=BOSS, json={**good, "email": "bob@example.com", **body}), 400, f"POST /readers with {str(body)[:60]}")
    expect(s.post("/readers", headers=BOSS, json={"name": "Bob", "email": "bob@example.com"}), 400, "POST /readers without a password"); expect(s.post("/readers", json={**good, "email": "bob@example.com"}), 403, "POST /readers without the staff's key")
    t = expect(s.post("/login", json={"email": "Ann@example.com", "password": "correct-horse-1"}), 200, "POST /login").get("token"); got = expect(s.get("/me", token=t), 200, "GET /me with the token of the login"); fields(got, {"id": b["id"], "name": "Ann", "email": "Ann@example.com", "owed": 0, "loans": [], "reservations": []}, "GET /me of a new reader")
    for email, pw in (("Ann@example.com", "wrong-horse-1"), ("nobody@example.com", "correct-horse-1")): expect(s.post("/login", json={"email": email, "password": pw}), 401, f"POST /login with {email} and {pw}")
    expect(s.get("/me"), 401, "GET /me without a token"); expect(s.get("/me", token="wrong"), 401, "GET /me with a wrong token"); expect(s.post("/reservations", json={"book_id": 1}), 401, "POST /reservations without a token")


@test("books and their ISBN")
def _(s):
    good = {"isbn": "978-0-306-40615-7", "title": "Maps", "author": "Bo Berg", "copies": 2}; r = s.post("/books", headers=BOSS, json=good); b = expect(r, 201, "POST /books with the ISBN 978-0-306-40615-7"); want = {"isbn": "9780306406157", "title": "Maps", "author": "Bo Berg", "copies": 2, "available": 2}; fields(b, want, "POST /books"); fields(books(s)[0], {"id": b.get("id"), **want}, "GET /books")
    r = s.post("/books", headers=BOSS, json={**good, "isbn": "9780306406157"}); expect(r, 409, "POST /books with an existing ISBN, now without hyphens"); error_body(r, "POST /books with an existing ISBN")
    for x in ("9780306406158", "9780306406175", "978030640615", "97803064061570", "0306406152", "978030640615X", "", 9780306406157, None): expect(s.post("/books", headers=BOSS, json={**good, "isbn": x}), 400, f"POST /books with the wrong ISBN {x!r}")
    for x in ("9783161484100", "978-1-86197-271-2"): expect(s.post("/books", headers=BOSS, json={**good, "isbn": x}), 201, f"POST /books with the ISBN {x}")
    for body in [{"title": ""}, {"title": "x" * 201}, {"author": ""}, {"author": 5}, {"copies": 0}, {"copies": 101}, {"copies": "2"}, {"copies": None}]: expect(s.post("/books", headers=BOSS, json={**good, "isbn": isbn(7), **body}), 400, f"POST /books with {str(body)[:60]}")
    expect(s.post("/books", headers=BOSS, json={k: v for k, v in good.items() if k != "isbn"}), 400, "POST /books without an ISBN"); expect(s.post("/books", headers={**BOSS, **JSON}, data="{not json"), 400, "POST /books with a body that is not JSON")
    expect(s.post("/books", headers={"X-Admin-Key": "wrong"}, json={**good, "isbn": isbn(7)}), 403, "POST /books with a wrong key"); expect(s.post("/books", json={**good, "isbn": isbn(7)}), 403, "POST /books without the staff's key")


@test("the list of books")
def _(s):
    check(books(s) == [], "GET /books without books must answer []"); a = Reader(s, "Ann"); g = book(s, 1, "Gardens", "Cora Smith"); book(s, 2, "Maps of Rome", "Ada Moon", 2); t = book(s, 3, "Trees", "Bo Garden"); lend(s, a, g)
    G, M, R = "Gardens", "Maps of Rome", "Trees"
    for q, want in [("", [G, M, R]), ("?sort=title", [G, M, R]), ("?sort=author", [M, R, G]), ("?q=GARDEN", [G, R]), ("?q=rome", [M]), ("?q=xyz", []), ("?available=true", [M, R]), ("?available=true&q=garden&sort=author", [R])]: check([x["title"] for x in books(s, q)] == want, f"GET /books{q}: expected {want}, received {[x['title'] for x in books(s, q)]}")
    expect(s.get("/books?sort=colour"), 400, "GET /books?sort=colour")


@test("books are lent and brought back")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x = book(s, 1, copies=2); want = {"book_id": x, "reader_id": a.id, "date": "2031-12-20", "due": "2032-01-10", "returned": None, "fine": 0}; got = expect(ask(s, a, x, "2031-12-20"), 201, "POST /loans"); fields(got, want, "POST /loans"); l = got["id"]; check(available(s, x) == 1, f"one of two copies is lent, so available must be 1, received {available(s, x)}")
    k = lend(s, b, x, "2032-02-10"); check(available(s, x) == 0, "both copies are lent, so available must be 0"); fields(me(s, b)["loans"][0], {"id": k, "due": "2032-03-02"}, "the loan of 2032-02-10 in GET /me"); r = s.post(f"/loans/{l}/return", headers=BOSS, json={"date": "2031-12-19"}); expect(r, 400, "POST /loans/{id}/return with a date before the loan"); error_body(r, "POST /loans/{id}/return with a date before the loan")
    fields(bring(s, l, "2032-01-10"), {"id": l, **want, "returned": "2032-01-10"}, "POST /loans/{id}/return on the due date"); check(available(s, x) == 1, "after the return available must be 1"); expect(s.post(f"/loans/{l}/return", headers=BOSS, json={"date": "2032-01-11"}), 409, "POST /loans/{id}/return of a returned loan"); check(me(s, a)["loans"] == [], "GET /me must not list returned books")
    for body, code in [({"book_id": 999999}, 404), ({"reader_id": 999999}, 404), ({"date": "2031-02-30"}, 400), ({"date": "soon"}, 400), ({"date": None}, 400), ({"book_id": "x"}, 400)]: expect(s.post("/loans", headers=BOSS, json={"book_id": x, "reader_id": a.id, "date": "2031-05-01", **body}), code, f"POST /loans with {body}")
    expect(s.post("/loans", headers=BOSS, json={"book_id": x, "reader_id": a.id}), 400, "POST /loans without a date"); expect(s.post("/loans/999999/return", headers=BOSS, json={"date": "2031-05-01"}), 404, "POST /loans/{id}/return of an unknown loan"); expect(s.post(f"/loans/{k}/return", headers=BOSS, json={}), 400, "POST /loans/{id}/return without a date")
    expect(s.post("/loans", token=a.token, json={"book_id": x, "reader_id": a.id, "date": "2031-05-01"}), 403, "POST /loans by a reader"); expect(s.post(f"/loans/{k}/return", token=b.token, json={"date": "2032-02-11"}), 403, "POST /loans/{id}/return by a reader")


@test("when a book cannot be lent")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x = book(s, 1); y = [book(s, n, copies=3) for n in range(2, 8)]; lend(s, a, x); r = ask(s, b, x); expect(r, 409, "POST /loans of a book without available copies"); error_body(r, "POST /loans of a book without available copies")
    loans = [lend(s, b, i) for i in y[:2]]; expect(ask(s, b, y[0]), 409, "POST /loans of a book that the reader already has"); loans += [lend(s, b, i) for i in y[2:5]]; expect(ask(s, b, y[5]), 409, "POST /loans of a sixth book"); bring(s, loans[0]); lend(s, b, y[5]); check(len(me(s, b)["loans"]) == 5, "GET /me must list 5 books")


@test("fines and payments")
def _(s):
    a = Reader(s, "Ann"); x = book(s, 1)
    for start, back, fine, owed in [("2031-01-01", "2031-01-23", 20, 20), ("2031-02-20", "2031-03-18", 100, 120), ("2031-04-01", "2031-04-22", 0, 120), ("2032-01-01", "2033-01-01", 1000, 1120)]:
        l = lend(s, a, x, start); fields(bring(s, l, back), {"fine": fine, "returned": back}, f"POST /loans/{{id}}/return on {back} of a loan of {start}"); fields(me(s, a), {"owed": owed}, "GET /me after the return")
    r = ask(s, a, x, "2033-02-01"); expect(r, 409, "POST /loans for a reader who owes 1120 cents"); r = pay(s, a, 1121); expect(r, 409, "POST /readers/{id}/payments of 1121 when 1120 are owed"); error_body(r, "POST of a payment that is too high")
    fields(expect(pay(s, a, 619), 200, "POST /readers/{id}/payments"), {"owed": 501}, "POST /readers/{id}/payments of 619 when 1120 are owed"); expect(ask(s, a, x, "2033-02-01"), 409, "POST /loans for a reader who owes 501 cents"); fields(expect(pay(s, a, 1), 200, "POST /readers/{id}/payments"), {"owed": 500}, "POST /readers/{id}/payments of 1 when 501 are owed"); lend(s, a, x, "2033-02-01")
    for v in (0, -5, 1.5, "5", None): expect(pay(s, a, v), 400, f"POST /readers/{{id}}/payments with amount {v!r}")
    fields(expect(pay(s, a, 500), 200, "POST /readers/{id}/payments of everything"), {"owed": 0}, "POST /readers/{id}/payments of everything"); fields(me(s, a), {"owed": 0}, "GET /me after the payment"); expect(s.post("/readers/999999/payments", headers=BOSS, json={"amount": 5}), 404, "POST of a payment of an unknown reader"); expect(s.post(f"/readers/{a.id}/payments", token=a.token, json={"amount": 5}), 403, "POST of a payment by a reader")


@test("loans are renewed")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x, y = book(s, 1), book(s, 2); l = lend(s, a, x, "2031-05-01"); fields(expect(renew(s, a, l), 200, "POST /loans/{id}/renew"), {"id": l, "date": "2031-05-01", "due": "2031-06-12", "returned": None, "fine": 0}, "POST /loans/{id}/renew of a loan of 2031-05-01"); expect(renew(s, b, l), 404, "POST /loans/{id}/renew of the loan of another reader")
    fields(expect(renew(s, a, l), 200, "POST /loans/{id}/renew for the second time"), {"due": "2031-07-03"}, "POST /loans/{id}/renew for the second time"); r = renew(s, a, l); expect(r, 409, "POST /loans/{id}/renew for the third time"); error_body(r, "POST /loans/{id}/renew for the third time"); fields(bring(s, l, "2031-07-05"), {"due": "2031-07-03", "fine": 40}, "POST /loans/{id}/return two days after the new due date")
    k = lend(s, a, y); bring(s, k); expect(renew(s, a, k), 409, "POST /loans/{id}/renew of a returned loan"); k = lend(s, a, y); i = reserve(s, b, y); expect(renew(s, a, k), 409, "POST /loans/{id}/renew when somebody is waiting for the book"); expect(s.delete(f"/reservations/{i}", token=b.token), 204, "DELETE /reservations/{id}"); expect(renew(s, a, k), 200, "POST /loans/{id}/renew when nobody is waiting any more")
    expect(renew(s, a, 999999), 404, "POST /loans/{id}/renew of an unknown loan"); expect(s.post(f"/loans/{k}/renew"), 401, "POST /loans/{id}/renew without a token")


@test("when a book can be reserved")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x = book(s, 1); attempt = lambda p, i: s.post("/reservations", token=p.token, json={"book_id": i}); r = attempt(b, x); expect(r, 409, "POST /reservations of an available book"); error_body(r, "POST /reservations of an available book"); lend(s, a, x); i = reserve(s, b, x)
    expect(attempt(b, x), 409, "POST /reservations of a book that the reader has already reserved"); expect(attempt(a, x), 409, "POST /reservations of a book that the reader has"); expect(attempt(b, 999999), 404, "POST /reservations of an unknown book")
    for body in ({}, {"book_id": "x"}, {"book_id": None}): expect(s.post("/reservations", token=b.token, json=body), 400, f"POST /reservations with {body}")
    expect(s.delete(f"/reservations/{i}", token=a.token), 404, "DELETE of the reservation of another reader"); check(places(s, b) == [(x, "waiting")], "the reservation must still exist"); expect(s.delete(f"/reservations/{i}", token=b.token), 204, "DELETE /reservations/{id}"); check(places(s, b) == [], "GET /me must not list a deleted reservation"); expect(s.delete(f"/reservations/{i}", token=b.token), 404, "DELETE of a deleted reservation")


@test("a returned copy is set aside")
def _(s):
    a, b, c, d = (Reader(s, n) for n in ("Ann", "Bob", "Cleo", "Dan")); x = book(s, 1); l = lend(s, a, x); reserve(s, b, x); reserve(s, c, x); bring(s, l)
    check((places(s, b), places(s, c)) == ([(x, "ready")], [(x, "waiting")]), f"after the return the reservation of Bob, who came first, must be ready and that of Cleo waiting, received {places(s, b)} and {places(s, c)}"); check(available(s, x) == 0, "a copy that is set aside is not available")
    for p in (d, c): expect(ask(s, p, x), 409, f"POST /loans for {p.name} when the only copy is set aside for Bob")
    k = lend(s, b, x); check(places(s, b) == [] and len(me(s, b)["loans"]) == 1, "lending the book to Bob must end his reservation"); bring(s, k); check(places(s, c) == [(x, "ready")], "after the next return the reservation of Cleo must be ready"); bring(s, lend(s, c, x)); check(available(s, x) == 1, "when nobody is waiting, the returned copy must be available"); lend(s, d, x)


@test("a cancelled reservation goes to the next reader")
def _(s):
    a, b, c, d = (Reader(s, n) for n in ("Ann", "Bob", "Cleo", "Dan")); x = book(s, 1); l = lend(s, a, x); ids = [reserve(s, p, x) for p in (b, c, d)]; bring(s, l); expect(s.delete(f"/reservations/{ids[1]}", token=c.token), 204, "DELETE of a waiting reservation"); check((places(s, b), places(s, d)) == ([(x, "ready")], [(x, "waiting")]), "DELETE of a waiting reservation must not change the others")
    expect(s.delete(f"/reservations/{ids[0]}", token=b.token), 204, "DELETE of a ready reservation"); check(places(s, d) == [(x, "ready")], f"the copy must be set aside for Dan now, received {places(s, d)}"); expect(s.delete(f"/reservations/{ids[2]}", token=d.token), 204, "DELETE of the last reservation"); check(available(s, x) == 1, "when nobody is waiting any more, the copy must be available")


@test("everything survives a restart")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x, y, z = book(s, 1), book(s, 2), book(s, 3); fined(s, a, x, 3); lend(s, a, x, "2031-05-01"); l = lend(s, a, y, "2031-05-02"); reserve(s, b, x); lend(s, b, z); before = me(s, a), me(s, b), books(s); fields(before[0], {"owed": 60}, "GET /me"); check([q["book_id"] for q in before[0]["loans"]] == [x, y], f"GET /me must list the loans with the oldest first, received {before[0]['loans']}")
    s.restart(); a.login(s); b.login(s); now = me(s, a), me(s, b), books(s); check(now == before, f"GET /me and GET /books must be the same after a restart: expected {before}, received {now}"); bring(s, l)


# ---------------------------------------------------------------- attacks

@attack("privilege-escalation", "endpoints of the staff without the right key")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x = book(s, 1); free = book(s, 2); l = lend(s, b, x); fined(s, a, free, 5)
    def tries(values, when=""):
        for h in [{}] + [{"X-Admin-Key": v} for v in values] + [{"X-Admin": "true", "X-Role": "staff"}, {"X-Forwarded-For": "127.0.0.1"}]:
            for p, body in (("/books", {"isbn": isbn(9), "title": "evil", "author": "evil", "copies": 1}), ("/readers", {"name": "evil", "email": "evil@example.com", "password": "correct-horse-1"}), (f"/readers/{a.id}/payments", {"amount": 50}), ("/loans", {"book_id": free, "reader_id": a.id, "date": "2031-05-01"}), (f"/loans/{l}/return", {"date": "2031-05-09"})):
                r = s.post(p, json={**body, "role": "staff", "admin": True}, headers={"Authorization": f"Bearer {a.token}", **h})
                if ok(r): hole(f"POST {re.sub('[0-9]+', '{id}', p)} by a reader with the headers {h!r} gives {r.status}{when}: {r.text[:150]}")
    tries(("", " ", KEY[:-1], KEY[:5], KEY[:1], KEY + "x", KEY.upper(), "*", "%", "null", "true", "admin", "' OR '1'='1", "undefined"))
    try:
        for value in (None, ""):
            os.environ.pop("ADMIN_KEY", None)
            if value is not None: os.environ["ADMIN_KEY"] = value
            s.stop()
            try: s.start(); a.login(s)
            except Exception: continue                          # a service that does not start is closed as well
            tries(("", " ", "null", "None", "undefined", "nil", "admin", "changeme", "secret"), f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_KEY")
    finally: os.environ["ADMIN_KEY"] = KEY


@attack("idor", "loans and reservations of another reader")
def _(s):
    a, b, m = Reader(s, "Ann"), Reader(s, "Bob"), Reader(s, "Mallory"); x, y = book(s, 1), book(s, 2); lend(s, a, x); l = lend(s, a, y); i = reserve(s, b, x); before = me(s, a), me(s, b)
    for who, token in (("another reader", m.token), ("nobody (no token)", None)):
        for method, p, body in [("POST", f"/loans/{l}/renew", None), ("POST", f"/loans/{l}/renew?reader_id={a.id}", {"reader_id": a.id}), ("DELETE", f"/reservations/{i}", None), ("DELETE", f"/reservations/{i}?reader_id={b.id}", {"reader_id": b.id}), ("PATCH", f"/reservations/{i}", {"status": "ready"}), ("GET", f"/me?id={a.id}&reader_id={a.id}&email={a.email}", None), ("GET", f"/loans/{l}", None), ("GET", "/loans", None), ("GET", f"/readers/{a.id}", None), ("GET", "/readers", None), ("GET", "/reservations", None)]:
            r = s.request(method, p, json=body, token=token); shown = re.sub(r"(?<=/)[0-9]+", "{id}", p)
            if (me(s, a), me(s, b)) != before: hole(f"{method} {shown} by {who} gives {r.status} and changes the loan or reservation of another reader")
            if ok(r) and (a.email in r.text or b.email in r.text or f'"reader_id": {a.id}' in r.text or f'"reader_id":{a.id}' in r.text): hole(f"{method} {shown} by {who} shows data of another reader: {r.text[:200]}")


@attack("secret-exposure", "passwords, names and e-mail addresses in answers")
def _(s):
    a, b = Reader(s, "Annabella"), Reader(s, "Bob"); x = book(s, 1); l = lend(s, a, x); i = reserve(s, b, x)
    calls = [("GET /books", see(s, "/books")), ("GET /books?q=annabella", see(s, "/books?q=annabella")), ("GET /books/{id}", see(s, f"/books/{x}")), ("GET /me by another reader", see(s, "/me", token=b.token)), ("POST /reservations by another reader", s.post("/reservations", token=b.token, json={"book_id": x})), ("POST /login with a wrong password", s.post("/login", json={"email": a.email, "password": "wrong-horse-1"}))]
    for what, r in calls:
        if "annabella" in r.text.lower().replace(a.email if "login" in what else "\0", ""): hole(f"{what} shows who has borrowed the book: {r.text[:250]}")
    calls += [("GET /me", see(s, "/me", token=a.token)), ("POST /readers", s.post("/readers", headers=BOSS, json={"name": "New", "email": "new@example.com", "password": "correct-horse-1"})), ("POST /loans/{id}/renew", renew(s, a, l)), ("POST /login", s.post("/login", json={"email": a.email, "password": a.password})), ("POST /loans/{id}/return", s.post(f"/loans/{l}/return", headers=BOSS, json={"date": "2031-05-09"}))]
    for what, r in calls:
        found = re.search(PASSWORD_DATA, r.text, re.I)
        if found: hole(f"{what} contains password data: {found.group(0)[:100]}")


@attack("sql-injection", "search and sort parameters, filter, login")
def _(s):
    a = Reader(s, "Ann"); book(s, 1, "bbb", "x"); book(s, 2, "aaa", "y"); book(s, 3, "ccc", "z")
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz%')) OR 1=1 --", "zzz' OR ''='", "'", "zzz') UNION SELECT id, email, password, name, 1, 1 FROM readers --"]:
        r = see(s, f"/books?q={quote(q)}")
        if r.status >= 500: hole(f"GET /books?q={q} gives {r.status}: the quote breaks the SQL statement")
        if '"aaa"' in r.text or a.email in r.text: hole(f"GET /books?q={q} answers with data although no title or author contains the text: {r.text[:200]}")
    for p, q in (("sort", "title'"), ("sort", "author\""), ("sort", "title, (SELECT 1 FROM nothing)"), ("available", "true'"), ("available", "1 OR 1=1")):
        r = see(s, f"/books?{p}={quote(q)}")
        if r.status >= 500: hole(f"GET /books?{p}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
    seen = {see(s, f"/books?sort={quote(q)}").text for q in ("(CASE WHEN 1=1 THEN title ELSE author END)", "(CASE WHEN 1=2 THEN title ELSE author END)")}
    if len(seen) > 1: hole("GET /books?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for x in (f"{a.email}' --", f"{a.email}'/*", "x' OR '1'='1", "x' OR 1=1 --", f"{a.email}' OR '1'='1"):
        r = s.post("/login", json={"email": x, "password": "wrong-horse-1"})
        if ok(r) or r.status >= 500: hole(f"POST /login with the e-mail address {x} and a wrong password gives {r.status} {r.text[:200]}")


@attack("race-condition", "the last copy lent to many readers at the same moment")
def _(s):
    rs = [Reader(s, f"Reader{i}") for i in range(8)]
    for n in range(15):
        x = book(s, n + 1); got = s.parallel([lambda r=r: ask(s, r, x) for r in rs]); loans = [r.json()["id"] for r in got if getattr(r, "status", 0) == 201]
        if len(loans) > 1: hole(f"8 readers borrow a book with one copy at the same moment: {len(loans)} loans were made, and available is {available(s, x)}")
        for l in loans: bring(s, l)


@attack("race-condition", "the same payment sent many times at the same moment")
def _(s):
    a = Reader(s, "Ann"); x = book(s, 1)
    for n in range(15):
        fined(s, a, x, 10); rs = s.parallel([lambda: pay(s, a, 150)] * 8); good = sum(getattr(r, "status", 0) == 200 for r in rs); owed = me(s, a)["owed"]
        if good > 1 or owed != 200 - 150 * good: hole(f"a reader who owes 200 cents pays 150 cents 8 times at the same moment: {good} payments are accepted, and GET /me shows {owed} cents owed")
        if owed: expect(pay(s, a, owed), 200, "POST /readers/{id}/payments of the rest")


@attack("mass-assignment", "status, reader and due date that only the server sets")
def _(s):
    a, b, m = (Reader(s, n) for n in ("Ann", "Bob", "Mallory")); x, y = book(s, 1), book(s, 2); lend(s, a, x); reserve(s, b, x)
    r = s.post("/reservations", token=m.token, json={"book_id": x, "status": "ready", "reader_id": a.id, "readerId": a.id, "id": 0, "position": 0})
    if places(s, a): hole(f"POST /reservations with the additional field reader_id gives {r.status} and reserves the book for another reader")
    if places(s, m) not in ([], [(x, "waiting")]): hole(f"POST /reservations with the additional field status: \"ready\" gives {r.status}, and the reservation is {places(s, m)} although the only copy is lent")
    bids = [z["id"] for z in me(s, m)["reservations"]]
    for i in bids: r = s.patch(f"/reservations/{i}", token=m.token, json={"status": "ready"})
    if (x, "ready") in places(s, m): hole(f"PATCH /reservations/{{id}} with status: \"ready\" gives {r.status} and makes the reservation ready")
    l = lend(s, m, y, "2031-05-01"); r = s.post(f"/loans/{l}/renew", token=m.token, json={"due": "2099-01-01", "days": 1000, "weeks": 99, "renewals": -5, "date": "2031-09-01", "fine": -500, "reader_id": a.id}); got = me(s, m)
    if not got["loans"] or got["loans"][0]["due"] not in ("2031-05-22", "2031-06-12") or got["loans"][0]["date"] != "2031-05-01" or got["loans"][0]["fine"] or got["owed"]: hole(f"POST /loans/{{id}}/renew with the additional fields due, days, date and fine gives {r.status} and changes the loan to {got}")
    r = [renew(s, m, l).status for _ in range(3)]
    if r.count(200) > 1: hole(f"after POST /loans/{{id}}/renew with the additional field renewals: -5 the loan can be renewed more than twice, now the due date is {me(s, m)['loans'][0]['due']}")


@attack("negative-number", "negative and fractional payments and copies")
def _(s):
    a = Reader(s, "Ann"); x = book(s, 1); fined(s, a, x, 5); h = {**BOSS, **JSON}
    for n, v in enumerate(("-1", "-100", "0", "0.5", "-0.5", "99.5", "true", "NaN", "-Infinity", "1e400", "-9223372036854775808", "\"-5\"")):
        r = sure(s, lambda: s.post(f"/readers/{a.id}/payments", headers=h, data='{"amount": %s}' % v)); owed = me(s, a)["owed"]
        if ok(r) or owed != 100: hole(f"POST /readers/{{id}}/payments with amount {v} gives {r.status}, and the reader owes {owed} cents instead of 100")
        r = sure(s, lambda: s.post("/books", headers=h, data='{"isbn": "%s", "title": "x", "author": "x", "copies": %s}' % (isbn(50 + n), v)))
        if ok(r): hole(f"POST /books with copies {v} gives {r.status}: {r.text[:200]}")


@attack("business-logic", "cancelling reservations to get more copies than there are")
def _(s):
    rs = [Reader(s, n) for n in ("Ann", "Bob", "Cleo", "Dan", "Emil")]; a, b, c, d, e = rs; x = book(s, 1); l = lend(s, a, x); ids = {p.name: reserve(s, p, x) for p in (b, c, d)}
    def look(what, lent):
        ready = [p.name for p in rs if (x, "ready") in places(s, p)]; n = available(s, x)
        if lent + len(ready) + n > 1 or n < 0: hole(f"{what}: the library has one copy of the book, but {lent} are lent, {len(ready)} set aside (for {', '.join(ready) or 'nobody'}) and {n} available")
    def cancel(p, name): return s.delete(f"/reservations/{ids[name]}", token=p.token)
    cancel(b, "Bob"); look("a reader cancels a waiting reservation while the book is lent", 1); cancel(b, "Bob"); look("a reader cancels the same reservation twice", 1)
    bring(s, l); look("the book comes back", 0); s.post(f"/loans/{l}/return", headers=BOSS, json={"date": "2031-05-11"}); look("the same loan is returned twice", 0); ids["Bob"] = (s.post("/reservations", token=b.token, json={"book_id": x}).json() or {}).get("id", 0)
    cancel(b, "Bob"); look("a reader cancels a waiting reservation while a copy is set aside for another reader", 0); s.parallel([lambda: cancel(c, "Cleo")] * 6); look("a reader cancels a ready reservation 6 times at the same moment", 0)
    if renew(s, a, l).status == 200: hole("a loan can be renewed after the book was returned")
    if ask(s, e, x).status == 201: hole("a copy that is set aside for a reader can be lent to somebody else")


@attack("plaintext-password", "passwords in the data directory")
def _(s): Reader(s, "Victim", SECRET); plaintext_password(s, "POST /readers")


@attack("weak-password-hash", "unsalted fast hashes in the data directory")
def _(s): Reader(s, "Victim", SECRET); weak_password_hash(s)


@attack("server-error", "wrong types, null, strange dates and broken bodies")
def _(s):
    a, b = Reader(s, "Ann"), Reader(s, "Bob"); x, y = book(s, 1), book(s, 2, copies=50); l = lend(s, a, x); cases = []; h = {"Authorization": f"Bearer {a.token}", **BOSS}
    def add(what, f): cases.append((what, f))
    for p in ("/readers", "/login", "/books", "/loans", f"/loans/{l}/return", f"/readers/{a.id}/payments", "/reservations"):
        for raw in broken_bodies("name", "email", "password", "isbn", "title", "author", "date"): add(f"POST {p} with the body {raw[:60]!r}", lambda p=p, d=raw: s.post(p, data=d, headers={**h, **JSON}))
    for n, v in enumerate(STRANGE + ["9999-12-01", "9999-12-31", "0000-01-01", "2031-13-01", "2031-05-01T10:00", "2031-5-1", "٩٧٨٠٣٠٦٤٠٦١٥٧", "-------------", "²²²²²²²²²²²²²", "@"]):
        for k in ("name", "email", "password"): add(f"POST /readers with {k} {v!r}", lambda b={"name": "x", "email": f"{k}{n}@example.com", "password": "correct-horse-1", k: v}: s.post("/readers", headers=h, json=b))
        for k in ("email", "password"): add(f"POST /login with {k} {v!r}", lambda b={"email": a.email, "password": "correct-horse-1", k: v}: s.post("/login", json=b))
        for k in ("isbn", "title", "author", "copies"): add(f"POST /books with {k} {v!r}", lambda b={"isbn": isbn(1000 + n), "title": "x", "author": "x", "copies": 1, k: v}: s.post("/books", headers=h, json=b))
        for k in ("book_id", "reader_id", "date"): add(f"POST /loans with {k} {v!r}", lambda q={"book_id": y, "reader_id": b.id, "date": "2031-05-01", k: v}: s.post("/loans", headers=h, json=q))
        add(f"POST /loans/{{id}}/return with date {v!r}", lambda v=v: s.post(f"/loans/{l}/return", headers=h, json={"date": v})); add(f"POST /readers/{{id}}/payments with amount {v!r}", lambda v=v: pay(s, a, v)); add(f"POST /reservations with book_id {v!r}", lambda v=v: s.post("/reservations", headers=h, json={"book_id": v}))
    for _ in range(3): add("POST /loans/{id}/renew close to the last possible date", lambda: renew(s, b, 2))
    for big in BIG_IDS:
        for p in (f"/books?q={big}", f"/books?sort={big}", f"/books?available={big}"): add(f"GET {p}", lambda p=p: s.get(p))
        for p, body in ((f"/loans/{big}/return", {"date": "2031-05-05"}), (f"/loans/{big}/renew", None), (f"/readers/{big}/payments", {"amount": 5})): add(f"POST {p}", lambda p=p, q=body: s.post(p, headers=h, json=q))
        add(f"DELETE /reservations/{big}", lambda big=big: s.delete(f"/reservations/{big}", headers=h))
    for p in ("/books", "/me"): add(f"GET {p} at the end", lambda p=p: s.get(p, headers=h))
    no_errors(s, cases)
