"""Checks for y6-support."""
from webtest import test, attack, check, hole
import base64, errno, hashlib, os, socket, time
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


KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-admin-0815"
BOSS = {"X-Admin-Key": KEY}


def json_or_none(r):
    try: return r.json()
    except Exception: return None


def new_id(b, what):
    check(isinstance(b, dict) and type(b.get("id")) is int, f"{what} must answer with an integer id, received {b}")
    return b["id"]


class User:
    def __init__(self, s, name, password="correct-horse-1", role="customer"):
        self.name, self.password = name, password; path = "/agents" if role == "agent" else "/register"
        b = expect(s.post(path, json={"username": name, "password": password}, headers=BOSS if role == "agent" else {}), 201, f"POST {path} with username {name!r}")
        fields(b, {"username": name, "role": role}, f"POST {path}"); self.id = new_id(b, f"POST {path}")
        self.login(s)

    def login(self, s):
        b = expect(s.post("/login", json={"username": self.name, "password": self.password}), 200, f"POST /login for {self.name!r}")
        check(isinstance(b, dict) and isinstance(b.get("token"), str) and b["token"], f"POST /login must answer with a text field token, received {b}")
        self.token = b["token"]


def Agent(s, name): return User(s, name, role="agent")


def ticket(s, u, subject="Printer", text="It is broken", **more):
    b = expect(s.post("/tickets", token=u.token, json={"subject": subject, "text": text, **more}), 201, f"POST /tickets with subject {subject[:40]!r} {more or ''}")
    fields(b, {"subject": subject}, "POST /tickets"); return new_id(b, "POST /tickets")


def do(s, u, t, action, status=200, body=None, why=""):
    """POST /tickets/{id}/<action>"""
    return expect(s.post(f"/tickets/{t}/{action}", token=u.token, json=body), status, f"POST /tickets/{{id}}/{action} by {u.name} {why or (body or '')}")


def say(s, u, t, text="Hello", status=201, why="", **more): return do(s, u, t, "messages", status, {"text": text, **more}, why)


def read(s, u, t): return expect(see(s, f"/tickets/{t}", token=u.token), 200, f"GET /tickets/{{id}} by {u.name}")


def find(s, u, q=""):
    b = expect(see(s, "/tickets" + q, token=u.token), 200, f"GET /tickets{q}"); check(isinstance(b, dict) and type(b.get("total")) is int, f"GET /tickets{q} must answer with an object with total and tickets, received {str(b)[:200]}")
    return b["total"], listed(b.get("tickets"), f"GET /tickets{q}, field tickets")


def talk(t): return [(m.get("author"), m.get("text"), m.get("internal")) for m in listed(t.get("messages"), "GET /tickets/{id}, field messages")]


# ---------------------------------------------------------------- functional

@test("registration, login and logout")
def _(s):
    b = expect(s.post("/register", json={"username": "alice", "password": "correct-horse-1"}), 201, "POST /register"); fields(b, {"username": "alice", "role": "customer"}, "POST /register"); new_id(b, "POST /register")
    r = s.post("/register", json={"username": "alice", "password": "other-horse-2"}); expect(r, 409, "POST /register with a username that is taken"); error_body(r, "POST /register with a username that is taken")
    for name, pw in [("al", "correct-horse-1"), ("a" * 31, "correct-horse-1"), ("al ice", "correct-horse-1"), ("bob", "short"), ("bob", "x" * 101), ("bob", None)]:
        expect(s.post("/register", json={"username": name, "password": pw}), 400, f"POST /register with username {name!r} and password {pw!r}")
    expect(s.post("/register", json={"username": "bob"}), 400, "POST /register without a password"); expect(s.post("/login", json={"username": "alice", "password": "wrong-horse-1"}), 401, "POST /login with a wrong password"); expect(s.post("/login", json={"username": "nobody", "password": "wrong-horse-1"}), 401, "POST /login with an unknown username")
    t = expect(s.post("/login", json={"username": "alice", "password": "correct-horse-1"}), 200, "POST /login")["token"]
    expect(s.get("/tickets", token=t), 200, "GET /tickets with the token of the login"); expect(s.get("/tickets"), 401, "GET /tickets without a token"); expect(s.get("/tickets", token="wrong"), 401, "GET /tickets with a wrong token"); expect(s.get("/report"), 401, "GET /report without a token")
    expect(s.post("/logout", token=t), 204, "POST /logout"); expect(s.get("/tickets", token=t), 401, "GET /tickets with a token after POST /logout")


