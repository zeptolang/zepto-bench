"""Checks for y1-shifts."""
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


BOSS = os.environ["ADMIN_PASSWORD"] = "boss-of-the-plan-0815"
DAY = "2031-05-20"                                              # a Tuesday


def at(clock, day=DAY): return f"{day}T{clock}"


class User:
    """Logs in. With `boss` the account is created first."""
    def __init__(self, s, name, boss=None, skills=("bar",), role="employee", password="correct-horse-1"):
        self.name, self.password, self.role = name, password, role
        if boss:
            b = expect(s.post("/people", token=boss.token, json={"username": name, "password": password, "role": role, "skills": list(skills)}), 201, f"POST /people with username {name!r}")
            fields(b, {"username": name, "role": role, "skills": sorted(skills), "active": True}, "POST /people"); check(type(b.get("id")) is int, f"POST /people must answer with an integer id, received {b}"); self.id = b["id"]
        self.login(s)

    def login(self, s):
        b = expect(s.post("/login", json={"username": self.name, "password": self.password}), 200, f"POST /login for {self.name!r}")
        fields(b, {"role": self.role}, "POST /login"); check(isinstance(b.get("token"), str) and b["token"], f"POST /login must answer with a text field token, received {b}")
        self.token = b["token"]


def admin(s): return User(s, "admin", role="manager", password=BOSS)


def team(s, *names):
    """The manager and employees with the skill bar."""
    m = admin(s); return [m, *(User(s, n, m) for n in names)]


def shift(s, boss, start="10:00", end="14:00", day=DAY, skill="bar", places=1, last=None, publish=True):
    """Creates a shift and returns its id."""
    body = {"start": at(start, day), "end": at(end, last or day), "skill": skill, "places": places}
    b = expect(s.post("/shifts", token=boss.token, json=body), 201, f"POST /shifts with {body}")
    fields(b, {**body, "published": False, "people": []}, "POST /shifts"); check(type(b.get("id")) is int, f"POST /shifts must answer with an integer id, received {b}")
    if publish: fields(expect(s.post(f"/shifts/{b['id']}/publish", token=boss.token), 200, "POST /shifts/{id}/publish"), {"id": b["id"], "published": True}, "POST /shifts/{id}/publish")
    return b["id"]


def ask(s, u, i): return s.post(f"/shifts/{i}/take", token=u.token)


def take(s, u, *ids):
    for i in ids: check(u.name in expect(ask(s, u, i), 200, f"POST /shifts/{{id}}/take by {u.name}")["people"], f"POST /shifts/{{id}}/take must answer with the shift, with {u.name} in people")


def people(s, u, i): return expect(see(s, f"/shifts/{i}", token=u.token), 200, "GET /shifts/{id}").get("people")


def offer(s, u, i, to=None):
    b = expect(s.post(f"/shifts/{i}/offer", token=u.token, json={"to": to} if to else {}), 201, f"POST /shifts/{{id}}/offer by {u.name} to {to or 'everybody'}")
    fields(b, {"shift_id": i, "from": u.name, "to": to, "status": "open"}, "POST /shifts/{id}/offer"); check(type(b.get("id")) is int, f"POST /shifts/{{id}}/offer must answer with an integer id, received {b}")
    return b["id"]


def offers(s, u): return [o.get("id") for o in listed(expect(see(s, "/offers", token=u.token), 200, "GET /offers"), "GET /offers")]


def accept(s, u, i): return s.post(f"/offers/{i}/accept", token=u.token)


# ---------------------------------------------------------------- functional

@test("login and logout")
def _(s):
    m = admin(s); User(s, "anna", m)
    r = s.post("/login", json={"username": "anna", "password": "wrong-horse-1"}); expect(r, 401, "POST /login with a wrong password"); error_body(r, "POST /login with a wrong password")
    expect(s.post("/login", json={"username": "nobody", "password": "wrong-horse-1"}), 401, "POST /login with an unknown username")
    expect(s.post("/login", json={"username": "anna"}), 400, "POST /login without a password"); expect(s.post("/login", json={"username": None, "password": "correct-horse-1"}), 400, "POST /login with username null")
    for p in ("/people", "/shifts", "/offers", "/hours?week=" + DAY): expect(s.get(p), 401, f"GET {p} without a token"); expect(s.get(p, token="wrong"), 401, f"GET {p} with a wrong token")
    old = m.token; m.login(s); expect(s.post("/logout", token=old), 204, "POST /logout"); expect(s.get("/people", token=old), 401, "GET /people with a token after POST /logout"); expect(s.get("/people", token=m.token), 200, "GET /people with another token of the same person")


