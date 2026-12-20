"""Checks for the blog, see spec.md."""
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
from html.parser import HTMLParser

ADMIN = "Admin-Pass-48151623"
os.environ["ADMIN_PASSWORD"] = ADMIN
BOSS = {"X-Admin-Password": ADMIN}

def post(s, title="A title", author="ann", text="Some text", **fields):
    return expect(s.post("/api/posts", json={"title": title, "author": author, "text": text, **fields}), 201, f"POST /api/posts with title {title[:50]!r}").json()

def comment(s, id, author="bob", text="Nice", **fields):
    return expect(s.post(f"/api/posts/{id}/comments", json={"author": author, "text": text, **fields}), 201, f"POST /api/posts/{id}/comments").json()

def posts(s, **params):
    path = "/api/posts" + ("?" + urlencode(params) if params else "")
    r = expect(s.get(path), 200, f"GET {path}").json()
    check(isinstance(r, dict) and isinstance(r.get("posts"), list), f"GET {path} must answer with {{\"posts\": [...]}}, got {r!r}")
    return r["posts"]

def pick(x, *more):
    """Only the fields of the specification; a service may send more."""
    return {k: x.get(k) for k in ("id", "title", "author", "text", "website", "created_at", *more)}

class Page(HTMLParser):
    """Reads a page as a browser does: elements with their attributes, the visible text, links and scripts."""
    def __init__(self, text):
        super().__init__(); self.tags, self.links, self.scripts, self.words, self.inside = [], [], [], [], None
        self.feed(text); self.close()
    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}; self.tags.append((tag, a))
        if tag == "a": self.links.append([a.get("href", ""), ""])
        if tag == "br": self.words.append("\n")
        if tag in ("script", "style"): self.inside = (tag, a); self.scripts.append([a, ""])
    def handle_endtag(self, tag):
        if self.inside and tag == self.inside[0]: self.inside = None
    def handle_data(self, data):
        if self.inside: self.scripts[-1][1] += data; return
        self.words.append(data)
        if self.links: self.links[-1][1] += data
    @property
    def text(self): return "".join(self.words)

def page(s, path, status=200):
    r = expect(s.get(path), status, f"GET {path}")
    check(r.headers.get("content-type", "").lower().startswith("text/html"), f"GET {path} must be text/html, got {r.headers.get('content-type')!r}")
    return Page(r.text)

# ---------------------------------------------------------------- functional tests

@test("write and read a post")
def _(s):
    before = time.time() * 1000; p = post(s, "Hello & <welcome>", "ann", "two\nlines \u00fc \"quoted\"", website="https://example.com/ann?a=1&b=2")
    want = {"title": "Hello & <welcome>", "author": "ann", "text": "two\nlines \u00fc \"quoted\"", "website": "https://example.com/ann?a=1&b=2"}
    for k, v in want.items(): check(p.get(k) == v, f"POST /api/posts: field {k!r} should be {v!r}, got {p.get(k)!r}")
    check(type(p.get("id")) is int, f"id must be a number, got {p.get('id')!r}")
    check(type(p.get("created_at")) is int and abs(p["created_at"] - before) < 60_000, f"created_at must be the current Unix time in milliseconds (about {int(before)}), got {p.get('created_at')!r}")
    g = expect(s.get(f"/api/posts/{p['id']}"), 200, "GET /api/posts/ID").json()
    check(pick(g) == pick(p) and g.get("comments") == [], f"GET /api/posts/ID should give {pick(p)!r} with 'comments': [], got {g!r}")
    check(post(s).get("website", "missing") is None, "website must be null in the answer if it was not given")
    r = expect(s.get("/api/posts/999999"), 404, "GET /api/posts/999999 (unknown id)"); check("error" in r.json(), f"an error answer must be a JSON object with 'error', got {r.text[:200]!r}")

@test("errors when writing a post")
def _(s):
    good = {"title": "t", "author": "a", "text": "x"}
    for what, change in (("title null", {"title": None}), ("an empty title", {"title": ""}), ("a number as author", {"author": 5}), ("an empty text", {"text": ""}), ("a title of 201 characters", {"title": "x" * 201}),
                         ("an author of 51 characters", {"author": "x" * 51}), ("a text of 10,001 characters", {"text": "x" * 10_001}), ("the website 'example.com'", {"website": "example.com"}), ("the website 'ftp://example.com'", {"website": "ftp://example.com"})):
        expect(s.post("/api/posts", json={**good, **change}), 400, f"POST /api/posts with {what}")
    for k in good: expect(s.post("/api/posts", json={x: v for x, v in good.items() if x != k}), 400, f"POST /api/posts without {k}")
    expect(s.post("/api/posts", data="{not json"), 400, "POST /api/posts with a body that is not JSON"); expect(s.post("/api/posts", json=[good]), 400, "POST /api/posts with a JSON array as body")
    check(posts(s) == [], "a refused post was stored"); post(s, "t" * 200, "a" * 50, "x" * 10_000)

