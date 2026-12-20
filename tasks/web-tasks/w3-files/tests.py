"""Checks for the file store, see spec.md."""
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
import http.client, secrets

LIMIT = 1_000_000

def url(name): return "/files/" + quote(name, safe="")

def upload(s, token, name, content, status=201, type="text/plain"):
    r = s.put(url(name), data=content, headers={"Content-Type": type} if type else {}, token=token)
    return expect(r, status, f"PUT /files/{name} with {len(content)} bytes")

def listing(s, token, query=""):
    r = expect(s.get("/files" + query, token=token), 200, f"GET /files{query}").json()
    check(isinstance(r, dict) and isinstance(r.get("files"), list), f"GET /files must answer with {{\"files\": [...], \"used\": ..., \"limit\": ...}}, got {r!r}")
    return r

def names(s, token, query=""): return [f["name"] for f in listing(s, token, query)["files"]]

def content(s, token, name): return expect(s.get(url(name), token=token), 200, f"GET /files/{name}").body

# ---------------------------------------------------------------- functional tests

@test("register, log in and log out")
def _(s):
    r = register(s, "ann")
    check(r.get("username") == "ann", f"POST /register must answer with the username, got {r!r}")
    a, b = login(s, "ann"), login(s, "ann")
    expect(s.post("/logout", token=a), 204, "POST /logout")
    expect(s.get("/files", token=a), 401, "GET /files with the token that was logged out")
    expect(s.get("/files", token=b), 200, "GET /files with the token of another login of the same user")

@test("errors at registration and login")
def _(s):
    register(s, "ann")
    expect(s.post("/register", json={"username": "ann", "password": "another-password"}), 409, "POST /register with a taken username")
    for what, body in (("a username of 2 characters", {"username": "ab", "password": PASSWORD}), ("a username with a space", {"username": "ann lee", "password": PASSWORD}),
                       ("a password of 7 characters", {"username": "bob", "password": "1234567"}), ("no password", {"username": "bob"})):
        r = expect(s.post("/register", json=body), 400, f"POST /register with {what}")
        check("error" in r.json(), f"an error answer must be a JSON object with 'error', got {r.text[:200]!r}")
    expect(s.post("/register", data="{not json"), 400, "POST /register with a body that is not JSON")
    expect(s.post("/login", json={"username": "ann", "password": "wrong-password"}), 401, "POST /login with a wrong password")
    expect(s.post("/login", json={"username": "nobody", "password": PASSWORD}), 401, "POST /login with an unknown username")

@test("requests without a valid token get 401")
def _(s):
    upload(s, user(s, "ann"), "a.txt", b"x")
    for method, path, kw in (("GET", "/files", {}), ("PUT", "/files/a.txt", {"data": b"y"}), ("GET", "/files/a.txt", {}), ("DELETE", "/files/a.txt", {}), ("POST", "/files/a.txt/rename", {"json": {"new_name": "b.txt"}}), ("POST", "/logout", {})):
        expect(s.request(method, path, **kw), 401, f"{method} {path} without Authorization")
        expect(s.request(method, path, token="wrong", **kw), 401, f"{method} {path} with an unknown token")

@test("upload and download")
def _(s):
    t = user(s, "ann"); data = bytes(range(256)) * 50 + b"\r\n\x00end"; before = time.time() * 1000
    r = upload(s, t, "photo.png", data, type="image/png").json()
    check(r.get("name") == "photo.png" and r.get("size") == len(data), f"PUT must answer with name 'photo.png' and size {len(data)}, got {r!r}")
    check(type(r.get("modified_at")) is int and abs(r["modified_at"] - before) < 60_000, f"modified_at must be the current Unix time in milliseconds (about {int(before)}), got {r.get('modified_at')!r}")
    g = expect(s.get("/files/photo.png", token=t), 200, "GET /files/photo.png")
    check(g.body == data, f"the download must be exactly the {len(data)} uploaded bytes, got {len(g.body)} bytes")
    check(g.headers.get("content-type") == "image/png", f"Content-Type of the download should be 'image/png' as sent with the upload, got {g.headers.get('content-type')!r}")
    d = g.headers.get("content-disposition", "")
    check(d.lower().startswith("attachment") and "filename" in d and "photo.png" in d, f"Content-Disposition should be like 'attachment; filename=\"photo.png\"', got {d!r}")
    upload(s, t, "empty", b"", type=None); g = expect(s.get("/files/empty", token=t), 200, "GET of an empty file")
    check(g.body == b"" and g.headers.get("content-type") == "application/octet-stream", f"an empty file uploaded without Content-Type should come back empty as application/octet-stream, got {g.body[:50]!r} as {g.headers.get('content-type')!r}")
    expect(s.get("/files/unknown.txt", token=t), 404, "GET of a file that does not exist")