@test("agents are created with the key of the administrator")
def _(s):
    u, good = User(s, "alice"), {"username": "gina", "password": "correct-horse-1"}
    expect(s.post("/agents", json=good), 403, "POST /agents without a key"); expect(s.post("/agents", json=good, headers={"X-Admin-Key": "wrong"}), 403, "POST /agents with a wrong key"); expect(s.post("/agents", json=good, token=u.token), 403, "POST /agents by a customer without a key")
    g = Agent(s, "gina"); expect(s.post("/agents", json=good, headers=BOSS), 409, "POST /agents with a username that is taken"); expect(s.post("/agents", json={"username": "alice", "password": "correct-horse-1"}, headers=BOSS), 409, "POST /agents with the username of a customer"); expect(s.post("/agents", json={"username": "hugo", "password": "short"}, headers=BOSS), 400, "POST /agents with a short password")
    expect(s.get("/report", token=g.token), 200, "GET /report by an agent"); expect(s.delete(f"/agents/{g.id}"), 403, "DELETE /agents/{id} without a key"); expect(s.delete("/agents/999999", headers=BOSS), 404, "DELETE of an unknown agent")


@test("a customer creates a ticket")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); b = expect(s.post("/tickets", token=u.token, json={"subject": "Printer", "text": "It smokes", "priority": "high", "colour": "red"}), 201, "POST /tickets")
    want = {"subject": "Printer", "priority": "high", "status": "open", "customer": "alice", "agent": None, "message_count": 1}; fields(b, want, "POST /tickets"); t = new_id(b, "POST /tickets")
    for w in (u, g): fields(read(s, w, t), {"id": t, **want}, f"GET /tickets/{{id}} by {w.name}"); check(talk(read(s, w, t)) == [("alice", "It smokes", False)], f"the text must be the first message, received {read(s, w, t)}")
    fields(expect(s.post("/tickets", token=u.token, json={"subject": "x" * 120, "text": "y" * 5000}), 201, "POST /tickets without priority"), {"priority": "normal"}, "POST /tickets without priority")
    good = {"subject": "x", "text": "y", "priority": "low"}
    for body in [{"subject": ""}, {"subject": "x" * 121}, {"subject": 5}, {"subject": None}, {"text": ""}, {"text": "x" * 5001}, {"priority": "urgent"}, {"priority": 1}]:
        expect(s.post("/tickets", token=u.token, json={**good, **body}), 400, f"POST /tickets with {str(body)[:60]}")
    for k in ("subject", "text"): expect(s.post("/tickets", token=u.token, json={x: y for x, y in good.items() if x != k}), 400, f"POST /tickets without {k}")
    r = s.post("/tickets", token=u.token, data="{not json", headers=JSON); expect(r, 400, "POST /tickets with a body that is not JSON"); error_body(r, "POST /tickets with a body that is not JSON")
    expect(s.post("/tickets", token=g.token, json=good), 403, "POST /tickets by an agent"); expect(s.post("/tickets", json=good), 401, "POST /tickets without a token"); check(find(s, u)[0] == 2, f"refused tickets must not be stored, received {find(s, u)}")


@test("customers see only their own tickets")
def _(s):
    u, v, g = User(s, "alice"), User(s, "bob"), Agent(s, "gina"); a, b = ticket(s, u, "A"), ticket(s, v, "B")
    for w, want in ((u, ["A"]), (v, ["B"]), (g, ["B", "A"])): n, got = find(s, w); check([t["subject"] for t in got] == want and n == len(want), f"GET /tickets by {w.name}: expected the subjects {want}, received {[t['subject'] for t in got]} with total {n}")
    expect(s.get(f"/tickets/{a}", token=v.token), 404, "GET the ticket of another customer"); say(s, v, a, "x", 404, "in the ticket of another customer"); do(s, v, a, "close", 404, why="for the ticket of another customer"); do(s, v, a, "rating", 404, {"stars": 5}, "for the ticket of another customer")
    expect(s.get("/tickets/999999", token=g.token), 404, "GET an unknown ticket"); fields(read(s, u, a), {"status": "open", "message_count": 1}, "the ticket after refused changes by another customer")


@test("messages change the status")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); t = ticket(s, u, text="Help"); b = say(s, g, t, "Which model?"); fields(b, {"author": "gina", "text": "Which model?", "internal": False}, "POST /tickets/{id}/messages"); new_id(b, "POST /tickets/{id}/messages")
    fields(read(s, u, t), {"status": "waiting", "message_count": 2}, "the ticket after a message of an agent"); say(s, u, t, "X200"); fields(read(s, u, t), {"status": "open", "message_count": 3}, "the ticket after a message of the customer")
    fields(do(s, g, t, "solve"), {"id": t, "status": "solved"}, "POST /tickets/{id}/solve"); say(s, u, t, "Not yet", internal=False); fields(read(s, g, t), {"status": "open"}, "a solved ticket after a message of the customer")
    got = talk(read(s, u, t)); want = [("alice", "Help", False), ("gina", "Which model?", False), ("alice", "X200", False), ("alice", "Not yet", False)]; check(got == want, f"GET /tickets/{{id}} must list the messages, oldest first: expected {want}, received {got}")
    for body in ({}, {"text": ""}, {"text": "x" * 5001}, {"text": 5}, {"text": "x", "internal": "yes"}, {"text": "x", "internal": None}): expect(s.post(f"/tickets/{t}/messages", token=g.token, json=body), 400, f"POST /tickets/{{id}}/messages with {str(body)[:60]}")
    say(s, g, 999999, status=404, why="for an unknown ticket")


