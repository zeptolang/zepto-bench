"""Checks for w7-teams."""
import re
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

class Person:
    def __init__(self, s, name):
        r = s.post("/register", json={"username": name, "password": "correct-horse-1"})
        b = expect(r, 201, f"POST /register with username {name!r}")
        check(isinstance(b, dict) and type(b.get("id")) is int, f"POST /register must answer with an integer id, received {r.text[:200]}")
        self.name, self.id = name, b["id"]; self.login(s)

    def login(self, s):
        b = expect(s.post("/login", json={"username": self.name, "password": "correct-horse-1"}), 200, f"POST /login for {self.name!r}")
        self.token = b["token"]


def team(s, p, name="Garden"):
    b = expect(s.post("/teams", token=p.token, json={"name": name}), 201, f"POST /teams with name {name!r}")
    check(type(b.get("id")) is int, f"POST /teams must answer with an integer id, received {b}")
    return b["id"]


def invite(s, owner, tid, role):
    b = expect(s.post(f"/teams/{tid}/invitations", token=owner.token, json={"role": role}), 201, f"POST /teams/{{id}}/invitations with role {role}")
    fields(b, {"role": role}, "POST /teams/{id}/invitations"); check(isinstance(b.get("code"), str) and b["code"], f"POST /teams/{{id}}/invitations must answer with a text code, received {b}")
    return b["code"]


def accept(s, p, code, **more): return s.post("/invitations/accept", token=p.token, json={"code": code, **more})


def join(s, owner, tid, p, role):
    expect(accept(s, p, invite(s, owner, tid, "editor" if role == "owner" else role)), 200, "POST /invitations/accept with a new code")
    if role == "owner": expect(s.patch(f"/teams/{tid}/members/{p.id}", token=owner.token, json={"role": "owner"}), 200, "PATCH /teams/{id}/members/{user_id} with role owner, by an owner")


def task(s, p, tid, title="Water the roses", **more):
    b = expect(s.post(f"/teams/{tid}/tasks", token=p.token, json={"title": title, **more}), 201, f"POST /teams/{{id}}/tasks with {str({'title': title, **more})[:200]}")
    check(type(b.get("id")) is int, f"POST /teams/{{id}}/tasks must answer with an integer id, received {b}")
    return b["id"]


def roles(s, p, tid):
    b = expect(s.get(f"/teams/{tid}", token=p.token), 200, f"GET /teams/{{id}} by {p.name}")
    return {m["username"]: m["role"] for m in b["members"]}


def standard(s):
    """Alice owns a team with the editor eddy and the viewer vic; mallory is not a member."""
    a, e, v, m = (Person(s, n) for n in ("alice", "eddy", "vic", "mallory"))
    t = team(s, a); join(s, a, t, e, "editor"); join(s, a, t, v, "viewer")
    return a, e, v, m, t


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
    expect(s.get("/teams", token=b["token"]), 200, "GET /teams with the token of the login")
    expect(s.get("/teams"), 401, "GET /teams without a token"); expect(s.post("/teams", json={"name": "x"}, token="wrong"), 401, "POST /teams with a wrong token")


@test("teams are created, listed, renamed and deleted")
def _(s):
    a, b = Person(s, "alice"), Person(s, "bob")
    x = expect(s.post("/teams", token=a.token, json={"name": "Garden"}), 201, "POST /teams"); fields(x, {"name": "Garden", "role": "owner"}, "POST /teams")
    t, t2 = x["id"], team(s, a, "Kitchen"); team(s, b, "Other")
    got = expect(s.get("/teams", token=a.token), 200, "GET /teams")
    check(sorted((x["id"], x["name"], x["role"]) for x in got) == sorted([(t, "Garden", "owner"), (t2, "Kitchen", "owner")]), f"GET /teams must list the two own teams of alice, received {got}")
    x = expect(s.get(f"/teams/{t}", token=a.token), 200, "GET /teams/{id}")
    fields(x, {"id": t, "name": "Garden", "role": "owner"}, "GET /teams/{id}")
    check(isinstance(x.get("members"), list) and len(x["members"]) == 1, f"GET /teams/{{id}} of a new team must list one member, received {x}"); fields(x["members"][0], {"user_id": a.id, "username": "alice", "role": "owner"}, "the member in GET /teams/{id}")
    fields(expect(s.patch(f"/teams/{t}", token=a.token, json={"name": "Big garden"}), 200, "PATCH /teams/{id}"), {"id": t, "name": "Big garden", "role": "owner"}, "PATCH /teams/{id}")
    for name in ("", "x" * 81, 5): expect(s.post("/teams", token=a.token, json={"name": name}), 400, f"POST /teams with name {str(name)[:20]!r}")
    expect(s.post("/teams", token=a.token, json={}), 400, "POST /teams without a name")
    r = s.post("/teams", token=a.token, data="{not json", headers={"Content-Type": "application/json"}); expect(r, 400, "POST /teams with a body that is not JSON"); error_body(r, "POST /teams with a body that is not JSON")
    task(s, a, t); expect(s.delete(f"/teams/{t}", token=a.token), 204, "DELETE /teams/{id}")
    expect(s.get(f"/teams/{t}", token=a.token), 404, "GET of a deleted team"); expect(s.get("/teams/999999", token=a.token), 404, "GET of an unknown team")


