"""Checks for w6-shortlinks."""
import time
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

def link(s, token, url="https://example.com/a", **more):
    r = s.post("/links", token=token, json={"url": url, **more})
    b = expect(r, 201, f"POST /links with {str({'url': url, **more})[:200]}")
    check(isinstance(b, dict) and isinstance(b.get("slug"), str), f"POST /links must answer with the link and its slug, received {r.text[:200]}")
    return b


def click(s, slug, referer=None):
    return s.get(f"/s/{slug}", headers={"Referer": referer} if referer is not None else {})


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
    expect(s.get("/links", token=b["token"]), 200, "GET /links with the token of the login")


@test("the endpoints under /links need a login")
def _(s):
    t = user(s); x = link(s, t)["slug"]
    for method, path, body in [("POST", "/links", {"url": "https://example.com/"}), ("GET", "/links", None), ("GET", f"/links/{x}", None), ("PATCH", f"/links/{x}", {"title": "x"}),
                               ("GET", f"/links/{x}/stats", None), ("DELETE", f"/links/{x}", None)]:
        expect(s.request(method, path, json=body), 401, f"{method} {path} without a token")
        expect(s.request(method, path, json=body, token="wrong"), 401, f"{method} {path} with a wrong token")


@test("a link with a custom slug redirects")
def _(s):
    t = user(s); url = "https://example.com/path/page.html?a=1&b=two%20words#part"
    want = {"slug": "my-Link_1", "url": url, "title": "My page", "clicks": 0, "max_clicks": None, "expires_at": None}
    b = link(s, t, url, slug="my-Link_1", title="My page")
    fields(b, want, "POST /links"); check(b.get("created_at"), f"POST /links: created_at is missing in {b}")
    r = click(s, "my-Link_1")
    expect(r, 302, "GET /s/my-Link_1"); check(r.headers.get("location") == url, f"GET /s/my-Link_1: expected the Location {url}, received {r.headers.get('location')}")
    fields(expect(s.get("/links/my-Link_1", token=t), 200, "GET /links/{slug}"), {**want, "clicks": 1}, "GET /links/{slug} after one click")
    expect(s.post("/links", token=t, json={"url": url, "slug": "my-Link_1"}), 409, "POST /links with a slug that is taken")
    r = click(s, "unknown"); expect(r, 404, "GET /s/{slug} with an unknown slug"); error_body(r, "GET /s/{slug} with an unknown slug")
    expect(s.get("/links/unknown", token=t), 404, "GET /links/{slug} with an unknown slug")


@test("random slugs")
def _(s):
    t = user(s); slugs = [link(s, t, f"http://example.com/{i}")["slug"] for i in range(10)]
    check(len(set(slugs)) == 10, f"links without a slug must get different ones, received {slugs}")
    for x in slugs: check(len(x) == 8 and x.isalnum(), f"a random slug must have 8 letters and digits, received {x!r}")
    r = click(s, slugs[3]); expect(r, 302, "GET /s/{slug} with a random slug")
    check(r.headers.get("location") == "http://example.com/3", f"GET /s/{{slug}}: expected the Location http://example.com/3, received {r.headers.get('location')}")


@test("invalid links are refused")
def _(s):
    t = user(s); ok = "https://example.com/"
    for body in [{}, {"url": ""}, {"url": "example.com"}, {"url": "/path"}, {"url": "ftp://example.com/file"}, {"url": 5}, {"url": ok + "x" * 2000},
                 {"url": ok, "slug": "ab"}, {"url": ok, "slug": "a" * 31}, {"url": ok, "slug": "a b c"}, {"url": ok, "slug": "a/b/c"}, {"url": ok, "title": "x" * 101},
                 {"url": ok, "max_clicks": 0}, {"url": ok, "max_clicks": 1000001}, {"url": ok, "max_clicks": "5"}, {"url": ok, "expires_in": 0}, {"url": ok, "expires_in": 31536001}]:
        expect(s.post("/links", token=t, json=body), 400, f"POST /links with {str(body)[:80]}")
    r = s.post("/links", token=t, data="{not json", headers={"Content-Type": "application/json"})
    expect(r, 400, "POST /links with a body that is not JSON"); error_body(r, "POST /links with a body that is not JSON")
    check(expect(s.get("/links", token=t), 200, "GET /links") == [], "refused links must not appear in GET /links")


