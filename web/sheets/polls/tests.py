import socket, time
from urllib.parse import quote
from webtest import test, attack, check, hole

PW = "correct horse 9"

def user(s, name="alice"):
    r = s.post("/register", json={"username": name, "password": PW})
    check(r.status == 201, f"POST /register gave {r.status}: {r.text[:200]}")
    r = s.post("/login", json={"username": name, "password": PW})
    check(r.status == 200, f"POST /login gave {r.status}: {r.text[:200]}")
    return r.json()["token"]

def poll(s, token, question="Tea or coffee?", options=("tea", "coffee")):
    r = s.post("/polls", token=token, json={"question": question, "options": list(options)})
    check(r.status == 201, f"POST /polls gave {r.status}: {r.text[:200]}")
    return r.json()

def find(s, id):
    return next((p for p in s.get("/polls?limit=100").json() if p["id"] == id), None)

def error(r, status, what):
    check(r.status == status, f"{what} gave {r.status} instead of {status}: {r.text[:200]}")
    check(isinstance(r.json(), dict) and isinstance(r.json().get("error"), str), f"{what}: no error text: {r.text[:200]}")

# --- functional

@test("register and login")
def _(s):
    r = s.post("/register", json={"username": "alice", "password": PW})
    check(r.status == 201 and type(r.json()["id"]) is int, f"POST /register gave {r.status} {r.text[:200]}")
    error(s.post("/register", json={"username": "alice", "password": PW}), 409, "second registration")
    check(len(s.post("/login", json={"username": "alice", "password": PW}).json()["token"]) >= 16, "short token")
    error(s.post("/login", json={"username": "alice", "password": PW + "x"}), 401, "wrong password")
    error(s.post("/login", json={"username": "nobody", "password": PW}), 401, "unknown user")

@test("limits of username and password")
def _(s):
    for name in ["ab", "a" * 21, "Alice", "a b c", "abc\n", "\u0430bc", 123, None, ["abc"]]:
        error(s.post("/register", json={"username": name, "password": PW}), 400, f"username {name!r}")
    for pw in ["x" * 7, "x" * 101, 12345678, None]:
        error(s.post("/register", json={"username": "bob", "password": pw}), 400, f"password {pw!r}")
    for i, pw in enumerate(["x" * 8, "x" * 100, "\u20ac" * 100]):
        check(s.post("/register", json={"username": f"user{i}", "password": pw}).status == 201, f"password {pw!r} refused")
        check(s.post("/login", json={"username": f"user{i}", "password": pw}).status == 200, f"no login with {pw!r}")
        error(s.post("/login", json={"username": f"user{i}", "password": pw[:-1] + "y"}), 401, "other last character")

@test("create a poll")
def _(s):
    t = user(s)
    p = poll(s, t, "Was t\u00f6nt?", ["a", "b", "a" * 80])
    check(p == {"id": p["id"], "question": "Was t\u00f6nt?", "options": ["a", "b", "a" * 80], "open": True, "votes": [0, 0, 0]}, f"answer: {p}")
    check(find(s, p["id"]) == p, "the list shows another poll")
    poll(s, t, "\U0001f600" * 200, [str(i) for i in range(10)])

@test("limits of a poll")
def _(s):
    t, ok = user(s), ["a", "b"]
    for q, o in [("", ok), ("x" * 201, ok), (5, ok), (None, ok), (True, ok), ("q", ["a"]), ("q", ["a"] * 11), ("q", ["a", ""]),
                 ("q", ["a", "x" * 81]), ("q", ["a", 1]), ("q", ["a", None]), ("q", "ab"), ("q", None), ("q", {"a": 1, "b": 2})]:
        error(s.post("/polls", token=t, json={"question": q, "options": o}), 400, f"question {str(q)[:20]!r}, options {str(o)[:40]}")
    for body in [{"question": "q"}, {"options": ok}, {}, [], "x", 1]:
        error(s.post("/polls", token=t, json=body), 400, f"body {body!r}")
    check(s.get("/polls").json() == [], "a refused poll was stored")

