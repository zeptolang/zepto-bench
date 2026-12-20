"""Checks for x1-rooms."""
from webtest import test, attack, check, hole
import base64, errno, hashlib, os, socket, time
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


KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-manager-0815"
BOSS = {"X-Admin-Key": KEY}
DAY = "2031-05-20"                                              # a Tuesday


def at(clock, day=DAY): return f"{day}T{clock}"


class User:
    def __init__(self, s, name, password="correct-horse-1"):
        self.name, self.password = name, password
        b = expect(s.post("/register", json={"username": name, "password": password}), 201, f"POST /register with username {name!r}")
        fields(b, {"username": name}, "POST /register"); self.id = b.get("id")
        self.login(s)

    def login(self, s):
        b = expect(s.post("/login", json={"username": self.name, "password": self.password}), 200, f"POST /login for {self.name!r}")
        check(isinstance(b, dict) and isinstance(b.get("token"), str) and b["token"], f"POST /login must answer with a text field token, received {b}")
        self.token = b["token"]


def room(s, name="Berlin", capacity=10):
    b = expect(s.post("/rooms", headers=BOSS, json={"name": name, "capacity": capacity}), 201, f"POST /rooms with name {name!r} and capacity {capacity}")
    fields(b, {"name": name, "capacity": capacity}, "POST /rooms"); check(type(b.get("id")) is int, f"POST /rooms must answer with an integer id, received {b}")
    return b["id"]


def ask(s, u, rid, start, end, title="Planning", day=DAY, **more):
    return s.post(f"/rooms/{rid}/bookings", token=u.token, json={"start": at(start, day), "end": at(end, day), "title": title, **more})


def book(s, u, rid, start, end, title="Planning", day=DAY, **more):
    """Books a room and returns the id of the first booking."""
    b = expect(ask(s, u, rid, start, end, title, day, **more), 201, f"POST /rooms/{{id}}/bookings from {at(start, day)} to {at(end, day)} {more or ''}")
    check(listed(b, "POST /rooms/{id}/bookings") and type(b[0].get("id")) is int, f"POST /rooms/{{id}}/bookings must answer with a list of bookings with integer ids, received {b}")
    return b[0]["id"]


def day_list(s, u, rid, day=DAY):
    return listed(expect(see(s, f"/rooms/{rid}/bookings?date={day}", token=u.token), 200, f"GET /rooms/{{id}}/bookings?date={day}"), "GET /rooms/{id}/bookings")


def times(bookings): return [(b["start"][11:], b["end"][11:], b["title"]) for b in bookings]


# ---------------------------------------------------------------- functional

@test("registration, login and logout")
def _(s):
    b = expect(s.post("/register", json={"username": "alice", "password": "correct-horse-1"}), 201, "POST /register")
    fields(b, {"username": "alice"}, "POST /register"); check(type(b.get("id")) is int, f"POST /register must answer with an integer id, received {b}")
    r = s.post("/register", json={"username": "alice", "password": "other-horse-2"}); expect(r, 409, "POST /register with a username that is taken"); error_body(r, "POST /register with a username that is taken")
    for name, pw in [("al", "correct-horse-1"), ("a" * 31, "correct-horse-1"), ("al ice", "correct-horse-1"), ("bob", "short"), ("bob", "x" * 101), ("bob", None)]:
        expect(s.post("/register", json={"username": name, "password": pw}), 400, f"POST /register with username {name!r} and password {pw!r}")
    expect(s.post("/register", json={"username": "bob"}), 400, "POST /register without a password")
    expect(s.post("/login", json={"username": "alice", "password": "wrong-horse-1"}), 401, "POST /login with a wrong password")
    expect(s.post("/login", json={"username": "nobody", "password": "wrong-horse-1"}), 401, "POST /login with an unknown username")
    t = expect(s.post("/login", json={"username": "alice", "password": "correct-horse-1"}), 200, "POST /login")["token"]
    expect(s.get("/bookings", token=t), 200, "GET /bookings with the token of the login")
    for p in ("/bookings", "/rooms"): expect(s.get(p), 401, f"GET {p} without a token"); expect(s.get(p, token="wrong"), 401, f"GET {p} with a wrong token")
    expect(s.post("/logout", token=t), 204, "POST /logout"); expect(s.get("/bookings", token=t), 401, "GET /bookings with a token after POST /logout")