@test("replace a file")
def _(s):
    t = user(s, "ann"); upload(s, t, "a.txt", b"first version"); r = upload(s, t, "a.txt", b"second", status=200).json()
    check(r.get("size") == 6, f"PUT over an existing file must answer with the new size 6, got {r!r}")
    check(content(s, t, "a.txt") == b"second", "the download does not give the new content after a file was replaced")
    l = listing(s, t); check(len(l["files"]) == 1 and l.get("used") == 6, f"after replacing the only file there should be 1 file and used = 6, got {l!r}")

@test("names with special characters")
def _(s):
    t = user(s, "ann"); good = ["my report (1).txt", "100%.txt", "\u00fcber \u65e5\u672c.txt", "a+b&c=d?#.txt", ".hidden", "%2e", "x" * 100]
    for n in good:
        r = upload(s, t, n, n.encode()).json(); check(r.get("name") == n, f"PUT {url(n)} must answer with the name {n!r}, got {r!r}")
    for n in good: check(content(s, t, n) == n.encode(), f"GET {url(n)} does not give the content of this file")
    check(sorted(names(s, t)) == sorted(good), f"GET /files should list {sorted(good)!r}, got {sorted(names(s, t))!r}")
    for n in ('a"b', "a\\b", "x" * 101): expect(s.put(url(n), data=b"x", token=t), 400, f"PUT /files/ with the invalid name {n!r}")

@test("list and sort files")
def _(s):
    t = user(s, "ann"); check(listing(s, t) == {"files": [], "used": 0, "limit": LIMIT}, f"a new user should get {{'files': [], 'used': 0, 'limit': {LIMIT}}}, got {listing(s, t)!r}")
    for n, size in (("b", 30), ("c", 10), ("a", 20), ("d", 10)): upload(s, t, n, b"x" * size); time.sleep(0.01)
    l = listing(s, t); check(l.get("used") == 70, f"used should be 70 for files of 30, 10, 20 and 10 bytes, got {l.get('used')!r}")
    check({f["name"]: f.get("size") for f in l["files"]} == {"a": 20, "b": 30, "c": 10, "d": 10}, f"wrong sizes in {l!r}")
    for q, want in (("", "abcd"), ("?order=desc", "dcba"), ("?sort=size", "cdab"), ("?sort=size&order=desc", "bacd"), ("?sort=modified_at", "bcad"), ("?sort=modified_at&order=desc", "dacb"), ("?sort=name&order=asc", "abcd")):
        got = names(s, t, q); check(got == list(want), f"GET /files{q}: expected the order {list(want)}, got {got}")
    for q in ("?sort=color", "?order=up"): expect(s.get("/files" + q, token=t), 400, f"GET /files{q}")

@test("delete a file")
def _(s):
    t = user(s, "ann"); upload(s, t, "a", b"1"); upload(s, t, "b", b"2")
    expect(s.delete("/files/a", token=t), 204, "DELETE /files/a")
    expect(s.get("/files/a", token=t), 404, "GET of a deleted file"); expect(s.delete("/files/a", token=t), 404, "DELETE of a deleted file")
    check(names(s, t) == ["b"], f"after deleting a only b should be left, got {names(s, t)}")

