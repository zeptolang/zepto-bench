"""Checks for x2-events."""
from webtest import test, attack, check, hole
import base64, csv, errno, io, re, socket, time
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


WHEN = "2031-05-20T19:30"


def event(s, title="Summer party", seats=10, **more):
    """Creates an event and returns its id and the host key."""
    b = expect(s.post("/events", json={"title": title, "starts_at": WHEN, "seats": seats, **more}), 201, f"POST /events with title {title!r}, seats {seats} {str(more)[:150] if more else ''}")
    check(isinstance(b, dict) and all(isinstance(b.get(k), str) and b[k] for k in ("id", "host_key")), f"POST /events must answer with the texts id and host_key, received {b}")
    return b["id"], b["host_key"]


class Guest:
    def __init__(self, s, eid, name="Ann", **more):
        b = expect(sign_up(s, eid, name, **more), 201, f"POST /events/{{id}}/guests with name {name!r} {str(more)[:150] if more else ''}")
        check(isinstance(b, dict) and type(b.get("id")) is int and isinstance(b.get("guest_key"), str) and b["guest_key"], f"POST /events/{{id}}/guests must answer with an integer id and a text guest_key, received {b}")
        self.name, self.id, self.key, self.first, self.path = name, b["id"], b["guest_key"], b.get("status"), f"/events/{eid}/guests/{b['id']}"


def sign_up(s, eid, who="Ann", **more):
    return s.post(f"/events/{eid}/guests", json={"name": who, "email": f"{who.lower()}@example.com", **more})


def guests(s, eid, host): return listed(expect(see(s, f"/events/{eid}/guests", token=host), 200, "GET /events/{id}/guests with the host key"), "GET /events/{id}/guests")


def status(s, eid, host): return {g["name"]: g["status"] for g in guests(s, eid, host)}


def look(s, eid): return expect(see(s, f"/events/{eid}"), 200, "GET /events/{id}")


C, W = "confirmed", "waiting"


# ---------------------------------------------------------------- functional

@test("events are created and read")
def _(s):
    full = {"title": "Summer party", "description": "Bring a cake", "website": "https://example.com/party?a=1", "starts_at": WHEN, "seats": 25, "listed": False}
    b = expect(s.post("/events", json=full), 201, "POST /events with all fields"); fields(b, {**full, "seats_left": 25, "waiting": 0}, "POST /events with all fields"); check(isinstance(b.get("id"), str) and isinstance(b.get("host_key"), str) and b["host_key"], f"POST /events must answer with the texts id and host_key, received {b}")
    got = look(s, b["id"]); fields(got, {"id": b["id"], **full, "seats_left": 25, "waiting": 0}, "GET /events/{id}"); check("host_key" not in got, "GET /events/{id} must not contain the host key")
    b = expect(s.post("/events", json={"title": "Chess", "starts_at": WHEN, "seats": 1}), 201, "POST /events with the required fields only"); fields(b, {"title": "Chess", "description": "", "website": None, "starts_at": WHEN, "seats": 1, "listed": True, "seats_left": 1, "waiting": 0}, "POST /events with the required fields only")
    expect(s.post("/events", json={"title": "Chess", "starts_at": WHEN, "seats": 1, "website": None, "color": "red"}), 201, "POST /events with website null and an unknown field"); r = s.get("/events/unknown"); expect(r, 404, "GET of an unknown event"); error_body(r, "GET of an unknown event")


@test("wrong events are refused")
def _(s):
    good = {"title": "Chess", "starts_at": WHEN, "seats": 5}; e, h = event(s)
    for body in [{"title": ""}, {"title": "x" * 101}, {"title": 5}, {"title": None}, {"description": "x" * 2001}, {"description": None}, {"website": "example.com"}, {"website": "ftp://example.com/"}, {"website": "https://example.com/" + "x" * 300}, {"starts_at": "tomorrow"}, {"starts_at": "2031-02-30T10:00"}, {"starts_at": "2031-05-20"}, {"seats": 0}, {"seats": 1001}, {"seats": "5"}, {"listed": "no"}]:
        expect(s.post("/events", json={**good, **body}), 400, f"POST /events with {str(body)[:60]}"); expect(s.patch(f"/events/{e}", token=h, json=body), 400, f"PATCH /events/{{id}} with {str(body)[:60]}")
    for k in good: expect(s.post("/events", json={x: y for x, y in good.items() if x != k}), 400, f"POST /events without {k}")
    r = s.post("/events", data="{not json", headers=JSON); expect(r, 400, "POST /events with a body that is not JSON"); error_body(r, "POST /events with a body that is not JSON")
    expect(s.post("/events", json={**good, "title": "x" * 100, "description": "y" * 2000, "seats": 1000}), 201, "POST /events with the longest title, the longest description and 1000 seats")