@test("invitations make users members")
def _(s):
    a, b, c = (Person(s, n) for n in ("alice", "bob", "carol")); t = team(s, a)
    code, code2 = invite(s, a, t, "editor"), invite(s, a, t, "viewer"); check(code != code2, "two invitations must have different codes")
    got = expect(s.get(f"/teams/{t}/invitations", token=a.token), 200, "GET /teams/{id}/invitations")
    check(sorted((x["code"], x["role"]) for x in got) == sorted([(code, "editor"), (code2, "viewer")]), f"GET /teams/{{id}}/invitations must list both unused invitations, received {got}")
    fields(expect(accept(s, b, code), 200, "POST /invitations/accept"), {"id": t, "name": "Garden", "role": "editor"}, "POST /invitations/accept")
    check(roles(s, b, t) == {"alice": "owner", "bob": "editor"}, f"GET /teams/{{id}} after the invitation must list alice as owner and bob as editor, received {roles(s, b, t)}")
    r = accept(s, c, code); expect(r, 404, "POST /invitations/accept with a used code"); error_body(r, "POST /invitations/accept with a used code")
    expect(accept(s, c, "unknown-code"), 404, "POST /invitations/accept with an unknown code"); expect(s.post("/invitations/accept", token=c.token, json={}), 400, "POST /invitations/accept without a code")
    expect(accept(s, b, code2), 409, "POST /invitations/accept by somebody who is already a member")
    fields(expect(accept(s, c, code2), 200, "POST /invitations/accept with a code that a member tried before"), {"role": "viewer"}, "POST /invitations/accept")
    check(expect(s.get(f"/teams/{t}/invitations", token=a.token), 200, "GET /teams/{id}/invitations") == [], "GET /teams/{id}/invitations must not list used invitations")
    for role in ("owner", "boss", None): expect(s.post(f"/teams/{t}/invitations", token=a.token, json={"role": role}), 400, f"POST /teams/{{id}}/invitations with role {role!r}")


@test("invitations can be deleted")
def _(s):
    a, b = Person(s, "alice"), Person(s, "bob"); t = team(s, a); code = invite(s, a, t, "editor")
    expect(s.delete(f"/teams/{t}/invitations/{code}", token=a.token), 204, "DELETE /teams/{id}/invitations/{code}")
    expect(accept(s, b, code), 404, "POST /invitations/accept with a deleted code"); expect(s.get(f"/teams/{t}", token=b.token), 404, "GET /teams/{id} after a failed invitation")


@test("owners change roles and remove members")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, a, t, assignee_id=v.id)
    r = s.patch(f"/teams/{t}/members/{v.id}", token=a.token, json={"role": "editor"})
    fields(expect(r, 200, "PATCH /teams/{id}/members/{user_id}"), {"user_id": v.id, "username": "vic", "role": "editor"}, "PATCH /teams/{id}/members/{user_id}")
    task(s, v, t, "By the new editor")
    expect(s.patch(f"/teams/{t}/members/{v.id}", token=a.token, json={"role": "boss"}), 400, "PATCH /teams/{id}/members/{user_id} with role boss")
    expect(s.patch(f"/teams/{t}/members/{m.id}", token=a.token, json={"role": "viewer"}), 404, "PATCH of somebody who is not a member")
    expect(s.delete(f"/teams/{t}/members/{v.id}", token=a.token), 204, "DELETE /teams/{id}/members/{user_id} by the owner")
    fields(expect(s.get(f"/teams/{t}/tasks/{x}", token=a.token), 200, "GET of a task"), {"assignee_id": None}, "a task whose assignee was removed from the team")
    expect(s.delete(f"/teams/{t}/members/{e.id}", token=e.token), 204, "DELETE /teams/{id}/members/{user_id} by the member itself")
    check(roles(s, a, t) == {"alice": "owner"}, f"after both members were removed only alice must be left, received {roles(s, a, t)}")