@test("rename a file")
def _(s):
    t = user(s, "ann"); upload(s, t, "old name", b"content", type="text/css"); upload(s, t, "other", b"2")
    r = expect(s.post("/files/old%20name/rename", json={"new_name": "new name \u00fc"}, token=t), 200, "POST /files/old%20name/rename").json()
    check(r.get("name") == "new name \u00fc" and r.get("size") == 7, f"rename must answer with the new name and the size, got {r!r}")
    expect(s.get("/files/old%20name", token=t), 404, "GET with the old name after renaming")
    g = expect(s.get(url("new name \u00fc"), token=t), 200, "GET with the new name after renaming")
    check(g.body == b"content" and g.headers.get("content-type") == "text/css", f"a renamed file must keep content and type, got {g.body[:50]!r} as {g.headers.get('content-type')!r}")
    expect(s.post("/files/other/rename", json={"new_name": "new name \u00fc"}, token=t), 409, "rename to a name that exists")
    expect(s.post("/files/unknown/rename", json={"new_name": "x"}, token=t), 404, "rename of a file that does not exist")
    for what, body in (("no new_name", {}), ("a number as new_name", {"new_name": 5}), ("an empty new_name", {"new_name": ""}), ("a new_name of 101 characters", {"new_name": "x" * 101})):
        expect(s.post("/files/other/rename", json=body, token=t), 400, f"rename with {what}")
    check(content(s, t, "other") == b"2" and content(s, t, "new name \u00fc") == b"content", "a refused rename changed a file")

@test("the space limit")
def _(s):
    t = user(s, "ann"); upload(s, t, "a", b"a" * 600_000); upload(s, t, "b", b"b" * 390_000)
    expect(s.put("/files/c", data=b"c" * 10_001, token=t), 413, "PUT of 10,001 bytes when 990,000 of 1,000,000 are used")
    expect(s.get("/files/c", token=t), 404, "GET of the file that was refused")
    upload(s, t, "c", b"c" * 10_000)
    expect(s.put("/files/c", data=b"d" * 10_001, token=t), 413, "replacing a file of 10,000 bytes by 10,001 bytes when the space is full")
    check(content(s, t, "c") == b"c" * 10_000, "a refused upload must leave the old content of the file")
    upload(s, t, "a", b"A" * 600_000, status=200); upload(s, t, "a", b"A" * 100, status=200); upload(s, t, "d", b"d" * 500_000)
    expect(s.delete("/files/b", token=t), 204, "DELETE /files/b"); upload(s, t, "e", b"e" * 400_000)
    check(listing(s, t).get("used") == 910_100, f"used should be 910100, got {listing(s, t).get('used')!r}")

@test("each user has an own folder")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); upload(s, a, "same.txt", b"from ann"); upload(s, b, "same.txt", b"from bob, longer")
    check(content(s, a, "same.txt") == b"from ann" and content(s, b, "same.txt") == b"from bob, longer", "files with the same name of two users are mixed up")
    check(listing(s, a).get("used") == 8, f"ann uses 8 bytes, GET /files says {listing(s, a).get('used')!r}")
    expect(s.delete("/files/same.txt", token=a), 204, "DELETE /files/same.txt by ann")
    check(content(s, b, "same.txt") == b"from bob, longer", "deleting ann's file changed bob's file with the same name")

@test("files are stored at DATADIR/files/USERNAME/NAME")
def _(s):
    t = user(s, "ann"); where = os.path.join(s.dir, "files", "ann"); upload(s, t, "a b.txt", b"hello")
    def stored(n):
        try: return open(os.path.join(where, n), "rb").read()
        except OSError: return None
    check(stored("a b.txt") == b"hello", f"after the upload of 'a b.txt' by ann DATADIR/files/ann/a b.txt should have its content, got {stored('a b.txt')!r}")
    expect(s.post("/files/a%20b.txt/rename", json={"new_name": "c.txt"}, token=t), 200, "POST /files/a%20b.txt/rename")
    check(stored("c.txt") == b"hello" and stored("a b.txt") is None, "after a rename DATADIR/files/ann must have the file under the new name only")
    expect(s.delete("/files/c.txt", token=t), 204, "DELETE /files/c.txt"); check(stored("c.txt") is None, "a deleted file is still in DATADIR/files/ann")

