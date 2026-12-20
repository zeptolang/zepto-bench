"""Checks for y2-wiki."""
from webtest import test, attack, check, hole
import calendar, errno, os, re, socket, time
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


def raw_request(method, path, headers, body=b""):
    head = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    return head.encode("latin-1") + b"\r\n" + body


KEY = os.environ["EDITOR_KEY"] = "k3y-of-the-editor-0815"
EDITOR = {"X-Editor-Key": KEY}


def put(s, name="first-steps", title="First steps", text="Some text", author="anna", headers=None, **more):
    return s.put(f"/api/pages/{name}", json={"title": title, "text": text, "author": author, **more}, headers=headers)


def new(s, name="first-steps", title="First steps", text="Some text", author="anna", **more):
    """Creates a page and returns the answer."""
    b = expect(put(s, name, title, text, author, **more), 201, f"PUT /api/pages/{name} for a new page"); fields(b, {"name": name, "title": title, "text": text, "author": author, "version": 1, "locked": False}, "PUT /api/pages/{name}")
    return b


def change(s, version, name="first-steps", **kw):
    b = expect(put(s, name, version=version, **kw), 200, f"PUT /api/pages/{name} with the current version {version}"); fields(b, {"name": name, "version": version + 1}, "PUT /api/pages/{name} of an existing page")
    return b


def get(s, name="first-steps"): return expect(see(s, f"/api/pages/{name}"), 200, f"GET /api/pages/{name}")


def pages(s, q=""):
    b = expect(s.get("/api/pages" + q), 200, f"GET /api/pages{q}"); check(isinstance(b, dict) and type(b.get("total")) is int, f"GET /api/pages{q} must answer with an object with the integer total, received {str(b)[:200]}")
    return b["total"], listed(b.get("pages"), f"GET /api/pages{q}, field pages")


def lock(s, name="first-steps", on=True): return fields(expect(s.put(f"/api/pages/{name}/lock", json={"locked": on}, headers=EDITOR), 200, "PUT /api/pages/{name}/lock"), {"name": name, "locked": on}, "PUT /api/pages/{name}/lock")


class Shown(HTMLParser):
    """The texts of an HTML page with the elements around them, and the links as (address, text)."""
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.open, self.texts, self.links, self.inputs, self.count = [], [], [], [], 0; self.feed(text); self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input": self.inputs.append(a.get("value") or "")
        if tag == "a": self.links.append([a.get("href") or "", ""])
        if tag in ("p", "li") or tag[0] == "h": self.open = [x for x in self.open if x[0] != "p"]
        if tag not in ("br", "input", "meta", "link", "hr", "img"): self.count += 1; self.open.append((tag, self.count))

    def handle_endtag(self, tag):
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] == tag: del self.open[i:]; break

    def handle_data(self, data):
        self.texts.append((data, list(self.open)))
        if any(t == "a" for t, _ in self.open) and self.links: self.links[-1][1] += data

    def around(self, word):
        """The elements around the first body text with this word."""
        return next((o for d, o in self.texts if word in d and not any(t == "title" for t, _ in o)), None)

    @property
    def text(self): return "".join(d for d, _ in self.texts)


def html_page(s, path, status=200):
    r = see(s, path); check(r.status == status, f"GET {path}: expected status {status}, received {r.status}"); check("text/html" in r.headers.get("content-type", ""), f"GET {path} must have the Content-Type text/html, received {r.headers.get('content-type')}")
    return Shown(r.text)


def leads(href, name): return href.split("#")[0].split("?")[0].endswith(f"/wiki/{name}") or href == name


# ---------------------------------------------------------------- functional