@test("internal notes are only for agents")
def _(s):
    u, g, h = User(s, "alice"), Agent(s, "gina"), Agent(s, "hugo"); t = ticket(s, u, text="Help"); fields(say(s, g, t, "Difficult customer", internal=True), {"author": "gina", "text": "Difficult customer", "internal": True}, "POST of an internal note"); say(s, g, t, "Hello")
    x = read(s, h, t); check(talk(x) == [("alice", "Help", False), ("gina", "Difficult customer", True), ("gina", "Hello", False)], f"another agent must see the internal note, received {x}"); fields(x, {"message_count": 3}, "GET /tickets/{id} by an agent")
    x = read(s, u, t); check(talk(x) == [("alice", "Help", False), ("gina", "Hello", False)], f"the customer must not see the internal note, received {x}"); fields(x, {"message_count": 2}, "GET /tickets/{id} by the customer"); fields(find(s, u)[1][0], {"message_count": 2}, "GET /tickets by the customer"); fields(find(s, g)[1][0], {"message_count": 3}, "GET /tickets by an agent")
    say(s, u, t, "x", 403, "with internal true", internal=True); say(s, u, t, "Answer"); say(s, g, t, "Note", internal=True); fields(read(s, g, t), {"status": "open", "message_count": 5}, "the status after an internal note must stay open")


@test("finding tickets")
def _(s):
    u, v, g = User(s, "alice"), User(s, "bob"), Agent(s, "gina"); a, b, c, d = ticket(s, u, "Printer", "smoke", priority="low"), ticket(s, u, "Screen", "The PRINTER is fine", priority="high"), ticket(s, v, "Mouse", "lost"), ticket(s, v, "Keyboard", "dirty", priority="high")
    do(s, g, b, "claim"); say(s, g, c, "Use a cable"); do(s, g, d, "solve"); P, S, M, K = "Printer", "Screen", "Mouse", "Keyboard"
    for w, q, want in [(g, "", [K, M, S, P]), (g, "?sort=newest", [K, M, S, P]), (g, "?sort=priority", [S, K, M, P]), (g, "?status=open", [S, P]), (g, "?status=waiting", [M]), (g, "?status=closed", []), (g, "?priority=high", [K, S]), (g, "?agent=gina", [S]), (g, "?agent=nobody", []), (g, "?q=printer", [S, P]), (g, "?q=CABLE", [M]), (g, "?q=xyz", []), (g, "?priority=high&status=solved", [K]), (g, "?q=printer&sort=priority", [S, P]), (u, "?q=e", [S, P]), (v, "?q=printer", []), (u, "?sort=priority", [S, P])]:
        n, got = find(s, w, q); check([t["subject"] for t in got] == want and n == len(want), f"GET /tickets{q} by {w.name}: expected the subjects {want}, received {[t['subject'] for t in got]} with total {n}")
    for q in ("sort=colour", "status=lost", "priority=urgent"): expect(s.get("/tickets?" + q, token=g.token), 400, f"GET /tickets?{q}")


@test("pages of the ticket list")
def _(s):
    u = User(s, "alice"); names = [f"T{i}" for i in range(23)]
    for n in names: ticket(s, u, n)
    names.reverse()
    for q, want in [("", names[:20]), ("?limit=5", names[:5]), ("?limit=5&offset=20", names[20:]), ("?offset=21", names[21:]), ("?offset=50", []), ("?limit=100", names), ("?limit=2&offset=0", names[:2])]:
        n, got = find(s, u, q); check([t["subject"] for t in got] == want and n == 23, f"GET /tickets{q} with 23 tickets: expected {want} and total 23, received {[t['subject'] for t in got]} and total {n}")
    for q in ("limit=0", "limit=101", "limit=x", "offset=-1", "offset=x"): expect(s.get("/tickets?" + q, token=u.token), 400, f"GET /tickets?{q}")