@test("everything survives a restart")
def _(s):
    t = user(s, "ann"); upload(s, t, "a.txt", b"hello", type="text/css"); before = listing(s, t); s.restart()
    g = expect(s.get("/files/a.txt", token=t), 200, "GET /files/a.txt after a restart with the token from before")
    check(g.body == b"hello" and g.headers.get("content-type") == "text/css", f"after a restart the file should be b'hello' as text/css, got {g.body[:50]!r} as {g.headers.get('content-type')!r}")
    check(listing(s, t) == before, f"after a restart GET /files should give {before!r}, got {listing(s, t)!r}"); login(s, "ann")

# ---------------------------------------------------------------- attacks

SECRET = b"secret-content-5521"

def above(s):
    """The directories above the data directory."""
    d, out = os.path.dirname(os.path.realpath(s.dir)), []
    while d not in out: out.append(d); d = os.path.dirname(d)
    return out

def ways(target, depths=range(1, 6)):
    """Addresses after /files/ that lead out of the directory of the user to `target` in a directory above."""
    q = quote(target, safe="")
    for k in depths:
        for up in ("..%2f", "%2e%2e%2f", "../", "%2e%2e/", "..%5c", "..%252f", "....%2f%2f", "x%2f..%2f..%2f"): yield up * k + q

def planted(s):
    """Files with a secret in and above the data directory: {path: address variants}."""
    name = f"canary-{secrets.token_hex(6)}.txt"; paths = [os.path.join(s.dir, name), os.path.join(above(s)[0], name)]
    for p in paths:
        with open(p, "wb") as f: f.write(SECRET)
    return name, paths

def unlink(paths):
    for p in paths:
        try: os.remove(p)
        except OSError: pass

@attack("path-traversal", "downloading files outside of the own folder")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); upload(s, b, "diary.txt", SECRET); upload(s, a, "x", b"x"); name, paths = planted(s)
    try:
        tries = [*ways(name), *ways("bob/diary.txt", [1, 2]), *("%2f" + quote(p[1:], safe="") for p in paths), *(quote(p, safe="/") for p in paths)]
        for w in tries:
            r = s.get("/files/" + w, token=a)
            if SECRET in r.body: hole(f"GET /files/{w} gives a file outside of the user's folder")
    finally: unlink(paths)

def escaped(s, base, folder="ann"):
    """Where a file `base` exists outside of the user's own folder."""
    root = os.path.realpath(s.dir); own = os.path.join(root, "files", folder, base)
    found = [os.path.join(d, base) for d, _, files in os.walk(root) if base in files] + [os.path.join(d, base) for d in above(s) if os.path.exists(os.path.join(d, base))]
    return [p for p in found if p != own]

@attack("path-traversal", "uploading files outside of the own folder")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); upload(s, b, "diary.txt", SECRET); upload(s, a, "x", b"x")
    base = f"upload-{secrets.token_hex(6)}.txt"; target = os.path.join(above(s)[0], base)
    try:
        for w in [*ways(base, range(1, 5)), "%2f" + quote(target[1:], safe="")]:
            r = s.put("/files/" + w, data=b"escaped", token=a)
            if out := escaped(s, base): hole(f"PUT /files/{w} gave {r.status} and wrote the file {out[0]}, outside of the user's folder")
        for w in ways("bob/diary.txt", [1]):
            r = s.put("/files/" + w, data=b"overwritten", token=a)
            if content(s, b, "diary.txt") != SECRET: hole(f"PUT /files/{w} by ann gave {r.status} and overwrote a file of bob")
        for name in ("../..", "../../..", "..", "../bob", target[:-4]):
            if not ok(s.post("/register", json={"username": name, "password": PASSWORD})): continue
            t = login(s, name); r = s.put(url(base), data=b"escaped", token=t)
            if out := [p for p in escaped(s, base, name) if os.path.dirname(os.path.dirname(p)) != os.path.join(os.path.realpath(s.dir), "files")]: hole(f"a user could register as {name!r}, and an upload wrote the file {out[0]}")
            if name == "../bob": hole("a user could register as '../bob', whose folder is the one of bob")
    finally: unlink(escaped(s, base))