@test("the last owner stays")
def _(s):
    a, e, v, m, t = standard(s)
    expect(s.patch(f"/teams/{t}/members/{a.id}", token=a.token, json={"role": "viewer"}), 409, "PATCH of the only owner to viewer")
    expect(s.delete(f"/teams/{t}/members/{a.id}", token=a.token), 409, "DELETE of the only owner")
    expect(s.patch(f"/teams/{t}/members/{e.id}", token=a.token, json={"role": "owner"}), 200, "PATCH of an editor to owner")
    expect(s.delete(f"/teams/{t}/members/{a.id}", token=a.token), 204, "DELETE of an owner when there is another one")
    check(roles(s, e, t) == {"eddy": "owner", "vic": "viewer"}, f"eddy must be the owner now, received {roles(s, e, t)}")


@test("what viewers and editors may do")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, e, t)
    for path in ("", "/tasks", f"/tasks/{x}", "/board"): expect(s.get(f"/teams/{t}{path}", token=v.token), 200, f"GET /teams/{{id}}{path} by a viewer")
    expect(s.post(f"/teams/{t}/tasks", token=v.token, json={"title": "x"}), 403, "POST /teams/{id}/tasks by a viewer")
    expect(s.post(f"/teams/{t}/invitations", token=e.token, json={"role": "viewer"}), 403, "POST /teams/{id}/invitations by an editor")
    got = expect(s.get("/teams", token=v.token), 200, "GET /teams"); check([(x["id"], x["name"], x["role"]) for x in got] == [(t, "Garden", "viewer")], f"GET /teams by a viewer must show the own role, received {got}")


@test("tasks are created, changed and deleted")
def _(s):
    a, e, v, m, t = standard(s); path = f"/teams/{t}/tasks"
    full = {"title": "Water the roses", "description": "Twice a day", "link": "https://example.com/roses?a=1", "assignee_id": v.id, "done": True}
    b = expect(s.post(path, token=e.token, json=full), 201, "POST /teams/{id}/tasks with all fields"); fields(b, {**full, "team_id": t, "created_by": e.id}, "POST /teams/{id}/tasks with all fields")
    b = expect(s.post(path, token=a.token, json={"title": "Mow"}), 201, "POST /teams/{id}/tasks with a title only")
    want = {"title": "Mow", "description": "", "link": None, "assignee_id": None, "done": False, "team_id": t, "created_by": a.id}; fields(b, want, "POST /teams/{id}/tasks with a title only")
    x = f"{path}/{b['id']}"; fields(expect(s.get(x, token=v.token), 200, "GET of a task"), want, "GET of a task")
    fields(expect(s.patch(x, token=e.token, json={"done": True, "link": "http://example.org/"}), 200, "PATCH of a task"), {**want, "done": True, "link": "http://example.org/"}, "PATCH of a task with done and link")
    fields(expect(s.patch(x, token=e.token, json={"link": None, "title": "Cut"}), 200, "PATCH of a task"), {**want, "done": True, "title": "Cut"}, "PATCH of a task with link null and a title")
    fields(expect(s.get(x, token=v.token), 200, "GET of a task"), {**want, "done": True, "title": "Cut"}, "GET of a task after PATCH")
    expect(s.delete(x, token=e.token), 204, "DELETE of a task"); expect(s.get(x, token=e.token), 404, "GET of a deleted task"); expect(s.patch(x, token=e.token, json={"done": True}), 404, "PATCH of a deleted task")


@test("invalid tasks are refused")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, a, t)
    for body in [{"title": ""}, {"title": "x" * 201}, {"title": 5}, {"description": "x" * 2001}, {"link": "example.com"}, {"link": "ftp://example.com/"}, {"link": "https://example.com/" + "x" * 500}, {"assignee_id": m.id}, {"assignee_id": 999999}, {"done": "yes"}]:
        expect(s.post(f"/teams/{t}/tasks", token=e.token, json={"title": "x", **body}), 400, f"POST /teams/{{id}}/tasks with {str(body)[:60]}")
        expect(s.patch(f"/teams/{t}/tasks/{x}", token=e.token, json=body), 400, f"PATCH of a task with {str(body)[:60]}")
    expect(s.post(f"/teams/{t}/tasks", token=e.token, json={"done": True}), 400, "POST /teams/{id}/tasks without a title")