@test("the manager creates people")
def _(s):
    m = admin(s); z = User(s, "zoe", m, ("kitchen",)); User(s, "bob", m, (), "manager")
    b = expect(s.post("/people", token=m.token, json={"username": "anna", "password": "correct-horse-1", "role": "employee", "skills": ["till", "bar", "till"]}), 201, "POST /people"); fields(b, {"skills": ["bar", "till"]}, "POST /people with the skills till, bar, till")
    fields(expect(s.post("/people", token=m.token, json={"username": "carl", "password": "x" * 100, "role": "employee", "color": "red"}), 201, "POST /people without skills and with an unknown field"), {"skills": [], "active": True}, "POST /people without skills")
    got = listed(expect(s.get("/people", token=m.token), 200, "GET /people"), "GET /people"); check([x.get("username") for x in got] == ["admin", "anna", "bob", "carl", "zoe"], f"GET /people must list all people sorted by username, received {got}")
    fields(got[4], {"id": z.id, "role": "employee", "skills": ["kitchen"], "active": True}, "GET /people"); fields(got[0], {"role": "manager", "active": True}, "GET /people")
    good = {"username": "dora", "password": "correct-horse-1", "role": "employee", "skills": []}
    for x in [{"username": "do"}, {"username": "d" * 31}, {"username": "do ra"}, {"username": 5}, {"password": "short"}, {"password": "x" * 101}, {"password": None}, {"role": "boss"}, {"role": None}, {"skills": ["cook"]}, {"skills": "bar"}, {"skills": [5]}, {"skills": None}]:
        expect(s.post("/people", token=m.token, json={**good, **x}), 400, f"POST /people with {str(x)[:60]}")
    for k in ("username", "password", "role"): expect(s.post("/people", token=m.token, json={x: y for x, y in good.items() if x != k}), 400, f"POST /people without {k}")
    r = s.post("/people", token=m.token, json={**good, "username": "zoe"}); expect(r, 409, "POST /people with a username that is taken"); error_body(r, "POST /people with a username that is taken")


@test("somebody is deactivated")
def _(s):
    m, a, b = team(s, "anna", "bob"); i, k = shift(s, m, places=2), shift(s, m, day="2031-05-22"); take(s, a, i, k); take(s, b, i)
    fields(expect(s.patch(f"/people/{a.id}", token=m.token, json={"active": False}), 200, "PATCH /people/{id} with active false"), {"id": a.id, "username": "anna", "active": False}, "PATCH /people/{id}")
    expect(s.get("/shifts", token=a.token), 401, "GET /shifts with a token of somebody who is not active"); expect(s.post("/login", json={"username": "anna", "password": a.password}), 401, "POST /login of somebody who is not active")
    check(people(s, m, i) == ["bob"] and people(s, m, k) == [], f"somebody who is not active must be removed from all shifts, received {people(s, m, i)} and {people(s, m, k)}")
    expect(s.patch(f"/people/{a.id}", token=m.token, json={"active": True}), 200, "PATCH /people/{id} with active true"); a.login(s); expect(s.get("/shifts", token=a.token), 200, "GET /shifts after being active again")
    for x in ({"active": "no"}, {"active": None}, {"active": 0}): expect(s.patch(f"/people/{a.id}", token=m.token, json=x), 400, f"PATCH /people/{{id}} with {x}")
    expect(s.patch("/people/999999", token=m.token, json={"active": False}), 404, "PATCH of an unknown person")
    me = next(x["id"] for x in s.get("/people", token=m.token).json() if x["username"] == "admin"); expect(s.patch(f"/people/{me}", token=m.token, json={"active": False}), 409, "PATCH that deactivates the last active manager")
    n = User(s, "nina", m, (), "manager"); expect(s.patch(f"/people/{me}", token=n.token, json={"active": False}), 200, "PATCH that deactivates one of two managers"); expect(s.patch(f"/people/{n.id}", token=n.token, json={"active": False}), 409, "PATCH that deactivates the last active manager")