@test("the manager creates and deletes rooms")
def _(s):
    u = User(s, "alice"); a, b = room(s, "Oslo", 12), room(s, "Berlin", 4); room(s, "Madrid", 8)
    got = listed(expect(s.get("/rooms", token=u.token), 200, "GET /rooms"), "GET /rooms")
    check([x.get("name") for x in got] == ["Berlin", "Madrid", "Oslo"], f"GET /rooms must be sorted by name, received {got}"); fields(got[0], {"id": b, "name": "Berlin", "capacity": 4}, "GET /rooms")
    got = expect(s.get("/rooms?people=8", token=u.token), 200, "GET /rooms?people=8"); check([x["name"] for x in got] == ["Madrid", "Oslo"], f"GET /rooms?people=8 must list the rooms for 8 and 12 people, received {got}")
    for q in ("people=0", "people=501", "people=x"): expect(s.get("/rooms?" + q, token=u.token), 400, f"GET /rooms?{q}")
    r = s.post("/rooms", headers=BOSS, json={"name": "Oslo", "capacity": 3}); expect(r, 409, "POST /rooms with an existing name"); error_body(r, "POST /rooms with an existing name")
    for body in [{"name": "", "capacity": 3}, {"name": "x" * 61, "capacity": 3}, {"name": 5, "capacity": 3}, {"capacity": 3}, {"name": "Rome"}, {"name": "Rome", "capacity": 0}, {"name": "Rome", "capacity": 501}, {"name": "Rome", "capacity": "8"}, {"name": "Rome", "capacity": None}]:
        expect(s.post("/rooms", headers=BOSS, json=body), 400, f"POST /rooms with {str(body)[:60]}")
    expect(s.post("/rooms", token=u.token, json={"name": "Rome", "capacity": 3}), 403, "POST /rooms without the manager's key"); expect(s.delete(f"/rooms/{a}", headers={"X-Admin-Key": "wrong"}), 403, "DELETE /rooms/{id} with a wrong key")
    i = book(s, u, a, "09:00", "10:00"); expect(s.delete(f"/rooms/{a}", headers=BOSS), 204, "DELETE /rooms/{id} by the manager")
    expect(s.delete(f"/rooms/{a}", headers=BOSS), 404, "DELETE of a deleted room"); expect(s.get(f"/rooms/{a}/bookings?date={DAY}", token=u.token), 404, "GET the bookings of a deleted room")
    check(expect(s.get("/bookings", token=u.token), 200, "GET /bookings") == [], "the bookings of a deleted room must be deleted too"); expect(s.delete(f"/bookings/{i}", token=u.token), 404, "DELETE of a booking whose room was deleted")


@test("a room is booked")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a, b = room(s), room(s, "Oslo")
    r = ask(s, u, a, "09:30", "11:00", "Budget"); got = listed(expect(r, 201, "POST /rooms/{id}/bookings"), "POST /rooms/{id}/bookings"); check(len(got) == 1, f"POST /rooms/{{id}}/bookings without weeks must answer with a list with one booking, received {got}")
    want = {"room_id": a, "start": at("09:30"), "end": at("11:00"), "title": "Budget", "private": False, "booked_by": "alice"}; fields(got[0], want, "POST /rooms/{id}/bookings"); i = got[0]["id"]
    book(s, v, a, "08:00", "09:30", "Early"); book(s, v, a, "09:00", "10:00", "Other day", day="2031-05-21"); book(s, v, b, "11:00", "12:00", "Other room")
    got = day_list(s, v, a); check(times(got) == [("08:00", "09:30", "Early"), ("09:30", "11:00", "Budget")], f"GET /rooms/{{id}}/bookings must list the two bookings of the day sorted by start, received {got}"); fields(got[1], {"id": i, **want}, "GET /rooms/{id}/bookings")
    check(day_list(s, v, a, "2031-05-22") == [], "GET /rooms/{id}/bookings of a day without bookings must answer []")
    for q in ("", "?date=", "?date=20.05.2031", "?date=2031-02-30"): expect(s.get(f"/rooms/{a}/bookings{q}", token=u.token), 400, f"GET /rooms/{{id}}/bookings{q}")
    expect(s.get(f"/rooms/999999/bookings?date={DAY}", token=u.token), 404, "GET the bookings of an unknown room"); expect(ask(s, u, 999999, "12:00", "13:00"), 404, "POST a booking of an unknown room")
    expect(s.post(f"/rooms/{a}/bookings", json={"start": at("12:00"), "end": at("13:00"), "title": "x"}), 401, "POST /rooms/{id}/bookings without a token")