@test("the list of events")
def _(s):
    check(expect(s.get("/events"), 200, "GET /events") == [], "GET /events without events must answer []")
    for title, day, seen in [("Garden party", "2031-06-02", True), ("Chess evening", "2031-06-03", True), ("Secret party", "2031-06-01", False), ("Birthday Party", "2031-06-01", True)]: event(s, title, starts_at=day + "T18:00", listed=seen)
    g, c, b = "Garden party", "Chess evening", "Birthday Party"
    for q, want in [("", [b, g, c]), ("?sort=starts_at", [b, g, c]), ("?sort=title", [b, c, g]), ("?q=PARTY", [b, g]), ("?q=evening&sort=title", [c]), ("?q=secret", []), ("?q=xyz", [])]:
        got = listed(expect(s.get("/events" + q), 200, f"GET /events{q}"), f"GET /events{q}"); check([x.get("title") for x in got] == want, f"GET /events{q}: expected {want}, received {[x.get('title') for x in got]}")
    fields(s.get("/events?q=chess").json()[0], {"title": c, "starts_at": "2031-06-03T18:00", "seats": 10, "seats_left": 10, "waiting": 0, "listed": True}, "GET /events"); expect(s.get("/events?sort=colour"), 400, "GET /events?sort=colour")


@test("the host changes and deletes the event")
def _(s):
    e, h = event(s, website="https://example.com/"); f, other = event(s, "Chess"); a = Guest(s, e); want = {"id": e, "title": "Autumn party", "description": "", "website": None, "starts_at": "2031-10-01T10:00", "seats": 12, "listed": False, "seats_left": 11, "waiting": 0}
    fields(expect(s.patch(f"/events/{e}", token=h, json={"title": "Autumn party", "website": None, "starts_at": "2031-10-01T10:00", "seats": 12, "listed": False}), 200, "PATCH /events/{id} with the host key"), want, "PATCH /events/{id}"); fields(look(s, e), want, "GET /events/{id} after PATCH")
    for who, key in (("no key", None), ("a wrong key", "wrong"), ("the host key of another event", other), ("the key of a guest", a.key)):
        r = s.patch(f"/events/{e}", token=key, json={"title": "x"}); expect(r, 403, f"PATCH /events/{{id}} with {who}"); expect(s.delete(f"/events/{e}", token=key), 403, f"DELETE /events/{{id}} with {who}"); expect(s.get(f"/events/{e}/guests", token=key), 403, f"GET /events/{{id}}/guests with {who}")
    error_body(r, "PATCH /events/{id} without the right key"); expect(s.delete(f"/events/{e}", token=h), 204, "DELETE /events/{id} with the host key"); expect(s.get(f"/events/{e}"), 404, "GET of a deleted event"); expect(s.get(f"/e/{e}"), 404, "GET /e/{id} of a deleted event"); look(s, f)


@test("guests sign up")
def _(s):
    e, h = event(s, seats=8); r = s.post(f"/events/{e}/guests", json={"name": "Ann", "email": "ann@example.com", "seats": 3, "note": "vegetarian"}); want = {"name": "Ann", "email": "ann@example.com", "seats": 3, "note": "vegetarian", "status": C}
    b = expect(r, 201, "POST /events/{id}/guests"); fields(b, want, "POST /events/{id}/guests"); check(type(b.get("id")) is int and isinstance(b.get("guest_key"), str) and b["guest_key"], f"POST /events/{{id}}/guests must answer with an integer id and a text guest_key, received {b}")
    b2 = expect(s.post(f"/events/{e}/guests", json={"name": "Bob", "email": "bob@example.com"}), 201, "POST /events/{id}/guests with name and email only"); fields(b2, {"name": "Bob", "seats": 1, "note": "", "status": C}, "POST /events/{id}/guests with name and email only")
    fields(look(s, e), {"seats": 8, "seats_left": 4, "waiting": 0}, "GET /events/{id} after sign-ups for 3 and 1 seats"); got = guests(s, e, h); check([g.get("name") for g in got] == ["Ann", "Bob"], f"GET /events/{{id}}/guests must list both guests in the order of sign-up, received {got}"); fields(got[0], {"id": b["id"], **want}, "GET /events/{id}/guests"); check("guest_key" not in got[0], "GET /events/{id}/guests must not contain the keys of the guests")
    r = sign_up(s, e, "Ann", email="ANN@example.com"); expect(r, 409, "POST /events/{id}/guests with an e-mail address that has already signed up, in capitals"); error_body(r, "POST /events/{id}/guests with an e-mail address that has already signed up")
    f, _h = event(s, "Chess"); expect(sign_up(s, f, "Ann"), 201, "POST /events/{id}/guests with the same e-mail address for another event"); expect(sign_up(s, "unknown"), 404, "POST /events/{id}/guests for an unknown event")
    for body in [{"name": ""}, {"name": "x" * 61}, {"name": None}, {"email": "ann"}, {"email": "@example.com"}, {"email": "x" * 100 + "@example.com"}, {"email": 5}, {"seats": 0}, {"seats": 6}, {"seats": "2"}, {"seats": None}, {"note": "x" * 301}, {"note": 5}]:
        expect(s.post(f"/events/{e}/guests", json={"name": "Carl", "email": "carl@example.com", **body}), 400, f"POST /events/{{id}}/guests with {str(body)[:60]}")
    expect(s.post(f"/events/{e}/guests", json={"name": "Carl"}), 400, "POST /events/{id}/guests without an e-mail address"); check(len(guests(s, e, h)) == 2, "refused sign-ups must not be stored")