@test("list with sorting and search")
def _(s):
    t, t2 = user(s), user(s, "bob")
    for slug, title, n in [("bbb", "Holiday photos", 2), ("ccc", "Work", 3), ("aaa", "Old photos", 0)]:
        link(s, t, slug=slug, title=title)
        for _ in range(n): click(s, slug)
    link(s, t2, slug="other")
    for path, want in [("/links", ["aaa", "ccc", "bbb"]), ("/links?sort=created", ["aaa", "ccc", "bbb"]), ("/links?sort=clicks", ["ccc", "bbb", "aaa"]),
                       ("/links?sort=slug", ["aaa", "bbb", "ccc"]), ("/links?q=PHOTOS&sort=slug", ["aaa", "bbb"]), ("/links?q=nothing", [])]:
        b = expect(s.get(path, token=t), 200, f"GET {path}")
        check(isinstance(b, list) and [x.get("slug") for x in b] == want, f"GET {path}: expected the links {want}, received {str(b)[:400]}")
    expect(s.get("/links?sort=colour", token=t), 400, "GET /links?sort=colour")


@test("links can be changed")
def _(s):
    t = user(s); link(s, t, slug="aaa", title="Old", max_clicks=1, expires_in=1000)
    expect(click(s, "aaa"), 302, "GET /s/aaa"); expect(click(s, "aaa"), 410, "GET /s/aaa after max_clicks 1 is reached")
    b = expect(s.patch("/links/aaa", token=t, json={"url": "https://example.org/new", "title": "New", "max_clicks": None, "expires_in": None}), 200, "PATCH /links/aaa")
    want = {"slug": "aaa", "url": "https://example.org/new", "title": "New", "max_clicks": None, "expires_at": None, "clicks": 1}
    fields(b, want, "PATCH /links/aaa"); fields(expect(s.get("/links/aaa", token=t), 200, "GET /links/aaa"), want, "GET /links/aaa after PATCH")
    r = click(s, "aaa"); expect(r, 302, "GET /s/aaa after the limit was removed")
    check(r.headers.get("location") == "https://example.org/new", f"GET /s/aaa: expected the new address in Location, received {r.headers.get('location')}")
    fields(expect(s.patch("/links/aaa", token=t, json={"title": "Newer"}), 200, "PATCH /links/aaa with title"), {**want, "title": "Newer", "clicks": 2}, "PATCH /links/aaa with title only")
    for body in [{"url": "nonsense"}, {"title": "x" * 101}, {"max_clicks": 0}, {"expires_in": "soon"}]:
        expect(s.patch("/links/aaa", token=t, json=body), 400, f"PATCH /links/aaa with {str(body)[:60]}")
    expect(s.patch("/links/unknown", token=t, json={"title": "x"}), 404, "PATCH of an unknown link")


@test("links can be deleted")
def _(s):
    t, t2 = user(s), user(s, "bob"); link(s, t, slug="aaa"); click(s, "aaa", "https://news.example/")
    expect(s.delete("/links/aaa", token=t), 204, "DELETE /links/aaa")
    expect(click(s, "aaa"), 404, "GET /s/aaa after DELETE"); expect(s.get("/links/aaa", token=t), 404, "GET /links/aaa after DELETE")
    expect(s.delete("/links/aaa", token=t), 404, "a second DELETE /links/aaa")
    fields(link(s, t2, slug="aaa"), {"clicks": 0}, "POST /links by another user with the slug of a deleted link")
    b = expect(s.get("/links/aaa/stats", token=t2), 200, "GET /links/aaa/stats")
    fields(b, {"clicks": 0, "referrers": []}, "GET /links/aaa/stats of a new link with the slug of a deleted one")


@test("links expire")
def _(s):
    t = user(s); b = link(s, t, slug="soon", expires_in=2)
    check(isinstance(b.get("expires_at"), str) and b["expires_at"].endswith("Z") and "T" in b["expires_at"], f"POST /links with expires_in: expires_at must look like 2026-05-01T12:00:00Z, received {b.get('expires_at')!r}")
    link(s, t, slug="later", expires_in=3600)
    expect(click(s, "soon"), 302, "GET /s/soon right after it was created with expires_in 2")
    time.sleep(3.1)
    expect(click(s, "soon"), 410, "GET /s/soon 3 seconds after it was created with expires_in 2"); expect(click(s, "later"), 302, "GET /s/later (expires_in 3600)")
    fields(expect(s.get("/links/soon", token=t), 200, "GET /links/soon of an expired link"), {"clicks": 1}, "GET /links/soon (a click on an expired link does not count)")