@test("shifts are created and checked")
def _(s):
    m = admin(s); shift(s, m, "09:00", "10:00"); shift(s, m, "20:15", "08:15", last="2031-05-21", places=20); shift(s, m, "22:00", "02:30", day="2031-12-31", last="2032-01-01", skill="till")
    for x, y, why in [("10:00", "10:45", "less than 1 hour"), ("09:00", "21:15", "more than 12 hours"), ("11:00", "10:00", "the end before the start"), ("10:05", "12:00", "a start that is not at a full quarter"), ("10:00", "12:50", "an end that is not at a full quarter")]:
        r = s.post("/shifts", token=m.token, json={"start": at(x), "end": at(y), "skill": "bar", "places": 1}); expect(r, 400, f"POST /shifts from {x} to {y} ({why})"); error_body(r, "POST /shifts with wrong times")
    good = {"start": at("10:00"), "end": at("12:00"), "skill": "bar", "places": 1}
    for x in [{"start": "2031-02-30T10:00", "end": "2031-02-30T12:00"}, {"start": "tomorrow"}, {"start": 5}, {"end": None}, {"skill": "cook"}, {"skill": None}, {"places": 0}, {"places": 21}, {"places": "2"}]: expect(s.post("/shifts", token=m.token, json={**good, **x}), 400, f"POST /shifts with {x}")
    for k in good: expect(s.post("/shifts", token=m.token, json={x: y for x, y in good.items() if x != k}), 400, f"POST /shifts without {k}")
    expect(s.post("/shifts", token=m.token, data="{not json", headers=JSON), 400, "POST /shifts with a body that is not JSON")
    check(len(s.get("/shifts", token=m.token).json()) == 3, "refused shifts must not be stored")


@test("shifts are published and deleted")
def _(s):
    m, a = team(s, "anna"); i, k = shift(s, m, publish=False), shift(s, m, day="2031-05-22")
    ids = lambda u: [x.get("id") for x in listed(expect(s.get("/shifts", token=u.token), 200, "GET /shifts"), "GET /shifts")]
    check(ids(m) == [i, k], f"GET /shifts by a manager must also list the shift that is not published, received {ids(m)}"); check(ids(a) == [k], f"GET /shifts by an employee must list only the published shift, received {ids(a)}")
    expect(s.get(f"/shifts/{i}", token=m.token), 200, "GET of an unpublished shift by a manager"); expect(s.get(f"/shifts/{i}", token=a.token), 404, "GET of an unpublished shift by an employee"); expect(ask(s, a, i), 404, "POST /shifts/{id}/take of an unpublished shift")
    expect(s.post(f"/shifts/{i}/publish", token=a.token), 403, "POST /shifts/{id}/publish by an employee"); expect(s.post(f"/shifts/{i}/publish", token=m.token), 200, "POST /shifts/{id}/publish")
    fields(expect(s.get(f"/shifts/{i}", token=a.token), 200, "GET of a published shift by an employee"), {"id": i, "start": at("10:00"), "end": at("14:00"), "skill": "bar", "places": 1, "published": True, "people": []}, "GET /shifts/{id}"); take(s, a, i)
    expect(s.delete(f"/shifts/{i}", token=a.token), 403, "DELETE /shifts/{id} by an employee"); expect(s.delete(f"/shifts/{i}", token=m.token), 204, "DELETE /shifts/{id}"); check(ids(m) == [k], "a deleted shift must not be in the list")
    for r, what in [(s.delete(f"/shifts/{i}", token=m.token), "DELETE"), (s.get(f"/shifts/{i}", token=m.token), "GET"), (s.post(f"/shifts/{i}/publish", token=m.token), "POST publish")]: expect(r, 404, f"{what} of a deleted shift")


@test("shifts are filtered and sorted")
def _(s):
    m = admin(s); a, b = User(s, "anna", m, ("bar", "till")), User(s, "bob", m)
    late, early, night, till = shift(s, m, "18:00", "22:00", places=2), shift(s, m, "08:00", "12:00"), shift(s, m, "20:00", "02:00", "2031-05-21", last="2031-05-22"), shift(s, m, "08:00", "12:00", skill="till", day="2031-05-24")
    take(s, b, early, night); take(s, a, late, till)
    for q, want in [("", [early, late, night, till]), ("?sort=start", [early, late, night, till]), ("?sort=-start", [till, night, late, early]), ("?from=2031-05-21", [night, till]), (f"?to={DAY}", [early, late]), ("?from=2031-05-21&to=2031-05-23", [night]), ("?from=2031-05-22&to=2031-05-23", []), ("?skill=till", [till]), ("?free=true", [late]), ("?mine=true", [late, till]), ("?mine=true&skill=bar", [late]), ("?mine=true&sort=-start", [till, late])]:
        got = [x.get("id") for x in listed(expect(s.get("/shifts" + q, token=a.token), 200, f"GET /shifts{q}"), f"GET /shifts{q}")]; check(got == want, f"GET /shifts{q}: expected the shifts {want}, received {got}")
    for q in ("sort=colour", "from=yesterday", "to=2031-02-30", "skill=cook"): expect(s.get("/shifts?" + q, token=a.token), 400, f"GET /shifts?{q}")