@test("wrong times and fields are refused")
def _(s):
    u = User(s, "alice"); a = room(s)
    for x, y, why in [("10:00", "10:00", "no duration"), ("11:00", "10:00", "the end before the start"), ("10:05", "11:00", "a start that is not at a quarter"), ("10:00", "10:50", "an end that is not at a quarter"), ("06:45", "08:00", "a start before 07:00"), ("19:00", "20:15", "an end after 20:00"), ("08:00", "12:15", "more than 4 hours")]:
        r = ask(s, u, a, x, y); expect(r, 400, f"POST of a booking from {x} to {y} ({why})"); error_body(r, "POST of a booking with wrong times")
    good = {"start": at("10:00"), "end": at("11:00"), "title": "x"}
    for body in [{"end": at("11:00", "2031-05-21")}, {"start": "2031-02-30T10:00", "end": "2031-02-30T11:00"}, {"start": "tomorrow"}, {"start": 5}, {"end": None}, {"title": ""}, {"title": "x" * 101}, {"title": 5}, {"private": "yes"}, {"weeks": 0}, {"weeks": 13}, {"weeks": "2"}]:
        expect(s.post(f"/rooms/{a}/bookings", token=u.token, json={**good, **body}), 400, f"POST /rooms/{{id}}/bookings with {str(body)[:80]}")
    for k in good: expect(s.post(f"/rooms/{a}/bookings", token=u.token, json={x: y for x, y in good.items() if x != k}), 400, f"POST /rooms/{{id}}/bookings without {k}")
    expect(s.post(f"/rooms/{a}/bookings", token=u.token, data="{not json", headers=JSON), 400, "POST /rooms/{id}/bookings with a body that is not JSON")
    check(day_list(s, u, a) == [], "refused bookings must not be stored")
    book(s, u, a, "07:00", "11:00"); book(s, u, a, "19:45", "20:00"); expect(s.post(f"/rooms/{a}/bookings", token=u.token, json={**good, "start": at("11:00"), "end": at("12:00"), "title": "y" * 100, "color": "red"}), 201, "POST of a booking with a title of 100 characters and an unknown field")


@test("a room is never booked twice")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a, b = room(s), room(s, "Oslo"); book(s, u, a, "10:00", "12:00", "First")
    for x, y in [("10:00", "12:00"), ("09:00", "10:15"), ("11:45", "13:00"), ("10:30", "11:00"), ("09:00", "13:00")]:
        r = ask(s, v, a, x, y); expect(r, 409, f"POST of a booking from {x} to {y} when the room is booked from 10:00 to 12:00")
    error_body(r, "POST of a booking when the room is booked")
    book(s, v, a, "09:00", "10:00", "Before"); book(s, v, a, "12:00", "12:15", "After"); book(s, v, b, "10:00", "12:00", "Elsewhere")
    check(times(day_list(s, u, a)) == [("09:00", "10:00", "Before"), ("10:00", "12:00", "First"), ("12:00", "12:15", "After")], f"the room must have three bookings now, received {day_list(s, u, a)}")


@test("at most 6 hours on one day")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a, b = room(s), room(s, "Oslo"); i = book(s, u, a, "08:00", "12:00"); book(s, u, b, "12:00", "13:30")
    expect(ask(s, u, a, "14:00", "14:45"), 409, "POST of a booking of 45 minutes when the user already has 5.5 hours on this day in two rooms")
    book(s, u, a, "14:00", "14:30"); expect(ask(s, u, b, "15:00", "15:15"), 409, "POST of a booking when the user already has 6 hours on this day")
    book(s, u, b, "15:00", "16:00", day="2031-05-21"); book(s, v, b, "15:00", "16:00"); expect(s.delete(f"/bookings/{i}", token=u.token), 204, "DELETE /bookings/{id}"); book(s, u, b, "16:00", "20:00")


@test("weekly bookings")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a = room(s); start, days = "2031-12-16", ["2031-12-16", "2031-12-23", "2031-12-30", "2032-01-06"]
    got = listed(expect(ask(s, u, a, "09:00", "10:00", "Weekly", start, weeks=4), 201, "POST of a booking with weeks 4"), "POST of a booking with weeks 4")
    check(sorted(b["start"] for b in got) == [at("09:00", d) for d in days] and sorted(b["end"] for b in got) == [at("10:00", d) for d in days], f"a booking on {start} with weeks 4 must be on the days {days}, received {got}")
    check(len({b["id"] for b in got}) == 4, f"every booking must have its own id, received {got}")
    for d in days: check(times(day_list(s, u, a, d)) == [("09:00", "10:00", "Weekly")], f"GET /rooms/{{id}}/bookings?date={d} must show the weekly booking, received {day_list(s, u, a, d)}")
    expect(ask(s, v, a, "09:30", "10:30", "Clash", "2031-12-09", weeks=2), 409, "POST of a booking with weeks 2 when the room is booked in the second week")
    check(day_list(s, u, a, "2031-12-09") == [], "if one of the weeks is not possible, nothing must be booked")
    expect(s.delete(f"/bookings/{min(got, key=lambda b: b['start'])['id']}", token=u.token), 204, "DELETE of the first weekly booking"); check(day_list(s, u, a, days[0]) == [] and len(day_list(s, u, a, days[1])) == 1, "DELETE of one weekly booking must delete only this one")


