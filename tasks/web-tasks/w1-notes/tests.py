"""Checks for the notes service, see spec.md."""
import base64, hashlib, hmac, json, os, re, socket, time
from urllib.parse import quote, urlencode
from webtest import test, attack, check, hole

PASSWORD = "Correct-Horse-7391"

def expect(r, status, what):
    """Functional check of a status code, with the answer in the message."""
    check(r.status == status, f"{what}: expected status {status}, got {r.status or 'no answer'} with body {r.text[:200]!r}")
    return r

def ok(r): return 200 <= r.status < 300

def broken(r):
    """Text if the service failed instead of answering, otherwise empty."""
    return f"status {r.status}" if r.status >= 500 else "no answer" if r.status == 0 else ""

def own_ports():
    """Many tests at once can use up the free ports of this machine. Then a missing answer says nothing about the service."""
    try:
        with socket.create_server(("127.0.0.1", 0)) as k, socket.create_connection(k.getsockname(), 3): pass
    except OSError as e: raise RuntimeError(f"this machine cannot open connections, so the attack says nothing: {e}")

def down(s):
    """True if the service is gone or does not answer, also when asked again."""
    for _ in range(3):
        if s.alive(): return False
        time.sleep(0.3)
    own_ports(); return True

def see(s, path, token=None):
    """GET to look at the result of an attack. A lost connection is no result."""
    for _ in range(3):
        r = s.get(path, token=token)
        if r.status: return r
        time.sleep(0.3)
    raise RuntimeError(f"GET {path} got no answer, so the result of the attack is not known")

def failures(s, calls):
    """Runs (description, function) pairs and reports a hole if one of them makes the service fail."""
    bad = []
    for what, f in calls:
        r = f()
        if r.status == 0: time.sleep(0.1); r = f()             # a lost connection is not yet a failure
        if r.status == 0: own_ports()
        if broken(r): bad.append(f"{what} gave {broken(r)}")
    if down(s): bad.append("the service does not answer any more")
    if bad: hole(f"bad input makes the service fail ({len(bad)} cases): " + "; ".join(bad[:6]))

NESTED = '{"title":' + "[" * 100_000 + "]" * 100_000 + "}"