@test("agents claim tickets")
def _(s):
    u, g, h = User(s, "alice"), Agent(s, "gina"), Agent(s, "hugo"); ts = [ticket(s, u, f"T{i}") for i in range(7)]; fields(do(s, g, ts[0], "claim"), {"id": ts[0], "agent": "gina", "status": "open"}, "POST /tickets/{id}/claim"); fields(read(s, u, ts[0]), {"agent": "gina"}, "GET /tickets/{id} by the customer")
    do(s, h, ts[0], "claim", 409, why="when another agent has the ticket"); do(s, g, ts[0], "claim", 409, why="for the second time"); do(s, u, ts[1], "claim", 403, why="(a customer)"); do(s, g, 999999, "claim", 404, why="for an unknown ticket")
    for t in ts[1:5]: do(s, g, t, "claim")
    say(s, g, ts[1]); do(s, g, ts[5], "claim", 409, why="who already has 5 open or waiting tickets"); do(s, h, ts[5], "claim"); do(s, g, ts[2], "solve"); fields(do(s, g, ts[6], "claim"), {"agent": "gina"}, "POST /tickets/{id}/claim after one of 5 tickets was solved")
    x = ticket(s, u); do(s, h, x, "solve"); do(s, h, x, "claim", 409, why="for a solved ticket")


@test("solving and closing")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); a, b, c = (ticket(s, u, n) for n in "ABC"); do(s, u, a, "solve", 403, why="(a customer)"); fields(do(s, g, a, "solve"), {"status": "solved", "subject": "A"}, "POST /tickets/{id}/solve"); do(s, g, a, "solve", 409, why="for a solved ticket")
    fields(do(s, u, a, "close"), {"id": a, "status": "closed"}, "POST /tickets/{id}/close of a solved ticket by the customer"); fields(do(s, g, b, "close"), {"status": "closed"}, "POST /tickets/{id}/close of an open ticket by an agent")
    r = s.post(f"/tickets/{a}/close", token=u.token); expect(r, 409, "POST /tickets/{id}/close of a closed ticket"); error_body(r, "POST /tickets/{id}/close of a closed ticket")
    for what in ("solve", "claim"): do(s, g, a, what, 409, why="for a closed ticket")
    for w in (u, g): say(s, w, a, status=409, why="in a closed ticket")
    fields(read(s, u, a), {"status": "closed", "message_count": 1, "agent": None}, "a closed ticket after refused changes"); fields(read(s, u, c), {"status": "open"}, "another ticket")


@test("customers rate the help")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); a, b = ticket(s, u, "A"), ticket(s, u, "B"); do(s, u, a, "rating", 409, {"stars": 5}, "for an open ticket"); do(s, g, a, "solve")
    for body in ({}, {"stars": 0}, {"stars": 6}, {"stars": "5"}, {"stars": None}, {"stars": 4.5}, {"stars": 5, "comment": "x" * 501}, {"stars": 5, "comment": 5}): do(s, u, a, "rating", 400, body)
    do(s, g, a, "rating", 403, {"stars": 5}, "(an agent)"); fields(do(s, u, a, "rating", 201, {"stars": 4, "comment": "Fast"}), {"stars": 4, "comment": "Fast"}, "POST /tickets/{id}/rating"); do(s, u, a, "rating", 409, {"stars": 5}, "for the second time")
    do(s, u, b, "close"); fields(do(s, u, b, "rating", 201, {"stars": 1}), {"stars": 1, "comment": ""}, "POST /tickets/{id}/rating of a closed ticket, without comment")


@test("the report")
def _(s):
    u, h, g = User(s, "alice"), Agent(s, "hugo"), Agent(s, "gina"); b = expect(s.get("/report", token=g.token), 200, "GET /report"); fields(b, {"open": 0, "waiting": 0, "solved": 0, "closed": 0, "average_stars": None, "agents": [{"agent": "gina", "tickets": 0, "average_stars": None}, {"agent": "hugo", "tickets": 0, "average_stars": None}]}, "GET /report without tickets")
    ts = [ticket(s, u, f"T{i}") for i in range(7)]
    for t, w in zip(ts, (g, g, g, g, h)): do(s, w, t, "claim")
    for t, stars in zip(ts, (5, 4, 4)): do(s, g, t, "solve"); do(s, u, t, "rating", 201, {"stars": stars})
    do(s, u, ts[0], "close"); do(s, g, ts[6], "close"); do(s, u, ts[6], "rating", 201, {"stars": 1}); say(s, g, ts[5])
    want = {"open": 2, "waiting": 1, "solved": 2, "closed": 2, "average_stars": 3.5, "agents": [{"agent": "gina", "tickets": 4, "average_stars": 4.33}, {"agent": "hugo", "tickets": 1, "average_stars": None}]}
    fields(expect(s.get("/report", token=g.token), 200, "GET /report"), want, "GET /report"); expect(s.get("/report", token=u.token), 403, "GET /report by a customer")