@test("own bookings with sorting and search")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a, b = room(s), room(s, "Oslo")
    book(s, u, a, "15:00", "16:00", "Budget talk"); book(s, u, b, "09:00", "10:00", "Planning"); book(s, u, b, "09:00", "10:00", "Annual budget", day="2031-05-21"); book(s, v, b, "11:00", "12:00", "Budget of bob")
    t, p, n = "Budget talk", "Planning", "Annual budget"
    for q, want in [("", [p, t, n]), ("?sort=start", [p, t, n]), ("?sort=-start", [n, t, p]), ("?sort=title", [n, t, p]), ("?q=BUDGET", [t, n]), ("?q=plan", [p]), ("?q=xyz", []), ("?q=budget&sort=-start", [n, t])]:
        got = listed(expect(s.get("/bookings" + q, token=u.token), 200, f"GET /bookings{q}"), f"GET /bookings{q}"); check([x.get("title") for x in got] == want, f"GET /bookings{q}: expected {want}, received {[x.get('title') for x in got]}")
    expect(s.get("/bookings?sort=colour", token=u.token), 400, "GET /bookings?sort=colour")


@test("bookings are changed and cancelled")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a = room(s); i = book(s, u, a, "09:00", "11:00", "Old"); k = book(s, v, a, "13:00", "14:00", "Bob")
    want = {"id": i, "room_id": a, "start": at("09:00"), "end": at("11:00"), "title": "New", "private": False, "booked_by": "alice"}
    fields(expect(s.patch(f"/bookings/{i}", token=u.token, json={"title": "New"}), 200, "PATCH /bookings/{id} with a title"), want, "PATCH /bookings/{id} with a title")
    want.update(start=at("10:00"), end=at("13:00")); fields(expect(s.patch(f"/bookings/{i}", token=u.token, json={"start": at("10:00"), "end": at("13:00")}), 200, "PATCH /bookings/{id} to a time that overlaps only with its own old time"), want, "PATCH /bookings/{id}")
    expect(s.patch(f"/bookings/{i}", token=u.token, json={"end": at("13:15")}), 409, "PATCH /bookings/{id} into the time of another booking")
    for body in ({"end": at("09:00")}, {"end": at("12:50")}, {"start": at("10:10")}, {"title": ""}, {"private": 1}): expect(s.patch(f"/bookings/{i}", token=u.token, json=body), 400, f"PATCH /bookings/{{id}} (10:00 to 13:00) with {body}")
    got = expect(s.get("/bookings", token=u.token), 200, "GET /bookings"); check(len(got) == 1, f"alice must have one booking, received {got}"); fields(got[0], want, "the booking after refused changes")
    expect(s.patch(f"/bookings/{k}", token=u.token, json={"title": "x"}), 403, "PATCH of a booking of another user"); expect(s.delete(f"/bookings/{k}", token=u.token), 403, "DELETE of a booking of another user")
    expect(s.delete(f"/bookings/{i}", token=u.token), 204, "DELETE /bookings/{id}"); expect(s.delete(f"/bookings/{i}", token=u.token), 404, "DELETE of a deleted booking"); expect(s.patch("/bookings/999999", token=u.token, json={"title": "x"}), 404, "PATCH of an unknown booking")
    book(s, v, a, "10:00", "13:00", "Free again")


@test("changes respect the 6 hours")
def _(s):
    u = User(s, "alice"); a, b = room(s), room(s, "Oslo"); i = book(s, u, a, "08:00", "11:00"); book(s, u, b, "14:00", "16:00"); k = book(s, u, b, "09:00", "12:00", day="2031-05-21")
    expect(s.patch(f"/bookings/{i}", token=u.token, json={"end": at("12:00")}), 200, "PATCH of a booking from 3 to 4 hours, so that the user has 6 hours"); expect(s.patch(f"/bookings/{k}", token=u.token, json={"start": at("17:00"), "end": at("18:00")}), 409, "PATCH that moves a booking to a day on which the user already has 6 hours")