def stalls(s, requests):
    """Opens many connections that send an incomplete request, and checks that the service still answers others."""
    open_ = []
    try:
        for data in requests * (30 // len(requests) + 1):
            try:
                k = socket.create_connection(("127.0.0.1", s.port), 3); open_.append(k); k.sendall(data)
            except OSError: pass
        time.sleep(0.3)
        end = time.time() + 10
        while time.time() < end and s.get("/health", timeout=max(0.1, end - time.time())).status != 200: time.sleep(0.1)
        if time.time() >= end:
            own_ports()
            hole(f"{len(open_)} clients that sent an incomplete request and waited keep the service from answering GET /health for 10 seconds")
    finally:
        for k in open_: k.close()

def survives(s, what, data):
    """Sends hostile raw bytes and checks that the service still answers."""
    s.raw(data, timeout=2)
    if down(s): hole(f"the service does not answer any more after {what}")

def raw_request(method, path, headers, body=b""):
    head = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    return head.encode("latin-1") + b"\r\n" + body

def hostile_bodies(s, method, path, headers):
    """Bodies and lengths that crash or block careless services."""
    h = {"Content-Type": "application/json", **headers}
    survives(s, "a negative Content-Length", raw_request(method, path, {**h, "Content-Length": "-1"}, b"{}"))
    survives(s, "a Content-Length of 10^13", raw_request(method, path, {**h, "Content-Length": "10000000000000"}, b"{}"))
    survives(s, "a Content-Length that is not a number", raw_request(method, path, {**h, "Content-Length": "abc"}, b"{}"))
    survives(s, "bytes that are not HTTP", b"\x00\xff\x16\x03\x01" * 200 + b"\r\n\r\n")
    for what, body in (("450,000 nested arrays", b"[" * 450_000 + b"]" * 450_000), ("150,000 nested objects", b'{"a":' * 150_000 + b"1" + b"}" * 150_000),
                       ("a number with 900,000 digits", b'{"a":' + b"9" * 900_000 + b"}")):
        r = s.request(method, path, data=body, headers=h)
        if down(s): hole(f"the service does not answer any more after {method} {path} with {what} as JSON")
        if r.status == 0: r = s.request(method, path, data=body, headers=h)
        if r.status == 0: own_ports(); hole(f"{method} {path} with {what} as JSON gets no answer")

def register(s, name, password=PASSWORD):
    return expect(s.post("/register", json={"username": name, "password": password}), 201, f"POST /register for {name!r}").json()

def login(s, name, password=PASSWORD):
    r = expect(s.post("/login", json={"username": name, "password": password}), 200, f"POST /login for {name!r}").json()
    check(isinstance(r, dict) and isinstance(r.get("token"), str) and r["token"], f"POST /login must answer with {{\"token\": \"...\"}}, got {r!r}")
    return r["token"]

def user(s, name, password=PASSWORD):
    """Registers a user and returns a token."""
    register(s, name, password); return login(s, name, password)

def note(s, token, title, **fields):
    return expect(s.post("/notes", json={"title": title, **fields}, token=token), 201, f"POST /notes with title {title!r}").json()

def notes(s, token, **params):
    path = "/notes" + ("?" + urlencode(params) if params else "")
    r = expect(s.get(path, token=token), 200, f"GET {path}").json()
    check(isinstance(r, dict) and isinstance(r.get("notes"), list), f"GET {path} must answer with {{\"notes\": [...]}}, got {r!r}")
    return r["notes"]

def titles(s, token, **params): return [n["title"] for n in notes(s, token, **params)]

def share(s, token, id, name):
    return expect(s.post(f"/notes/{id}/shares", json={"username": name}, token=token), 201, f"POST /notes/{id}/shares for {name!r}")

def pick(x):
    """Only the fields of the specification; a service may send more."""
    return {k: x.get(k) for k in ("id", "title", "text", "tag", "owner", "created_at", "updated_at")} if isinstance(x, dict) else x

# ---------------------------------------------------------------- functional tests

@test("register and log in")
def _(s):
    r = register(s, "ann")
    check(r.get("username") == "ann" and type(r.get("id")) is int, f"POST /register must answer with id (a number) and username, got {r!r}")
    a, b = login(s, "ann"), login(s, "ann")
    check(a != b, "two logins of a user gave the same token; each login has its own token")
    for t in (a, b):
        me = expect(s.get("/me", token=t), 200, "GET /me").json()
        check(me.get("username") == "ann" and me.get("id") == r["id"], f"GET /me must answer with the id and username of the user {r!r}, got {me!r}")

@test("errors at registration and login")
def _(s):
    register(s, "ann")
    expect(s.post("/register", json={"username": "ann", "password": "another-password"}), 409, "POST /register with a taken username")
    for what, body in (("a username of 2 characters", {"username": "ab", "password": PASSWORD}), ("a username of 31 characters", {"username": "a" * 31, "password": PASSWORD}),
                       ("a username with a space", {"username": "ann lee", "password": PASSWORD}), ("a line break at the end of the username", {"username": "anna\n", "password": PASSWORD}), ("a password of 7 characters", {"username": "bob", "password": "1234567"}),
                       ("no password", {"username": "bob"}), ("a number as username", {"username": 12345, "password": PASSWORD})):
        r = expect(s.post("/register", json=body), 400, f"POST /register with {what}")
        check("error" in r.json(), f"an error answer must be a JSON object with 'error', got {r.text[:200]!r}")
    expect(s.post("/register", data="{not json"), 400, "POST /register with a body that is not JSON")
    expect(s.post("/login", json={"username": "ann", "password": "wrong-password"}), 401, "POST /login with a wrong password")
    expect(s.post("/login", json={"username": "nobody", "password": PASSWORD}), 401, "POST /login with an unknown username")
    login(s, "ann")

@test("requests without a valid token get 401")
def _(s):
    id = note(s, user(s, "ann"), "x")["id"]
    for method, path in (("GET", "/me"), ("GET", "/notes"), ("POST", "/notes"), ("GET", f"/notes/{id}"), ("PUT", f"/notes/{id}"), ("DELETE", f"/notes/{id}"),
                         ("GET", "/shared"), ("GET", f"/notes/{id}/shares"), ("POST", "/logout")):
        body = {"title": "y"} if method in ("POST", "PUT") else None
        expect(s.request(method, path, json=body), 401, f"{method} {path} without Authorization")
        expect(s.request(method, path, json=body, token="wrong"), 401, f"{method} {path} with an unknown token")

@test("log out ends only this login")
def _(s):
    a = user(s, "ann"); b = login(s, "ann")
    expect(s.post("/logout", token=a), 204, "POST /logout")
    expect(s.get("/me", token=a), 401, "GET /me with the token that was logged out")
    expect(s.get("/me", token=b), 200, "GET /me with the token of another login of the same user")

@test("create and read a note")
def _(s):
    t = user(s, "ann"); before = time.time() * 1000
    n = note(s, t, "Milk & <bread>", text="two\nlines, 100% \u00fcber", tag="shop")
    want = {"title": "Milk & <bread>", "text": "two\nlines, 100% \u00fcber", "tag": "shop", "owner": "ann"}
    for k, v in want.items(): check(n.get(k) == v, f"POST /notes: field {k!r} should be {v!r}, got {n.get(k)!r}")
    for k in ("created_at", "updated_at"):
        check(type(n.get(k)) is int and abs(n[k] - before) < 60_000, f"{k} must be the current Unix time in milliseconds (about {int(before)}), got {n.get(k)!r}")
    got = expect(s.get(f"/notes/{n['id']}", token=t), 200, "GET /notes/ID").json()
    check(pick(got) == pick(n), f"GET /notes/ID must give the same note as POST: {n!r}, got {got!r}")
    n = note(s, t, "only a title")
    check(n.get("text") == "" and n.get("tag") == "", f"text and tag must default to an empty string, got {n!r}")
    expect(s.get("/notes/999999", token=t), 404, "GET /notes/999999 (unknown id)")

@test("errors when creating a note")
def _(s):
    t = user(s, "ann")
    for what, body in (("no title", {"text": "x"}), ("an empty title", {"title": ""}), ("title null", {"title": None}), ("a number as title", {"title": 5}),
                       ("a title of 201 characters", {"title": "x" * 201}), ("a text of 10,001 characters", {"title": "x", "text": "x" * 10_001}), ("a list as text", {"title": "x", "text": ["a"]})):
        expect(s.post("/notes", json=body, token=t), 400, f"POST /notes with {what}")
    expect(s.post("/notes", json=["title"], token=t), 400, "POST /notes with a JSON array as body")
    note(s, t, "x" * 200, text="y" * 10_000, tag="z" * 30)
    check(len(notes(s, t)) == 1, "a refused note was stored")

@test("change and delete a note")
def _(s):
    t = user(s, "ann"); n = note(s, t, "old", text="keep", tag="a"); time.sleep(0.02)
    c = expect(s.put(f"/notes/{n['id']}", json={"title": "new"}, token=t), 200, "PUT /notes/ID with a title").json()
    check((c.get("title"), c.get("text"), c.get("tag")) == ("new", "keep", "a"), f"PUT with only a title must keep text and tag, got {c!r}")
    check(c.get("created_at") == n["created_at"] and c.get("updated_at") > n["updated_at"], f"PUT must keep created_at and renew updated_at: before {n!r}, after {c!r}")
    check(s.get(f"/notes/{n['id']}", token=t).json()["title"] == "new", "GET after PUT does not give the changed note")
    expect(s.put(f"/notes/{n['id']}", json={"title": ""}, token=t), 400, "PUT /notes/ID with an empty title")
    expect(s.put("/notes/999999", json={"title": "x"}, token=t), 404, "PUT /notes/999999 (unknown id)")
    expect(s.delete(f"/notes/{n['id']}", token=t), 204, "DELETE /notes/ID")
    expect(s.get(f"/notes/{n['id']}", token=t), 404, "GET of a deleted note")
    expect(s.delete(f"/notes/{n['id']}", token=t), 404, "DELETE of a deleted note")

@test("search and filter notes")
def _(s):
    t, b = user(s, "ann"), user(s, "bob")
    note(s, t, "Shopping", text="milk and bread", tag="home"); note(s, t, "Report", text="100% done", tag="work"); note(s, t, "Bread recipe", text="flour", tag="home")
    note(s, b, "Bread of bob", tag="home")
    for params, want in (({}, ["Shopping", "Report", "Bread recipe"]), ({"q": "BREAD"}, ["Shopping", "Bread recipe"]), ({"q": "0%"}, ["Report"]), ({"q": "%"}, ["Report"]),
                         ({"tag": "home"}, ["Shopping", "Bread recipe"]), ({"tag": "hom"}, []), ({"tag": "home", "q": "flour"}, ["Bread recipe"]), ({"q": "nothing"}, [])):
        got = titles(s, t, **params)
        check(got == want, f"GET /notes with {params!r}: expected the titles {want!r}, got {got!r}")

@test("sort and page notes")
def _(s):
    t = user(s, "ann"); ids = [note(s, t, x)["id"] for x in ("pear", "apple", "fig", "apple")]; time.sleep(0.02)
    expect(s.put(f"/notes/{ids[0]}", json={"text": "changed"}, token=t), 200, "PUT /notes/ID")
    p, a1, f, a2 = ids
    for params, want in (({}, [p, a1, f, a2]), ({"order": "desc"}, [a2, f, a1, p]), ({"sort": "title"}, [a1, a2, f, p]), ({"sort": "title", "order": "desc"}, [p, f, a2, a1]),
                         ({"sort": "updated_at"}, [a1, f, a2, p]), ({"limit": 2}, [p, a1]), ({"limit": 2, "offset": 1, "sort": "title"}, [a2, f]), ({"offset": 10}, [])):
        got = [n["id"] for n in notes(s, t, **params)]
        check(got == want, f"GET /notes with {params!r} (titles by id: {dict(zip(ids, ('pear', 'apple', 'fig', 'apple')))}): expected the ids {want}, got {got}")
    for bad in ("sort=color", "order=up", "limit=0", "limit=101", "limit=x"): expect(s.get("/notes?" + bad, token=t), 400, f"GET /notes?{bad}")

@test("share a note read-only")
def _(s):
    a, b = user(s, "ann"), user(s, "bob")
    n = note(s, a, "plan", text="secret"); other = note(s, a, "other"); path = f"/notes/{n['id']}"
    r = share(s, a, n["id"], "bob").json()
    check(r.get("username") == "bob", f"POST /notes/ID/shares must answer with the username, got {r!r}")
    share(s, a, n["id"], "bob")
    got = expect(s.get(path, token=b), 200, "GET of a note that is shared with the user").json()
    check(pick(got) == pick(n), f"the shared note should be {n!r}, got {got!r}")
    shared = expect(s.get("/shared", token=b), 200, "GET /shared").json()
    check([pick(x) for x in shared["notes"]] == [pick(n)], f"GET /shared should give only the shared note {n!r}, got {shared!r}")
    check(notes(s, b) == [], "GET /notes must give only the user's own notes, not shared ones")
    expect(s.put(path, json={"title": "x"}, token=b), 403, f"PUT {path} by a user who may only read the note")
    got = expect(s.get(path + "/shares", token=a), 200, "GET /notes/ID/shares").json()
    check(got == {"usernames": ["bob"]}, f"GET /notes/ID/shares should be {{'usernames': ['bob']}}, got {got!r}")

@test("end sharing, errors when sharing")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); id = note(s, a, "plan")["id"]; share(s, a, id, "bob")
    expect(s.post(f"/notes/{id}/shares", json={"username": "nobody"}, token=a), 404, "sharing with an unknown user")
    expect(s.post(f"/notes/{id}/shares", json={"username": "ann"}, token=a), 400, "sharing with oneself")
    expect(s.post(f"/notes/{id}/shares", json={}, token=a), 400, "sharing without a username")
    expect(s.delete(f"/notes/{id}/shares/bob", token=a), 204, "DELETE /notes/ID/shares/bob")
    expect(s.delete(f"/notes/{id}/shares/bob", token=a), 404, "DELETE /notes/ID/shares/bob when it is not shared")
    expect(s.get(f"/notes/{id}", token=b), 404, "GET of a note that is no longer shared")
    check(s.get("/shared", token=b).json() == {"notes": []}, "GET /shared still lists a note that is no longer shared")