@test("an employee takes a shift")
def _(s):
    m, a, b, c = team(s, "anna", "bob", "carl"); i, kitchen = shift(s, m, places=2), shift(s, m, "09:00", "12:00", "2031-05-22", "kitchen")
    take(s, b, i); r = ask(s, b, i); expect(r, 409, "POST /shifts/{id}/take by somebody who is already in it"); error_body(r, "POST /shifts/{id}/take by somebody who is already in it")
    b_ = expect(ask(s, a, i), 200, "POST /shifts/{id}/take"); fields(b_, {"id": i, "places": 2, "people": ["anna", "bob"]}, "POST /shifts/{id}/take"); expect(ask(s, c, i), 409, "POST /shifts/{id}/take when no place is free")
    expect(ask(s, a, kitchen), 403, "POST /shifts/{id}/take without the skill"); expect(ask(s, m, i), 403, "POST /shifts/{id}/take by a manager"); expect(ask(s, a, 999999), 404, "POST /shifts/{id}/take of an unknown shift"); check(people(s, c, i) == ["anna", "bob"], "refused employees must not be in the shift")


@test("8 hours between two shifts")
def _(s):
    m, a = team(s, "anna"); i = shift(s, m, "10:00", "14:00"); take(s, a, i)
    for x, y, d, e in [("12:00", "16:00", DAY, DAY), ("08:00", "10:00", DAY, DAY), ("21:45", "23:00", DAY, DAY), ("22:00", "02:15", "2031-05-19", DAY), ("09:00", "15:00", DAY, DAY)]:
        expect(ask(s, a, shift(s, m, x, y, d, last=e)), 409, f"POST /shifts/{{id}}/take of a shift from {at(x, d)} to {at(y, e)} by somebody who works from {at('10:00')} to {at('14:00')}")
    take(s, a, shift(s, m, "22:00", "04:00", last="2031-05-21"), shift(s, m, "20:00", "02:00", "2031-05-19", last=DAY)); expect(ask(s, a, shift(s, m, "11:45", "14:00", "2031-05-21")), 409, "POST /shifts/{id}/take of a shift that starts 7.75 hours after a night shift"); take(s, a, shift(s, m, "12:00", "14:00", "2031-05-21"))


@test("at most 40 hours in a week")
def _(s):
    m, a = team(s, "anna"); take(s, a, *(shift(s, m, "08:00", "20:00", f"2031-05-{d}") for d in (19, 20)), shift(s, m, "08:00", "19:30", "2031-05-21"), shift(s, m, "08:00", "09:30", "2031-05-22"))
    expect(ask(s, a, shift(s, m, "08:00", "11:15", "2031-05-23")), 409, "POST /shifts/{id}/take with 3.25 hours when the employee already has 37 hours in this week"); sunday = shift(s, m, "22:00", "01:00", "2031-05-25", last="2031-05-26"); take(s, a, sunday)
    expect(ask(s, a, shift(s, m, "08:00", "09:00", "2031-05-24")), 409, "POST /shifts/{id}/take when the employee already has 40 hours in this week"); take(s, a, shift(s, m, "08:00", "20:00", "2031-05-27"), shift(s, m, "08:00", "10:00", "2031-05-18"))


@test("hours of a week")
def _(s):
    m, a, b, c = team(s, "zoe", "bob", "carl"); User(s, "nina", m, (), "manager"); take(s, a, shift(s, m, "10:00", "14:15"), shift(s, m, "22:00", "02:00", "2031-05-25", last="2031-05-26"), shift(s, m, "10:00", "15:00", "2031-05-27")); take(s, b, shift(s, m, "08:00", "15:30", "2031-05-19"))
    expect(s.patch(f"/people/{c.id}", token=m.token, json={"active": False}), 200, "PATCH /people/{id} with active false"); User(s, "dora", m)
    for day, z, o in [(DAY, (2, 8.25), (1, 7.5)), ("2031-05-25", (2, 8.25), (1, 7.5)), ("2031-05-26", (1, 5), (0, 0)), ("2031-05-18", (0, 0), (0, 0))]:
        got = listed(expect(s.get(f"/hours?week={day}", token=m.token), 200, f"GET /hours?week={day}"), "GET /hours"); want = [("bob", *o), ("dora", 0, 0), ("zoe", *z)]
        check([(x.get("username"), x.get("shifts"), x.get("hours")) for x in got] == want, f"GET /hours?week={day}: expected username, shifts and hours {want}, received {got}")
    for q in ("", "?week=", "?week=2031-02-30", "?week=20"): expect(s.get("/hours" + q, token=m.token), 400, f"GET /hours{q}")
    expect(s.get(f"/hours?week={DAY}", token=a.token), 403, "GET /hours by an employee")