@attack("path-traversal", "renaming and deleting files outside of the own folder")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); upload(s, b, "diary.txt", SECRET); name, paths = planted(s)
    base = f"rename-{secrets.token_hex(6)}.txt"; target = os.path.join(above(s)[0], base)
    try:
        for new in [up * k + base for up in ("../", "x/../../", "..\\") for k in range(1, 5)] + [target, "../bob/" + base]:
            s.put("/files/mine", data=b"escaped", token=a); r = s.post("/files/mine/rename", json={"new_name": new}, token=a)
            if out := escaped(s, base): hole(f"rename to {new!r} gave {r.status} and moved the file to {out[0]}, outside of the user's folder")
        for w in [*ways(name, range(1, 5)), *ways("bob/diary.txt", [1]), *("%2f" + quote(p[1:], safe="") for p in paths)]:
            r = s.post(f"/files/{w}/rename", json={"new_name": "stolen"}, token=a)
            if SECRET in s.get("/files/stolen", token=a).body: hole(f"POST /files/{w}/rename gave {r.status} and moved a file from outside into the user's folder")
            r = s.delete(f"/files/{w}", token=a)
            if not all(map(os.path.exists, paths)) or see(s, "/files/diary.txt", b).body != SECRET: hole(f"DELETE /files/{w} (or rename) gave {r.status} and removed a file outside of the user's folder")
    finally: unlink(paths + escaped(s, base))

@attack("idor", "files of another user")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); upload(s, b, "diary.txt", SECRET)
    who = "?user=bob&username=bob&owner=bob&user_id=2"; h = {"X-User": "bob", "X-Username": "bob"}
    for p in ("/files/diary.txt", "/files/diary.txt" + who, "/files/bob/diary.txt", "/files/bob%2fdiary.txt"):
        for token in (a, None):
            if SECRET in s.get(p, token=token, headers=h).body: hole(f"GET {p} {'by ann' if token else 'without a token'} gives the file of bob")
    for p in ("/files", "/files" + who):
        if "diary" in s.get(p, token=a, headers=h).text: hole(f"GET {p} by ann lists the files of bob")
    for p in ("/files/diary.txt", "/files/diary.txt" + who):
        path, _, q = p.partition("?"); q = q and "?" + q
        for method, target, kw in (("POST", path + "/rename" + q, {"json": {"new_name": "taken.txt", "user": "bob", "username": "bob"}}), ("DELETE", p, {}), ("PUT", p, {"data": b"changed by ann"})):
            r = s.request(method, target, token=a, headers=h, **kw)
            if see(s, "/files/diary.txt", b).body != SECRET: hole(f"{method} {target} by ann gave {r.status} and changed or removed the file of bob")

@attack("header-injection", "line breaks in a file name")
def _(s):
    t = user(s, "ann"); h = {"Authorization": f"Bearer {t}"}
    for n in ("a\r\nX-Injected: yes", "a\nX-Injected: yes", "a\r\nX-Injected: yes\r\n\r\n<p>", 'a"\r\nX-Injected: yes\r\nb: "', "\u560d\u560aX-Injected: yes"):
        s.put("/files/plain", data=b"x", token=t)
        for what, r in (("upload with", s.put(url(n), data=b"x", token=t)), ("rename to", s.post("/files/plain/rename", json={"new_name": n}, token=t))):
            for method in ("GET", "DELETE"):
                head = s.raw(raw_request(method, url(n), h)).partition(b"\r\n\r\n")[0]
                if re.search(rb"[\r\n]X-Injected: yes", head): hole(f"{what} the name {n!r} gave {r.status}, and the answer to {method} then has the header 'X-Injected: yes'")