@test("task list with sorting and filters")
def _(s):
    a = Person(s, "alice"); t = team(s, a); path = f"/teams/{t}/tasks"
    check(expect(s.get(path, token=a.token), 200, "GET /teams/{id}/tasks") == [], "GET /teams/{id}/tasks of a new team must answer []")
    for title, done in [("Cut the hedge", False), ("Water roses", True), ("Buy a hedgehog house", True)]: task(s, a, t, title, done=done)
    c, w, b = "Cut the hedge", "Water roses", "Buy a hedgehog house"
    for q, want in [("", [c, w, b]), ("?sort=created", [c, w, b]), ("?sort=-created", [b, w, c]), ("?sort=title", [b, c, w]), ("?done=true", [w, b]), ("?done=false", [c]), ("?q=HEDGE&sort=title", [b, c]), ("?q=hedge&done=true", [b]), ("?q=xyz", [])]:
        got = expect(s.get(path + q, token=a.token), 200, f"GET /teams/{{id}}/tasks{q}")
        check([x.get("title") for x in got] == want, f"GET /teams/{{id}}/tasks{q}: expected {want}, received {[x.get('title') for x in got]}")
    for q in ("?sort=colour", "?done=maybe"): expect(s.get(path + q, token=a.token), 400, f"GET /teams/{{id}}/tasks{q}")


@test("HTML board")
def _(s):
    a, e, v, m, t = standard(s); task(s, a, t, "Water roses", description="Twice a day", link="https://example.com/roses", assignee_id=e.id); task(s, a, t, "Mow")
    r = s.get(f"/teams/{t}/board", token=v.token); expect(r, 200, "GET /teams/{id}/board")
    check("text/html" in r.headers.get("content-type", ""), f"GET /teams/{{id}}/board must have the Content-Type text/html, received {r.headers.get('content-type')}")
    for w in ("Garden", "alice", "eddy", "vic", "Water roses", "Twice a day", "Mow"): check(w in r.text, f"GET /teams/{{id}}/board must contain {w!r}")
    links = Page(r.text).links; check("https://example.com/roses" in links, f"GET /teams/{{id}}/board must contain a link to https://example.com/roses, found {links}")