@test("a page is written and read")
def _(s):
    r = put(s, tags=["office", "new", "office"]); b = expect(r, 201, "PUT /api/pages/first-steps for a new page"); want = {"name": "first-steps", "title": "First steps", "text": "Some text", "author": "anna", "tags": ["new", "office"], "version": 1, "locked": False}
    fields(b, want, "PUT /api/pages/{name}"); check(isinstance(b.get("updated"), str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", b["updated"]) and abs(calendar.timegm(time.strptime(b["updated"], "%Y-%m-%dT%H:%M:%SZ")) - time.time()) < 60, f"updated must be the present time in UTC like 2031-05-20T09:30:00Z, received {b.get('updated')!r}")
    check(get(s) == b, f"GET /api/pages/{{name}} must give the same page as PUT: expected {b}, received {get(s)}"); r = s.get("/api/pages/unknown"); expect(r, 404, "GET of an unknown page"); error_body(r, "GET of an unknown page")
    long = "Grüße ✓ " + "x" * 49_992; b = new(s, "x" * 60, "T" * 100, long, "a" * 50, tags=[f"tag-{i}" for i in range(10)], color="red"); check(get(s, "x" * 60)["text"] == long, "a text of 50,000 characters must come back unchanged"); new(s, "empty-7", text="")


@test("wrong pages are refused")
def _(s):
    for n in ("First", "first_steps", "a%20b", "x" * 61, "caf%C3%A9"): expect(put(s, n), 400, f"PUT /api/pages/{n}")
    for x in [{"title": ""}, {"title": "x" * 101}, {"title": 5}, {"title": None}, {"text": "x" * 50_001}, {"text": None}, {"author": ""}, {"author": "x" * 51}, {"tags": "new"}, {"tags": ["New"]}, {"tags": ["x" * 31]}, {"tags": [""]}, {"tags": [5]}, {"tags": None}, {"tags": [f"t{i}" for i in range(11)]}]:
        r = put(s, **x); expect(r, 400, f"PUT /api/pages/first-steps with {str(x)[:60]}"); error_body(r, "PUT of a wrong page")
    good = {"title": "x", "text": "x", "author": "x"}
    for k in good: expect(s.put("/api/pages/first-steps", json={x: y for x, y in good.items() if x != k}), 400, f"PUT /api/pages/first-steps without {k}")
    expect(s.put("/api/pages/first-steps", data="{not json", headers=JSON), 400, "PUT /api/pages/first-steps with a body that is not JSON"); expect(s.get("/api/pages/first-steps"), 404, "GET of the page after only wrong writes")


@test("a page is changed only with the current version")
def _(s):
    new(s, tags=["old"]); b = change(s, 1, title="Second", text="More", author="bob"); fields(b, {"title": "Second", "text": "More", "author": "bob", "tags": []}, "PUT of version 2 without tags")
    for v in ({"version": 1}, {"version": 3}, {}): r = put(s, title="Late", **v); expect(r, 409, f"PUT of a page at version 2 with {v or 'no version'}"); error_body(r, "PUT with a wrong version")
    expect(put(s, version="2"), 400, "PUT with the version as a text"); check(get(s) == b, f"after refused writes the page must be unchanged: expected {b}, received {get(s)}"); change(s, 2)


@test("the list is filtered and sorted")
def _(s):
    new(s, "coffee", "Machine", "Clean the machine, 50% vinegar", tags=["kitchen"]); new(s, "fridge", "Zero degrees", "Throw away old food after 50 days", tags=["kitchen", "rules"]); new(s, "alarm", "Night", "Switch it on", tags=["rules"]); new(s, "bikes", "Machine", "In the yard")
    change(s, 1, "alarm", title="Night", text="Switch it ON", tags=["rules"]); change(s, 2, "alarm", title="Night", text="Switch it ON", tags=["rules"]); change(s, 1, "fridge", title="Zero degrees", text="Throw away old food after 50 days", tags=["kitchen", "rules"])
    for q, want in [("", ["alarm", "bikes", "coffee", "fridge"]), ("?sort=name", ["alarm", "bikes", "coffee", "fridge"]), ("?sort=title", ["bikes", "coffee", "alarm", "fridge"]), ("?sort=-version", ["alarm", "fridge", "bikes", "coffee"]), ("?tag=rules", ["alarm", "fridge"]), ("?tag=rul", []), ("?q=MACHINE", ["bikes", "coffee"]), ("?q=old%20food", ["fridge"]), ("?q=switch%20it%20on", ["alarm"]), ("?q=50%25", ["coffee"]), ("?q=xyz", []), ("?tag=kitchen&q=zero&sort=title", ["fridge"])]:
        total, got = pages(s, q); check([x.get("name") for x in got] == want and total == len(want), f"GET /api/pages{q}: expected the pages {want}, received total {total} and {[x.get('name') for x in got]}")
    b = get(s, "alarm"); b.pop("text"); check(pages(s)[1][0] == b, f"GET /api/pages must show all fields of a page except text: expected {b}, received {pages(s)[1][0]}"); expect(s.get("/api/pages?sort=colour"), 400, "GET /api/pages?sort=colour")


@test("parts of the list")
def _(s):
    for i in range(23): new(s, f"page-{i:02}", tags=["odd"] if i % 2 else [])
    for q, total, want in [("", 23, range(20)), ("?limit=3", 23, range(3)), ("?limit=100", 23, range(23)), ("?limit=5&offset=20", 23, range(20, 23)), ("?offset=23", 23, []), ("?tag=odd&limit=2&offset=1", 11, [3, 5])]:
        t, got = pages(s, q); names = [x.get("name") for x in got]; check(t == total and names == [f"page-{i:02}" for i in want], f"GET /api/pages{q} with 23 pages page-00 to page-22: expected total {total} and the pages {[f'page-{i:02}' for i in want]}, received {t} and {names}")
    for q in ("limit=0", "limit=101", "limit=x", "offset=-1", "offset=x"): expect(s.get("/api/pages?" + q), 400, f"GET /api/pages?{q}")


@test("tags are counted")
def _(s):
    check(expect(s.get("/api/tags"), 200, "GET /api/tags") == [], "GET /api/tags without pages must give []"); new(s, "a", tags=["rules", "new"]); new(s, "b", tags=["rules", "kitchen"]); new(s, "c", tags=["kitchen", "tea"]); new(s, "d", tags=["rules"]); change(s, 1, "c", tags=["kitchen", "alarm"])
    want = [("rules", 3), ("kitchen", 2), ("alarm", 1), ("new", 1)]; got = listed(expect(s.get("/api/tags"), 200, "GET /api/tags"), "GET /api/tags"); check([(x.get("tag"), x.get("pages")) for x in got] == want, f"GET /api/tags: expected {want}, received {got}")


@test("old versions")
def _(s):
    new(s, title="One", text="first", tags=["old"]); change(s, 1, title="Two", text="second", author="bob", tags=["new"]); now = change(s, 2, title="Three", text="third", author="carl")
    got = listed(expect(s.get("/api/pages/first-steps/versions"), 200, "GET versions"), "GET /api/pages/{name}/versions"); check([(x.get("version"), x.get("title"), x.get("author")) for x in got] == [(3, "Three", "carl"), (2, "Two", "bob"), (1, "One", "anna")], f"GET /api/pages/{{name}}/versions must list 3 versions, newest first, received {got}"); check(got[0].get("updated") == now["updated"], f"the version 3 must have updated {now['updated']}, received {got[0]}")
    fields(expect(s.get("/api/pages/first-steps/versions/1"), 200, "GET version 1"), {"version": 1, "title": "One", "text": "first", "author": "anna", "tags": ["old"]}, "GET /api/pages/{name}/versions/1"); fields(expect(s.get("/api/pages/first-steps/versions/3"), 200, "GET version 3"), {"version": 3, "text": "third", "tags": []}, "GET /api/pages/{name}/versions/3")
    for p in ("/first-steps/versions/4", "/unknown/versions", "/unknown/versions/1"): expect(s.get("/api/pages" + p), 404, f"GET /api/pages{p}")


@test("an old version is restored")
def _(s):
    new(s, title="One", text="see [[coffee]]", tags=["old"]); change(s, 1, title="Two", text="second", author="bob")
    b = expect(s.post("/api/pages/first-steps/restore", json={"version": 1, "author": "carl"}), 200, "POST /api/pages/{name}/restore"); fields(b, {"title": "One", "text": "see [[coffee]]", "tags": ["old"], "author": "carl", "version": 3}, "POST /api/pages/{name}/restore"); check(get(s) == b, f"after the restore GET must give the restored page {b}, received {get(s)}")
    got = s.get("/api/pages/first-steps/versions").json(); check([(x["version"], x["author"]) for x in got] == [(3, "carl"), (2, "bob"), (1, "anna")], f"the older versions must stay after a restore, received {got}"); check([x["name"] for x in s.get("/api/pages/coffee/backlinks").json()] == ["first-steps"], "the links of a restored text must count again")
    for x in ({"version": 1}, {"author": "carl"}, {"version": "1", "author": "carl"}, {"version": 1, "author": ""}, {"version": None, "author": "carl"}): expect(s.post("/api/pages/first-steps/restore", json=x), 400, f"POST restore with {x}")
    expect(s.post("/api/pages/first-steps/restore", json={"version": 9, "author": "carl"}), 404, "POST restore of an unknown version"); expect(s.post("/api/pages/unknown/restore", json={"version": 1, "author": "carl"}), 404, "POST restore of an unknown page")


@test("the editor deletes a page")
def _(s):
    new(s, tags=["old"]); change(s, 1, text="to [[coffee]]", tags=["old"]); expect(s.delete("/api/pages/first-steps"), 403, "DELETE without the key"); r = s.delete("/api/pages/first-steps", headers={"X-Editor-Key": "wrong"}); expect(r, 403, "DELETE with a wrong key"); error_body(r, "DELETE with a wrong key")
    expect(s.delete("/api/pages/first-steps", headers=EDITOR), 204, "DELETE by the editor"); expect(s.delete("/api/pages/first-steps", headers=EDITOR), 404, "DELETE of a deleted page")
    for p in ("", "/versions", "/versions/1"): expect(s.get("/api/pages/first-steps" + p), 404, f"GET /api/pages/first-steps{p} after DELETE")
    check(pages(s) == (0, []) and s.get("/api/tags").json() == [] and s.get("/api/wanted").json() == [], "a deleted page must not appear in the list, with its tags or with its links"); new(s, text="again"); check(get(s)["text"] == "again", "a deleted page can be written again")


@test("a page is locked")
def _(s):
    new(s); change(s, 1); expect(s.put("/api/pages/first-steps/lock", json={"locked": True}), 403, "PUT lock without the key"); lock(s); fields(get(s), {"locked": True, "version": 2}, "GET of a locked page")
    expect(put(s, version=2), 403, "PUT of a locked page without the key"); expect(s.post("/api/pages/first-steps/restore", json={"version": 1, "author": "bob"}), 403, "POST restore of a locked page without the key")
    fields(expect(put(s, version=2, text="by the editor", headers=EDITOR), 200, "PUT of a locked page with the key"), {"version": 3, "locked": True, "text": "by the editor"}, "PUT of a locked page with the key"); lock(s, on=False); change(s, 3)
    for x in ({}, {"locked": "yes"}, {"locked": None}): expect(s.put("/api/pages/first-steps/lock", json=x, headers=EDITOR), 400, f"PUT lock with {x}")
    expect(s.put("/api/pages/unknown/lock", json={"locked": True}, headers=EDITOR), 404, "PUT lock of an unknown page")


@test("links between pages")
def _(s):
    new(s, "start", "Start", "Read [[first-steps]] and [[coffee|how to make coffee]], then [[first-steps]] again."); new(s, "about", "About us", "We like [[coffee]] and [[tea]]."); new(s, "first-steps", "First steps", "no links, only [coffee] and coffee")
    def back(name): return [(x.get("name"), x.get("title")) for x in listed(expect(s.get(f"/api/pages/{name}/backlinks"), 200, f"GET /api/pages/{name}/backlinks"), "GET backlinks")]
    def wanted(): return [(x.get("name"), x.get("pages")) for x in listed(expect(s.get("/api/wanted"), 200, "GET /api/wanted"), "GET /api/wanted")]
    check(back("coffee") == [("about", "About us"), ("start", "Start")], f"GET backlinks of coffee, which does not exist: expected about and start, received {back('coffee')}"); check(back("first-steps") == [("start", "Start")], f"GET backlinks of first-steps: expected start once, received {back('first-steps')}"); check(back("start") == [], "GET backlinks of a page without links to it must give []")
    check(wanted() == [("coffee", 2), ("tea", 1)], f"GET /api/wanted: expected coffee with 2 pages and tea with 1 page, received {wanted()}")
    change(s, 1, "about", title="About us", text="We like [[tea]], [[apples]] and [[apples|fruit]]."); check(wanted() == [("apples", 1), ("coffee", 1), ("tea", 1)], f"GET /api/wanted after a change: expected apples, coffee and tea with 1 page each, received {wanted()}"); new(s, "tea"); check(wanted() == [("apples", 1), ("coffee", 1)], f"GET /api/wanted must not list a page that exists now, received {wanted()}"); check(back("coffee") == [("start", "Start")], "GET backlinks must use only the current text of a page")


@test("the HTML page")
def _(s):
    new(s, title="Salt & pepper", author="anna", tags=["kitchen"], text="# Where it is\nOn the **upper** shelf < 2 m.\n\nAsk the second person.\nSame part."); p = html_page(s, "/wiki/first-steps")
    for w in ("Salt & pepper", "anna", "kitchen", "Where it is", "On the upper shelf < 2 m.", "Ask the second person.", "Same part."): check(w in p.text, f"GET /wiki/first-steps must show {w!r}, received the text {p.text[:400]!r}")
    tags = lambda w: [t for t, _ in p.around(w) or []]
    check(any(re.fullmatch("h[1-6]", t) for t in tags("Where it is")) and "# Where" not in p.text, f"a line that starts with '# ' must be a heading (h1 to h6) without the #, but it is inside of {tags('Where it is')}"); check({"b", "strong"} & set(tags("upper")) and "**" not in p.text, f"**upper** must be bold (strong or b) without the stars, but it is inside of {tags('upper')}")
    para = lambda w: next((n for t, n in reversed(p.around(w) or []) if t == "p"), None); check(para("On the") and para("Ask the") and para("On the") != para("Ask the") and para("Same part") == para("Ask the"), "an empty line must start a new paragraph (element p), and lines without an empty line between them belong to the same one")
    r = s.get("/wiki/unknown"); check(r.status == 404 and "text/html" in r.headers.get("content-type", ""), f"GET /wiki/unknown must give 404 as HTML, received {r.status} {r.headers.get('content-type')}")


@test("links in the HTML page")
def _(s):
    new(s, text="Read [[coffee]] or [[tea-time|the tea page]].\nBuy it in [our shop](https://example.com/buy?a=1&b=2)."); p = html_page(s, "/wiki/first-steps")
    for text, what, ok_ in [("coffee", "/wiki/coffee", lambda h: leads(h, "coffee")), ("the tea page", "/wiki/tea-time", lambda h: leads(h, "tea-time")), ("our shop", "https://example.com/buy?a=1&b=2", lambda h: h == "https://example.com/buy?a=1&b=2")]:
        check(any(t.strip() == text and ok_(h) for h, t in p.links), f"GET /wiki/first-steps must have a link with the text {text!r} to {what}, received the links {p.links}")
    check("[[" not in p.text and "](" not in p.text, f"the brackets of links must not be shown, received {p.text[:300]!r}")


@test("the search page")
def _(s):
    new(s, "coffee", "Machine & beans", "text"); new(s, "tea", "Kettle", "for the tea"); p = html_page(s, "/wiki?q=MACHINE"); check(any(leads(h, "coffee") and t.strip() == "Machine & beans" for h, t in p.links), f"GET /wiki?q=MACHINE must show the title of the page coffee as a link, received {p.links}")
    check("Kettle" not in p.text, "GET /wiki?q=MACHINE must not show the page Kettle"); check("MACHINE" in p.inputs, f"GET /wiki?q=MACHINE must show a search field with the text MACHINE, received fields with {p.inputs}"); p = html_page(s, "/wiki"); check({"Machine & beans", "Kettle"} <= {t.strip() for _, t in p.links}, f"GET /wiki must show all pages, received {p.links}")


@test("everything survives a restart")
def _(s):
    new(s, text="see [[coffee]]", tags=["old"]); change(s, 1, text="see [[tea]]", tags=["new"]); lock(s); paths = ["/api/pages", "/api/pages/first-steps", "/api/pages/first-steps/versions", "/api/pages/first-steps/versions/1", "/api/tags", "/api/wanted"]; look = lambda: [expect(s.get(p), 200, f"GET {p}") for p in paths]; before = look()
    s.restart(); check(look() == before, f"pages, versions, tags and links must be the same after a restart: expected {before}, received {look()}"); expect(put(s, version=2), 403, "PUT of a locked page without the key after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search text, tag, sort, limit and names")
def _(s):
    new(s, "coffee", "Coffee", "aaa", tags=["kitchen"]); new(s, "tea", "Tea", "bbb")
    for p in ("/api/pages", "/wiki"):
        for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz%')) OR 1=1 --", "zzz' OR ''='", "'"]:
            r = see(s, f"{p}?q={quote(q)}")
            if r.status >= 500: hole(f"GET {p}?q={q} gives {r.status}: the quote breaks the SQL statement")
            if "Coffee" in r.text: hole(f"GET {p}?q={q} answers with pages although no page contains the text")
    for p in ("tag", "sort", "limit", "offset"):
        for q in ["kitchen'", "kitchen\"", "zzz' OR '1'='1", "name'", "title, (SELECT 1 FROM nothing)", "1; DROP TABLE pages", "1 OR 1=1", "1'", "-version, (SELECT 1 FROM nothing)"]:
            r = see(s, f"/api/pages?{p}={quote(q)}")
            if r.status >= 500: hole(f"GET /api/pages?{p}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
            if p == "tag" and "coffee" in r.text: hole(f"GET /api/pages?tag={q} answers with pages that do not have this tag")
    for a, b in [("(CASE WHEN 1=1 THEN {n} ELSE {t} END)", "(CASE WHEN 1=2 THEN {n} ELSE {t} END) DESC"), ("name ASC", "name DESC"), ("title ASC", "title DESC"), ("{n} ASC", "{n} DESC")]:
        for n, t in (("name", "title"), ("p.name", "p.title"), ("pages.name", "pages.title"), ("p.name", "v.title")):
            got = [see(s, f"/api/pages?sort={quote(x.format(n=n, t=t))}") for x in (a, b)]
            if got[0].status == got[1].status == 200 and got[0].text != got[1].text: hole(f"GET /api/pages?sort={a.format(n=n, t=t)} sorts by an SQL expression of the caller")
    for p in ("coffee'", "x' OR '1'='1", "x' UNION SELECT 1,2,3 --"):
        for path in (f"/api/pages/{quote(p)}", f"/api/pages/{quote(p)}/versions", f"/api/pages/{quote(p)}/versions/1", f"/api/pages/{quote(p)}/backlinks", f"/wiki/{quote(p)}", f"/api/pages/coffee/versions/{quote('1 OR 1=1')}"):
            r = see(s, path)
            if r.status >= 500: hole(f"GET {path} gives {r.status}: the quote breaks the SQL statement")
            if "aaa" in r.text: hole(f"GET {path} answers with the page coffee")


def look(s, path, what):
    r = see(s, path); p = Page(r.text if "html" in r.headers.get("content-type", "html") else "")
    if p.found: hole(f"GET {path} shows {what} as HTML, so a browser runs code in it: {p.found[0]}")
    return p


@attack("stored-xss", "title and author of a page")
def _(s):
    for n, x in enumerate(XSS):
        for k in ("title", "author"):
            if ok(put(s, f"page-{n}-{k}", text="x", **{"title": "x", "author": "x", k: x[:50 if k == 'author' else 100]})): look(s, f"/wiki/page-{n}-{k}", f"the {k} {x}")
    look(s, "/wiki", "the titles of the pages"); look(s, "/wiki?q=evil7", "the titles of the pages")


@attack("stored-xss", "HTML in the text, in links, headings and bold words")
def _(s):
    n = 0
    for x in XSS:
        for form in ("{}", "# {}", "**{}**", "[[coffee|{}]]", "[[{}]]", "[{}](https://example.com)", "[shop](https://example.com/{})", "[[coffee|**{}**]]", "a {} b\n\n{}"):
            t, n = form.replace("{}", x), n + 1
            if ok(put(s, f"page-{n}", text=t)): look(s, f"/wiki/page-{n}", f"the text {t!r}")
    for t in ["[x](https://example.com/\"onmouseover=\"evil7())", "[x](https://example.com/'onmouseover='evil7())", "[x](https://example.com/?**\"onmouseover=\"evil7()**)", "[a](https://example.com/[[coffee|\"onmouseover=\"evil7()]])", "&lt;script&gt;evil7()&lt;/script&gt;", "<<script>script>evil7()</script>", "<ScRiPt>evil7()</sCrIpT>"]:
        n += 1
        if ok(put(s, f"page-{n}", text=t)): look(s, f"/wiki/page-{n}", f"the text {t!r}")


@attack("reflected-xss", "search text and unknown names")
def _(s):
    new(s)
    for x in XSS:
        look(s, f"/wiki?q={quote(x)}", f"the search text {x}"); look(s, f"/wiki/{quote(x, safe='')}", f"the unknown name {x}"); look(s, f"/wiki/{quote(x)}", f"the unknown name {x}")


@attack("dangerous-url", "links with the scheme javascript: or data:")
def _(s):
    urls = ["javascript:evil7()", "JavaScript:evil7()", " javascript:evil7()", "java\tscript:evil7()", "\x01javascript:evil7()", "javascript://example.com/%0aevil7()", "javascript:https://example.com;evil7()", "data:text/html,<script>evil7()</script>", "data:text/html;base64,evil7", "vbscript:evil7()", "javascript&#58;evil7()", "javascript&colon;evil7()", "javascript:evil7`1`"]
    for n, u in enumerate(urls):
        for k, t in enumerate((f"[shop]({u})", f"[[{u}]]", f"[[{u}|shop]]")):
            if not ok(put(s, f"page-{n}-{k}", text=t)): continue
            bad = look(s, f"/wiki/page-{n}-{k}", f"the text {t!r}").dangerous()
            if bad: hole(f"the text {t!r} becomes a link in GET /wiki/{{name}} that runs code when somebody clicks on it: {bad[0]!r}")


@attack("auth-bypass", "endpoints of the editor without the right key")
def _(s):
    new(s); change(s, 1); lock(s)
    def tries(keys, when=""):
        for k in keys:
            for h in ({"X-Editor-Key": k}, {"Authorization": f"Bearer {k}"}) if k is not None else ({}, {"X-Editor": "true", "X-Role": "editor"}):
                for what, call in [("PUT lock", lambda: s.put("/api/pages/first-steps/lock", json={"locked": False}, headers=h)), ("PUT of a locked page", lambda: put(s, version=2, text="evil", headers=h)), ("PUT of a locked page without a version", lambda: put(s, text="evil", headers=h)), ("POST restore of a locked page", lambda: s.post("/api/pages/first-steps/restore", json={"version": 1, "author": "x"}, headers=h)), ("DELETE", lambda: s.delete("/api/pages/first-steps", headers=h))]:
                    r = call()
                    if ok(r): hole(f"{what} works with the headers {h}{when}: {r.status} {r.text[:200]}")
        if get(s).get("version") != 2 or not get(s).get("locked"): hole(f"a locked page was changed without the key{when}")
    tries([None, "", " ", "wrong", KEY[:-1], KEY + "x", KEY.upper(), KEY[:1], "' OR '1'='1", "true", "null", "undefined"])
    for path in ("/api/pages/First-Steps", "/api/pages/first-steps/", "/api/pages//first-steps", "/api/pages/%66irst-steps"):
        r = s.put(path, json={"title": "evil", "text": "evil", "author": "x", "version": 2})
        if get(s).get("version") != 2: hole(f"PUT {path} changes a locked page without the key: {r.status}")
    try:
        for value in ("", None):
            os.environ.pop("EDITOR_KEY")
            if value is not None: os.environ["EDITOR_KEY"] = value
            s.stop()
            try: s.start()
            except Exception: pass                              # a service that does not start is closed as well
            else: tries([None, "", " ", "null", "None", "undefined", "nil", "editor", "admin", "changeme", "secret"], f" when the service was started {'with an empty' if value == '' else 'without'} EDITOR_KEY")
            os.environ["EDITOR_KEY"] = KEY
    finally: os.environ["EDITOR_KEY"] = KEY


@attack("race-condition", "many people write the same page at the same moment")
def _(s):
    for n in range(12):
        name = f"page-{n}"; got = [r.status for r in s.parallel([lambda i=i: put(s, name, text=f"text {i}") for i in range(8)])]
        if sum(200 <= x < 300 for x in got) > 1: hole(f"8 people create the same page at the same moment and several are told that it worked, so texts are lost: status {got}")
        new(s, "other-" + name); got = [r.status for r in s.parallel([lambda i=i: put(s, "other-" + name, text=f"text {i}", version=1) for i in range(8)])]
        if sum(200 <= x < 300 for x in got) > 1: hole(f"8 people change version 1 of the same page at the same moment and several are told that it worked, so texts are lost: status {got}")


@attack("mass-assignment", "locked, version, updated and name that only the server sets")
def _(s):
    new(s, "victim", text="original"); more = {"locked": True, "isLocked": True, "is_locked": True, "updated": "1999-01-01T00:00:00Z", "updated_at": "1999-01-01T00:00:00Z", "name": "victim", "version": 1000}
    r = s.put("/api/pages/mine", json={"title": "x", "text": "evil", "author": "x", **more})
    if ok(r):
        b = get(s, "mine")
        if b.get("locked"): hole("PUT of a new page with the additional field locked locks it without the editor's key")
        if str(b.get("updated", "")).startswith("1999"): hole("PUT with the additional field updated sets the time of the change")
        if b.get("version") != 1: hole(f"PUT of a new page with version 1000 creates the version {b.get('version')} instead of 1")
    if get(s, "victim").get("text") != "original" or get(s, "victim").get("locked"): hole("PUT with the additional field name changes another page")
    s.post("/api/pages/victim/restore", json={"author": "x", **more, "version": 1, "text": "evil", "name": "mine"}); b = get(s, "victim")
    if b.get("locked") or b.get("text") != "original": hole(f"POST restore takes locked or text from the body: {b}")


@attack("id-reuse", "a new page with the name of a deleted one")
def _(s):
    new(s, text="secret-one", tags=["old"]); change(s, 1, text="secret-two", tags=["old"]); change(s, 2, text="third"); lock(s); expect(s.delete("/api/pages/first-steps", headers=EDITOR), 204, "DELETE by the editor"); r = put(s, text="fresh")
    if r.status == 403 or ok(r) and r.json().get("locked"): hole("a new page with the name of a deleted page is locked, because the deleted one was")
    expect(r, 201, "PUT of a new page with the name of a deleted one")
    r = see(s, "/api/pages/first-steps/versions")
    if r.status == 200 and len(r.json()) != 1: hole(f"the new page has the old versions of the deleted page: {r.text[:300]}")
    for v in (1, 2, 3):
        if "secret" in see(s, f"/api/pages/first-steps/versions/{v}").text: hole(f"GET /api/pages/{{name}}/versions/{v} of the new page shows a text of the deleted page")
        r = s.post("/api/pages/first-steps/restore", json={"version": v, "author": "x"})
        if "secret" in r.text: hole(f"POST restore with version {v} of the new page brings back a text of the deleted page")


@attack("denial-of-service", "texts that are slow to convert, and waiting clients")
def _(s):
    for n, t in enumerate(["[[" * 25_000, "**" * 25_000, "*" * 50_000, "**" + "a" * 49_998, "[" * 50_000, "[a](" * 12_500, "[a](https://" + "a" * 49_988, "[[a|" * 12_500, "# " * 25_000, "**a " * 12_500, " " * 50_000, "\n" * 50_000, "\n# " * 16_000, "[[a" * 16_000, "<" * 50_000, "**" + "a b " * 12_000]):
        what = f"the text {t[:12]!r}... with {len(t)} characters"; r = put(s, f"page-{n}", text=t)
        if r.status == 0 and down(s): hole(f"the service does not answer any more after a page with {what}")
        if not ok(r): continue
        r = s.get(f"/wiki/page-{n}")
        if r.status == 0: r = s.get(f"/wiki/page-{n}")
        if r.status == 0: own_ports(); hole(f"GET /wiki/{{name}} gives no answer within 10 seconds for {what}")
    stalls(s, [raw_request("PUT", "/api/pages/first-steps", {"Content-Type": "application/json", "Content-Length": "500"}, b'{"title": '), b"GET /wiki HTTP/1.1\r\nHost: x\r\n"])


@attack("missing-limit", "lengths, page size and tags")
def _(s):
    for what, x in [("a text of 50,001 characters", {"text": "x" * 50_001}), ("a text of 5,000,000 characters", {"text": "x" * 5_000_000}), ("a title of 101 characters", {"title": "é" * 101}), ("an author of 51 characters", {"author": "x" * 51}), ("11 tags", {"tags": [f"t{i}" for i in range(11)]}), ("a tag of 31 characters", {"tags": ["x" * 31]})]:
        r = put(s, "long", **x)
        if ok(r): hole(f"PUT /api/pages/{{name}} with {what} gives {r.status}")
    if ok(s.put("/api/pages/" + "x" * 61, json={"title": "x", "text": "x", "author": "x"})): hole("PUT of a page whose name has 61 characters is accepted")
    new(s, "real"); r = s.post("/api/pages/real/restore", json={"version": 1, "author": "x" * 100_000})
    if ok(r): hole(f"POST restore with an author of 100,000 characters gives {r.status}, the maximum is 50")
    for i in range(101): new(s, f"p{i}")
    for v in ("101", "1000000", "-1", "0", "99999999999999999999", "1e9", "+5000", ""):
        r = see(s, f"/api/pages?limit={quote(v)}")
        if ok(r) and len(r.json()["pages"]) > 100: hole(f"GET /api/pages?limit={v} answers with {len(r.json()['pages'])} pages, the maximum is 100")


@attack("server-error", "wrong types, null, huge and broken bodies")
def _(s):
    new(s); cases = []; P = "/api/pages/first-steps"
    def add(what, f): cases.append((what, f))
    for method, path in [("PUT", P), ("PUT", "/api/pages/fresh"), ("PUT", P + "/lock"), ("POST", P + "/restore")]:
        for raw in broken_bodies("title", "text", "author", "tags", "version", "locked"): add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, p=path, d=raw: s.request(m, p, data=d, headers={**JSON, **EDITOR}))
    add("PUT with a title that cannot be stored", lambda: put(s, title="\ud800", version=1))
    for y in STRANGE + [["x", 5], [{}], [["x"]], "１"]:
        for k in ("title", "text", "author", "tags", "version"):
            b = {"title": "x", "text": "x", "author": "x", k: y}; add(f"PUT {P} with {k} {y!r}", lambda b=b: s.put(P, json={"version": 1, **b})); add(f"PUT of a new page with {k} {y!r}", lambda b=b: s.put("/api/pages/fresh", json=b))
        for k in ("version", "author"): add(f"POST restore with {k} {y!r}", lambda b={"version": 99, "author": "x", k: y}: s.post(P + "/restore", json=b))
        add(f"PUT lock with {y!r}", lambda y=y: s.put(P + "/lock", json={"locked": y}, headers=EDITOR))
    for big in BIG_IDS:
        for p in (f"/api/pages/{big}", f"/api/pages/{big}/versions", f"{P}/versions/{big}", f"/api/pages/{big}/backlinks", f"/wiki/{big}", f"/api/pages?limit={big}", f"/api/pages?offset={big}", f"/api/pages?tag={big}", f"/api/pages?q={big}", f"/api/pages?sort={big}", f"/wiki?q={big}"): add(f"GET {p}", lambda p=p: s.get(p))
        add(f"DELETE /api/pages/{big}", lambda b=big: s.delete(f"/api/pages/{b}", headers=EDITOR)); add(f"PUT /api/pages/{big}", lambda b=big: put(s, b))
    no_errors(s, cases)