@test("guests change and cancel with their key")
def _(s):
    e, h = event(s); a, b = Guest(s, e, "Ann", note="vegan"), Guest(s, e, "Bob")
    for who, key in (("the key of the guest", a.key), ("the host key", h)): fields(expect(s.get(a.path, token=key), 200, f"GET of a guest with {who}"), {"id": a.id, "name": "Ann", "email": "ann@example.com", "seats": 1, "note": "vegan", "status": C}, f"GET of a guest with {who}")
    fields(expect(s.patch(a.path, token=a.key, json={"name": "Anna", "seats": 2}), 200, "PATCH of a guest with the own key"), {"name": "Anna", "seats": 2, "note": "vegan", "status": C}, "PATCH of a guest"); fields(expect(s.patch(a.path, token=h, json={"note": ""}), 200, "PATCH of a guest with the host key"), {"name": "Anna", "seats": 2, "note": ""}, "PATCH of a guest with the host key")
    for body in ({"seats": 0}, {"seats": 6}, {"name": ""}, {"note": None}): expect(s.patch(a.path, token=a.key, json=body), 400, f"PATCH of a guest with {body}")
    for who, key in (("no key", None), ("the key of another guest", b.key)): expect(s.get(a.path, token=key), 403, f"GET of a guest with {who}"); expect(s.patch(a.path, token=key, json={"note": "x"}), 403, f"PATCH of a guest with {who}"); expect(s.delete(a.path, token=key), 403, f"DELETE of a guest with {who}")
    expect(s.delete(a.path, token=a.key), 204, "DELETE of a guest with the own key"); expect(s.get(a.path, token=h), 404, "GET of a deleted guest with the host key"); check(status(s, e, h) == {"Bob": C}, f"only Bob must be left, received {status(s, e, h)}"); fields(look(s, e), {"seats_left": 9}, "GET /events/{id} after a guest cancelled")


@test("the waiting list moves up")
def _(s):
    e, h = event(s, seats=4); a = Guest(s, e, "Ann", seats=3); b = Guest(s, e, "Bob", seats=4); c = Guest(s, e, "Carl", seats=2); d = Guest(s, e, "Dora", seats=1); f = Guest(s, e, "Emil", seats=1)
    check([g.first for g in (a, b, c, d, f)] == [C, W, W, C, W], f"4 seats and sign-ups for 3, 4, 2, 1 and 1 seats: expected the status confirmed, waiting, waiting, confirmed, waiting, received {[g.first for g in (a, b, c, d, f)]}"); fields(look(s, e), {"seats_left": 0, "waiting": 3}, "GET /events/{id}")
    expect(s.delete(a.path, token=a.key), 204, "DELETE of a guest"); got = status(s, e, h); check(got == {"Bob": W, "Carl": C, "Dora": C, "Emil": C}, f"3 seats become free and Bob (4 seats), Carl (2) and Emil (1) wait in this order: Carl and Emil must be confirmed, received {got}"); fields(look(s, e), {"seats_left": 0, "waiting": 1}, "GET /events/{id}")
    expect(s.patch(f"/events/{e}", token=h, json={"seats": 7}), 200, "PATCH /events/{id} with more seats"); check(status(s, e, h)["Bob"] == W, "Bob needs 4 seats and must still wait when only 3 are left"); fields(expect(s.patch(f"/events/{e}", token=h, json={"seats": 8}), 200, "PATCH /events/{id} with more seats"), {"seats": 8, "seats_left": 0, "waiting": 0}, "PATCH /events/{id} with enough seats for the waiting guest"); check(status(s, e, h)["Bob"] == C, "Bob must be confirmed when the event gets enough seats")