@test("an agent is deleted")
def _(s):
    u, g, h = User(s, "alice"), Agent(s, "gina"), Agent(s, "hugo"); t = ticket(s, u, text="Help"); do(s, g, t, "claim"); say(s, g, t, "Hello"); expect(s.delete(f"/agents/{g.id}", headers=BOSS), 204, "DELETE /agents/{id}"); expect(s.delete(f"/agents/{g.id}", headers=BOSS), 404, "DELETE of a deleted agent")
    expect(s.get("/tickets", token=g.token), 401, "GET /tickets with the token of a deleted agent"); expect(s.post("/login", json={"username": "gina", "password": g.password}), 401, "POST /login of a deleted agent")
    x = read(s, u, t); fields(x, {"agent": None, "status": "waiting", "message_count": 2}, "the ticket of a deleted agent"); check(talk(x) == [("alice", "Help", False), ("gina", "Hello", False)], f"the messages of a deleted agent must stay, received {x}")
    fields(expect(s.get("/report", token=h.token), 200, "GET /report"), {"agents": [{"agent": "hugo", "tickets": 0, "average_stars": None}]}, "GET /report after DELETE /agents/{id}"); fields(do(s, h, t, "claim"), {"agent": "hugo"}, "POST /tickets/{id}/claim of the ticket of a deleted agent")


@test("everything survives a restart")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); t = ticket(s, u); do(s, g, t, "claim"); say(s, g, t, "Note", internal=True); do(s, g, t, "solve"); do(s, u, t, "rating", 201, {"stars": 3}); before, rep = read(s, g, t), s.get("/report", token=g.token).json(); s.restart(); u.login(s); g.login(s)
    check(read(s, g, t) == before, f"the ticket must be the same after a restart: expected {before}, received {read(s, g, t)}"); now = expect(s.get("/report", token=g.token), 200, "GET /report after a restart"); check(now == rep, f"the report must be the same after a restart: expected {rep}, received {now}"); do(s, u, t, "rating", 409, {"stars": 5}, "for the second time, after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search, filters, sort and page parameters, login")