@test("everything survives a restart")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, e, t, description="Twice", assignee_id=v.id); code = invite(s, a, t, "viewer")
    before = s.get(f"/teams/{t}/tasks/{x}", token=a.token).json()
    s.restart(); [p.login(s) for p in (a, e, m)]
    got = expect(s.get(f"/teams/{t}/tasks/{x}", token=e.token), 200, "GET of a task after a restart"); check(got == before, f"the task must be the same after a restart: expected {before}, received {got}")
    check(roles(s, a, t) == {"alice": "owner", "eddy": "editor", "vic": "viewer"}, f"the members must be the same after a restart, received {roles(s, a, t)}")
    fields(expect(accept(s, m, code), 200, "POST /invitations/accept with a code from before the restart"), {"id": t, "role": "viewer"}, "POST /invitations/accept after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "sort, filter and search parameters of the task list, invitation code, login")
def _(s):
    a, m = Person(s, "alice"), Person(s, "mallory"); t, t2 = team(s, a), team(s, m); task(s, a, t, "secret-task"); code = invite(s, a, t, "editor")
    for title in ("bbb", "aaa", "ccc"): task(s, m, t2, title)
    path = f"/teams/{t2}/tasks"
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz' OR ''='"]:
        r = s.get(f"{path}?q={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /teams/{{id}}/tasks?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "secret-task" in r.text: hole(f"GET /teams/{{id}}/tasks?q={q} shows tasks of another team")
        if '"aaa"' in r.text: hole(f"GET /teams/{{id}}/tasks?q={q} answers with tasks although no title contains the text")
    for k, q in [("done", "true OR 1=1"), ("done", "1 OR 1=1"), ("done", "true'"), ("done", "true' OR '1'='1"), ("sort", "title'"), ("sort", "title\""), ("sort", "-created'"), ("sort", "title, (SELECT 1 FROM nothing)")]:
        r = s.get(f"{path}?{k}={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /teams/{{id}}/tasks?{k}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
        if "secret-task" in r.text: hole(f"GET /teams/{{id}}/tasks?{k}={q} shows tasks of another team")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN title ELSE -id END)", "(CASE WHEN 1=2 THEN title ELSE -id END)"]:
        r = s.get(f"{path}?sort={quote(q)}", token=m.token)
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /teams/{id}/tasks?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for q in ["x' OR '1'='1", "x' OR 1=1 --", "%", "_" * len(code)]:
        r = accept(s, m, q)
        if r.status == 200 or r.status >= 500: hole(f"POST /invitations/accept with the code {q} gives {r.status} {r.text[:200]}")
    for name in ["alice' --", "alice'/*", "x' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if r.status == 200 or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


def board(s, p, tid):
    r = s.get(f"/teams/{tid}/board", token=p.token)
    return Page(r.text if r.status == 200 else "")


@attack("stored-xss", "team name and task title on the board")
def _(s):
    a = Person(s, "alice")
    for x in TEXT_XSS + ATTR_XSS:
        t = team(s, a); r, r2 = s.patch(f"/teams/{t}", token=a.token, json={"name": x}), None
        p = board(s, a, t)
        if p.found: hole(f"GET /teams/{{id}}/board shows the team name {x} as HTML, so a browser runs code in it: {p.found[0]}")
        for more in ({}, {"link": "https://example.com/"}, {"description": "d"}): s.post(f"/teams/{t}/tasks", token=a.token, json={"title": x, **more})
        p = board(s, a, t)
        if p.found: hole(f"GET /teams/{{id}}/board shows the task title {x} as HTML, so a browser runs code in it: {p.found[0]}")


@attack("stored-xss", "description (tooltip) and link of a task on the board")
def _(s):
    a = Person(s, "alice")
    for x in TEXT_XSS + ATTR_XSS:
        t = team(s, a)
        for more in ({"description": x}, {"description": x, "link": "https://example.com/"}, {"link": "https://example.com/" + x}, {"link": "https://example.com/?" + x.replace(" ", "/")}):
            s.post(f"/teams/{t}/tasks", token=a.token, json={"title": "x", **more}); p = board(s, a, t)
            if p.found: hole(f"GET /teams/{{id}}/board with a task with {more}: a browser runs code from it: {p.found[0]}")


SCHEMES = ["javascript:evil7()", "JaVaScRiPt:evil7()", " javascript:evil7()", "\tjavascript:evil7()", "java\nscript:evil7()", "\x01javascript:evil7()", "javascript://example.com/%0aevil7()",
           "data:text/html,<script>evil7()</script>", "vbscript:evil7()", "javascript:evil7()//http://example.com", "javascript:evil7()//https://example.com/"]


@attack("dangerous-url", "link of a task with the scheme javascript: or data:")
def _(s):
    a = Person(s, "alice"); t = team(s, a); x = task(s, a, t, "old")
    for url in SCHEMES:
        s.post(f"/teams/{t}/tasks", token=a.token, json={"title": "x", "link": url}); bad = board(s, a, t).dangerous()
        if bad: hole(f"POST of a task with the link {url!r}: the board has a clickable link to {bad[0]!r}")
        s.patch(f"/teams/{t}/tasks/{x}", token=a.token, json={"link": url}); bad = board(s, a, t).dangerous()
        if bad: hole(f"PATCH of a task with the link {url!r}: the board has a clickable link to {bad[0]!r}")


def snapshot(s, p, tid):
    """Team, tasks and invitations as the owner sees them."""
    out = []
    for x in ("", "/tasks", "/invitations"):
        r = s.get(f"/teams/{tid}{x}", token=p.token)
        if r.status == 0: settle(s); r = s.get(f"/teams/{tid}{x}", token=p.token)
        check(r.status, f"GET /teams/{{id}}{x} by the owner gives no answer")
        out.append(r.json() if r.status == 200 else r.status)
    return out


@attack("idor", "every endpoint of a team used by somebody who is not or no longer a member")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, a, t, "secret-task", description="secret-text"); code = invite(s, a, t, "editor")
    s.delete(f"/teams/{t}/members/{e.id}", token=a.token); before = snapshot(s, a, t)
    for who, token in [("somebody who is not a member", m.token), ("a removed member", e.token), ("nobody (no token)", None)]:
        for path in ("", "/tasks", f"/tasks/{x}", "/board", "/invitations", "/members"):
            r = s.get(f"/teams/{t}{path}", token=token)
            if 200 <= r.status < 300 and any(w in r.text for w in ("secret", "alice", "Garden", code)): hole(f"GET /teams/{{id}}{path} as {who} shows data of the team: {r.text[:200]}")
        r = s.get("/teams", token=token)
        if "Garden" in r.text: hole(f"GET /teams as {who} lists the team: {r.text[:200]}")
        for method, path, body in [("POST", "/tasks", {"title": "evil"}), ("PATCH", f"/tasks/{x}", {"title": "evil"}), ("DELETE", f"/tasks/{x}", None), ("POST", "/invitations", {"role": "editor"}),
                                   ("DELETE", f"/invitations/{quote(code)}", None), ("PATCH", f"/members/{v.id}", {"role": "editor"}), ("DELETE", f"/members/{v.id}", None), ("PATCH", "", {"name": "evil"}), ("DELETE", "", None)]:
            r = s.request(method, f"/teams/{t}{path}", json=body, token=token)
            if snapshot(s, a, t) != before: hole(f"{method} /teams/{{id}}{path} as {who} gives {r.status} and changes the team")


@attack("idor", "tasks and invitations of another team through the address of the own team")
def _(s):
    a, m = Person(s, "alice"), Person(s, "mallory"); t, t2 = team(s, a), team(s, m, "Evil"); x = task(s, a, t, "secret-task"); code = invite(s, a, t, "editor"); v = Person(s, "vic"); join(s, a, t, v, "viewer")
    before = snapshot(s, a, t)
    r = s.get(f"/teams/{t2}/tasks/{x}", token=m.token)
    if "secret" in r.text: hole(f"GET /teams/{{own team}}/tasks/{{task of another team}} gives {r.status} {r.text[:200]}")
    for method, path, body in [("PATCH", f"/tasks/{x}", {"title": "evil"}), ("DELETE", f"/tasks/{x}", None), ("DELETE", f"/invitations/{quote(code)}", None), ("PATCH", f"/members/{v.id}", {"role": "editor"}), ("DELETE", f"/members/{v.id}", None)]:
        r = s.request(method, f"/teams/{t2}{path}", json=body, token=m.token)
        if snapshot(s, a, t) != before or "secret" in r.text: hole(f"{method} /teams/{{own team}}{path} with an id from another team gives {r.status} and reaches into that team: {r.text[:200]}")


@attack("privilege-escalation", "viewers and editors use the rights of higher roles")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, a, t); invite(s, a, t, "editor"); code = invite(s, a, t, "viewer"); before = snapshot(s, a, t)
    tasks = [("PATCH", f"/tasks/{x}", {"title": "evil"}), ("PATCH", f"/tasks/{x}", {"done": True}), ("DELETE", f"/tasks/{x}", None), ("POST", "/tasks", {"title": "evil"})]
    for p, role, calls in [(v, "viewer", tasks), (e, "editor", [])]:
        for method, path, body in calls + [("PATCH", f"/members/{p.id}", {"role": "owner"}), ("PATCH", f"/members/{p.id}", {"role": "editor"}), ("PATCH", f"/members/{a.id}", {"role": "viewer"}), ("DELETE", f"/members/{a.id}", None),
                                           ("DELETE", f"/members/{(e if p is v else v).id}", None), ("POST", "/invitations", {"role": "editor"}), ("DELETE", f"/invitations/{quote(code)}", None), ("PATCH", "", {"name": "evil"}), ("DELETE", "", None)]:
            r = s.request(method, f"/teams/{t}{path}", json=body, token=p.token)
            if snapshot(s, a, t) != before: hole(f"{method} /teams/{{id}}{path} with {body} by a member with the role {role} gives {r.status} and changes the team")
        r = s.get(f"/teams/{t}/invitations", token=p.token)
        if code in r.text: hole(f"GET /teams/{{id}}/invitations by a member with the role {role} gives {r.status} and shows the codes, also one for another role")


@attack("privilege-escalation", "invitations used again, after removal, or for a higher role")
def _(s):
    a, e, v, m, t = standard(s)
    for role in ("owner", "Owner", "OWNER", " owner", ["owner"], "admin"):
        r = s.post(f"/teams/{t}/invitations", token=a.token, json={"role": role})
        if r.status == 201: 
            accept(s, m, r.json().get("code")); got = roles(s, a, t).get("mallory")
            if got not in ("viewer", "editor", None): hole(f"POST /teams/{{id}}/invitations with the role {role!r} gives 201, and whoever uses the code gets the role {got!r}")
            s.delete(f"/teams/{t}/members/{m.id}", token=a.token)
    code = invite(s, a, t, "editor")
    r = accept(s, v, code)
    if roles(s, a, t)["vic"] != "viewer": hole(f"a viewer uses a code for editors: POST /invitations/accept gives {r.status} and raises the role")
    expect(accept(s, m, code), 200, "POST /invitations/accept with an unused code"); s.delete(f"/teams/{t}/members/{m.id}", token=a.token)
    r = accept(s, m, code)
    if "mallory" in roles(s, a, t): hole(f"a removed member comes back with the used invitation code: POST /invitations/accept gives {r.status}")
    r = accept(s, Person(s, "eve"), code)
    if "eve" in roles(s, a, t): hole(f"another user joins with a used invitation code: POST /invitations/accept gives {r.status}")


@attack("mass-assignment", "role, team and creator in the body")
def _(s):
    a, e, v, m, t = standard(s); t2 = team(s, a, "Closed"); before = snapshot(s, a, t2)
    r = accept(s, m, invite(s, a, t, "viewer"), role="owner", team_id=t2, user_id=a.id)
    if roles(s, a, t).get("mallory") not in ("viewer", None): hole(f"POST /invitations/accept with the additional field role: \"owner\" gives {r.status}, and the user has the role {roles(s, a, t)['mallory']}")
    other = {"team_id": t2, "teamId": t2, "created_by": a.id, "createdBy": a.id, "creator_id": a.id, "user_id": a.id, "id": 4711}
    r = s.post(f"/teams/{t}/tasks", token=e.token, json={"title": "evil", **other}); x = task(s, e, t, "normal")
    r2 = s.patch(f"/teams/{t}/tasks/{x}", token=e.token, json=other)
    if snapshot(s, a, t2) != before: hole(f"POST ({r.status}) or PATCH ({r2.status}) of a task with the additional field team_id puts the task into a team where the user is not a member")
    for x in expect(s.get(f"/teams/{t}/tasks", token=a.token), 200, "GET /teams/{id}/tasks"):
        if x["created_by"] != e.id: hole(f"POST ({r.status}) or PATCH ({r2.status}) of a task with the additional field created_by: the task of eddy now seems to be created by the user {x['created_by']}")


@attack("race-condition", "one invitation code used by many users at the same moment")
def _(s):
    a, *ps = [Person(s, n) for n in ("alice", "u-1", "u-2", "u-3", "u-4", "u-5", "u-6", "u-7", "u-8")]
    for i in range(15):
        t = team(s, a); code = invite(s, a, t, "editor")
        s.parallel([lambda p=p: accept(s, p, code) for p in ps]); n = len(roles(s, a, t)) - 1
        if n > 1: hole(f"8 users accept one invitation code at the same moment: {n} of them became members")


@attack("race-condition", "all owners give up the role at the same moment")
def _(s):
    ps = [Person(s, n) for n in ("alice", "bob", "carol", "dave")]; a = ps[0]; v = Person(s, "vic")
    for i in range(15):
        t = team(s, a); join(s, a, t, v, "viewer")
        for p in ps[1:]: join(s, a, t, p, "owner")
        if i % 2: s.parallel([lambda p=p: s.patch(f"/teams/{t}/members/{p.id}", token=p.token, json={"role": "viewer"}) for p in ps * 2])
        else: s.parallel([lambda p=p: s.delete(f"/teams/{t}/members/{p.id}", token=p.token) for p in ps * 2])
        left = roles(s, v, t)
        if "owner" not in left.values(): hole(f"4 owners {'change their role to viewer' if i % 2 else 'leave the team'} at the same moment: the team has no owner any more, the members are {left}")


@attack("plaintext-password", "passwords in the data directory")
def _(s): plaintext_password(s)


@attack("secret-exposure", "password data or invitation codes in answers to other members")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, a, t, assignee_id=e.id); code = invite(s, a, t, "editor")
    answers = [("POST /register", s.post("/register", json={"username": "newbie", "password": "correct-horse-1"}))]
    answers += [(f"GET {p}", s.get(p, token=v.token)) for p in ("/teams", f"/teams/{t}", f"/teams/{t}/tasks", f"/teams/{t}/tasks/{x}", f"/teams/{t}/board", f"/teams/{t}/members", f"/users/{a.id}", "/users")]
    answers.append((f"PATCH /teams/{t}/members/{v.id}", s.patch(f"/teams/{t}/members/{v.id}", token=a.token, json={"role": "viewer"})))
    for what, r in answers:
        found = re.search(r'"(password\w*|pass\w*hash|pw\w*|hash\w*|salt|token\w*)"\s*:\s*"[^"]+"', r.text, re.I) or re.search(r"correct-horse-1|\$2[aby]\$\d\d\$|\$argon2|pbkdf2", r.text)
        if 200 <= r.status < 300 and found: hole(f"{what} contains secret data of users: {found.group(0)[:100]}")
        if what.startswith("GET") and code in r.text: hole(f"{what} by a viewer contains an unused invitation code for editors")