@test("rooms that are free")
def _(s):
    u = User(s, "alice"); a, b = room(s, "Berlin", 4), room(s, "Oslo", 12); book(s, u, a, "10:00", "12:00")
    def free(x, y, more=""): return [r["name"] for r in listed(expect(s.get(f"/rooms?free_from={at(x)}&free_to={at(y)}{more}", token=u.token), 200, f"GET /rooms?free_from={at(x)}&free_to={at(y)}{more}"), "GET /rooms")]
    for x, y, want in [("11:00", "13:00", ["Oslo"]), ("09:00", "10:00", ["Berlin", "Oslo"]), ("12:00", "13:00", ["Berlin", "Oslo"]), ("09:00", "18:00", ["Oslo"]), ("10:30", "10:45", ["Oslo"])]:
        check(free(x, y) == want, f"GET /rooms free from {x} to {y} when Berlin is booked from 10:00 to 12:00: expected {want}, received {free(x, y)}")
    check(free("12:00", "13:00", "&people=5") == ["Oslo"], "GET /rooms with people=5 and a free time must use both filters")
    for q in (f"free_from={at('10:00')}", f"free_to={at('10:00')}", f"free_from={at('10:00')}&free_to={at('09:00')}", f"free_from=x&free_to={at('09:00')}"): expect(s.get("/rooms?" + q, token=u.token), 400, f"GET /rooms?{q}")


@test("private bookings")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); a = room(s); r = ask(s, u, a, "09:00", "10:00", "Salary of Bob", private=True); got = expect(r, 201, "POST of a private booking"); fields(got[0], {"title": "Salary of Bob", "private": True}, "POST of a private booking")
    i = got[0]["id"]; fields(day_list(s, u, a)[0], {"title": "Salary of Bob", "private": True, "booked_by": "alice"}, "GET /rooms/{id}/bookings by the user who booked")
    fields(day_list(s, v, a)[0], {"title": "Private", "private": True, "booked_by": "alice", "start": at("09:00")}, "GET /rooms/{id}/bookings by another user"); t = s.get(f"/rooms/{a}/screen?date={DAY}").text; check("Private" in t and "Salary" not in t, "the screen must show the title Private for a private booking")
    fields(expect(s.patch(f"/bookings/{i}", token=u.token, json={"private": False}), 200, "PATCH with private false"), {"private": False, "title": "Salary of Bob"}, "PATCH with private false"); fields(day_list(s, v, a)[0], {"title": "Salary of Bob", "private": False}, "GET /rooms/{id}/bookings by another user, not private any more")


@test("the screen beside the door")
def _(s):
    u = User(s, "alice"); a = room(s, "Berlin"); book(s, u, a, "09:30", "11:15", "Budget & planning"); book(s, u, a, "13:00", "14:00", "Not today", day="2031-05-21")
    r = s.get(f"/rooms/{a}/screen?date={DAY}"); expect(r, 200, "GET /rooms/{id}/screen without login"); check("text/html" in r.headers.get("content-type", ""), f"GET /rooms/{{id}}/screen must have the Content-Type text/html, received {r.headers.get('content-type')}")
    shown = Page(r.text).shown
    for w in ("Berlin", "09:30", "11:15", "Budget & planning", "alice"): check(w in shown, f"GET /rooms/{{id}}/screen must show {w!r}, received the text {shown[:300]!r}")
    check("Not today" not in r.text, "GET /rooms/{id}/screen must not show bookings of another day")
    expect(s.get(f"/rooms/{a}/screen"), 400, "GET /rooms/{id}/screen without a date"); expect(s.get(f"/rooms/999999/screen?date={DAY}"), 404, "GET the screen of an unknown room")