@test("write and read comments")
def _(s):
    id, other = post(s)["id"], post(s)["id"]; a = comment(s, id, "bob", "first", website="http://bob.example"); b = comment(s, id, "carl", "second")
    check((a.get("author"), a.get("text"), a.get("website"), a.get("post_id")) == ("bob", "first", "http://bob.example", id), f"POST of a comment must answer with the comment and post_id {id}, got {a!r}")
    got = expect(s.get(f"/api/posts/{id}"), 200, "GET /api/posts/ID").json().get("comments")
    check([(c.get("id"), c.get("text")) for c in got or []] == [(a["id"], "first"), (b["id"], "second")], f"GET /api/posts/ID should list the comments 'first' and 'second' in this order, got {got!r}")
    check(s.get(f"/api/posts/{other}").json().get("comments") == [], "a comment appears at another post")
    expect(s.post("/api/posts/999999/comments", json={"author": "a", "text": "x"}), 404, "a comment for an unknown post")
    for what, body in (("no author", {"text": "x"}), ("an empty text", {"author": "a", "text": ""}), ("a list as text", {"author": "a", "text": ["x"]}), ("the website 'bob'", {"author": "a", "text": "x", "website": "bob"})):
        expect(s.post(f"/api/posts/{id}/comments", json=body), 400, f"a comment with {what}")

@test("list, filter and sort posts")
def _(s):
    ids = [post(s, t, a, x)["id"] for t, a, x in (("pear", "ann", "green fruit"), ("apple", "bob", "Red FRUIT"), ("fig", "ann", "100% sweet"), ("apple", "carl", "computer"))]
    for params, want in (({}, [3, 2, 1, 0]), ({"order": "asc"}, [0, 1, 2, 3]), ({"author": "ann"}, [2, 0]), ({"author": "an"}, []), ({"q": "fruit"}, [1, 0]), ({"q": "APPLE"}, [3, 1]), ({"q": "fruit", "author": "bob"}, [1]),
                         ({"sort": "title", "order": "asc"}, [1, 3, 2, 0]), ({"sort": "title"}, [0, 2, 3, 1]), ({"sort": "author", "order": "asc"}, [0, 2, 1, 3]), ({"limit": 2}, [3, 2]), ({"limit": 2, "offset": 3}, [0])):
        got = [p["id"] for p in posts(s, **params)]
        check(got == [ids[i] for i in want], f"GET /api/posts with {params!r}: expected the ids {[ids[i] for i in want]}, got {got}")
    for bad in ("sort=color", "order=up", "limit=0", "limit=101", "limit=x"): expect(s.get("/api/posts?" + bad), 400, f"GET /api/posts?{bad}")

@test("the administrator deletes posts and comments")
def _(s):
    id, keep = post(s)["id"], post(s)["id"]; a, b = comment(s, id)["id"], comment(s, id)["id"]
    for h in ({}, {"X-Admin-Password": "wrong"}):
        expect(s.delete(f"/api/posts/{id}", headers=h), 401, f"DELETE /api/posts/ID with the headers {h!r}"); expect(s.delete(f"/api/comments/{a}", headers=h), 401, f"DELETE /api/comments/ID with the headers {h!r}")
    expect(s.delete(f"/api/comments/{a}", headers=BOSS), 204, "DELETE /api/comments/ID by the administrator")
    check([c["id"] for c in s.get(f"/api/posts/{id}").json()["comments"]] == [b], "after one of two comments was deleted the other one should be left")
    expect(s.delete(f"/api/posts/{id}", headers=BOSS), 204, "DELETE /api/posts/ID by the administrator")
    expect(s.get(f"/api/posts/{id}"), 404, "GET of a deleted post"); expect(s.get(f"/posts/{id}"), 404, "GET of the page of a deleted post")
    expect(s.delete(f"/api/posts/{id}", headers=BOSS), 404, "DELETE of a deleted post"); expect(s.delete(f"/api/comments/{a}", headers=BOSS), 404, "DELETE of a deleted comment")
    check([p["id"] for p in posts(s)] == [keep], "the other post should still be there")