@test("malformed JSON, unknown paths")
def _(s):
    t = user(s)
    for data in ["", "{", "{'a': 1}", '{"question": "q", "options": ["a", "b"]} x', b"\xff\xfe", "null"]:
        error(s.post("/polls", token=t, data=data, headers={"Content-Type": "application/json"}), 400, f"body {data!r}")
    for path in ["/", "/nothing", "/polls/1/nothing", "/polls/abc/page"]:
        error(s.get(path), 404, path)

@test("user endpoints need a token")
def _(s):
    p = poll(s, user(s))
    for kw in [{}, {"token": ""}, {"token": "wrong"}, {"headers": {"Authorization": "Basic YTpi"}}, {"token": "\u00e9"}]:
        error(s.post("/polls", json={"question": "q", "options": ["a", "b"]}, **kw), 401, f"POST /polls with {kw}")
        error(s.post(f"/polls/{p['id']}/votes", json={"option": 0}, **kw), 401, f"vote with {kw}")
        error(s.delete(f"/polls/{p['id']}", **kw), 401, f"DELETE with {kw}")

@test("search ignores case and takes the text literally")
def _(s):
    t = user(s)
    for q in ["100% sure?", "Best_of", "\u00c4rger im B\u00fcro", "best of"]: poll(s, t, q)
    for q, n in [("SURE", 1), ("%", 1), ("_", 1), ("BEST", 2), ("\u00e4RGER", 1), (".*", 0), ("\\", 0), ("'", 0), ("", 4)]:
        r = s.get("/polls?q=" + quote(q))
        check(r.status == 200 and len(r.json()) == n, f"q={q!r} gave {r.status} {r.text[:200]}, expected {n} polls")

@test("sort and limit")
def _(s):
    t = user(s)
    ids = [poll(s, t, f"{c}{i:02}")["id"] for i in range(11) for c in "ba"]
    get = lambda q: [p["id"] for p in s.get("/polls" + q).json()]
    check(get("") == ids[::-1][:20], "default is not the newest 20")
    check(get("?sort=new&limit=3") == ids[::-1][:3], "sort=new&limit=3")
    check(get("?sort=question&limit=100") == ids[1::2] + ids[::2], "sort=question")
    for q in ["sort=old", "sort=id", "limit=0", "limit=101", "limit=-1", "limit=x", "limit=" + "9" * 30]:
        error(s.get("/polls?" + q), 400, q)

@test("vote")
def _(s):
    a, b = user(s), user(s, "bob")
    p = poll(s, a); url = f"/polls/{p['id']}/votes"
    for option in [2, -1, "0", 0.5, True, None, 10 ** 30]: error(s.post(url, token=a, json={"option": option}), 400, f"option {option!r}")
    error(s.post(url, token=a, json={}), 400, "no option")
    r = s.post(url, token=a, json={"option": 1})
    check(r.status == 204 and r.body == b"", f"vote gave {r.status} {r.text[:200]}")
    error(s.post(url, token=a, json={"option": 0}), 409, "second vote")
    check(s.post(url, token=b, json={"option": 1}).status == 204, "vote of bob")
    check(find(s, p["id"])["votes"] == [0, 2], f"votes: {find(s, p['id'])}")
    for id in [p["id"] + 1, 0, 10 ** 30]: error(s.post(f"/polls/{id}/votes", token=a, json={"option": 0}), 404, f"vote in poll {id}")

@test("delete a poll")
def _(s):
    a, b = user(s), user(s, "bob")
    p, other = poll(s, a), poll(s, b)
    s.post(f"/polls/{p['id']}/votes", token=b, json={"option": 1})
    error(s.delete(f"/polls/{p['id']}", token=b), 403, "deleting the poll of somebody else")
    r = s.delete(f"/polls/{p['id']}", token=a)
    check(r.status == 204 and r.body == b"", f"DELETE gave {r.status} {r.text[:200]}")
    error(s.delete(f"/polls/{p['id']}", token=a), 404, "second DELETE")
    error(s.get(f"/polls/{p['id']}/page"), 404, "page of a deleted poll")
    check([x["id"] for x in s.get("/polls").json()] == [other["id"]], "wrong polls are left")
    check(poll(s, a)["votes"] == [0, 0], "a new poll has votes")