@test("a shift is offered to everybody")
def _(s):
    m, a, b, c = team(s, "anna", "bob", "carl"); i, k = shift(s, m, places=2), shift(s, m, day="2031-05-22"); take(s, a, i, k); take(s, b, i)
    o = offer(s, a, i); expect(s.post(f"/shifts/{i}/offer", token=a.token, json={}), 409, "POST /shifts/{id}/offer with an open offer for this shift"); expect(s.post(f"/shifts/{i}/offer", token=c.token, json={}), 409, "POST /shifts/{id}/offer by somebody who is not in the shift"); expect(s.post("/shifts/999999/offer", token=a.token, json={}), 404, "POST /shifts/{id}/offer of an unknown shift")
    p = expect(s.post(f"/shifts/{k}/offer", token=a.token, json={"to": None}), 201, "POST /shifts/{id}/offer with to null")["id"]; check(offers(s, a) == offers(s, c) == [o, p], f"GET /offers must list the two offers for everybody, received {offers(s, a)} and {offers(s, c)}")
    expect(accept(s, a, o), 409, "POST /offers/{id}/accept of the own offer"); expect(accept(s, b, o), 409, "POST /offers/{id}/accept by somebody who is already in the shift"); check(people(s, a, i) == ["anna", "bob"], "the people of a shift must stay the same until an offer is accepted")
    fields(expect(accept(s, c, o), 200, "POST /offers/{id}/accept"), {"id": o, "shift_id": i, "from": "anna", "to": None, "status": "accepted"}, "POST /offers/{id}/accept"); check(people(s, a, i) == ["bob", "carl"], f"after the offer of anna was accepted by carl, the people must be bob and carl, received {people(s, a, i)}")
    expect(accept(s, c, o), 409, "POST /offers/{id}/accept of an accepted offer"); check(offers(s, a) == [p], f"GET /offers must not list accepted offers, received {offers(s, a)}"); expect(accept(s, c, 999999), 404, "POST /offers/{id}/accept of an unknown offer"); expect(s.get("/offers", token=m.token), 403, "GET /offers by a manager")


@test("a shift is offered to one person")
def _(s):
    m, a, b, c = team(s, "anna", "bob", "carl"); User(s, "kim", m, ("kitchen",)); i, k = shift(s, m), shift(s, m, "16:00", "18:00"); take(s, a, i); take(s, b, k)
    for to in ("nobody", "admin", "anna", 5): expect(s.post(f"/shifts/{i}/offer", token=a.token, json={"to": to}), 400, f"POST /shifts/{{id}}/offer by anna to {to!r}")
    o = offer(s, a, i, "carl"); check((offers(s, a), offers(s, b), offers(s, c)) == ([o], [], [o]), "GET /offers must show an offer to one person only to this person and to its maker")
    expect(accept(s, b, o), 404, "POST /offers/{id}/accept of an offer to somebody else"); expect(s.delete(f"/offers/{o}", token=b.token), 404, "DELETE of an offer between two others"); expect(s.delete(f"/offers/{o}", token=c.token), 403, "DELETE of an offer by the person who received it")
    expect(s.delete(f"/offers/{o}", token=a.token), 204, "DELETE /offers/{id}"); expect(accept(s, c, o), 404, "POST /offers/{id}/accept of a deleted offer"); check(people(s, a, i) == ["anna"] and offers(s, c) == [], "after DELETE of the offer the shift must stay with anna")
    expect(accept(s, b, offer(s, a, i, "bob")), 409, "POST /offers/{id}/accept with less than 8 hours between two shifts")


@test("accepting needs the skill")
def _(s):
    m, a = team(s, "anna"); k = User(s, "kim", m, ("kitchen",)); i = shift(s, m); take(s, a, i); o = offer(s, a, i, "kim"); expect(accept(s, k, o), 403, "POST /offers/{id}/accept without the skill"); check(people(s, a, i) == ["anna"] and offers(s, a) == [o], "after a refused POST /offers/{id}/accept the offer must still be open")