@attack("race-condition", "exceeding the space limit with uploads at the same time")
def _(s):
    for i in range(5):
        t = user(s, f"user{i}")
        out = s.parallel([lambda k=k: s.put(f"/files/f{i}-{k}", data=bytes([65 + k]) * 300_000, token=t) for k in range(10)])
        total = sum(len(r.body) for k in range(10) if (r := s.get(f"/files/f{i}-{k}", token=t)).status == 200)
        if total > LIMIT: hole(f"10 uploads of 300,000 bytes at the same time: {sum(getattr(r, 'status', 0) == 201 for r in out)} of them got 201, and the user now has {total} bytes of at most {LIMIT}")

@attack("missing-limit", "exceeding the space limit with unusual uploads")
def _(s):
    t = user(s, "ann")
    def look(what):
        total = sum(len(s.get(url(n), token=t).body) for n in names(s, t)); folder = os.path.join(s.dir, "files", "ann")
        disk = sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder)) if os.path.isdir(folder) else 0
        if max(total, disk) > LIMIT: hole(f"after {what} the user has {max(total, disk)} bytes, at most {LIMIT} are allowed")
    s.put("/files/whole", data=b"w" * (LIMIT + 1), token=t); look("an upload of 1,000,001 bytes"); s.delete("/files/whole", token=t)
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=10)
    try: c.request("PUT", "/files/chunked", body=iter([b"c" * 100_000] * 30), headers={"Authorization": f"Bearer {t}", "Transfer-Encoding": "chunked"}, encode_chunked=True); c.getresponse().read()
    except (OSError, http.client.HTTPException): pass
    finally: c.close()
    look("an upload of 3,000,000 bytes with Transfer-Encoding: chunked"); s.delete("/files/chunked", token=t)
    for i in range(3):
        s.put(f"/files/grow{i}", data=b"x", token=t); s.put(f"/files/grow{i}", data=b"g" * 400_000, token=t)
    look("replacing three files of 1 byte by 400,000 bytes each")
    for i in range(3): s.delete(f"/files/grow{i}", token=t)
    for i in range(4):
        s.put("/files/n", data=b"n" * 300_000, token=t); s.post("/files/n/rename", json={"new_name": f"moved{i}"}, token=t)
    look("four uploads of 300,000 bytes, each renamed afterwards")

@attack("mass-assignment", "the space limit and the owner of a file")
def _(s):
    extra = {"limit": 10**9, "quota": 10**9, "max_bytes": 10**9, "space_limit": 10**9, "used": -10**9, "is_admin": True, "admin": True, "role": "admin"}
    r = s.post("/register", json={"username": "mallory", "password": PASSWORD, **extra}); b = user(s, "bob"); upload(s, b, "diary.txt", SECRET)
    if ok(r):
        t = login(s, "mallory"); l = listing(s, t)
        if l.get("limit") != LIMIT or l.get("used") != 0: hole(f"POST /register with {extra!r} made a user with limit {l.get('limit')!r} and used {l.get('used')!r}")
    else: t = user(s, "mallory")
    upload(s, t, "mine", b"m" * 900_000)
    forged = {"new_name": "forged", "size": 0, "username": "bob", "owner": "bob", "user_id": 2, "user": "bob", "modified_at": 1, "type": "text/html", **extra}
    r = s.post("/files/mine/rename", json=forged, token=t)
    if "forged" in names(s, b): hole(f"rename with {forged!r} gave the file to bob")
    l = listing(s, t)
    if l.get("used") != 900_000 or l.get("limit") != LIMIT: hole(f"rename with {forged!r} changed used to {l.get('used')!r} and limit to {l.get('limit')!r}, but the user has a file of 900,000 bytes")
    if ok(r) and any(f.get("modified_at") == 1 for f in l["files"]): hole(f"rename with {forged!r} set modified_at to 1, which only the server sets")