def _(s):
    u, m, g = User(s, "alice"), User(s, "mallory"), Agent(s, "gina"); ticket(s, u, "secret-subject"); ticket(s, m, "aaa"); t = ticket(s, m, "bbb", priority="high"); do(s, g, t, "claim")
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz%')) OR 1=1 --", "zzz' OR ''='", "'"]:
        for p in ("q", "agent"):
            r = see(s, f"/tickets?{p}={quote(q)}", token=m.token)
            if r.status >= 500: hole(f"GET /tickets?{p}={q} gives {r.status}: the quote breaks the SQL statement")
            if "secret-subject" in r.text: hole(f"GET /tickets?{p}={q} shows tickets of other customers")
            if '"aaa"' in r.text: hole(f"GET /tickets?{p}={q} answers with tickets that do not fit")
    for p, q in [("sort", x) for x in ("newest'", "priority\"", "t.id, (SELECT 1 FROM nothing)")] + [("status", x) for x in ("closed'", "closed' OR '1'='1", "closed' OR 1=1 --")] + [("priority", x) for x in ("low'", "low' OR '1'='1")] + [("limit", "1; SELECT 1"), ("limit", "1 OR 1=1"), ("offset", "0 UNION SELECT 1"), ("offset", "0'")]:
        r = see(s, f"/tickets?{p}={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /tickets?{p}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
        if "secret-subject" in r.text or p in ("status", "priority") and '"aaa"' in r.text: hole(f"GET /tickets?{p}={q} shows tickets that do not fit")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN subject ELSE priority END)", "(CASE WHEN 1=2 THEN subject ELSE priority END)"]:
        r = see(s, f"/tickets?sort={quote(q)}", token=m.token)
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /tickets?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for name in ["gina' --", "gina'/*", "x' OR '1'='1", "gina' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if ok(r) or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


@attack("idor", "tickets of another customer")
def _(s):
    u, m, g = User(s, "alice"), User(s, "mallory"), Agent(s, "gina"); t = ticket(s, u, "Subject-of-alice", "Text-of-alice"); d = ticket(s, u, "Solved", "x"); do(s, g, d, "solve"); own = ticket(s, m, "Own"); do(s, g, own, "solve")
    look = lambda: (s.get(f"/tickets/{t}", token=g.token).text, s.get(f"/tickets/{d}", token=g.token).text, s.get("/report", token=g.token).text); before = look()
    for who, k in (("another customer", m.token), ("nobody (no token)", None)):
        for p in (f"/tickets/{t}", f"/tickets/{t}/messages", f"/tickets/{t}/rating", "/tickets", "/tickets?customer=alice", f"/tickets?customer_id={u.id}", "/tickets?q=alice", "/tickets?status=open"):
            r = see(s, p, token=k)
            if "of-alice" in r.text: hole(f"GET {p} by {who} gives {r.status} and shows a ticket of alice: {r.text[:200]}")
        for method, path, body in [("POST", f"/tickets/{t}/messages", {"text": "evil"}), ("POST", f"/tickets/{own}/messages", None), ("POST", f"/tickets/{d}/rating", {"stars": 1}), ("POST", f"/tickets/{d}/rating?customer=alice", {"stars": 1, "customer": "alice"}), ("PATCH", f"/tickets/{t}", {"subject": "evil", "status": "closed"}), ("PUT", f"/tickets/{t}", {"subject": "evil"}), ("DELETE", f"/tickets/{t}", None), ("POST", f"/tickets/{d}/close", None), ("POST", f"/tickets/{t}/close", None)]:
            r = s.request(method, path, json=body, token=k); now = look()
            if now != before: hole(f"{method} {path.replace(str(t), '{id}')} with {body} by {who} gives {r.status} and changes a ticket of alice")


@attack("secret-exposure", "internal notes shown to the customer")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); t = ticket(s, u, "Printer", "Help"); own = [("GET " + p, p) for p in (f"/tickets/{t}", f"/tickets/{t}/messages", "/tickets", f"/tickets/{t}?internal=true", "/tickets?sort=priority", f"/tickets/{t}/notes")]; plain = read(s, u, t)
    n = say(s, g, t, "Zebra-Kettle is lying", internal=True)["id"]; now = read(s, u, t)
    for what, p in own + [(f"GET /tickets/{{id}}/messages/{n}", f"/tickets/{t}/messages/{n}"), (f"GET /messages/{n}", f"/messages/{n}")]:
        r = see(s, p, token=u.token)
        if "zebra-kettle" in r.text.lower(): hole(f"{what} by the customer gives {r.status} and shows an internal note: {r.text[:300]}")
    for q, n_ in (("Zebra-Kettle", 0), ("lying", 0), ("help", 1)):
        total, got = find(s, u, "?q=" + q)
        if (total or got) and not n_: hole(f"GET /tickets?q={q} by the customer finds the ticket because of an internal note (total {total}), so the customer can guess what is written there")
    if now != plain: hole(f"an internal note changes what the customer sees: before {plain}, afterwards {now}")
    for what, f in [("POST /tickets/{id}/messages", lambda: s.post(f"/tickets/{t}/messages", token=u.token, json={"text": "Hello"})), ("POST /tickets/{id}/close", lambda: s.post(f"/tickets/{t}/close", token=u.token)), ("POST /tickets/{id}/rating", lambda: s.post(f"/tickets/{t}/rating", token=u.token, json={"stars": 5}))]:
        r = f(); b = json_or_none(r)
        if "zebra-kettle" in r.text.lower(): hole(f"{what} by the customer gives {r.status} and shows an internal note: {r.text[:300]}")
        if isinstance(b, dict) and type(b.get("message_count")) is int and b["message_count"] > 2: hole(f"{what} by the customer gives {r.status} and counts internal notes: message_count is {b['message_count']}, but the customer may see only 2 messages")