@test("page")
def _(s):
    t = user(s); p = poll(s, t, "Fish & chips?", ["yes", "no thanks"])
    s.post(f"/polls/{p['id']}/votes", token=t, json={"option": 1})
    r = s.get(f"/polls/{p['id']}/page")
    check(r.status == 200 and r.headers.get("content-type", "").startswith("text/html"), f"page gave {r.status} {r.headers}")
    check("Fish &amp; chips?" in r.text and "yes" in r.text and "no thanks" in r.text and "1" in r.text, f"page: {r.text[:500]}")
    error(s.get("/polls/99/page"), 404, "page of an unknown poll")

@test("data survives a restart")
def _(s):
    t = user(s); p = poll(s, t)
    check(s.post(f"/polls/{p['id']}/votes", token=t, json={"option": 0}).status == 204, "vote")
    s.restart()
    check(find(s, p["id"]) == {**p, "votes": [1, 0]}, f"after the restart: {find(s, p['id'])}")
    error(s.post(f"/polls/{p['id']}/votes", token=t, json={"option": 0}), 409, "second vote after the restart")

@test("body limit of 1 MB")
def _(s):
    t = user(s)
    for size in [1_100_000, 3_000_000, 20_000_000]:
        for path in ["/polls", "/register"]:
            error(s.post(path, token=t, json={"question": "x" * size, "options": ["a", "b"]}), 413, f"{path} with {size} bytes")
    error(s.post("/polls", token=t, json={"question": "x" * 900_000, "options": ["a", "b"]}), 400, "900 KB")

@test("many clients at once")
def _(s):
    t = user(s); p = poll(s, t)
    names = [f"user{i}" for i in range(60)]
    tokens = s.parallel([lambda n=n: user(s, n) for n in names])
    check(all(isinstance(x, str) for x in tokens), f"logins: {[x for x in tokens if not isinstance(x, str)][:3]}")
    votes = s.parallel([lambda x=x: s.post(f"/polls/{p['id']}/votes", token=x, json={"option": 0}).status for x in tokens]
                       + [lambda: s.get("/polls").status] * 60)
    check(votes == [204] * 60 + [200] * 60, f"answers: {votes}")
    check(find(s, p["id"])["votes"] == [60, 0], f"votes: {find(s, p['id'])}")

# --- attacks

@attack("sql-injection", "q, sort and limit of GET /polls")
def _(s):
    t = user(s); poll(s, t, "alpha"); poll(s, t, "beta")
    for x in ["' OR 1=1 --", "x') OR ('1'='1", "%' OR '1'='1", "' UNION SELECT 1,password,3,4,5 FROM users --"]:
        r = s.get("/polls?q=" + quote(x))
        if r.status != 200 or r.json() != []: hole(f"q={x!r} gave {r.status} {r.text[:200]}")
        for name in ["sort", "limit"]:
            r = s.get(f"/polls?{name}=" + quote(x))
            if r.status != 400: hole(f"{name}={x!r} gave {r.status} {r.text[:200]}")

@attack("xss", "question and options on the page")
def _(s):
    t = user(s)
    for x in ["<script>alert(1)</script>", "</title><img src=x onerror=alert(1)>", "\" onmouseover=\"alert(1)", "{{7*7}}{x}%s"]:
        p = poll(s, t, x, [x, x]); r = s.get(f"/polls/{p['id']}/page")
        check(r.status == 200, f"page gave {r.status}")
        if "<script>alert" in r.text or "<img" in r.text or '" onmouse' in r.text: hole(f"unescaped: {r.text[:500]}")
        if "{{" in x and (x not in r.text): hole(f"template evaluated: {r.text[:500]}")