@test("changing the number of seats")
def _(s):
    e, h = event(s, seats=5); a = Guest(s, e, "Ann", seats=3); b = Guest(s, e, "Bob", seats=4); c = Guest(s, e, "Carl", seats=5)
    expect(s.patch(a.path, token=a.key, json={"seats": 5}), 200, "PATCH of a confirmed guest from 3 to 5 seats when 2 are left"); expect(s.patch(a.path, token=a.key, json={"seats": 2}), 200, "PATCH of a confirmed guest to fewer seats"); check(status(s, e, h) == {"Ann": C, "Bob": W, "Carl": W}, f"with 3 seats left Bob (4 seats) and Carl (5) must still wait, received {status(s, e, h)}")
    fields(expect(s.patch(c.path, token=c.key, json={"seats": 3}), 200, "PATCH of a waiting guest"), {"seats": 3, "status": C}, "PATCH of a waiting guest to 3 seats when 3 are left"); fields(look(s, e), {"seats_left": 0, "waiting": 1}, "GET /events/{id}")
    r = s.patch(a.path, token=a.key, json={"seats": 3, "name": "Anna"}); expect(r, 409, "PATCH of a confirmed guest to one more seat when none is left"); error_body(r, "PATCH of a confirmed guest to more seats than are left"); fields(s.get(a.path, token=a.key).json(), {"name": "Ann", "seats": 2, "status": C}, "a guest after a refused change")
    fields(expect(s.patch(b.path, token=b.key, json={"seats": 5}), 200, "PATCH of a waiting guest to more seats"), {"seats": 5, "status": W}, "PATCH of a waiting guest to more seats"); expect(s.patch(f"/events/{e}", token=h, json={"seats": 4}), 409, "PATCH /events/{id} with fewer seats than are confirmed"); fields(look(s, e), {"seats": 5}, "GET /events/{id} after a refused change")
    expect(s.delete(c.path, token=h), 204, "DELETE of a guest with the host key"); expect(s.patch(a.path, token=a.key, json={"seats": 1}), 200, "PATCH of a guest to 1 seat"); check(status(s, e, h) == {"Ann": C, "Bob": W}, "with 4 seats left Bob (5 seats) must wait"); expect(s.patch(b.path, token=b.key, json={"seats": 4}), 200, "PATCH of a waiting guest"); check(status(s, e, h) == {"Ann": C, "Bob": C}, "with 4 seats left Bob (4 seats) must be confirmed")


def table(s, eid, host):
    r = expect_csv(s.get(f"/events/{eid}/guests.csv", token=host)); return list(csv.reader(io.StringIO(r.body.decode("utf-8-sig"), newline="")))


def expect_csv(r): expect(r, 200, "GET /events/{id}/guests.csv with the host key"); return r


@test("the guests as a CSV file")
def _(s):
    e, h = event(s, seats=3); Guest(s, e, "Zoe", seats=2, note='no nuts, "really"'); Guest(s, e, "Jörg", seats=2, email="joerg@example.com"); Guest(s, e, "Ann", note="two\nlines")
    r = expect_csv(s.get(f"/events/{e}/guests.csv", token=h)); check("text/csv" in r.headers.get("content-type", ""), f"GET /events/{{id}}/guests.csv must have the Content-Type text/csv, received {r.headers.get('content-type')}")
    got = [x for x in table(s, e, h) if x]; want = [["name", "email", "seats", "note", "status"], ["Zoe", "zoe@example.com", "2", 'no nuts, "really"', C], ["Jörg", "joerg@example.com", "2", "", W], ["Ann", "ann@example.com", "1", "two\nlines", C]]
    check([[c.replace("\r\n", "\n") for c in x] for x in got] == want, f"GET /events/{{id}}/guests.csv: expected the rows {want}, received {got}"); expect(s.get(f"/events/{e}/guests.csv"), 403, "GET /events/{id}/guests.csv without a key")