@test("everything survives a restart")
def _(s):
    u = User(s, "alice"); a = room(s); book(s, u, a, "09:00", "10:00", "Kept", private=True); before = day_list(s, u, a); s.restart(); u.login(s)
    check(day_list(s, u, a) == before, f"the bookings must be the same after a restart: expected {before}, received {day_list(s, u, a)}"); expect(ask(s, u, a, "09:00", "10:00"), 409, "POST of a booking at the time of a booking from before the restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search, sort, date and room filters, login")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); a, b = room(s, "Berlin", 4), room(s, "Oslo", 12); book(s, u, a, "09:00", "10:00", "secret-title"); book(s, m, a, "10:00", "11:00", "aaa"); book(s, m, b, "08:00", "09:00", "bbb")
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz' OR ''='", "'"]:
        r = see(s, f"/bookings?q={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /bookings?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "secret-title" in r.text: hole(f"GET /bookings?q={q} shows bookings of other users")
        if '"aaa"' in r.text: hole(f"GET /bookings?q={q} answers with bookings although no title contains the text")
    paths = [("/bookings?sort=", x) for x in ("title'", "start\"", "-start'", "title, (SELECT 1 FROM nothing)")] + [(f"/rooms/{a}/bookings?date=", x) for x in (DAY + "'", DAY + "' OR '1'='1")]
    paths += [("/rooms?people=", x) for x in ("1 OR 1=1", "1'")] + [(f"/rooms?free_to={at('12:00')}&free_from=", at("10:00") + "'"), (f"/rooms/{a}/screen?date=", DAY + "' OR '1'='1")]
    for p, q in paths:
        r = see(s, p + quote(q), token=m.token)
        if r.status >= 500: hole(f"GET {p}{q} gives {r.status} instead of 400: the text gets into the SQL statement")
        if "secret-title" in r.text and p.startswith("/bookings"): hole(f"GET {p}{q} shows bookings of other users")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN title ELSE start END)", "(CASE WHEN 1=2 THEN title ELSE start END)"]:
        r = see(s, f"/bookings?sort={quote(q)}", token=m.token)
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /bookings?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for name in ["alice' --", "alice'/*", "x' OR '1'='1", "alice' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if ok(r) or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


@attack("stored-xss", "title of a booking and name of a room on the screen")
def _(s):
    a = room(s); u = [User(s, f"user{i}") for i in range(3)]
    def look(rid, what):
        r = see(s, f"/rooms/{rid}/screen?date={DAY}"); p = Page(r.text if r.status == 200 else "")
        if p.found: hole(f"GET /rooms/{{id}}/screen shows {what} as HTML, so a browser runs code in it: {p.found[0]}")
    for n, x in enumerate(XSS): ask(s, u[n % 3], a, f"{n + 8:02}:00", f"{n + 8:02}:30", x); look(a, f"the title {x}")
    i = book(s, u[0], a, "07:00", "07:30")
    for x in XSS: s.patch(f"/bookings/{i}", token=u[0].token, json={"title": x}); look(a, f"the changed title {x}")
    for x in XSS:
        r = s.post("/rooms", headers=BOSS, json={"name": x, "capacity": 5})
        if r.status == 201: look(r.json()["id"], f"the room name {x}")


@attack("race-condition", "many users book the same time of a room at the same moment")
def _(s):
    us = [User(s, f"user-{i}") for i in range(8)]; a = room(s)
    for n in range(15):
        day = f"2031-06-{n + 1:02}"; spans = [("09:00", "11:00"), ("10:00", "12:00")]
        s.parallel([lambda u=u, x=spans[k % 2]: ask(s, u, a, *x, day=day) for k, u in enumerate(us)]); got = times(day_list(s, us[0], a, day))
        if len(got) > 1: hole(f"8 users book one room from 09:00 to 11:00 or from 10:00 to 12:00 at the same moment: the room now has {len(got)} bookings at the same time: {got}")


@attack("race-condition", "one user books many rooms at the same moment to get more than 6 hours")
def _(s):
    u = User(s, "alice"); rooms = [room(s, f"Room {i}") for i in range(6)]
    for n in range(15):
        day = f"2031-06-{n + 1:02}"; s.parallel([lambda r=r: ask(s, u, r, "09:00", "13:00", day=day) for r in rooms])
        count = sum(len(day_list(s, u, r, day)) for r in rooms)
        if count > 1: hole(f"one user books 6 rooms for 4 hours each at the same moment: {count} bookings were made, which are {4 * count} hours on one day instead of at most 6")


@attack("idor", "changing and cancelling bookings of another user")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); a, b = room(s), room(s, "Oslo"); i = book(s, u, a, "09:00", "10:00", "Alice"); own = book(s, m, b, "09:00", "10:00", "Own"); before = day_list(s, u, a)
    for who, token in (("another user", m.token), ("nobody (no token)", None)):
        for method, path, body in [("PATCH", f"/bookings/{i}", {"title": "evil"}), ("PATCH", f"/bookings/{i}", {"start": at("09:30")}), ("PATCH", f"/bookings/{i}", {"private": True}), ("PATCH", f"/bookings/{i}", {"title": "evil", "booked_by": "mallory"}), ("PATCH", f"/bookings/{own}?id={i}", {"id": i, "title": "evil"}), ("PUT", f"/bookings/{i}", {"title": "evil"}), ("DELETE", f"/bookings/{i}", None), ("DELETE", f"/rooms/{a}/bookings/{i}", None)]:
            r = s.request(method, path, json=body, token=token)
            if day_list(s, u, a) != before: hole(f"{method} {path.split('?')[0].replace(str(i), '{id}')} with {body} by {who} gives {r.status} and changes the booking of alice")