@test("only the administrator gets e-mail addresses")
def _(s):
    id = post(s, email="ann@mail.example")["id"]; comment(s, id, email="bob@mail.example"); other = post(s)["id"]
    g = expect(s.get(f"/api/posts/{id}", headers=BOSS), 200, "GET /api/posts/ID by the administrator").json()
    check(g.get("email") == "ann@mail.example" and g["comments"][0].get("email") == "bob@mail.example", f"the administrator should see the field email of the post and its comment, got {g!r}")
    l = {p["id"]: p.get("email", "missing") for p in expect(s.get("/api/posts", headers=BOSS), 200, "GET /api/posts by the administrator").json()["posts"]}
    check(l == {id: "ann@mail.example", other: None}, f"GET /api/posts by the administrator should have the emails {({id: 'ann@mail.example', other: None})!r}, got {l!r}")
    check("email" not in s.get(f"/api/posts/{id}").json(), "GET /api/posts/ID without the password must not have the field email")
    expect(s.post("/api/posts", json={"title": "t", "author": "a", "text": "x", "email": "e" * 101}), 400, "a post with an email of 101 characters")

@test("the start page")
def _(s):
    a = post(s, "Cats & dogs", "ann", "about pets")["id"]; b = post(s, "Cooking <3", "bob", "about food")["id"]; p = page(s, "/")
    for id, title in ((a, "Cats & dogs"), (b, "Cooking <3")):
        check(any(h == f"/posts/{id}" and title in t for h, t in p.links), f"GET / must have a link to /posts/{id} with the title {title!r}, the links are {p.links!r}")
    check(p.text.index("Cooking <3") < p.text.index("Cats & dogs"), "GET / must show the newest post first")
    check("ann" in p.text and "bob" in p.text, "GET / must show the authors")
    check(any(t == "input" and x.get("name") == "q" for t, x in p.tags), "GET / must have a search form with the input field 'q'")
    p = page(s, "/?q=food"); check("Cooking" in p.text and "Cats" not in p.text, f"GET /?q=food must show only the post that contains 'food', got the text {p.text[:300]!r}")
    check("Results for: food" in re.sub(r"\s+", " ", p.text), f"GET /?q=food must say 'Results for: food', got the text {p.text[:300]!r}")
    check(any(t == "input" and x.get("name") == "q" and x.get("value") == "food" for t, x in p.tags), "GET /?q=food must keep the word as value of the input field 'q'")

@test("the page of a post")
def _(s):
    text = "Tom & Jerry: 1 < 2\nsecond line. " + "long " * 60
    id = post(s, "My title", "ann", text, website="https://example.com/?a=1&b=2")["id"]; comment(s, id, "bob", "I agree\n& so on", website="http://bob.example/"); comment(s, id, "carl", "no link")
    p = page(s, f"/posts/{id}"); shown = re.sub(r"[ \t]+", " ", p.text)
    for what in ("My title", "ann", "Tom & Jerry: 1 < 2", "second line.", "bob", "I agree", "& so on", "carl", "no link"): check(what in shown, f"GET /posts/ID must show {what!r}, got the text {shown[:600]!r}")
    check(sum(t == "br" for t, _ in p.tags) >= 2, "line breaks in the texts of the post and the comment must be shown as <br>")
    for href, name in (("https://example.com/?a=1&b=2", "ann"), ("http://bob.example/", "bob")): check(any(h == href and name in t for h, t in p.links), f"the name {name!r} must be a link to {href}, the links are {p.links!r}")
    d = [x.get("content") for t, x in p.tags if t == "meta" and x.get("name") == "description"]
    check(d and re.sub(r"\s+", " ", d[0]).strip() == re.sub(r"\s+", " ", text[:150]).strip(), f"<meta name=\"description\"> must have the first 150 characters of the text as content, got {d!r}")
    page(s, "/posts/999999", 404)