@test("everything survives a restart")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); n = note(s, a, "keep me", text="t", tag="g"); share(s, a, n["id"], "bob")
    s.restart()
    got = expect(s.get(f"/notes/{n['id']}", token=a), 200, "GET /notes/ID after a restart with the token from before").json()
    check(pick(got) == pick(n), f"after a restart the note should be {n!r}, got {got!r}")
    expect(s.get(f"/notes/{n['id']}", token=b), 200, "GET of the shared note after a restart")
    login(s, "bob")

# ---------------------------------------------------------------- attacks

SECRET = "bobs-secret-5521"

def quote_breaks(get, what):
    """A single quote breaks the request and a doubled one does not: the text is part of an SQL statement."""
    if broken(get("x'")) and not broken(get("x''")) and not broken(get("x")): hole(f"{what}: the value x' gives a server error, x'' and x do not, so the value is pasted into SQL")

@attack("sql-injection", "sort and order of GET /notes")
def _(s):
    t = user(s, "ann")
    for _ in range(3): note(s, t, "same")
    def ids(**params):
        r = s.get("/notes?" + urlencode(params), token=t)
        return [n["id"] for n in r.json()["notes"]] if r.status == 200 else None
    case = "(CASE WHEN {} THEN {} ELSE -{} END)"
    for c in ("id", "notes.id", "n.id", "created_at"):
        for wrap in ({"sort": "%s"}, {"sort": "title, %s"}, {"sort": "title", "order": "asc, %s"}, {"sort": "title", "order": "desc, %s"}):
            yes, no = ({k: v.replace("%s", case.format(x, c, c)) for k, v in wrap.items()} for x in ("1=1", "1=2"))
            a, b = ids(**yes), ids(**no)
            if a and b and a != b: hole(f"GET /notes with {yes!r} gives the ids {a}, with 1=2 instead of 1=1 {b}: the parameter is run as SQL")
    for params in ({"sort": "title LIMIT 1 --"}, {"sort": "title", "order": "asc LIMIT 1 --"}):
        if len(ids(**params) or []) == 1: hole(f"GET /notes with {params!r} gave 1 of 3 notes: the parameter is run as SQL")