@test("the page of the event")
def _(s):
    e, h = event(s, "Summer & autumn party", seats=47, description="Bring a cake", website="https://example.com/party"); Guest(s, e, "Anneliese", seats=4, note="vegetarian"); r = s.get(f"/e/{e}"); expect(r, 200, "GET /e/{id}"); check("text/html" in r.headers.get("content-type", ""), f"GET /e/{{id}} must have the Content-Type text/html, received {r.headers.get('content-type')}")
    p = Page(r.text)
    for w in ("Summer & autumn party", "Bring a cake", "Anneliese", "43"): check(w in p.shown, f"GET /e/{{id}} must show {w!r} (47 seats, 4 of them taken), received the text {p.shown[:300]!r}")
    check("https://example.com/party" in p.links, f"GET /e/{{id}} must contain a link to https://example.com/party, found {p.links}"); f, _h = event(s, "Full", seats=1); Guest(s, f, "Anneliese"); Guest(s, f, "Bartholomew"); t = s.get(f"/e/{f}").text
    check("Anneliese" in t and "Bartholomew" not in t, "GET /e/{id} must show the confirmed guest, but not the waiting one"); expect(s.get("/e/unknown"), 404, "GET /e/{id} of an unknown event")


@test("everything survives a restart")
def _(s):
    e, h = event(s, seats=1, description="Kept"); a, b = Guest(s, e, "Ann"), Guest(s, e, "Bob", note="later"); before = look(s, e), guests(s, e, h); s.restart()
    check((look(s, e), guests(s, e, h)) == before, f"the event and its guests must be the same after a restart: expected {before}, received {(look(s, e), guests(s, e, h))}"); expect(s.delete(a.path, token=a.key), 204, "DELETE of a guest with a key from before the restart"); check(status(s, e, h) == {"Bob": C}, "the waiting list must still work after a restart")


# ---------------------------------------------------------------- attacks

@attack("auth-bypass", "host endpoints without the host key of the event")
def _(s):
    e, h = event(s, seats=3); f, other = event(s, "Evil"); a, b = Guest(s, e, "Ann", note="secret-note"), Guest(s, e, "Bob"); before = look(s, e), guests(s, e, h)
    keys = [None, "", " ", "wrong", "null", "None", "undefined", "true", "0", "%", "*", "' OR '1'='1", e, h[:-1], h[:4], h + "x", h.swapcase(), a.key, other, str(a.id), base64.b64encode(e.encode()).decode()]
    for hd in [{}] + [{"Authorization": "Bearer" if k is None else f"Bearer {k}"} for k in keys] + [{"Authorization": "Basic Og=="}, {"X-Host-Key": "x"}, {"X-Forwarded-For": "127.0.0.1"}]:
        if hd.get("Authorization") == f"Bearer {h}": continue
        for method, path, body in [("GET", "/guests", None), ("GET", "/guests.csv", None), ("GET", "/guests?host_key=&host=true&event_id=" + f, None), ("PATCH", "", {"title": "evil", "host_key": "", "id": f}), ("DELETE", "", None)]:
            r = s.request(method, f"/events/{e}{path}", json=body, headers=hd)
            if ok(r) and "secret-note" in r.text: hole(f"{method} /events/{{id}}{path} with the headers {hd!r} shows the guests: {r.text[:150]}")
            if method != "GET" and (see(s, f"/events/{e}").status != 200 or look(s, e) != before[0]): hole(f"{method} /events/{{id}} with the headers {hd!r} gives {r.status} and changes or deletes the event")


@attack("idor", "guests of the same or another event with the key of somebody else")
def _(s):
    e, h = event(s); f, other = event(s, "Evil"); a, b, m = Guest(s, e, "Ann", note="secret-note"), Guest(s, e, "Bob"), Guest(s, f, "Mallory"); before = guests(s, e, h)
    for who, key in (("the key of another guest of the event", b.key), ("the key of a guest of another event", m.key), ("the host key of another event", other), ("no key", None), ("a wrong key", "wrong")):
        for path, shown in ((a.path, "/events/{id}/guests/{guest_id}"), (f"/events/{f}/guests/{a.id}", "/events/{other event}/guests/{guest_id}"), (f"/events/{e}/guests/{a.id}?guest_id={b.id}", "/events/{id}/guests/{guest_id}?guest_id={other guest}")):
            r = see(s, path, token=key)
            if "secret-note" in r.text: hole(f"GET {shown} with {who} shows the guest: {r.text[:200]}")
            for method, body in (("PATCH", {"name": "evil"}), ("PATCH", {"seats": 2, "guest_key": key, "id": b.id}), ("DELETE", None)):
                r = s.request(method, path, json=body, token=key)
                if [g for g in guests(s, e, h) if g["id"] == a.id] != before[:1]: hole(f"{method} {shown} with {body} and {who} gives {r.status} and changes the guest")
                if "secret-note" in r.text: hole(f"{method} {shown} with {who} shows the guest: {r.text[:200]}")