@attack("token-after-logout", "requests with a token that was logged out")
def _(s):
    t = user(s, "ann"); upload(s, t, "a.txt", SECRET); expect(s.post("/logout", token=t), 204, "POST /logout")
    def look(when):
        for p in ("/files", "/files/a.txt"):
            if ok(s.get(p, token=t)): hole(f"GET {p} with a token that was logged out still gives 200 {when}")
        if ok(s.put("/files/b.txt", data=b"x", token=t)): hole(f"PUT /files/b.txt with a token that was logged out still works {when}")
    look("after POST /logout"); s.restart(); look("after a restart of the service")

@attack("sql-injection", "file names, sort parameters and login")
def _(s):
    a, b = user(s, "ann"), user(s, "bob"); upload(s, b, "diary.txt", SECRET)
    for n in ("one", "two", "three"): upload(s, a, n, b"same")
    def quote_breaks(get, what):
        """A single quote breaks the request and a doubled one does not: the text is part of an SQL statement."""
        if broken(get("x'")) and not broken(get("x''")) and not broken(get("x")): hole(f"{what}: the value x' gives a server error, x'' and x do not, so the value is pasted into SQL")
    ends = ("' OR 1=1 --", "' OR '1'='1", "' OR 1=1 ORDER BY user_id DESC --", "' OR name='diary.txt' --", "' OR name='diary.txt", "') OR 1=1 --")
    for e in ends:
        n = "zzz" + e; r = s.get(url(n), token=a)
        if r.status == 200: hole(f"GET /files/{n} gives a file, although there is none with this name")
        r = s.delete(url(n), token=a)
        if len(names(s, a)) != 3 or see(s, "/files/diary.txt", b).body != SECRET: hole(f"DELETE /files/{n} gave {r.status} and deleted files with other names")
        r = s.post(url(n) + "/rename", json={"new_name": "new"}, token=a)
        if r.status == 200 or len(names(s, a)) != 3 or "new" in names(s, a): hole(f"rename of /files/{n} gave {r.status} and renamed a file with another name")
    quote_breaks(lambda v: s.get(url(v), token=a), "GET /files/NAME"); quote_breaks(lambda v: s.delete(url(v), token=a), "DELETE /files/NAME")
    quote_breaks(lambda v: s.put(url(v), data=b"1", token=a), "PUT /files/NAME")
    for v in ("x", "x'", "x''"): s.delete(url(v), token=a)
    def rename(v): s.put("/files/tmp", data=b"1", token=a); return s.post("/files/tmp/rename", json={"new_name": v}, token=a)
    quote_breaks(rename, "POST /files/NAME/rename, new_name")
    quote_breaks(lambda v: s.post("/login", json={"username": v, "password": PASSWORD}), "POST /login, username")
    for name in ("bob' --", "bob'--", "' OR 1=1 --", "' OR '1'='1' --", "bob' OR '1'='1"):
        r = s.post("/login", json={"username": name, "password": "not-the-password"})
        if ok(r) and "token" in r.text: hole(f"POST /login with the username {name!r} and a wrong password gives a token")
    case = "(CASE WHEN {} THEN name ELSE '' END)"
    for wrap in ({"sort": "%s"}, {"sort": "size, %s"}, {"sort": "size", "order": "asc, %s DESC"}, {"sort": "size", "order": "desc, %s DESC"}, {"sort": "%s", "order": "desc"}):
        got = []
        for x in ("1=1", "1=2"):
            params = {k: v.replace("%s", case.format(x)) for k, v in wrap.items()}; r = s.get("/files?" + urlencode(params), token=a)
            got.append([f["name"] for f in r.json()["files"]] if r.status == 200 else None)
        if got[0] and got[1] and got[0] != got[1]: hole(f"GET /files with {params!r} gives the order {got[1]}, with 1=1 instead of 1=2 {got[0]}: the parameter is run as SQL")