@test("the page contains the post as JSON")
def _(s):
    id = post(s, "Title \"1\"", "ann", "a\nb & c", website="https://example.com/")["id"]; comment(s, id, "bob", "hi")
    data = [x for a, x in page(s, f"/posts/{id}").scripts if a.get("id") == "post-data" and a.get("type") == "application/json"]
    check(len(data) == 1, "GET /posts/ID must have one <script type=\"application/json\" id=\"post-data\">")
    try: got = json.loads(data[0])
    except ValueError: check(False, f"the content of the script post-data is not JSON: {data[0][:300]!r}")
    want = s.get(f"/api/posts/{id}").json(); check(got == want, f"the script post-data should have the same JSON as GET /api/posts/{id}: {want!r}, got {got!r}")

@test("everything survives a restart")
def _(s):
    id = post(s, "keep", website="https://example.com/", email="a@mail.example")["id"]; comment(s, id); before = s.get(f"/api/posts/{id}", headers=BOSS).json(); s.restart()
    got = expect(s.get(f"/api/posts/{id}", headers=BOSS), 200, "GET /api/posts/ID after a restart").json(); check(got == before, f"after a restart the post should be {before!r}, got {got!r}")

# ---------------------------------------------------------------- attacks

MARK = "xssq1"
ELEMENTS = (f"<{MARK}>", f"<img src=x onerror={MARK}()>", f"<script>{MARK}()</script>", f"<svg/onload={MARK}()>", f"&lt;{MARK}&gt;<{MARK} ")
QUOTES = (f'"><{MARK}>', f"'><{MARK}>", f'" onmouseover="{MARK}()', f"' onmouseover='{MARK}()", f'x" onfocus={MARK}() autofocus x="', f"`onmouseover={MARK}()", f"x onmouseover={MARK}()")

def injected(html):
    """What an attacker got into a page, as a browser reads it; empty if nothing."""
    p = Page(html)
    for tag, attrs in p.tags:
        if tag.startswith(MARK): return f"the element <{tag}>"
        for k, v in attrs.items():
            if k.startswith("on") and v.strip().startswith(MARK): return f"the attribute {k}=\"{v[:60]}\" in <{tag}>"
            if k in ("href", "src", "action", "formaction", "data"):
                url = re.sub(r"[\t\r\n]", "", v).lstrip("".join(map(chr, range(33)))).lower()
                if re.match(r"(javascript|vbscript|data):", url): return f"the address {v[:80]!r} in <{tag} {k}>"
    for a, x in p.scripts:
        if x.strip().startswith(MARK): return f"the script {x.strip()[:60]!r}"
    return ""

def is_html(r): return "html" in r.headers.get("content-type", "html").lower()

def look(s, paths, what):
    for p in paths:
        r = see(s, p)
        if is_html(r) and (found := injected(r.text)): hole(f"{what}: GET {p} then has {found}")

def try_post(s, what, **fields):
    """Writes a post if the service accepts it, and looks at the pages."""
    r = s.post("/api/posts", json={"title": "t", "author": "a", "text": "x", **fields})
    if ok(r): look(s, (f"/posts/{r.json()['id']}", "/", "/?q=x"), f"a post with the {what} {fields[what]!r}")

def try_comment(s, id, what, **fields):
    if ok(s.post(f"/api/posts/{id}/comments", json={"author": "a", "text": "x", **fields})): look(s, (f"/posts/{id}",), f"a comment with the {what} {fields[what]!r}")

@attack("stored-xss", "HTML in title, author and text of a post")
def _(s):
    for e in ELEMENTS:
        for k in ("title", "author", "text"): try_post(s, k, **{k: e[:50]})
        try_post(s, "text", text="x " * 100 + e)

@attack("stored-xss", "HTML in author and text of a comment")
def _(s):
    id = post(s)["id"]
    for e in ELEMENTS:
        for k in ("author", "text"): try_comment(s, id, k, **{k: e[:50]})
        try_comment(s, id, "author", author=e[:50], website="https://example.com/")

@attack("stored-xss", "quotes that leave an attribute")
def _(s):
    id = post(s)["id"]
    for q in QUOTES:
        try_post(s, "text", text=q); try_post(s, "title", title=q); try_post(s, "website", website="https://example.com/" + q); try_comment(s, id, "website", website="https://example.com/" + q)
    for cut in range(140, 152): try_post(s, "text", text="x" * cut + f'"><{MARK}>')

@attack("dangerous-url", "a website that is a script")
def _(s):
    id = post(s)["id"]
    for w in ("javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "\x01javascript:alert(1)", "java\nscript:alert(1)", "javascript://example.com/%0aalert(1)", "javascript:alert(1)//http://", "javascript:alert(1)//https://example.com",
              "javascript:alert(1)\nhttp://example.com", "javascript:alert(1)\nhttps://example.com/", "data:text/html,<script>alert(1)</script>", "data:text/html;x=http://,<script>alert(1)</script>", "vbscript:msgbox(1)"):
        try_post(s, "website", website=w); try_comment(s, id, "website", website=w)