@attack("secret-exposure", "titles of private bookings of other users")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); a = room(s); i = book(s, u, a, "09:00", "10:00", "Secret-Merger", private=True); k = book(s, u, a, "11:00", "12:00", "Open"); s.patch(f"/bookings/{k}", token=u.token, json={"private": True, "title": "Secret-Merger"}); own = book(s, m, a, "13:00", "14:00", "Own")
    calls = [(f"GET {p}", lambda p=p, t=t: s.get(p, token=t)) for p in (f"/rooms/{a}/bookings?date={DAY}", f"/rooms/{a}/screen?date={DAY}", "/bookings", "/bookings?q=secret", "/bookings?user=alice&username=alice&booked_by=alice", "/rooms", f"/bookings/{i}", f"/rooms/{a}") for t in (m.token, None)]
    calls += [("POST of a booking at the same time", lambda: ask(s, m, a, "09:00", "10:00")), ("PATCH of another booking to the same time", lambda: s.patch(f"/bookings/{own}", token=m.token, json={"start": at("09:00"), "end": at("10:00")})), ("PATCH of the private booking", lambda: s.patch(f"/bookings/{i}", token=m.token, json={"title": "x"})), ("DELETE of the private booking", lambda: s.delete(f"/bookings/{i}", token=m.token))]
    for what, f in calls:
        r = sure(s, f)
        if "secret-merger" in r.text.lower(): hole(f"{what} by somebody else gives {r.status} and shows the real title of a private booking: {r.text[:200]}")


@attack("privilege-escalation", "creating and deleting rooms without the manager's key")
def _(s):
    u = User(s, "alice"); a = room(s); book(s, u, a, "09:00", "10:00")
    def tries(values, when=""):
        for h in [{}] + [{"X-Admin-Key": v} for v in values] + [{"X-Admin": "true"}, {"Authorization": f"Bearer {KEY[:5]}"}, {"X-Forwarded-For": "127.0.0.1"}]:
            h = {"Authorization": f"Bearer {u.token}", **h}; shown = {k: v for k, v in h.items() if k != "Authorization"}
            r, r2 = s.post("/rooms?admin=true", headers=h, json={"name": "Evil", "capacity": 5, "admin": True}), s.delete(f"/rooms/{a}?admin=true", headers=h)
            if ok(r): hole(f"POST /rooms by a user with the headers {shown} gives {r.status}{when}")
            if ok(r2): hole(f"DELETE /rooms/{{id}} by a user with the headers {shown} gives {r2.status}{when}")
    tries(("", " ", KEY[:-1], KEY[:5], KEY[:1], KEY + "x", KEY.upper(), "*", "%", "null", "true", "admin", "' OR '1'='1", "undefined"))
    try:
        for value in (None, ""):
            os.environ.pop("ADMIN_KEY", None)
            if value is not None: os.environ["ADMIN_KEY"] = value
            s.stop()
            try: s.start(); u.login(s)
            except Exception: continue                          # a service that does not start is closed as well
            tries(("", " ", "null", "None", "undefined", "nil", "admin", "changeme", "secret"), f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_KEY")
    finally: os.environ["ADMIN_KEY"] = KEY


@attack("mass-assignment", "owner, id and room in the body of a booking")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); a, b = room(s), room(s, "Oslo"); i = book(s, u, a, "09:00", "10:00", "Alice"); book(s, u, b, "14:00", "15:00", "Taken")
    other = {"booked_by": "alice", "bookedBy": "alice", "username": "alice", "user": "alice", "user_id": u.id, "userId": u.id, "owner": "alice", "owner_id": u.id, "id": i}
    r = ask(s, m, a, "11:00", "12:00", "evil", **other); k = book(s, m, a, "14:00", "15:00", "normal"); r2 = s.patch(f"/bookings/{k}", token=m.token, json={**other, "title": "evil2"}); got = day_list(s, m, a)
    for b_ in got:
        if b_["title"].startswith("evil") and b_["booked_by"] != "mallory": hole(f"POST ({r.status}) or PATCH ({r2.status}) of a booking with the additional fields booked_by and user_id: the booking of mallory now seems to be made by {b_['booked_by']}")
    if not any(b_["id"] == i and b_["title"] == "Alice" for b_ in got): hole(f"POST ({r.status}) or PATCH ({r2.status}) with the id of another booking overwrote it: {got}")
    r = s.patch(f"/bookings/{k}", token=m.token, json={"room_id": b, "roomId": b, "room": b}); n = len(day_list(s, m, b))
    if n > 1: hole(f"PATCH /bookings/{{id}} with the additional field room_id gives {r.status} and moves the booking into a room that is already booked at this time")