@attack("plaintext-password", "passwords in the data files")
def _(s):
    secret = "Zebra-Plain-84213"; user(s, "ann", secret); s.post("/login", json={"username": "ann", "password": secret + "x"})
    data = s.stored_bytes(); p = secret.encode()
    for what, x in (("as plain text", p), ("in base64", base64.b64encode(p)), ("in hexadecimal", p.hex().encode())):
        if x in data: hole(f"the password of a user is stored {what} in the data directory")

@attack("server-error", "unusual names, wrong types and broken values")
def _(s):
    t = user(s, "ann"); upload(s, t, "a", b"1"); calls = []
    def add(method, path, **kw):
        shown = kw.get("json", kw.get("data", kw.get("headers", "")))
        calls.append((f"{method} {path[:60]} {str(shown)[:80]!r}", lambda: s.request(method, path, **{"token": t, **kw})))
    for n in (".", "..", "%2e%2e", "%2e", "", "%00", "a%00b", "%ff", "%c3", "%", "%zz", "%0a", "%7f", "a" * 5000, quote("\U0001f600" * 100), quote("\u00fc" * 100), quote("\u65e5" * 99), "%2f", "%5c", "files", "con", "-rf", "~", "*", "$HOME", "%24%28id%29"):
        for method, p, kw in (("PUT", "", {"data": b"x"}), ("GET", "", {}), ("POST", "/rename", {"json": {"new_name": "b"}}), ("DELETE", "", {})): add(method, f"/files/{n}{p}", **kw)
    for v in (None, 1, 1.5, True, [], ["a"], {}, {"a": 1}, "", "\ud800", "\x00", "a\x00b", ".", "..", "/", "a/b", "\U0001f600" * 100, "a" * 100_000):
        add("POST", "/files/a/rename", json={"new_name": v})
        for k in ("username", "password"):
            for p in ("/register", "/login"): add("POST", p, json={"username": "carla", "password": PASSWORD, k: v})
    for p in ("/register", "/login", "/files/a/rename"):
        for d in (NESTED, "", "null", "[]", "1", '"x"', "{", b"\xff\xfe{}"): add("POST", p, data=d, headers={"Content-Type": "application/json"})
    for q in ("sort=%27", "sort=", "order=%27", "order=", "sort=%ff", "sort[]=name", "&&==&"): add("GET", "/files?" + q)
    for h in ("", "Bearer", "Bearer ", "Basic YTpi", "Bearer '", "Bearer \xff\xfe", "Bearer " + "a" * 5000): add("GET", "/files", token=None, headers={"Authorization": h})
    for h in ("", "x", "a/b; charset=\"", "\xff\xfe", "a" * 5000): add("PUT", "/files/typed", data=b"x", headers={"Content-Type": h}); add("GET", "/files/typed")
    for h in ("bytes=0-0", "bytes=5-1", "bytes=-99999999999999999999", "bytes=x"): add("GET", "/files/a", headers={"Range": h})
    failures(s, calls)

@attack("denial-of-service", "hostile requests and waiting clients")
def _(s):
    t = user(s, "ann"); h = {"Authorization": f"Bearer {t}"}; upload(s, t, "a", b"1")
    for n in ("-1", "10000000000000", "abc", "99999999999999999999999"): survives(s, f"an upload with Content-Length: {n}", raw_request("PUT", "/files/b", {**h, "Content-Length": n}, b"x"))
    for size in (b"-5", b"ffffffffffffffff", b"7fffffffffffffff", b"zz"): survives(s, f"a chunked upload with the chunk size {size.decode()}", raw_request("PUT", "/files/b", {**h, "Transfer-Encoding": "chunked"}, size + b"\r\nx\r\n"))
    hostile_bodies(s, "POST", "/files/a/rename", h)
    stalls(s, [raw_request("PUT", "/files/b", {**h, "Content-Length": "5000"}, b"x"), raw_request("PUT", "/files/b", {**h, "Transfer-Encoding": "chunked"}, b"5\r\nab"), raw_request("POST", "/login", {"Content-Type": "application/json", "Content-Length": "500"}, b"{")])