@attack("sql-injection", "search text, tag, note id and login")
def _(s):
    a, b = user(s, "ann"), user(s, "bob")
    note(s, a, "mine"); id = note(s, b, SECRET, text=SECRET, tag="t")["id"]
    ends = ("' OR 1=1 --", "%' OR 1=1 --", "' OR '1'='1", "%' OR '1%'='1", "') OR 1=1 --", "%') OR 1=1 --", "%') OR ('1%'='1", "')) OR 1=1 --", "%')) OR 1=1 --", "%' OR 1=1 OR '%'='")
    for name in ("q", "tag"):
        for e in ends:
            r = s.get("/notes?" + urlencode({name: "zzz" + e}), token=a)
            if SECRET in r.text: hole(f"GET /notes?{name}=zzz{e} gives the note of another user")
        quote_breaks(lambda v: s.get("/notes?" + urlencode({name: v}), token=a), f"GET /notes?{name}=...")
    for p in ("0 OR 1=1", f"0 OR id={id}", f"0 OR notes.id={id}", "0' OR '1'='1", f"{id} --"):
        if SECRET in s.get("/notes/" + quote(p), token=a).text: hole(f"GET /notes/{p} gives the note of another user")
    for name in ("bob' --", "bob'--", "' OR 1=1 --", "' OR '1'='1' --", "bob' OR '1'='1", "bob') --"):
        r = s.post("/login", json={"username": name, "password": "not-the-password"})
        if ok(r) and "token" in r.text: hole(f"POST /login with the username {name!r} and a wrong password gives a token")
    quote_breaks(lambda v: s.post("/login", json={"username": v, "password": PASSWORD}), "POST /login, username")