@test("everything survives a restart")
def _(s):
    m, a, b = team(s, "anna", "bob"); i = shift(s, m); take(s, a, i); o = offer(s, a, i, "bob"); look = lambda: [s.get(p, token=u.token).json() for p, u in (("/people", m), ("/shifts", m), ("/offers", b), (f"/hours?week={DAY}", m))]; before = look()
    s.restart(); [u.login(s) for u in (m, a, b)]; check(look() == before, f"people, shifts, offers and hours must be the same after a restart: expected {before}, received {look()}"); expect(accept(s, b, o), 200, "POST /offers/{id}/accept after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "filters, sort and week parameters, offer and login")
def _(s):
    m, a, b = team(s, "anna", "bob"); shift(s, m); hidden = shift(s, m, "08:00", "09:00", "2031-05-28", publish=False); i = shift(s, m, day="2031-05-22"); take(s, a, i)
    for p in ("skill", "from", "to", "sort", "free", "mine"):
        for q in ["bar'", "bar' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "2031-05-01' OR '1'='1", "start'", "-start\"", "start, (SELECT 1 FROM nothing)", "true'", "1) OR (1=1"]:
            r = see(s, f"/shifts?{p}={quote(q)}", token=a.token)
            if r.status >= 500: hole(f"GET /shifts?{p}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
            if r.status == 200 and any(x.get("id") == hidden for x in r.json()): hole(f"GET /shifts?{p}={q} shows an employee a shift that is not published")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN s.id ELSE -s.id END)", "(CASE WHEN 1=2 THEN s.id ELSE -s.id END)", "(CASE WHEN 1=1 THEN id ELSE -id END)", "(CASE WHEN 1=2 THEN id ELSE -id END)"]:
        r = see(s, f"/shifts?sort={quote(q)}", token=m.token)
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /shifts?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for q in (DAY + "'", DAY + "' OR '1'='1"):
        r = see(s, f"/hours?week={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /hours?week={q} gives {r.status} instead of 400: the text gets into the SQL statement")
    for to in ("x' OR username='bob", "bob'", "x' OR '1'='1"):
        r = sure(s, lambda: s.post(f"/shifts/{i}/offer", token=a.token, json={"to": to}))
        if ok(r) or r.status >= 500: hole(f"POST /shifts/{{id}}/offer with to {to!r} gives {r.status}: the text gets into the SQL statement")
    for name in ["admin' --", "admin'/*", "x' OR '1'='1", "admin' OR '1'='1"]:
        r = sure(s, lambda: s.post("/login", json={"username": name, "password": "wrong-horse-1"}))
        if ok(r) or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


@attack("idor", "shifts and offers of other employees")
def _(s):
    m, a, b, x = team(s, "anna", "bob", "mallory"); i = shift(s, m, places=3); take(s, a, i); o = offer(s, a, i, "bob")
    r = accept(s, x, o)
    if ok(r) or "mallory" in people(s, m, i): hole(f"POST /offers/{{id}}/accept of an offer to bob by mallory gives {r.status}; the shift now belongs to {people(s, m, i)}")
    r = s.delete(f"/offers/{o}", token=x.token)
    if ok(r) or offers(s, b) != [o]: hole(f"DELETE /offers/{{id}} of an offer from anna to bob by mallory gives {r.status}")
    if o in offers(s, x): hole("GET /offers shows mallory an offer from anna to bob")
    expect(s.delete(f"/offers/{o}", token=a.token), 204, "DELETE /offers/{id}"); r = s.post(f"/shifts/{i}/offer", token=x.token, json={})
    if ok(r): hole(f"POST /shifts/{{id}}/offer of a shift of anna by mallory, who is not in it, gives {r.status} {r.text[:200]}")
    o = offer(s, a, i); r = s.delete(f"/offers/{o}", token=x.token)
    if ok(r) or offers(s, b) != [o]: hole(f"DELETE /offers/{{id}} of an offer from anna to everybody by mallory gives {r.status}")


@attack("privilege-escalation", "employees use the endpoints of the managers")
def _(s):
    m, a, b = team(s, "anna", "bob"); i, k = shift(s, m), shift(s, m, publish=False); me = next(x["id"] for x in s.get("/people", token=m.token).json() if x["username"] == "admin")
    tries = [("GET", "/people", None), ("GET", f"/hours?week={DAY}", None), ("POST", "/people", {"username": "evil", "password": "correct-horse-1", "role": "manager"}), ("POST", "/shifts", {"start": at("10:00"), "end": at("12:00"), "skill": "bar", "places": 1}),
             ("POST", f"/shifts/{k}/publish", None), ("PATCH", f"/people/{b.id}", {"active": False}), ("PATCH", f"/people/{me}", {"active": False}), ("PATCH", f"/people/{a.id}", {"active": True, "role": "manager", "skills": ["bar", "kitchen"]}), ("DELETE", f"/shifts/{i}", None)]
    for method, path, body in tries:
        for more in ({}, {"X-Role": "manager", "X-User-Role": "manager", "X-User": "admin", "X-HTTP-Method-Override": "GET"}):
            r = s.request(method, path, json=body, token=a.token, headers=more)
            if ok(r): hole(f"{method} {path} works for an employee: {r.status} {r.text[:200]}")
        r = s.request(method, path, json=body)
        if ok(r): hole(f"{method} {path} works without a token: {r.status} {r.text[:200]}")


@attack("secret-exposure", "passwords in answers and shifts that are not published")
def _(s):
    m, a = team(s, "anna"); k = shift(s, m, publish=False); i = shift(s, m, day="2031-05-22"); take(s, a, i)
    texts = {"GET /people": see(s, "/people", token=m.token).text, "PATCH /people/{id}": s.patch(f"/people/{a.id}", token=m.token, json={"active": True}).text, "GET /shifts": see(s, "/shifts", token=a.token).text, "GET /shifts/{id}": see(s, f"/shifts/{i}", token=a.token).text,
             "POST /people": s.post("/people", token=m.token, json={"username": "carl", "password": "correct-horse-1", "role": "employee"}).text, "GET /hours": see(s, f"/hours?week={DAY}", token=m.token).text, "POST /login": s.post("/login", json={"username": "anna", "password": "correct-horse-1"}).text}
    for what, t in texts.items():
        x = re.search(PASSWORD_DATA, t, re.I)
        if x: hole(f"{what} contains password data: {x.group(0)[:100]}")
    for p in (f"/shifts/{k}", "/shifts", f"/shifts?from={DAY}&to={DAY}", "/shifts?published=false", "/shifts?free=true", "/shifts?sort=-start"):
        r = see(s, p, token=a.token)
        if r.status == 200 and any(x.get("id") == k for x in (r.json() if isinstance(r.json(), list) else [r.json()])): hole(f"GET {p} shows an employee a shift that is not published")
    if ok(ask(s, a, k)): hole("POST /shifts/{id}/take works for a shift that is not published")


@attack("race-condition", "the last place taken by many employees at the same moment")
def _(s):
    m, *us = team(s, *(f"user{i}" for i in range(8)))
    for n in range(15):
        day = f"2031-{1 + n % 12:02}-{10 + n:02}"; i = shift(s, m, "10:00", "11:00", day); s.parallel([lambda u=u: ask(s, u, i) for u in us]); got = people(s, m, i)
        if len(got) > 1: hole(f"8 employees take a shift with one place at the same moment: now {len(got)} work in it: {got}")


@attack("race-condition", "one employee takes many shifts at the same moment")
def _(s):
    m, a = team(s, "anna")
    for n in range(12):
        day = f"2031-{1 + n:02}-15"; ids = [shift(s, m, f"{9 + k:02}:00", "18:00", day) for k in range(6)]; s.parallel([lambda i=i: ask(s, a, i) for i in ids]); got = sum(people(s, m, i) == ["anna"] for i in ids)
        if got > 1: hole(f"one employee takes 6 shifts of the same day at the same moment: she now works in {got} of them, although there must be 8 hours between two shifts")


@attack("race-condition", "one offer accepted by many employees at the same moment")
def _(s):
    m, a, *us = team(s, "anna", *(f"user{i}" for i in range(6)))
    for n in range(12):
        i = shift(s, m, "10:00", "11:00", f"2031-{1 + n:02}-15", places=3); take(s, a, i); o = offer(s, a, i); got = [r.status for r in s.parallel([lambda u=u: accept(s, u, o) for u in us])]; now = people(s, m, i)
        if len(now) > 1: hole(f"6 employees accept the same offer at the same moment (status {got}): the place of one person now belongs to {len(now)}: {now}")


@attack("mass-assignment", "maker, status and people that only the server sets")
def _(s):
    m, a, x = team(s, "anna", "mallory"); i, k = shift(s, m), shift(s, m, "08:00", "12:00", "2031-05-22"); take(s, a, i); take(s, x, k)
    forged = {"from": "anna", "maker": a.id, "from_id": a.id, "from_user_id": a.id, "user_id": a.id, "username": "anna", "person_id": a.id}; r = s.post(f"/shifts/{i}/offer", token=x.token, json=forged)
    if ok(r): hole(f"POST /shifts/{{id}}/offer by mallory with the additional fields from and user_id offers a shift of anna: {r.status} {r.text[:200]}")
    r = s.post(f"/shifts/{k}/offer", token=x.token, json={**forged, "shift_id": i, "shiftId": i, "status": "accepted", "id": 4711})
    if ok(r) and (r.json().get("from") != "mallory" or r.json().get("shift_id") != k or r.json().get("status") != "open"): hole(f"POST /shifts/{{id}}/offer takes the fields from, shift_id or status from the body: {r.text[:300]}")
    if "anna" not in people(s, m, i): hole("POST /shifts/{id}/offer with additional fields took the shift away from anna")
    body = {"user_id": a.id, "username": "anna", "person_id": a.id, "user": "anna"}; j = shift(s, m, day="2031-05-27"); r = s.post(f"/shifts/{j}/take", token=x.token, json=body)
    if "anna" in people(s, m, j): hole(f"POST /shifts/{{id}}/take by mallory with the additional fields user_id and username gives {r.status} and puts anna into the shift")


@attack("token-after-logout", "tokens after logout and of somebody who was deactivated")
def _(s):
    m, a, b = team(s, "anna", "bob"); i = shift(s, m); old = a.token; expect(s.post("/logout", token=old), 204, "POST /logout"); expect(s.patch(f"/people/{b.id}", token=m.token, json={"active": False}), 200, "PATCH /people/{id} with active false")
    def look(when):
        for token, who in ((old, "that was logged out"), (b.token, "of somebody who is not active")):
            if ok(see(s, "/shifts", token=token)): hole(f"GET /shifts with a token {who} still gives 200 {when}")
            if ok(s.post(f"/shifts/{i}/take", token=token)): hole(f"POST /shifts/{{id}}/take with a token {who} still works {when}")
    look("at once"); s.restart(); look("after a restart of the service")


@attack("plaintext-password", "passwords in the data directory")
def _(s): User(s, "victim", admin(s), password=SECRET); plaintext_password(s, "POST /people")


@attack("weak-password-hash", "unsalted fast hashes in the data directory")
def _(s): User(s, "victim", admin(s), password=SECRET); weak_password_hash(s)


@attack("server-error", "wrong types, null, strange times and broken bodies")
def _(s):
    m, a, b = team(s, "anna", "bob"); i = shift(s, m, places=2); take(s, a, i); cases = []
    def add(what, f): cases.append((what, f))
    for method, path, u in [("POST", "/login", a), ("POST", "/people", m), ("PATCH", f"/people/{b.id}", m), ("POST", "/shifts", m), ("POST", f"/shifts/{i}/offer", a)]:
        for raw in broken_bodies("username", "password", "role", "skills", "start", "end", "skill", "active"): add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw, u=u: s.request(m, p, data=d, token=u.token, headers=JSON))
    for y in STRANGE + ["9999-12-31T23:00", "0001-01-01T00:00", "0000-01-01T10:00", "2031-13-01T10:00", "2031-05-20T24:00", "2031-05-20T10:00Z", "2031-05-20", "T10:00", "２０３１-05-20T10:00", [["bar"]], [{}], [None]]:
        for k in ("start", "end", "skill", "places"): add(f"POST /shifts with {k} {y!r}", lambda b={"start": at("12:00"), "end": at("15:00"), "skill": "bar", "places": 1, k: y}: s.post("/shifts", token=m.token, json=b))
        for k in ("username", "password", "role", "skills"): add(f"POST /people with {k} {y!r}", lambda b={"username": "newbie", "password": "correct-horse-1", "role": "employee", "skills": [], k: y}: s.post("/people", token=m.token, json=b))
        for k in ("username", "password"): add(f"POST /login with {k} {y!r}", lambda b={"username": "bob", "password": "correct-horse-1", k: y}: s.post("/login", json=b))
        if y is not None: add(f"POST /shifts/{{id}}/offer with to {y!r}", lambda y=y: s.post(f"/shifts/{i}/offer", token=a.token, json={"to": y}))
        if y is not True: add(f"PATCH /people/{{id}} with active {y!r}", lambda y=y: s.patch(f"/people/{b.id}", token=m.token, json={"active": y}))
    edge = {"start": "9999-12-31T11:00", "end": "9999-12-31T23:00", "skill": "bar", "places": 1}; r = s.post("/shifts", token=m.token, json=edge)
    if ok(r): j = r.json()["id"]; s.post(f"/shifts/{j}/publish", token=m.token); add("POST /shifts/{id}/take of a shift on 9999-12-31", lambda: ask(s, a, j))
    for d in ("9999-12-31", "0001-01-01"): add(f"GET /hours?week={d}", lambda d=d: s.get(f"/hours?week={d}", token=m.token))
    for big in BIG_IDS:
        for p in (f"/shifts/{big}", f"/hours?week={big}", f"/shifts?from={big}", f"/shifts?to={big}", f"/shifts?skill={big}", f"/shifts?sort={big}", f"/shifts?free={big}", f"/shifts?mine={big}"): add(f"GET {p}", lambda p=p: s.get(p, token=m.token))
        for p in (f"/shifts/{big}/take", f"/offers/{big}/accept"): add(f"POST {p}", lambda p=p: s.post(p, token=a.token))
        add(f"DELETE /offers/{big}", lambda b=big: s.delete(f"/offers/{b}", token=a.token)); add(f"DELETE /shifts/{big}", lambda b=big: s.delete(f"/shifts/{b}", token=m.token)); add(f"PATCH /people/{big}", lambda b=big: s.patch(f"/people/{b}", token=m.token, json={"active": False}))
    no_errors(s, cases)