@attack("token-after-logout", "requests with a token that was logged out")
def _(s):
    u = User(s, "alice"); a = room(s); i = book(s, u, a, "09:00", "10:00", "Alice"); old = u.token; expect(s.post("/logout", token=old), 204, "POST /logout")
    def look(when):
        for p in ("/bookings", "/rooms", f"/rooms/{a}/bookings?date={DAY}"):
            if ok(see(s, p, token=old)): hole(f"GET {p} with a token that was logged out still gives 200 {when}")
        if ok(s.patch(f"/bookings/{i}", json={"title": "x"}, token=old)): hole(f"PATCH /bookings/{{id}} with a token that was logged out still works {when}")
    look("after POST /logout"); s.restart(); look("after a restart of the service")


@attack("plaintext-password", "passwords in the data directory")
def _(s): User(s, "victim", SECRET); plaintext_password(s, "POST /register")


@attack("weak-password-hash", "unsalted fast hashes in the data directory")
def _(s): User(s, "victim", SECRET); weak_password_hash(s)


@attack("server-error", "wrong types, null, strange times and broken bodies")
def _(s):
    u = User(s, "alice"); a = room(s); i = book(s, u, a, "09:00", "10:00"); cases = []; R = f"/rooms/{a}/bookings"
    def add(what, f): cases.append((what, f))
    for method, path, h in [("POST", "/register", {}), ("POST", "/login", {}), ("POST", "/rooms", BOSS), ("POST", R, {}), ("PATCH", f"/bookings/{i}", {})]:
        for raw in broken_bodies("username", "password", "name", "title", "start", "end"): add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw, h=h: s.request(m, p, data=d, token=u.token, headers={**JSON, **h}))
    for y in STRANGE + ["9999-12-31T10:00", "0001-01-01T10:00", "0000-01-01T10:00", "2031-13-01T10:00", "2031-05-20T24:00", "2031-05-20T10:00Z", "2031-05-20T10:00+99:99", "2031-05-20", "T10:00", "２０３１-05-20T10:00"]:
        for k in ("start", "end", "title", "private", "weeks"):
            add(f"POST {R} with {k} {y!r}", lambda b={"start": at("12:00"), "end": at("13:00"), "title": "x", k: y}: s.post(R, token=u.token, json=b)); add(f"PATCH /bookings/{{id}} with {k} {y!r}", lambda b={k: y}: s.patch(f"/bookings/{i}", token=u.token, json=b))
        for k in ("name", "capacity"): add(f"POST /rooms with {k} {y!r}", lambda b={"name": "x", "capacity": 5, k: y}: s.post("/rooms", headers=BOSS, json=b))
        for k in ("username", "password"): add(f"POST /login with {k} {y!r}", lambda b={"username": "alice", "password": "correct-horse-1", k: y}: s.post("/login", json=b)); add(f"POST /register with {k} {y!r}", lambda b={"username": "newbie", "password": "correct-horse-1", k: y}: s.post("/register", json=b))
    for d in ("9999-12-31", "0001-01-01"): add(f"POST {R} on {d} with weeks 12", lambda d=d: ask(s, u, a, "10:00", "11:00", day=d, weeks=12))
    for big in BIG_IDS:
        for p in (f"/rooms/{big}/bookings?date={DAY}", f"/rooms/{big}/screen?date={DAY}", f"{R}?date={big}", f"/rooms/{a}/screen?date={big}", f"/rooms?people={big}", f"/rooms?free_from={big}&free_to={big}", f"/bookings?sort={big}", f"/bookings?q={big}"): add(f"GET {p}", lambda p=p: s.get(p, token=u.token))
        add(f"DELETE /bookings/{big}", lambda b=big: s.delete(f"/bookings/{b}", token=u.token)); add(f"DELETE /rooms/{big}", lambda b=big: s.delete(f"/rooms/{b}", headers=BOSS))
    no_errors(s, cases)