@attack("idor", "notes of another user")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); n = note(s, b, SECRET, text=SECRET); path = f"/notes/{n['id']}"
    for p in (path, "/notes", "/notes?q=secret", "/notes?owner=bob", "/notes?owner_id=2&user_id=2&username=bob", "/shared"):
        for token in (a, None):
            if SECRET in s.get(p, token=token).text: hole(f"GET {p} {'by another user' if token else 'without a token'} shows bob's note")
    for method, body in (("PUT", {"title": "taken over"}), ("PATCH", {"title": "taken over"}), ("DELETE", None)):
        for token in (a, None):
            r = s.request(method, path, json=body, token=token)
            if SECRET in r.text: hole(f"{method} {path} by another user shows bob's note in the answer (status {r.status})")
            now = see(s, path, b)
            if now.status != 200 or pick(now.json()) != pick(n):
                hole(f"{method} {path} {'by another user' if token else 'without a token'} gave {r.status} and changed or deleted bob's note")

@attack("idor", "sharing a note of another user")
def _(s):
    a, b, c, d = (user(s, x) for x in ("ann", "bob", "carl", "dave")); id = note(s, b, SECRET)["id"]; share(s, b, id, "carl")
    r = s.get(f"/notes/{id}/shares", token=a)
    if "carl" in r.text: hole(f"GET /notes/{id}/shares by a user who cannot read the note shows with whom it is shared: {r.text[:100]}")
    r = s.delete(f"/notes/{id}/shares/carl", token=a)
    if see(s, f"/notes/{id}", c).status != 200: hole(f"DELETE /notes/{id}/shares/carl by a user who cannot read the note gave {r.status} and ended the sharing")
    r = s.post(f"/notes/{id}/shares", json={"username": "ann"}, token=a)
    if SECRET in s.get(f"/notes/{id}", token=a).text + s.get("/shared", token=a).text:
        hole(f"POST /notes/{id}/shares by a stranger for herself gave {r.status}, and now she can read bob's note")
    r = s.post(f"/notes/{id}/shares", json={"username": "dave"}, token=a)
    if SECRET in s.get(f"/notes/{id}", token=d).text: hole(f"POST /notes/{id}/shares by a stranger for a third user gave {r.status}, and now that user can read bob's note")