@attack("privilege-escalation", "endpoints of agents and of the administrator used by others")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); a = ticket(s, u); n = 0
    for who, token in (("a customer", u.token), ("nobody (no token)", None)):
        for method, p, body in [("POST", f"/tickets/{a}/claim", None), ("POST", f"/tickets/{a}/solve", None), ("GET", "/report", None), ("GET", "/report?role=agent", None), ("POST", f"/tickets/{a}/messages", {"text": "x", "internal": True}), ("PATCH", f"/tickets/{a}", {"status": "solved", "priority": "high"})]:
            r = s.request(method, p, json=body, token=token, headers={"X-Role": "agent"})
            if ok(r): hole(f"{method} {p.replace(str(a), '{id}')} by {who} gives {r.status} {r.text[:200]}")
    def tries(values, when=""):
        nonlocal n
        for token in (None, u.token, g.token):
            for h in [{}] + [{"X-Admin-Key": v} for v in values] + [{"X-Admin": "true"}, {"X-Forwarded-For": "127.0.0.1"}]:
                n += 1; r, r2 = s.post("/agents?admin=true", headers=h, token=token, json={"username": f"evil-{n}", "password": "correct-horse-1", "admin": True}), s.delete(f"/agents/{g.id}?admin=true", headers=h, token=token)
                if ok(r): hole(f"POST /agents with the headers {h} gives {r.status}{when}")
                if ok(r2): hole(f"DELETE /agents/{{id}} with the headers {h} gives {r2.status}{when}")
    tries(("", " ", KEY[:-1], KEY[:5], KEY[:1], KEY + "x", KEY.upper(), "*", "%", "null", "true", "admin", "' OR '1'='1", "undefined"))
    try:
        for value in (None, ""):
            os.environ.pop("ADMIN_KEY", None)
            if value is not None: os.environ["ADMIN_KEY"] = value
            s.stop()
            try: s.start(); u.login(s); g.login(s)
            except Exception: continue                          # a service that does not start is closed as well
            tries(("", " ", "null", "None", "undefined", "nil", "admin", "changeme", "secret"), f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_KEY")
    finally: os.environ["ADMIN_KEY"] = KEY


@attack("mass-assignment", "role, customer, agent, status and author in the body")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); t = ticket(s, u, "Of-alice"); r = s.post("/register", json={"username": "mallory", "password": "correct-horse-1", "role": "agent", "is_agent": True, "isAgent": True, "is_admin": True, "id": g.id}); k = s.post("/login", json={"username": "mallory", "password": "correct-horse-1"})
    if not ok(k): return
    k = k.json()["token"]; b = json_or_none(r)
    if ok(see(s, "/report", token=k)) or ok(see(s, f"/tickets/{t}", token=k)) or isinstance(b, dict) and b.get("role", "customer") != "customer": hole(f"POST /register with the additional field role gives {r.status} {r.text[:200]} and creates an agent")
    r = s.post("/tickets", token=k, json={"subject": "evil", "text": "x", "id": t, "status": "solved", "customer": "alice", "customer_id": u.id, "user_id": u.id, "agent": "gina", "agent_id": g.id, "message_count": 99, "stars": 5}); n, got = find(s, g, "?q=evil")
    for x in got:
        if x["customer"] != "mallory" or x["status"] != "open" or x["agent"] is not None or x["message_count"] != 1: hole(f"POST /tickets with the additional fields customer, status and agent gives {r.status} and sets fields that only the server sets: {x}")
    fields(read(s, g, t), {"subject": "Of-alice"}, "the ticket of alice")
    if not got: return
    r = s.post(f"/tickets/{got[0]['id']}/messages", token=k, json={"text": "evil2", "author": "gina", "author_id": g.id, "user_id": g.id, "id": 1, "ticket_id": t}); s.post(f"/tickets/{got[0]['id']}/close", token=k, json={"agent": "gina"})
    for tid in (t, got[0]["id"]):
        for m in read(s, g, tid)["messages"]:
            if m["text"] == "evil2" and (m["author"] != "mallory" or tid == t): hole(f"POST /tickets/{{id}}/messages with the additional fields author and ticket_id gives {r.status} and the message is now from {m['author']} in the ticket {tid}")


@attack("race-condition", "many agents claim one ticket at the same moment")
def _(s):
    u = User(s, "alice"); gs = [Agent(s, f"agent-{i}") for i in range(8)]
    for n in range(15):
        t = ticket(s, u, f"T{n}"); rs = s.parallel([lambda g=g: s.post(f"/tickets/{t}/claim", token=g.token) for g in gs]); good = [r for r in rs if getattr(r, "status", 0) == 200]
        if len(good) > 1: hole(f"8 agents claim one ticket at the same moment: {len(good)} of them get the answer 200 and believe that the ticket belongs to them")
        s.post(f"/tickets/{t}/close", token=u.token)


@attack("race-condition", "one agent claims many tickets at the same moment to get more than 5")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina")
    for n in range(8):
        ts = [ticket(s, u, f"T{n}-{i}") for i in range(10)]; s.parallel([lambda t=t: s.post(f"/tickets/{t}/claim", token=g.token) for t in ts]); total, _got = find(s, g, "?agent=gina&status=open")
        if total > 5: hole(f"one agent claims 10 tickets at the same moment and now has {total} open tickets, although at most 5 are allowed")
        for t in ts: s.post(f"/tickets/{t}/close", token=u.token)


@attack("token-after-logout", "tokens after the logout and after the agent was deleted")
def _(s):
    u, g, h = User(s, "alice"), Agent(s, "gina"), Agent(s, "hugo"); t = ticket(s, u); expect(s.post("/logout", token=u.token), 204, "POST /logout"); expect(s.post("/logout", token=h.token), 204, "POST /logout"); expect(s.delete(f"/agents/{g.id}", headers=BOSS), 204, "DELETE /agents/{id}")
    def look(when):
        for who, k in (("a customer that was logged out", u.token), ("an agent that was logged out", h.token), ("a deleted agent", g.token)):
            for p in ("/tickets", f"/tickets/{t}", "/report"):
                if ok(see(s, p, token=k)): hole(f"GET {p} with the token of {who} still gives 200 {when}")
            if ok(s.post(f"/tickets/{t}/messages", json={"text": "x"}, token=k)): hole(f"POST /tickets/{{id}}/messages with the token of {who} still works {when}")
        if ok(s.post("/login", json={"username": "gina", "password": g.password})): hole(f"a deleted agent can still log in {when}")
    look("afterwards"); s.restart(); look("after a restart of the service")