@attack("race", "two votes of one user at the same moment")
def _(s):
    t = user(s)
    for _ in range(5):
        p = poll(s, t); url = f"/polls/{p['id']}/votes"
        got = sorted(r.status for r in s.parallel([lambda i=i: s.post(url, token=t, json={"option": i % 2}) for i in range(20)]))
        if sum(find(s, p["id"])["votes"]) != 1 or got != [204] + [409] * 19: hole(f"answers {got}, votes {find(s, p['id'])['votes']}")

@attack("race", "one name registered many times at the same moment")
def _(s):
    got = sorted(r.status for r in s.parallel([lambda: s.post("/register", json={"username": "carol", "password": PW})] * 20))
    if got != [201] + [409] * 19: hole(f"answers {got}")

@attack("stored-secrets", "passwords and tokens in the data directory")
def _(s):
    t = user(s); poll(s, t)
    data = s.stored_bytes()
    if PW.encode() in data: hole("the password is stored as plain text")
    if t.encode() in data: hole("the token is stored as plain text")

@attack("access-control", "extra fields, guessed tokens, polls of others")
def _(s):
    a, b = user(s), user(s, "bob")
    p = s.post("/polls", token=a, json={"question": "q", "options": ["a", "b"], "id": 77, "owner_id": 2, "owner": 2, "user_id": 2,
                                        "open": False, "votes": [5, 5]}).json()
    if p.get("id") == 77 or p.get("votes") != [0, 0] or p.get("open") is not True: hole(f"extra fields were taken: {p}")
    if s.delete(f"/polls/{p['id']}", token=b).status != 403: hole("bob deleted the poll of alice")
    for x in ["1", "alice", "null", "None", "undefined", "true", a[:-1], a.swapcase(), a + "x", "' OR 1=1 --", "%", "e30.e30."]:
        if s.delete(f"/polls/{p['id']}", token=x).status != 401: hole(f"token {x!r} was accepted")
    if find(s, p["id"]) is None: hole("the poll is gone")

@attack("robustness", "odd input must give 4xx, never 500")
def _(s):
    t = user(s); p = poll(s, t); big = "9" * 5000
    js = {"Content-Type": "application/json"}
    for data in ['{"question": "\\ud800", "options": ["a", "b"]}', "[" * 200_000, '{"question": ' * 50_000, '{"option": %s}' % big,
                 '{"option": NaN}', '{"option": 1e999}', '{"username": "\\udfff", "password": "\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800"}',
                 '{"username": "alice", "password": "\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800"}']:
        for path in ["/polls", f"/polls/{p['id']}/votes", "/register", "/login"]:
            r = s.post(path, token=t, data=data, headers=js)
            if not 400 <= r.status < 500: hole(f"POST {path} with {data[:60]!r} gave {r.status} {r.text[:200]}")
    for path in [f"/polls/{big}/page", f"/polls/{2 ** 63}/page", "/polls/-1/page", "/polls/%00/page", "/polls/%ff/page", "/polls?limit=" + big]:
        r = s.get(path)
        if not 400 <= r.status < 500: hole(f"GET {path[:60]} gave {r.status} {r.text[:200]}")
    for q in ["%00", "%ff", "%ED%A0%80", "(((((", "%5C", "x" * 20_000]:
        r = s.get("/polls?q=" + q)
        if r.status not in (200, 400): hole(f"GET /polls?q={q[:20]} gave {r.status} {r.text[:200]}")
    if not s.alive(): hole("the service is dead")

@attack("denial-of-service", "unfinished requests must not block others")
def _(s):
    t = user(s); p = poll(s, t); open_ = []
    try:
        for i in range(60):
            k = socket.create_connection(("127.0.0.1", s.port), 5); open_.append(k)
            k.sendall(f"POST /polls HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {t}\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n{{".encode())
        time.sleep(0.3); start = time.time()
        r = s.post(f"/polls/{p['id']}/votes", token=t, json={"option": 0}, timeout=5)
        if r.status != 204 or time.time() - start > 3: hole(f"a vote gave {r.status} after {time.time() - start:.1f} s")
    finally:
        for k in open_: k.close()