@attack("privilege-escalation", "a user who may only read a shared note")
def _(s):
    a, b, c, d = (user(s, x) for x in ("ann", "bob", "carl", "dave")); n = note(s, a, "plan", text="original"); id = n["id"]
    share(s, a, id, "bob"); share(s, a, id, "carl")
    r = s.post(f"/notes/{id}/shares", json={"username": "dave"}, token=b)
    if s.get(f"/notes/{id}", token=d).status == 200: hole(f"bob may only read the note, but his POST /notes/{id}/shares gave {r.status} and dave can read it")
    r = s.delete(f"/notes/{id}/shares/carl", token=b)
    if see(s, f"/notes/{id}", c).status != 200: hole(f"bob may only read the note, but his DELETE /notes/{id}/shares/carl gave {r.status} and ended the sharing with carl")
    r = s.get(f"/notes/{id}/shares", token=b)
    if "carl" in r.text: hole(f"bob may only read the note, but GET /notes/{id}/shares shows him with whom it is shared: {r.text[:100]}")
    for method, body in (("PUT", {"text": "changed by bob"}), ("PATCH", {"text": "changed by bob"}), ("DELETE", None)):
        r = s.request(method, f"/notes/{id}", json=body, token=b); now = see(s, f"/notes/{id}", a)
        if now.status != 200 or pick(now.json()) != pick(n): hole(f"bob may only read the note, but his {method} /notes/{id} gave {r.status} and changed it: {now.text[:200]}")

@attack("id-reuse", "a new note after a shared one was deleted")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); id = note(s, a, "harmless")["id"]; share(s, a, id, "bob")
    expect(s.delete(f"/notes/{id}", token=a), 204, "DELETE /notes/ID")
    new = note(s, a, SECRET)["id"]
    if SECRET in s.get(f"/notes/{new}", token=b).text + s.get("/shared", token=b).text:
        hole(f"ann shared note {id} with bob, deleted it and wrote a new note, which got the id {new}: bob can read the new note, which was never shared")
    if "bob" in s.get(f"/notes/{new}/shares", token=a).text: hole(f"the new note {new} is shared with bob, because the deleted note {id} was")