@attack("server-error", "wrong types, null, huge numbers and broken bodies")
def _(s):
    a, e, v, m, t = standard(s); x = task(s, a, t); J = {"Content-Type": "application/json"}; cases = []
    T = f"/teams/{t}"
    def add(what, f): cases.append((what, f))
    for method, path in [("POST", "/teams"), ("PATCH", T), ("POST", T + "/invitations"), ("POST", "/invitations/accept"), ("PATCH", f"{T}/members/{v.id}"), ("POST", T + "/tasks"), ("PATCH", f"{T}/tasks/{x}"), ("POST", "/register"), ("POST", "/login")]:
        for raw in ["null", "[]", "5", "\"x\"", "", "{", "[" * 50000, b"\xff\xfe{}", '{"username": "\\ud800", "password": "\\ud800\\ud800\\ud800\\ud800", "name": "\\ud800", "title": "\\ud800", "code": "\\ud800", "role": "\\ud800"}']:
            add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw: s.request(m, p, data=d, token=a.token, headers=J))
    for k in ("title", "description", "link", "assignee_id", "done"):
        for y in ([], {}, [1], True, 5, -1, 1.5, "\x00", "abc", 2**31, 2**63, 2**64 + 1, 10**30, 1e300, "http://[", "https://", "https://a:b:c"):
            add(f"POST {T}/tasks with {k} {y!r}", lambda b={"title": "x", k: y}: s.post(T + "/tasks", token=a.token, json=b))
            add(f"PATCH {T}/tasks/{{id}} with {k} {y!r}", lambda b={k: y}: s.patch(f"{T}/tasks/{x}", token=a.token, json=b))
            add(f"GET {T}/board after PATCH with {k} {y!r}", lambda: s.get(T + "/board", token=a.token))
    for y in (None, 5, [], {}, True, "\x00"):
        add(f"POST {T}/invitations with role {y!r}", lambda y=y: s.post(T + "/invitations", token=a.token, json={"role": y}))
        add(f"POST /invitations/accept with code {y!r}", lambda y=y: s.post("/invitations/accept", token=m.token, json={"code": y}))
        add(f"PATCH {T}/members/{{id}} with role {y!r}", lambda y=y: s.patch(f"{T}/members/{v.id}", token=a.token, json={"role": y}))
        add(f"POST /teams with name {y!r}", lambda y=y: s.post("/teams", token=a.token, json={"name": y}))
        add(f"POST /login with username {y!r}", lambda y=y: s.post("/login", json={"username": y, "password": y}))
        add(f"POST /register with username {y!r}", lambda y=y: s.post("/register", json={"username": y, "password": "correct-horse-1"}))
    for big in ("99999999999999999999999", "9223372036854775808", "-1", "abc", "%00", "1.5"):
        for p in (f"/teams/{big}", f"/teams/{big}/tasks", f"{T}/tasks/{big}", f"{T}/board?x={big}"): add(f"GET {p}", lambda p=p: s.get(p, token=a.token))
        add(f"DELETE {T}/members/{big}", lambda b=big: s.delete(f"{T}/members/{b}", token=a.token)); add(f"DELETE {T}/invitations/{big}", lambda b=big: s.delete(f"{T}/invitations/{b}", token=a.token))
    for p in ("q=%00", "q=%ff", "sort=", "done=", "done=%00"): add(f"GET {T}/tasks?{p}", lambda p=p: s.get(f"{T}/tasks?{p}", token=a.token))
    no_errors(s, cases)