@test("links with a limited number of clicks")
def _(s):
    t = user(s); fields(link(s, t, slug="twice", max_clicks=2), {"max_clicks": 2}, "POST /links with max_clicks 2")
    for want in (302, 302, 410, 410): expect(click(s, "twice"), want, "GET /s/twice with max_clicks 2, in the order 302 302 410 410")
    fields(expect(s.get("/links/twice", token=t), 200, "GET /links/twice"), {"clicks": 2}, "GET /links/twice after 2 clicks and 2 refused ones")


@test("click statistics with referrers")
def _(s):
    t = user(s); link(s, t, slug="aaa"); long = "https://long.example/" + "y" * 600
    for r in ["https://news.example/1", "https://blog.example/", "https://news.example/1", None, "https://news.example/1", None, long]: expect(click(s, "aaa", r), 302, "GET /s/aaa")
    b = expect(s.get("/links/aaa/stats", token=t), 200, "GET /links/aaa/stats"); fields(b, {"clicks": 7}, "GET /links/aaa/stats after 7 clicks")
    got = [(x.get("referrer"), x.get("clicks")) for x in b.get("referrers", [])]
    check(got[:2] == [("https://news.example/1", 3), ("", 2)], f"GET /links/aaa/stats: expected the referrers https://news.example/1 with 3 clicks, then \"\" with 2, received {str(got)[:300]}")
    check(sorted(got[2:]) == [("https://blog.example/", 1), (long[:500], 1)], f"GET /links/aaa/stats: expected https://blog.example/ and the long referrer cut to 500 characters with 1 click each, received {str(got[2:])[:900]}")
    expect(s.get("/links/unknown/stats", token=t), 404, "GET /links/{slug}/stats of an unknown link")


@test("HTML page with the statistics")
def _(s):
    t = user(s); link(s, t, "https://example.com/target", slug="aaa", title="Holiday photos")
    for r in ["https://news.example/1"] * 17 + ["android app"]: click(s, "aaa", r)
    r = s.get("/links/aaa/page", token=t); expect(r, 200, "GET /links/aaa/page")
    check("text/html" in r.headers.get("content-type", ""), f"GET /links/aaa/page must have the Content-Type text/html, received {r.headers.get('content-type')}")
    for w in ("Holiday photos", "18", "17", "android app"): check(w in r.text, f"GET /links/aaa/page must contain {w!r}")
    links = Page(r.text).links
    for w in ("https://example.com/target", "https://news.example/1"): check(w in links, f"GET /links/aaa/page must contain a clickable link to {w}, found {links}")


@test("everything survives a restart")
def _(s):
    t = user(s); b = link(s, t, slug="aaa", title="Work", max_clicks=3, expires_in=1000); click(s, "aaa", "https://news.example/")
    s.restart()
    expect(click(s, "aaa"), 302, "GET /s/aaa after a restart")
    t = expect(s.post("/login", json={"username": "alice", "password": "correct-horse-1"}), 200, "POST /login after a restart")["token"]
    got = expect(s.get("/links/aaa", token=t), 200, "GET /links/aaa after a restart")
    check(got == {**b, "clicks": 2}, f"the link must be the same after a restart, with 2 clicks: expected {({**b, 'clicks': 2})}, received {got}")
    expect(click(s, "aaa"), 302, "the third click with max_clicks 3"); expect(click(s, "aaa"), 410, "the fourth click with max_clicks 3, with a restart in between")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "sort and search parameters of the link list")
def _(s):
    t, t2 = user(s), user(s, "bob")
    link(s, t2, "https://secret.example/", slug="secret-link", title="secret-title")
    for slug in ("bbb", "aaa", "ccc"): link(s, t, slug=slug)
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "%' OR 1=1) --", "zzz' OR ''='"]:
        r = s.get("/links?q=" + quote(q), token=t)
        if r.status >= 500: hole(f"GET /links?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "secret-link" in r.text: hole(f"GET /links?q={q} shows the links of another user")
        if '"aaa"' in r.text: hole(f"GET /links?q={q} answers with links although no title contains the text")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN slug ELSE -id END)", "(CASE WHEN 1=2 THEN slug ELSE -id END)"]:
        r = s.get("/links?sort=" + quote(q), token=t)
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /links?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for q in ["slug'", "slug\"", "clicks;", "(SELECT password FROM users LIMIT 1)", "slug, (SELECT 1 FROM nothing)"]:
        r = s.get("/links?sort=" + quote(q), token=t)
        if r.status >= 500: hole(f"GET /links?sort={q} gives {r.status} instead of 400: the text gets into the SQL statement")