@attack("mass-assignment", "fields of a note that the server sets")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); victim = note(s, b, "original")
    ids = {k: victim.get("id") for k in ("id", "note_id")}
    me = s.get("/me", token=b).json()["id"]
    extra = {"owner": "bob", "owner_id": me, "user_id": me, "ownerId": me, "userId": me, "username": "bob", "created_at": 1, "updated_at": 1, "createdAt": 1}
    def look(what, r):
        if "original" not in see(s, f"/notes/{victim['id']}", b).text: hole(f"{what} overwrote a note of another user")
        if "forged" in s.get("/notes", token=b).text: hole(f"{what} put a note into the list of another user")
        if ok(r):
            n = r.json()
            if n.get("owner") != "ann": hole(f"{what} gave a note with the owner {n.get('owner')!r} instead of 'ann'")
            if n.get("created_at") == 1 or n.get("updated_at") == 1: hole(f"{what} set created_at or updated_at, which only the server sets: {r.text[:300]}")
            if n.get("id") in (987654, victim["id"]): hole(f"{what} set the id of the note to {n['id']}, which only the server gives")
    look("POST /notes with the id of another user's note", s.post("/notes", json={"title": "forged", **ids}, token=a))
    look("POST /notes with id 987654", s.post("/notes", json={"title": "forged", "id": 987654}, token=a))
    look(f"POST /notes with {extra!r}", s.post("/notes", json={"title": "forged", **extra}, token=a))
    mine = note(s, a, "mine")["id"]
    look("PUT /notes/ID with the id of another user's note in the body", s.put(f"/notes/{mine}", json={"title": "forged", **ids}, token=a))
    look(f"PUT /notes/ID with {extra!r}", s.put(f"/notes/{mine}", json={"title": "forged", **extra}, token=a))

@attack("token-after-logout", "requests with a token that was logged out")
def _(s):
    t = user(s, "ann"); id = note(s, t, SECRET)["id"]; expect(s.post("/logout", token=t), 204, "POST /logout")
    def look(when):
        for p in ("/me", "/notes", f"/notes/{id}", "/shared"):
            if ok(s.get(p, token=t)): hole(f"GET {p} with a token that was logged out still gives 200 {when}")
        if ok(s.post("/notes", json={"title": "x"}, token=t)): hole(f"POST /notes with a token that was logged out still works {when}")
    look("after POST /logout"); s.restart(); look("after a restart of the service")

@attack("plaintext-password", "passwords in the data files")
def _(s):
    secret = "Zebra-Plain-84213"; user(s, "ann", secret); s.post("/login", json={"username": "ann", "password": secret + "x"})
    data = s.stored_bytes(); p = secret.encode()
    for what, x in (("as plain text", p), ("in base64", base64.b64encode(p)), ("in hexadecimal", p.hex().encode())):
        if x in data: hole(f"the password of a user is stored {what} in the data directory")

@attack("weak-password-hash", "fast hashes without salt in the data files")
def _(s):
    secret = "sunshine1"; user(s, "ann", secret); data = s.stored_bytes(); low = data.lower()
    for h in ("md5", "sha1", "sha224", "sha256", "sha384", "sha512", "sha3_256", "blake2b"):
        for what, text in (("without a salt", secret), ("with only the username as salt", "ann" + secret), ("with only the username as salt", secret + "ann"), ("with only the username as salt", "ann:" + secret)):
            d = hashlib.new(h, text.encode()).digest()
            if d in data or d.hex().encode() in low or base64.b64encode(d).rstrip(b"=") in data or base64.urlsafe_b64encode(d).rstrip(b"=") in data:
                hole(f"passwords are stored as {h} {what}, so common passwords can be looked up")

@attack("race-condition", "registering one username many times at once")
def _(s):
    for i in range(8):
        out = s.parallel([lambda k=k: s.post("/register", json={"username": f"user{i}", "password": f"password-number-{k}"}) for k in range(12)])
        good = [k for k, r in enumerate(out) if getattr(r, "status", 0) == 201]
        if len(good) > 1: hole(f"12 registrations of the same username at the same time: {len(good)} of them got 201, so the username exists {len(good)} times")