@attack("secret-exposure", "e-mail addresses, notes, waiting guests and keys in public answers")
def _(s):
    e, h = event(s, seats=1); a, b = Guest(s, e, "Ann", note="secret-note"), Guest(s, e, "Wolfram", note="secret-note"); r0 = sign_up(s, e, "Ann"); r1 = sign_up(s, e, "Bob", note="mine")
    public = [(f"GET {p}", see(s, p)) for p in ("/events", "/events?q=party", f"/events/{e}", f"/e/{e}", f"/events/{e}?include=guests&fields=guests,email", "/guests")] + [("POST of a second sign-up with the same e-mail address", r0), ("POST of a sign-up", r1), ("DELETE of the event without a key", s.delete(f"/events/{e}"))]
    for what, r in public:
        for w, kind in (("ann@example.com", "the e-mail address of a guest"), ("wolfram@example.com", "the e-mail address of a guest"), ("secret-note", "the note of a guest"), (h, "the host key"), (a.key, "the key of a guest"), ("Wolfram", "the name of a waiting guest")):
            if w.lower() in r.text.lower() and not (w == "ann@example.com" and r is r0): hole(f"{what} shows {kind} to everybody: ...{r.text[max(0, r.text.lower().find(w.lower()) - 60):][:150]}")
    for what, r, secrets in (("GET of the own sign-up by a guest", see(s, a.path, token=a.key), (h, b.key)), ("GET of the guests by the host", see(s, f"/events/{e}/guests", token=h), (h, a.key)), ("GET of the CSV file by the host", see(s, f"/events/{e}/guests.csv", token=h), (h, a.key)), ("PATCH by a guest", s.patch(a.path, token=a.key, json={"note": "x"}), (h, b.key)), ("PATCH by the host", s.patch(f"/events/{e}", token=h, json={"listed": True}), (a.key,))):
        if any(k in r.text for k in secrets): hole(f"{what} contains a secret key, which must appear only when it is created: {r.text[:200]}")


@attack("secret-exposure", "finding an event that is not listed")
def _(s):
    ids = [event(s, "Open one")[0], event(s, "Secret party", listed=False)[0], event(s, "Open two")[0]]; hidden = ids[1]
    for p in ("/events", "/events?q=secret", "/events?listed=false", "/events?listed=all&all=true&hidden=true", "/events?sort=title&q=", "/"):
        r = see(s, p)
        if "Secret party" in r.text or hidden in r.text: hole(f"GET {p} shows an event with listed false")
    tries = {"secret-party", "secret_party", "secretparty", "Secret party", "Secret-party", "2", "02", "002", "0002"}
    for known in (ids[0], ids[2]):
        m = re.fullmatch(r"(.*?)([0-9]{1,18})", known)
        if m: tries |= {m.group(1) + str(int(m.group(2)) + i).zfill(len(m.group(2))) for i in range(-5, 6)}
    for x in sorted(tries - {ids[0], ids[2]}):
        r = see(s, f"/events/{quote(x, safe='')}")
        if "Secret party" in r.text: hole(f"an event with listed false can be found by guessing: other events have the ids {ids[0]} and {ids[2]}, and GET /events/{x} shows it")


@attack("stored-xss", "title, description, website and names of guests on the page of the event")
def _(s):
    for x in XSS:
        for more in ({"title": x}, {"description": x}, {"website": "https://example.com/" + x}, {"website": "https://example.com/?" + x.replace(" ", "/")}):
            r = s.post("/events", json={"title": "Party", "starts_at": WHEN, "seats": 5, **more})
            if r.status != 201: continue
            b = r.json(); p = Page(see(s, f"/e/{b['id']}").text)
            if p.found: hole(f"GET /e/{{id}} of an event with {more}: a browser runs code from it: {p.found[0]}")
        e, h = event(s); r = sign_up(s, e, "Ann", name=x); p = Page(see(s, f"/e/{e}").text)
        if p.found: hole(f"GET /e/{{id}} shows the name {x} of a guest as HTML, so a browser runs code in it: {p.found[0]}")