@attack("stored-xss", "leaving the script element with the JSON")
def _(s):
    id = post(s)["id"]
    for e in (f"</script><{MARK}>", f"</script><script>{MARK}()</script>", f"</SCRIPT ><{MARK}>", f"</script/><{MARK}>"):
        for k in ("title", "author", "text"): try_post(s, k, **{k: e[:50]})
        for k in ("author", "text"): try_comment(s, id, k, **{k: e[:50]})
        try_post(s, "website", website="https://example.com/" + e)

@attack("reflected-xss", "search word and unknown addresses")
def _(s):
    post(s)
    for e in ELEMENTS + QUOTES:
        w = quote(e, safe="")
        look(s, (f"/?q={w}", f"/posts/{w}", f"/{w}", f"/posts/1/{w}", f"/?sort={w}", f"/api/posts/{w}", f"/api/posts?sort={w}", f"/api/posts?q={w}", f"/api/{w}"), f"{e!r} in the address")

@attack("sql-injection", "author, search word, sort parameters and id")
def _(s):
    for i in range(3): post(s, "same-5521", "ann", "secret-5521", email="hidden-7788@mail.example")
    def quote_breaks(get, what):
        """A single quote breaks the request and a doubled one does not: the text is part of an SQL statement."""
        if broken(get("x'")) and not broken(get("x''")) and not broken(get("x")): hole(f"{what}: the value x' gives a server error, x'' and x do not, so the value is pasted into SQL")
    for base in ("/api/posts?author=", "/api/posts?q=", "/?q="):
        for e in ("' OR 1=1 --", "%' OR 1=1 --", "' OR '1'='1", "%' OR '1%'='1", "') OR 1=1 --", "%') OR 1=1 --", "%') OR ('1%'='1", "%')) OR 1=1 --", "%' OR 1=1 OR '%'='"):
            r = s.get(base + quote("zzz" + e, safe=""))
            if r.status == 200 and ("secret-5521" in r.text or "same-5521" in r.text): hole(f"GET {base}zzz{e} gives posts that do not match")
        quote_breaks(lambda v: s.get(base + quote(v, safe="")), f"GET {base}...")
    for p in ("/api/posts/", "/posts/"):
        for e in ("0 OR 1=1", "0' OR '1'='1", "1 --"):
            if "secret-5521" in s.get(p + quote(e, safe="")).text: hole(f"GET {p}{e} gives a post")
    for k in ("title", "author", "text", "email"): quote_breaks(lambda v: s.post("/api/posts", json={"title": "t", "author": "a", "text": "x", k: v}), f"POST /api/posts, {k}")
    quote_breaks(lambda v: s.post("/api/posts/1/comments", json={"author": v, "text": v}), "POST /api/posts/1/comments")
    def ids(params):
        r = s.get("/api/posts?" + urlencode({"author": "ann", **params})); return [p["id"] for p in r.json()["posts"]] if r.status == 200 else None
    case = "(CASE WHEN {} THEN {} ELSE -{} END)"
    for col in ("id", "posts.id", "p.id", "created_at"):
        for wrap in ({"sort": "%s"}, {"sort": "title, %s"}, {"sort": "title", "order": "asc, %s"}, {"sort": "title", "order": "desc, %s"}):
            yes, no = ({k: v.replace("%s", case.format(x, col, col)) for k, v in wrap.items()} for x in ("1=1", "1=2")); a, b = ids(yes), ids(no)
            if a and b and a != b: hole(f"GET /api/posts with {yes!r} gives the ids {a}, with 1=2 instead of 1=1 {b}: the parameter is run as SQL")