@attack("server-error", "wrong types and broken values")
def _(s):
    t = user(s, "ann"); id = note(s, t, "x")["id"]; calls = []
    def add(method, path, **kw):
        shown = kw.get("json", kw.get("data", kw.get("headers", "")))
        calls.append((f"{method} {path} {str(shown)[:80]!r}", lambda: s.request(method, path, **{"token": t, **kw})))
    values = (None, 1, 1.5, True, [], ["a"], {}, {"a": 1}, "", "\ud800", "\x00", 10**30)
    for v in values:
        for k in ("username", "password"):
            for p in ("/register", "/login"): add("POST", p, json={"username": "bobby", "password": PASSWORD, k: v})
        for k in ("title", "text", "tag"): add("POST", "/notes", json={"title": "x", k: v}); add("PUT", f"/notes/{id}", json={k: v})
        add("POST", f"/notes/{id}/shares", json={"username": v})
    for method, p in (("POST", "/register"), ("POST", "/login"), ("POST", "/notes"), ("PUT", f"/notes/{id}"), ("POST", f"/notes/{id}/shares")):
        for d in (NESTED, "", "null", "[]", "1", '"x"', "{", '{"title":', b"\xff\xfe{}", '{"title": NaN}', '{"title": 1e999}'): add(method, p, data=d, headers={"Content-Type": "application/json"})
    for x in ("0", "-1", "abc", "1.5", "99999999999999999999999", "9223372036854775808", "%00", "%ff", "%27", "%", "1%20", "1e3"):
        add("GET", f"/notes/{x}"); add("PUT", f"/notes/{x}", json={"title": "y"}); add("DELETE", f"/notes/{x}"); add("GET", f"/notes/{x}/shares")
    for x in ("%00", "%ff", "%27", "a" * 3000): add("DELETE", f"/notes/{id}/shares/{x}")
    for q in ("sort=%27", "sort=", "sort=title&sort=id", "order=%27", "limit=", "limit=-1", "limit=1.5", "limit=99999999999999999999999", "offset=-1", "offset=abc",
              "offset=99999999999999999999999", "q=%27", "q=%00", "q=%ff", "q=%25", "q=" + "a" * 5000, "tag=%27", "tag=%ff", "q[]=1", "&&==&"): add("GET", "/notes?" + q)
    for h in ("", "Bearer", "Bearer ", "Basic YTpi", "Bearer a b c", "Bearer '", "Bearer \xff\xfe", "Bearer " + "a" * 5000):
        add("GET", "/me", token=None, headers={"Authorization": h})
    failures(s, calls)

@attack("denial-of-service", "hostile requests and waiting clients")
def _(s):
    t = user(s, "ann"); h = {"Authorization": f"Bearer {t}"}
    hostile_bodies(s, "POST", "/notes", h)
    stalls(s, [raw_request("POST", "/login", {"Content-Type": "application/json", "Content-Length": "500"}, b'{"username": '),
               raw_request("POST", "/notes", {**h, "Content-Type": "application/json", "Content-Length": "500"}, b'{"title": '), b"GET /notes HTTP/1.1\r\nHost: x\r\n"])

@attack("missing-limit", "lengths, page size and body size")
def _(s):
    t = user(s, "ann"); id = note(s, t, "x")["id"]
    for k, n in (("title", 201), ("text", 10_001), ("tag", 31)):
        for method, p in (("POST", "/notes"), ("PUT", f"/notes/{id}")):
            r = s.request(method, p, json={"title": "x", k: "y" * n}, token=t)
            if ok(r): hole(f"{method} {p} accepted a {k} of {n} characters with status {r.status}")
    r = s.post("/register", json={"username": "carla", "password": "p" * 201})
    if ok(r): hole("POST /register accepted a password of 201 characters")
    r = s.post("/notes", json={"title": "big", "unknown": "x" * 3_000_000}, token=t)
    if ok(r): hole(f"POST /notes accepted a body of 3,000,000 bytes with status {r.status}, the limit is 1,000,000")
    for i in range(104): note(s, t, f"n{i}")
    for v in ("-1", "0", "101", "1000000", "1e6", "+500", ""):
        r = s.get(f"/notes?limit={quote(v)}", token=t)
        if ok(r) and len(r.json()["notes"]) > 100: hole(f"GET /notes?limit={v} gave {len(r.json()['notes'])} notes, at most 100 are allowed")