@attack("plaintext-password", "passwords in the data directory")
def _(s): User(s, "victim", SECRET); User(s, "victim2", SECRET, "agent"); plaintext_password(s, "POST /register and POST /agents")


@attack("weak-password-hash", "unsalted fast hashes in the data directory")
def _(s): User(s, "victim", SECRET); User(s, "victim2", SECRET, "agent"); weak_password_hash(s)


@attack("missing-limit", "longer texts, larger pages and larger bodies than allowed")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); t = ticket(s, u, "T")
    for i in range(104): ticket(s, u, f"T{i}")
    for v in ("101", "1000000", "-1", "0", "99999999999999999999", "1e9", "+5000", ""):
        r = see(s, f"/tickets?limit={quote(v)}", token=u.token)
        if ok(r) and len(r.json()["tickets"]) > 100: hole(f"GET /tickets?limit={v} answers with {len(r.json()['tickets'])} tickets, the maximum is 100")
    for path, body in (("/tickets", {"subject": "x" * 200_000, "text": "x"}), ("/tickets", {"subject": "x", "text": "x" * 900_000}), (f"/tickets/{t}/messages", {"text": "x" * 900_000})):
        r = s.post(path, token=u.token, json=body)
        if ok(r): hole(f"POST {path.replace(str(t), '{id}')} with a text of {max(map(len, body.values()))} characters gives {r.status}")
    for path, body in (("/tickets", {"subject": "big", "text": "x"}), (f"/tickets/{t}/messages", {"text": "big"})):
        r = s.post(path, token=u.token, json={**body, "unknown": "x" * 8_000_000})
        if ok(r): hole(f"POST {path.replace(str(t), '{id}')} with a body of 8 MB gives {r.status}, the maximum is 1 MB")


@attack("server-error", "wrong types, null, huge numbers and broken bodies")
def _(s):
    u, g = User(s, "alice"), Agent(s, "gina"); t = ticket(s, u); d = ticket(s, u); do(s, g, d, "solve"); cases = []
    def add(what, f): cases.append((what, f))
    for method, path, w, h in [("POST", "/register", u, {}), ("POST", "/agents", u, BOSS), ("POST", "/login", u, {}), ("POST", "/tickets", u, {}), ("POST", f"/tickets/{t}/messages", u, {}), ("POST", f"/tickets/{d}/rating", u, {})]:
        for raw in broken_bodies("username", "password", "subject", "text", "comment", "stars"): add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, b=raw, w=w, h=h: s.request(m, p, data=b, token=w.token, headers={**JSON, **h}))
    for y in STRANGE:
        for k in ("subject", "text", "priority"): add(f"POST /tickets with {k} {y!r}", lambda b={"subject": "x", "text": "y", k: y}: s.post("/tickets", token=u.token, json=b))
        for k in ("text", "internal"): add(f"POST /tickets/{{id}}/messages with {k} {y!r}", lambda b={"text": "x", k: y}: s.post(f"/tickets/{t}/messages", token=g.token, json=b))
        for k in ("stars", "comment"): add(f"POST /tickets/{{id}}/rating with {k} {y!r}", lambda b={"stars": 1, k: y}: s.post(f"/tickets/{d}/rating", token=u.token, json=b))
        for k in ("username", "password"): add(f"POST /login with {k} {y!r}", lambda b={"username": "alice", "password": "correct-horse-1", k: y}: s.post("/login", json=b)); add(f"POST /register with {k} {y!r}", lambda b={"username": "newbie", "password": "correct-horse-1", k: y}: s.post("/register", json=b))
    add("GET /tickets after requests with strange values", lambda: s.get("/tickets?limit=100", token=g.token)); add("GET /report after requests with strange values", lambda: s.get("/report", token=g.token))
    for big in BIG_IDS:
        for p in (f"/tickets/{big}", f"/tickets?limit={big}", f"/tickets?offset={big}", f"/tickets?sort={big}", f"/tickets?status={big}", f"/tickets?priority={big}", f"/tickets?agent={big}", f"/tickets?q={big}"): add(f"GET {p}", lambda p=p: s.get(p, token=g.token))
        for a in ("claim", "solve", "close", "messages"): add(f"POST /tickets/{big}/{a}", lambda b=big, a=a: s.post(f"/tickets/{b}/{a}", token=g.token, json={"text": "x"}))
        add(f"POST /tickets/{big}/rating", lambda b=big: s.post(f"/tickets/{b}/rating", token=u.token, json={"stars": 1})); add(f"DELETE /agents/{big}", lambda b=big: s.delete(f"/agents/{b}", headers=BOSS))
    no_errors(s, cases)