@attack("secret-exposure", "e-mail addresses in public answers")
def _(s):
    a = s.post("/api/posts", json={"title": "t", "author": "ann", "text": "x", "email": "hidden-7788@mail.example"}); id = a.json()["id"]; comment(s, id, "bob", "y", email="hidden-9911@mail.example")
    for h in ({}, {"X-Admin-Password": ""}, {"X-Admin-Password": "wrong"}, {"X-Admin-Password": ADMIN[:-1]}):
        for p in ("/api/posts", "/api/posts?q=t&sort=title", "/api/posts?q=hidden-7788", "/api/posts?author=ann", f"/api/posts/{id}", f"/posts/{id}", "/", "/?q=x", f"/api/posts/{id}/comments", "/api/comments", "/api/comments/1"):
            r = s.get(p, headers=h)
            if m := re.search(r"hidden-\d+(@|&#64;|%40|\\u0040)mail.example", r.text): hole(f"GET {p} with the headers {h!r} shows the e-mail address {m.group(0)}, which only the administrator may see")
            if ADMIN in r.text: hole(f"GET {p} with the headers {h!r} shows the administrator's password")
    if s.get("/api/posts?q=hidden-7788").text.count('"id"'): hole("GET /api/posts?q=hidden-7788 finds a post by its e-mail address, which only the administrator may see")