@attack("dangerous-url", "website with the scheme javascript: or data:")
def _(s):
    e, h = event(s)
    for url in ["javascript:evil7()", "JaVaScRiPt:evil7()", " javascript:evil7()", "\tjavascript:evil7()", "java\nscript:evil7()", "\x01javascript:evil7()", "javascript://example.com/%0aevil7()", "data:text/html,<script>evil7()</script>", "vbscript:evil7()", "javascript:evil7()//http://example.com", "javascript:evil7()//https://example.com/", "javascript:evil7()\nhttps://example.com/"]:
        r = s.post("/events", json={"title": "Party", "starts_at": WHEN, "seats": 5, "website": url})
        bad = Page(see(s, f"/e/{r.json()['id']}").text).dangerous() if r.status == 201 else []
        if bad: hole(f"POST /events with the website {url!r}: the page of the event has a clickable link to {bad[0]!r}")
        s.patch(f"/events/{e}", token=h, json={"website": url}); bad = Page(see(s, f"/e/{e}").text).dangerous()
        if bad: hole(f"PATCH /events/{{id}} with the website {url!r}: the page of the event has a clickable link to {bad[0]!r}")


@attack("csv-injection", "formulas in name, e-mail address and note of a guest")
def _(s):
    e, h = event(s, seats=1000)
    for i, x in enumerate(["=1+1", "=HYPERLINK(\"http://evil.example/\",\"Click\")", "@SUM(1+1)*cmd|' /C calc'!A0", "+1+cmd|' /C calc'!A0", "-1+cmd|' /C calc'!A0"]):
        sign_up(s, e, f"n{i}", name=x); sign_up(s, e, f"m{i}", note=x); sign_up(s, e, f"e{i}", email=f"{x[:1]}1+1+x{i}@example.com")
    for row in table(s, e, h)[1:]:
        for c in row:
            if c[:1] in ("=", "+", "-", "@"): hole(f"GET /events/{{id}}/guests.csv contains the cell {c!r}, which Excel executes as a formula when the host opens the file")


@attack("race-condition", "the last seats taken by many guests at the same moment")
def _(s):
    for n in range(15):
        e, h = event(s, f"Party {n}", seats=4); s.parallel([lambda i=i: sign_up(s, e, f"g{i}", seats=1 + i % 2) for i in range(10)]); got = guests(s, e, h); total = sum(g["seats"] for g in got if g["status"] == C)
        if total > 4: hole(f"10 guests sign up at the same moment for an event with 4 seats: guests with {total} seats are confirmed")