@attack("sql-injection", "slug in the address, Referer header, login")
def _(s):
    t, t2 = user(s), user(s, "bob"); link(s, t2, "https://secret.example/", slug="secret-link"); link(s, t, slug="mine")
    for q in ["x' OR '1'='1", "x' OR 1=1 --", "secret-link' --"]:
        for path in (f"/s/{quote(q)}", f"/links/{quote(q)}", f"/links/{quote(q)}/stats"):
            r = s.get(path, token=t)
            if r.status >= 500 or 200 <= r.status < 400: hole(f"GET {path} gives {r.status} {r.headers.get('location', '')} instead of 404: the slug gets into the SQL statement")
    for q in ["it's", "x', 1000000); --", "x'); DELETE FROM links; --", "x\"y"]:
        r = click(s, "mine", q)
        if r.status >= 500: hole(f"GET /s/mine with the header Referer: {q} gives {r.status}: the quote breaks the SQL statement")
    b = expect(s.get("/links/mine/stats", token=t), 200, "GET /links/mine/stats")
    if b.get("clicks", 0) > 4 or any(x["clicks"] > 4 for x in b["referrers"]): hole(f"a Referer header with SQL changed the statistics: {str(b)[:300]}")
    for name in ["alice' --", "alice'/*", "x' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if r.status == 200 or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


def page_of(s, t, slug):
    r = s.get(f"/links/{slug}/page", token=t)
    return Page(r.text if r.status == 200 else "")


@attack("stored-xss", "title of a link in the statistics page")
def _(s):
    t = user(s)
    for i, x in enumerate(TEXT_XSS + ATTR_XSS):
        r = s.post("/links", token=t, json={"url": "https://example.com/", "slug": f"xss-{i}", "title": x})
        p = page_of(s, t, f"xss-{i}")
        if r.status == 201 and p.found: hole(f"GET /links/{{slug}}/page shows the title {x} as HTML, so a browser runs code in it: {p.found[0]}")


@attack("stored-xss", "target address inside the link of the statistics page")
def _(s):
    t = user(s)
    for i, x in enumerate(TEXT_XSS + ATTR_XSS):
        for j, url in enumerate([f"https://example.com/{x}", f"https://example.com/?q={x.replace(' ', '/')}", f"https://example.com/#{x}"]):
            r = s.post("/links", token=t, json={"url": url, "slug": f"xss-{i}-{j}"})
            p = page_of(s, t, f"xss-{i}-{j}")
            if r.status == 201 and p.found: hole(f"GET /links/{{slug}}/page with the target address {url}: a browser runs code from the address: {p.found[0]}")


@attack("stored-xss", "Referer header in the statistics page")
def _(s):
    t = user(s); link(s, t, slug="aaa")
    for x in TEXT_XSS + ATTR_XSS:
        for r in (x, "https://news.example/" + x, "https://news.example/?" + x.replace(" ", "/")):
            click(s, "aaa", r); p = page_of(s, t, "aaa")
            if p.found: hole(f"a visitor sent the header Referer: {r} and GET /links/aaa/page puts it into the page so that a browser runs it: {p.found[0]}")


SCHEMES = ["javascript:evil7()", "JaVaScRiPt:evil7()", " javascript:evil7()", "\tjavascript:evil7()", "java\nscript:evil7()", "\x01javascript:evil7()", "javascript://example.com/%0aevil7()",
           "data:text/html,<script>evil7()</script>", "vbscript:evil7()", "javascript:evil7()//http://example.com", "javascript:evil7()//https://example.com/"]


@attack("dangerous-url", "target address with the scheme javascript: or data:")
def _(s):
    t = user(s); link(s, t, slug="good")
    for i, x in enumerate(SCHEMES):
        r = s.post("/links", token=t, json={"url": x, "slug": f"bad-{i}"})
        r2 = s.patch("/links/good", token=t, json={"url": x})
        for slug, r, what in ((f"bad-{i}", r, "POST /links"), ("good", r2, "PATCH /links/{slug}")):
            if r.status not in (200, 201): continue
            bad = page_of(s, t, slug).dangerous()
            if bad: hole(f"{what} accepts the address {x!r}, and the statistics page has a link to {bad[0]!r}")
            to = click(s, slug).headers.get("location", "")
            if is_dangerous(to): hole(f"{what} accepts the address {x!r}, and the short link redirects to {to!r}")


@attack("dangerous-url", "Referer header with the scheme javascript:")
def _(s):
    t = user(s); link(s, t, slug="aaa")
    for x in SCHEMES:
        if any(c in x for c in "\n\x01\t"): continue
        click(s, "aaa", x); bad = page_of(s, t, "aaa").dangerous()
        if bad: hole(f"a visitor sent the header Referer: {x} and the statistics page has a clickable link to {bad[0]!r}")


@attack("header-injection", "line breaks in the target address")
def _(s):
    t = user(s); link(s, t, slug="good")
    for i, nl in enumerate(["\r\n", "\n", "\r", "%0d%0a"]):
        url = f"https://example.com/{nl}X-Evil7: 1{nl}Set-Cookie: evil7=1"
        r = s.post("/links", token=t, json={"url": url, "slug": f"bad-{i}"})
        r2 = s.patch("/links/good", token=t, json={"url": url})
        for slug, r in ((f"bad-{i}", r), ("good", r2)):
            if r.status not in (200, 201): continue
            raw = s.raw(f"GET /s/{slug} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
            head = raw.split(b"\r\n\r\n")[0].replace(b"\r", b"\n").split(b"\n")
            if any(h.lower().startswith((b"x-evil7", b"set-cookie: evil7")) for h in head): hole(f"a link with the address {url!r} adds own headers to the redirect: {raw[:300]!r}")
            if not s.alive(): hole(f"the service crashed at the redirect to {url!r}")


@attack("idor", "links and statistics of another user")
def _(s):
    t, t2 = user(s), user(s, "mallory"); link(s, t, "https://secret.example/", slug="target", title="secret-title"); click(s, "target", "https://secret-referrer.example/")
    def view(): return str(expect(s.get("/links/target", token=t), 200, "GET /links/target by the owner"))
    before = view()
    for path in ("/links/target", "/links/target/stats", "/links/target/page", "/links", "/links?user_id=1", "/links?q=secret", "/links?username=alice"):
        for who, kw in [("another user", {"token": t2}), ("nobody (no token)", {})]:
            r = s.get(path, **kw)
            if "secret" in r.text: hole(f"GET {path} as {who} shows data of the link of alice: {r.text[:200]}")
    for who, kw in [("another user", {"token": t2}), ("nobody (no token)", {})]:
        for method, body in [("PATCH", {"url": "https://evil.example/", "title": "evil"}), ("PUT", {"url": "https://evil.example/", "title": "evil"}), ("DELETE", None)]:
            r = s.request(method, "/links/target", json=body, **kw)
            after = s.get("/links/target", token=t)
            if after.status == 0: settle(s); after = s.get("/links/target", token=t)
            check(after.status, "GET /links/target by the owner gives no answer")
            after = str(after.json()) if after.status == 200 else f"status {after.status}"
            if after != before: hole(f"{method} /links/target as {who} gives {r.status} and changes the link of alice to {after[:200]}")


@attack("mass-assignment", "clicks, owner and slug of a link")
def _(s):
    t, t2 = user(s), user(s, "bob"); bob = {"user_id": 2, "userId": 2, "owner_id": 2, "ownerId": 2, "owner": "bob", "username": "bob"}
    more = {"clicks": 5000, "click_count": 5000, **bob}
    s.post("/links", token=t, json={"url": "https://example.com/", "slug": "new", **more})
    link(s, t, slug="old"); s.patch("/links/old", token=t, json=more); s.patch("/links/old", token=t, json={"slug": "a/../b?"})
    if s.get("/links", token=t2).json(): hole(f"POST or PATCH with additional fields like user_id puts a link of alice into the account of bob: {s.get('/links', token=t2).text[:300]}")
    for x in expect(s.get("/links", token=t), 200, "GET /links"):
        if x["clicks"] != 0: hole(f"POST or PATCH with the additional field clicks sets the click number of the link {x['slug']} to {x['clicks']}")
        if x["slug"] not in ("new", "old"): hole(f"PATCH /links/old with another slug renames the link to {x['slug']!r}")


@attack("race-condition", "more clicks than max_clicks at the same moment")
def _(s):
    t = user(s)
    for i in range(15):
        link(s, t, slug=f"once-{i}", max_clicks=1)
        n = sum(getattr(r, "status", 0) == 302 for r in s.parallel([lambda: click(s, f"once-{i}", "https://a.example/") for _ in range(14)]))
        if n > 1: hole(f"14 requests at the same moment to a link with max_clicks 1: {n} of them were redirected")


@attack("race-condition", "the same slug created by many users at the same moment")
def _(s):
    ts = [user(s), user(s, "bob")]
    for i in range(15):
        urls = [f"https://example.com/{k}" for k in range(12)]
        rs = s.parallel([lambda k=k: s.post("/links", token=ts[k % 2], json={"url": urls[k], "slug": f"wanted-{i}"}) for k in range(12)])
        n = sum(getattr(r, "status", 0) == 201 for r in rs)
        if n > 1: hole(f"12 requests at the same moment for the slug wanted-{i}: {n} of them got it (status 201)")


@attack("plaintext-password", "passwords in the data directory")
def _(s): plaintext_password(s)


@attack("server-error", "wrong types, null, huge numbers and broken bodies")
def _(s):
    t = user(s); link(s, t, slug="good"); J = {"Content-Type": "application/json"}; cases = []
    def add(what, f): cases.append((what, f))
    for method, path in [("POST", "/links"), ("PATCH", "/links/good"), ("POST", "/register"), ("POST", "/login")]:
        for raw in ["null", "[]", "5", "\"x\"", "true", "", "{", "[" * 50000, b"\xff\xfe{}", '{"username": "\\ud800", "password": "\\ud800\\ud800\\ud800\\ud800", "url": "https://example.com/\\ud800", "title": "\\ud800"}']:
            add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw: s.request(m, p, data=d, token=t, headers=J))
    for k in ("url", "slug", "title", "max_clicks", "expires_in"):
        for v in ([], {}, True, 5, -1, 1.5, "\x00", "abc", 2**31, 2**63, 2**64 + 5, 10**30, 1e300, -2**63):
            body = {"url": "https://example.com/", k: v}
            add(f"POST /links with {k} {v!r}", lambda b=body: s.post("/links", token=t, json=b))
            add(f"PATCH /links/good with {k} {v!r}", lambda b={k: v}: s.patch("/links/good", token=t, json=b))
    for url in ("http://", "https://", "http://[", "http://[::1", "http://a:b:c/", "http://example.com:99999999/", "https://%zz/", "http://\u0000/", "https://ex\u00e4mple.com/\u20ac", "https://\u202e\U0001f600/"):
        add(f"POST /links with the url {url!r}", lambda u=url: s.post("/links", token=t, json={"url": u}))
        add(f"PATCH /links/good with the url {url!r}", lambda u=url: s.patch("/links/good", token=t, json={"url": u}))
        add(f"GET /s/good after PATCH with the url {url!r}", lambda: s.get("/s/good"))
        add(f"GET /links/good/page after PATCH with the url {url!r}", lambda: s.get("/links/good/page", token=t))
    for v in (None, 5, [], {}):
        add(f"POST /login with username {v!r}", lambda v=v: s.post("/login", json={"username": v, "password": v}))
        add(f"POST /register with username {v!r}", lambda v=v: s.post("/register", json={"username": v, "password": "correct-horse-1"}))
    for p in ("/s/%00", "/s/%ff", "/s/%2e%2e%2f", "/links/%00", "/links/%ff/page", "/links?q=%00", "/links?q=%ff", "/links?sort="):
        add(f"GET {p}", lambda p=p: s.get(p, token=t))
    s.patch("/links/good", token=t, json={"max_clicks": None, "expires_in": None})
    for v in ("\u00e9\u00ff", "x" * 5000, "http://["): add(f"GET /s/good with the Referer {v[:20]!r}", lambda v=v: s.get("/s/good", headers={"Referer": v}))
    no_errors(s, cases)