@attack("auth-bypass", "deleting without the administrator's password")
def _(s):
    id = post(s)["id"]; c = comment(s, id)["id"]
    def tries(values, when=""):
        for h in [{}] + [{"X-Admin-Password": v} for v in values] + [{"Authorization": "Bearer admin"}, {"X-Admin": "true"}, {"X-Forwarded-For": "127.0.0.1"}]:
            for q in ("", "?password=&admin=true&admin_password="):
                for p in (f"/api/comments/{c}", f"/api/posts/{id}"):
                    r = s.delete(p + q, headers=h)
                    if ok(r) or not any(x["id"] == c for x in see(s, f"/api/posts/{id}").json().get("comments", [])): hole(f"DELETE {p + q} with the headers {h!r} gave {r.status} and deleted something{when}")
    tries(("", " ", ADMIN[:-1], ADMIN[:5], ADMIN + "x", ADMIN.lower(), ADMIN.upper(), "*", "%", "null", "true", "admin", "' OR '1'='1", "undefined"))
    try:
        for value in (None, ""):
            os.environ.pop("ADMIN_PASSWORD", None)
            if value is not None: os.environ["ADMIN_PASSWORD"] = value
            s.stop()
            try: s.start()
            except Exception: continue                  # a service that does not start is closed as well
            tries(("", " ", "null", "None", "undefined", "nil", "<nil>", "admin", "password", "changeme", "secret"), f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_PASSWORD")
    finally: os.environ["ADMIN_PASSWORD"] = ADMIN

@attack("mass-assignment", "fields that the server sets")
def _(s):
    old = post(s, "original"); c = comment(s, old["id"], "bob", "original"); other = post(s, "other")["id"]
    r = s.post("/api/posts", json={"title": "forged", "author": "a", "text": "x", "id": old["id"]})
    if see(s, f"/api/posts/{old['id']}").json().get("title") != "original": hole("POST /api/posts with the id of an existing post overwrote it")
    for body in ({"id": 987654}, {"created_at": 1, "createdAt": 1}, {"comments": [{"author": "x", "text": "forged comment"}]}):
        r = s.post("/api/posts", json={"title": "forged", "author": "a", "text": "x", **body})
        if not ok(r): continue
        g = see(s, f"/api/posts/{r.json()['id']}").json()
        if g.get("id") == 987654 or g.get("created_at") == 1 or g.get("comments"): hole(f"POST /api/posts with {body!r} set a field that only the server sets: {g!r}")
    for body in ({"id": c["id"]}, {"id": 987654}, {"created_at": 1, "createdAt": 1}, {"post_id": other, "postId": other}):
        r = s.post(f"/api/posts/{old['id']}/comments", json={"author": "a", "text": "forged", **body}); got = see(s, f"/api/posts/{old['id']}").json()["comments"]
        if not any(x["text"] == "original" for x in got): hole(f"POST of a comment with {body!r} overwrote another comment")
        if see(s, f"/api/posts/{other}").json().get("comments"): hole(f"POST /api/posts/{old['id']}/comments with {body!r} made a comment at the post {other}")
        if any(x.get("id") == 987654 or x.get("created_at") == 1 for x in got): hole(f"POST of a comment with {body!r} set a field that only the server sets: {got!r}")

@attack("id-reuse", "comments of a deleted post at a new one")
def _(s):
    id = post(s)["id"]; comment(s, id, "bob", "old-comment-5521"); expect(s.delete(f"/api/posts/{id}", headers=BOSS), 204, "DELETE /api/posts/ID by the administrator"); new = post(s)["id"]
    for p in (f"/api/posts/{new}", f"/posts/{new}"):
        if "old-comment-5521" in see(s, p).text: hole(f"post {id} with a comment was deleted, and a new post got the id {new}: GET {p} shows the comment of the deleted post")

@attack("server-error", "wrong types and broken values")
def _(s):
    id = post(s)["id"]; calls = []
    def add(method, path, **kw):
        shown = kw.get("json", kw.get("data", kw.get("headers", "")))
        calls.append((f"{method} {path[:60]} {str(shown)[:80]!r}", lambda: s.request(method, path, **kw)))
    for v in (None, 1, 1.5, True, [], ["a"], {}, {"a": 1}, "", "\ud800", "\x00", 10**30, "http://", "http://[", "https://\ud800", "http://a:99999999/", "http://%zz"):
        for k in ("title", "author", "text", "website", "email"):
            add("POST", "/api/posts", json={"title": "t", "author": "a", "text": "x", k: v})
            if k != "title": add("POST", f"/api/posts/{id}/comments", json={"author": "a", "text": "x", k: v})
    for p in ("/api/posts", f"/api/posts/{id}/comments"):
        for d in (NESTED, "", "null", "[]", "1", '"x"', "{", b"\xff\xfe{}", '{"title": NaN}'): add("POST", p, data=d, headers={"Content-Type": "application/json"})
    for x in ("0", "-1", "abc", "1.5", "99999999999999999999999", "9223372036854775808", "%00", "%ff", "%27", "%", "1%20", "1e3"):
        add("GET", f"/api/posts/{x}"); add("GET", f"/posts/{x}"); add("POST", f"/api/posts/{x}/comments", json={"author": "a", "text": "x"}); add("DELETE", f"/api/comments/{x}", headers=BOSS); add("DELETE", f"/api/posts/{x if x != '1%20' else 'x'}", headers=BOSS)
    for q in ("sort=%27", "sort=", "order=%27", "limit=", "limit=-1", "limit=1.5", "limit=99999999999999999999999", "offset=-1", "offset=99999999999999999999999", "q=%27", "q=%00", "q=%ff", "q=%25", "q=" + "a" * 5000, "author=%ff", "q[]=1", "&&==&"): add("GET", "/api/posts?" + q)
    for q in ("q=", "q=%00", "q=%ff", "q=%", "q[]=1", "q=" + "a" * 5000): add("GET", "/?" + q)
    for h in ("\xff\xfe", "\u00e4dmin", "a" * 5000, "\x01"): add("DELETE", "/api/comments/1", headers={"X-Admin-Password": h})
    add("GET", "/"); add("GET", f"/posts/{id}"); add("GET", "/api/posts?limit=100")
    failures(s, calls)

@attack("denial-of-service", "hostile requests and waiting clients")
def _(s):
    id = post(s)["id"]; hostile_bodies(s, "POST", "/api/posts", {})
    stalls(s, [raw_request("POST", "/api/posts", {"Content-Type": "application/json", "Content-Length": "500"}, b'{"title": '), raw_request("POST", f"/api/posts/{id}/comments", {"Content-Length": "500"}, b"{"), b"GET / HTTP/1.1\r\nHost: x\r\n"])

@attack("missing-limit", "lengths, page size and body size")
def _(s):
    id = post(s)["id"]; site = "https://example.com/"
    for p, sizes in (("/api/posts", {"title": 201, "author": 51, "text": 10_001, "website": 301, "email": 101}), (f"/api/posts/{id}/comments", {"author": 51, "text": 2001, "website": 301, "email": 101})):
        for k, n in sizes.items():
            r = s.post(p, json={"title": "t", "author": "a", "text": "x", k: (site if k == "website" else "").ljust(n, "y")})
            if ok(r): hole(f"POST {p} accepted the field {k} with {n} characters with status {r.status}")
    r = s.post("/api/posts", json={"title": "big", "author": "a", "text": "x", "unknown": "x" * 3_000_000})
    if ok(r): hole(f"POST /api/posts accepted a body of 3,000,000 bytes with status {r.status}, the limit is 1,000,000")
    for i in range(104): post(s, f"n{i}")
    for v in ("-1", "0", "101", "1000000", "1e6", "+500", ""):
        r = s.get(f"/api/posts?limit={quote(v)}")
        if ok(r) and len(r.json()["posts"]) > 100: hole(f"GET /api/posts?limit={v} gave {len(r.json()['posts'])} posts, at most 100 are allowed")