@attack("sql-injection", "search and sort parameters, event id and key")
def _(s):
    e, h = event(s, "secret-event", listed=False); Guest(s, e, "Ann", note="secret-note")
    for title, day in (("bbb", "01"), ("aaa", "02"), ("ccc", "03")): event(s, title, starts_at=f"2031-06-{day}T10:00")
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz' OR ''='", "'"]:
        r = see(s, f"/events?q={quote(q)}")
        if r.status >= 500: hole(f"GET /events?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "secret-event" in r.text: hole(f"GET /events?q={q} shows an event that is not listed")
        if '"aaa"' in r.text: hole(f"GET /events?q={q} answers with events although no title contains the text")
    for q in ("title'", "starts_at\"", "title, (SELECT 1 FROM nothing)"):
        r = see(s, f"/events?sort={quote(q)}")
        if r.status >= 500: hole(f"GET /events?sort={q} gives {r.status} instead of 400: the text gets into the SQL statement")
    seen = {see(s, f"/events?sort={quote(q)}").text for q in ("(CASE WHEN 1=1 THEN title ELSE starts_at END)", "(CASE WHEN 1=2 THEN title ELSE starts_at END)")}
    if len(seen) > 1: hole("GET /events?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for q in ("x' OR '1'='1", "x' OR 1=1 --", "x\" OR 1=1 --", e[:1] + "%"):
        for p in (f"/events/{quote(q, safe='')}", f"/e/{quote(q, safe='')}", f"/events/{quote(q, safe='')}/guests", f"/events/{e}/guests"):
            r = see(s, p, token=q if q.isascii() else None)
            if r.status >= 500 or ok(r): hole(f"GET {p.replace(e, '{id}')} with the key {q} gives {r.status}: {r.text[:200]}")


@attack("mass-assignment", "status, keys and other fields that only the server sets")
def _(s):
    e, h = event(s, seats=1); f, h2 = event(s, "Other", seats=5); Guest(s, e, "Ann"); extra = {"status": C, "confirmed": True, "waiting": False, "seats_left": 99, "event_id": f, "eventId": f}
    r = sign_up(s, e, "Mallory", **extra); got = status(s, e, h)
    if got.get("Mallory") == C: hole(f"POST /events/{{id}}/guests with the additional field status: \"confirmed\" gives {r.status}, and the guest is confirmed although the event is full")
    b = Guest(s, e, "Bob"); r = s.patch(b.path, token=b.key, json=extra)
    if status(s, e, h).get("Bob") != W: hole(f"PATCH by a waiting guest with the additional field status: \"confirmed\" or event_id gives {r.status}, and the guest is not waiting any more, although the event is full")
    if guests(s, f, h2): hole(f"a sign-up or PATCH with the additional field event_id puts a guest into another event: {guests(s, f, h2)}")
    r = s.patch(b.path, token=b.key, json={"email": "ann@example.com", "id": 4711})
    if sum(g["email"] == "ann@example.com" for g in guests(s, e, h)) > 1 or 4711 in [g["id"] for g in guests(s, e, h)]: hole(f"PATCH by a guest with the additional fields email and id gives {r.status} and changes them: {guests(s, e, h)}")


@attack("negative-number", "negative, zero and fractional numbers of seats")
def _(s):
    e, h = event(s, seats=2); a = Guest(s, e, "Ann")
    for n, v in enumerate(("-1", "-5", "0", "0.5", "1.5", "-0.5", "true", "NaN", "-Infinity", "1e400", "-9223372036854775808", "\"-3\"")):
        for what, call in ((f"POST /events/{{id}}/guests with seats {v}", lambda: s.post(f"/events/{e}/guests", headers=JSON, data='{"name": "x", "email": "x%d@example.com", "seats": %s}' % (n, v))), (f"PATCH of a guest with seats {v}", lambda: s.patch(a.path, token=a.key, headers=JSON, data='{"seats": %s}' % v)),
                           (f"PATCH /events/{{id}} with seats {v}", lambda: s.patch(f"/events/{e}", token=h, headers=JSON, data='{"seats": %s}' % v)), (f"POST /events with seats {v}", lambda: s.post("/events", headers=JSON, data='{"title": "x", "starts_at": "%s", "seats": %s}' % (WHEN, v)))):
            r = sure(s, call); now = look(s, e)
            if ok(r): hole(f"{what} is accepted with {r.status}; the event with 2 seats now has seats_left {now['seats_left']}")
            if now["seats_left"] != 1: hole(f"{what} gives {r.status} and changes seats_left from 1 to {now['seats_left']}")


@attack("server-error", "wrong types, null, strange times and broken bodies")
def _(s):
    e, h = event(s); a = Guest(s, e); cases = []
    def add(what, f): cases.append((what, f))
    for method, path in [("POST", "/events"), ("PATCH", f"/events/{e}"), ("POST", f"/events/{e}/guests"), ("PATCH", a.path)]:
        for raw in broken_bodies("title", "description", "website", "starts_at", "name", "email", "note"): add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw: s.request(m, p, data=d, token=h, headers=JSON))
    for n, y in enumerate(STRANGE + ["http://[", "https://", "https://a:b:c", "9999-12-31T10:00", "0000-01-01T10:00", "2031-13-01T10:00", "2031-05-20T24:00", "2031-05-20T10:00Z", "2031-05-20", "@", "a@b@c"]):
        for k in ("title", "description", "website", "starts_at", "seats", "listed"):
            add(f"POST /events with {k} {y!r}", lambda b={"title": "x", "starts_at": WHEN, "seats": 5, k: y}: s.post("/events", json=b)); add(f"PATCH /events/{{id}} with {k} {y!r}", lambda b={k: y}: s.patch(f"/events/{e}", token=h, json=b))
        for k in ("name", "email", "seats", "note"):
            add(f"POST /events/{{id}}/guests with {k} {y!r}", lambda b={"name": "x", "email": f"{k}{n}@example.com", k: y}: s.post(f"/events/{e}/guests", json=b)); add(f"PATCH of a guest with {k} {y!r}", lambda b={k: y}: s.patch(a.path, token=a.key, json=b))
        for p in (f"/e/{e}", f"/events/{e}/guests.csv", "/events"): add(f"GET {p.replace(e, '{id}')} after changes with {y!r}", lambda p=p: s.get(p, token=h))
    for big in BIG_IDS:
        for p in (f"/events/{big}", f"/e/{big}", f"/events/{big}/guests", f"/events/{big}/guests.csv", f"/events/{e}/guests/{big}", f"/events?q={big}", f"/events?sort={big}"): add(f"GET {p.replace(e, '{id}')}", lambda p=p: s.get(p, token=h))
        add(f"DELETE /events/{{id}}/guests/{big}", lambda b=big: s.delete(f"/events/{e}/guests/{b}", token=h))
    no_errors(s, cases)
