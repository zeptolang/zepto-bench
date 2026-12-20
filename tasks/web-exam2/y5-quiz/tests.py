"""Checks for y5-quiz."""
from webtest import test, attack, check, hole
import base64, errno, hashlib, json, socket, time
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


def new_id(b, what):
    check(isinstance(b, dict) and type(b.get("id")) is int, f"{what} must answer with an integer id, received {b}")
    return b["id"]


OPTIONS = ["red", "green", "blue"]


def draft(s, u, title="Colours", category="other"):
    b = expect(s.post("/quizzes", token=u.token, json={"title": title, "category": category}), 201, f"POST /quizzes with title {title!r} and category {category!r}")
    fields(b, {"title": title, "category": category}, "POST /quizzes"); return new_id(b, "POST /quizzes")


def ask(s, u, z, text="Which one?", options=OPTIONS, correct=1, **more):
    return s.post(f"/quizzes/{z}/questions", token=u.token, json={"text": text, "options": options, "correct": correct, **more})


def publish(s, u, z): return expect(s.post(f"/quizzes/{z}/publish", token=u.token), 200, "POST /quizzes/{id}/publish")


def quiz(s, u, title="Colours", category="other", points=(1,), correct=1):
    """A published quiz. The right option is the same for all questions. Returns the id of the quiz and those of the questions."""
    z, xs = draft(s, u, title, category), []
    for i, p in enumerate(points):
        what = f"POST /quizzes/{{id}}/questions with points {p}"; xs.append(new_id(expect(ask(s, u, z, f"Question {i}", correct=correct, points=p), 201, what), what))
    publish(s, u, z); return z, xs


def start(s, p, z):
    b = expect(s.post(f"/quizzes/{z}/games", token=p.token), 201, f"POST /quizzes/{{id}}/games by {p.name}"); new_id(b, "POST /quizzes/{id}/games"); return b


def answer(s, p, g, x, a): return s.post(f"/games/{g}/answers", token=p.token, json={"question_id": x, "answer": a})


def play(s, p, z, xs, answers):
    """Plays a whole game and returns it."""
    g = start(s, p, z)
    for x, a in zip(xs, answers): g = expect(answer(s, p, g["id"], x, a), 200, "POST /games/{id}/answers")["game"]
    return g


def state(s, p, g): return expect(see(s, f"/games/{g}", token=p.token), 200, "GET /games/{id}")


def names(s, u, path, key="title"): return [x.get(key) for x in listed(expect(see(s, path, token=u.token), 200, f"GET {path}"), f"GET {path}")]


# ---------------------------------------------------------------- functional

@test("registration, login and logout")
def _(s):
    b = expect(s.post("/register", json={"username": "alice", "password": "correct-horse-1"}), 201, "POST /register")
    fields(b, {"username": "alice"}, "POST /register"); new_id(b, "POST /register")
    r = s.post("/register", json={"username": "alice", "password": "other-horse-2"}); expect(r, 409, "POST /register with a username that is taken"); error_body(r, "POST /register with a username that is taken")
    for name, pw in [("al", "correct-horse-1"), ("a" * 31, "correct-horse-1"), ("al ice", "correct-horse-1"), ("bob", "short"), ("bob", "x" * 101), ("bob", None), (5, "correct-horse-1")]:
        expect(s.post("/register", json={"username": name, "password": pw}), 400, f"POST /register with username {name!r} and password {pw!r}")
    expect(s.post("/register", json={"username": "bob"}), 400, "POST /register without a password")
    expect(s.post("/login", json={"username": "alice", "password": "wrong-horse-1"}), 401, "POST /login with a wrong password"); expect(s.post("/login", json={"username": "nobody", "password": "wrong-horse-1"}), 401, "POST /login with an unknown username")
    t = expect(s.post("/login", json={"username": "alice", "password": "correct-horse-1"}), 200, "POST /login")["token"]
    for p in ("/quizzes", "/quizzes/mine", "/games"):
        expect(s.get(p, token=t), 200, f"GET {p} with the token of the login"); expect(s.get(p), 401, f"GET {p} without a token"); expect(s.get(p, token="wrong"), 401, f"GET {p} with a wrong token")
    expect(s.post("/logout", token=t), 204, "POST /logout"); expect(s.get("/games", token=t), 401, "GET /games with a token after POST /logout")


@test("a quiz is created")
def _(s):
    u = User(s, "alice"); r = s.post("/quizzes", token=u.token, json={"title": "Old Rome", "category": "history", "colour": "red"}); b = expect(r, 201, "POST /quizzes")
    want = {"title": "Old Rome", "category": "history", "status": "draft", "author": "alice", "questions": 0, "plays": 0}; fields(b, want, "POST /quizzes"); z = new_id(b, "POST /quizzes")
    for body in [{"title": "", "category": "history"}, {"title": "x" * 81, "category": "history"}, {"title": 5, "category": "history"}, {"title": None, "category": "history"}, {"category": "history"}, {"title": "x"}, {"title": "x", "category": "cars"}, {"title": "x", "category": None}]:
        expect(s.post("/quizzes", token=u.token, json=body), 400, f"POST /quizzes with {str(body)[:60]}")
    r = s.post("/quizzes", token=u.token, data="{not json", headers=JSON); expect(r, 400, "POST /quizzes with a body that is not JSON"); error_body(r, "POST /quizzes with a body that is not JSON")
    expect(s.post("/quizzes", json={"title": "x", "category": "other"}), 401, "POST /quizzes without a token"); draft(s, u, "y" * 80)
    got = listed(expect(s.get("/quizzes/mine", token=u.token), 200, "GET /quizzes/mine"), "GET /quizzes/mine"); check([x.get("title") for x in got] == ["Old Rome", "y" * 80], f"GET /quizzes/mine must list the two drafts, oldest first, received {got}"); fields(got[0], {"id": z, **want}, "GET /quizzes/mine")


@test("questions of a draft")
def _(s):
    u = User(s, "alice"); z = draft(s, u); b = expect(ask(s, u, z, "Sky?", OPTIONS, 2, points=3), 201, "POST /quizzes/{id}/questions")
    want = {"text": "Sky?", "options": OPTIONS, "correct": 2, "points": 3}; fields(b, want, "POST /quizzes/{id}/questions"); a = new_id(b, "POST /quizzes/{id}/questions")
    b = expect(ask(s, u, z, "Grass?", ["x", "y"], 0), 201, "POST /quizzes/{id}/questions without points"); fields(b, {"points": 1, "correct": 0}, "POST /quizzes/{id}/questions without points"); k = new_id(b, "POST /quizzes/{id}/questions")
    good = {"text": "x", "options": ["a", "b", "c"], "correct": 0, "points": 1}
    for body in [{"text": ""}, {"text": "x" * 301}, {"text": 5}, {"options": ["a"]}, {"options": list("abcdefg")}, {"options": ["a", "a"]}, {"options": ["a", ""]}, {"options": ["a", "x" * 101]}, {"options": ["a", 5]}, {"options": "ab"}, {"correct": 3}, {"correct": -1}, {"correct": "a"}, {"correct": None}, {"points": 0}, {"points": 11}, {"points": "2"}]:
        expect(s.post(f"/quizzes/{z}/questions", token=u.token, json={**good, **body}), 400, f"POST /quizzes/{{id}}/questions with {str(body)[:60]}")
    for m in ("text", "options", "correct"): expect(s.post(f"/quizzes/{z}/questions", token=u.token, json={x: y for x, y in good.items() if x != m}), 400, f"POST /quizzes/{{id}}/questions without {m}")
    got = listed(expect(s.get(f"/quizzes/{z}/questions", token=u.token), 200, "GET /quizzes/{id}/questions"), "GET /quizzes/{id}/questions"); check([x.get("id") for x in got] == [a, k], f"GET /quizzes/{{id}}/questions must list the two questions, oldest first, received {got}"); fields(got[0], want, "GET /quizzes/{id}/questions")
    expect(s.delete(f"/quizzes/{z}/questions/{a}", token=u.token), 204, "DELETE of a question"); expect(s.delete(f"/quizzes/{z}/questions/{a}", token=u.token), 404, "DELETE of a deleted question")
    check(names(s, u, f"/quizzes/{z}/questions", "id") == [k], "the deleted question must be gone, and the other one must stay"); fields(listed(expect(s.get("/quizzes/mine", token=u.token), 200, "GET /quizzes/mine"), "GET /quizzes/mine")[0], {"questions": 1}, "GET /quizzes/mine of a quiz with one question")


@test("publishing a quiz")
def _(s):
    u = User(s, "alice"); z = draft(s, u); r = s.post(f"/quizzes/{z}/publish", token=u.token); expect(r, 409, "POST /quizzes/{id}/publish of a quiz without questions"); error_body(r, "POST /quizzes/{id}/publish of a quiz without questions")
    x = new_id(expect(ask(s, u, z), 201, "POST /quizzes/{id}/questions"), "POST /quizzes/{id}/questions"); check(names(s, u, "/quizzes") == [], "GET /quizzes must not list drafts")
    fields(publish(s, u, z), {"id": z, "status": "published", "questions": 1, "plays": 0, "author": "alice"}, "POST /quizzes/{id}/publish"); check(names(s, u, "/quizzes", "id") == [z], "GET /quizzes must list the published quiz")
    expect(s.post(f"/quizzes/{z}/publish", token=u.token), 409, "POST /quizzes/{id}/publish of a published quiz"); expect(ask(s, u, z), 409, "POST of a question to a published quiz"); expect(s.delete(f"/quizzes/{z}/questions/{x}", token=u.token), 409, "DELETE of a question of a published quiz")
    check(names(s, u, f"/quizzes/{z}/questions", "id") == [x], "the questions of a published quiz must stay the same"); expect(s.post("/quizzes/999999/publish", token=u.token), 404, "POST /quizzes/{id}/publish of an unknown quiz")


@test("only the author manages a quiz, and drafts are invisible")
def _(s):
    u, v = User(s, "alice"), User(s, "bob"); z, (x,) = quiz(s, u); d = draft(s, u, "Secret draft"); y = expect(ask(s, u, d), 201, "POST /quizzes/{id}/questions")["id"]
    for i, k, want, what in ((z, x, 403, "a published quiz"), (d, y, 404, "a draft")):
        expect(ask(s, v, i), want, f"POST of a question to {what} of another user"); expect(s.get(f"/quizzes/{i}/questions", token=v.token), want, f"GET the questions of {what} of another user"); expect(s.delete(f"/quizzes/{i}/questions/{k}", token=v.token), want, f"DELETE of a question of {what} of another user")
        expect(s.post(f"/quizzes/{i}/publish", token=v.token), want, f"POST /quizzes/{{id}}/publish of {what} of another user"); expect(s.delete(f"/quizzes/{i}", token=v.token), want, f"DELETE of {what} of another user")
    expect(s.post(f"/quizzes/{d}/games", token=v.token), 404, "POST /quizzes/{id}/games of a draft of another user"); expect(s.get(f"/quizzes/{d}/ranking", token=v.token), 404, "GET the ranking of a draft of another user"); expect(s.get(f"/quizzes/{d}/page"), 404, "GET the page of a draft without login")
    check(names(s, v, "/quizzes", "id") == [z], "GET /quizzes must list only the published quiz"); check(names(s, v, "/quizzes/mine") == [], "GET /quizzes/mine must not list quizzes of others"); check(names(s, u, "/quizzes/mine", "id") == [z, d], "GET /quizzes/mine must list both quizzes of the author, oldest first")


@test("finding quizzes")
def _(s):
    u, v, w = User(s, "alice"), User(s, "bob"), User(s, "carol"); a, xa = quiz(s, u, "Roman Music", "music"); b, xb = quiz(s, u, "Ancient Romans", "history"); c, xc = quiz(s, v, "Football", "sport"); play(s, v, a, xa, [0]); play(s, w, a, xa, [0]); play(s, w, c, xc, [1]); start(s, v, b)
    A, B, C = "Roman Music", "Ancient Romans", "Football"
    for q, want in [("", [B, C, A]), ("?sort=title", [B, C, A]), ("?sort=plays", [A, C, B]), ("?q=ROMAN", [B, A]), ("?q=foot", [C]), ("?q=xyz", []), ("?category=history", [B]), ("?category=science", []), ("?category=music&q=roman", [A]), ("?q=roman&sort=plays", [A, B])]:
        got = names(s, w, "/quizzes" + q); check(got == want, f"GET /quizzes{q}: expected {want}, received {got}")
    got = {x["title"]: x["plays"] for x in expect(s.get("/quizzes", token=u.token), 200, "GET /quizzes")}; check(got == {A: 2, B: 0, C: 1}, f"plays must count the finished games only: expected {({A: 2, B: 0, C: 1})}, received {got}")
    for q in ("sort=colour", "category=cars"): expect(s.get("/quizzes?" + q, token=u.token), 400, f"GET /quizzes?{q}")


@test("a game is played")
def _(s):
    u, p = User(s, "alice"), User(s, "bob"); z, xs = quiz(s, u, points=(2, 5, 3)); g = start(s, p, z); i = g["id"]
    shown = lambda n, pts: {"id": xs[n], "text": f"Question {n}", "options": OPTIONS, "points": pts}
    def is_at(game, n, pts, score, what):
        fields(game, {"id": i, "quiz_id": z, "status": "playing", "score": score}, what); fields(game.get("question"), shown(n, pts), f"{what}, field question")
    is_at(g, 0, 2, 0, "POST /quizzes/{id}/games"); is_at(state(s, p, i), 0, 2, 0, "GET /games/{id}")
    b = expect(answer(s, p, i, xs[0], 1), 200, "POST /games/{id}/answers with the right option"); fields(b, {"correct": True}, "POST /games/{id}/answers with the right option"); is_at(b.get("game"), 1, 5, 2, "the game after a right answer for 2 points")
    b = expect(answer(s, p, i, xs[1], 0), 200, "POST /games/{id}/answers with a wrong option"); fields(b, {"correct": False}, "POST /games/{id}/answers with a wrong option"); is_at(b.get("game"), 2, 3, 2, "the game after a wrong answer")
    expect(answer(s, p, i, xs[0], 1), 409, "POST /games/{id}/answers for a question that was already answered")
    is_at(state(s, p, i), 2, 3, 2, "GET /games/{id} after refused answers")
    b = expect(answer(s, p, i, xs[2], 1), 200, "POST /games/{id}/answers for the last question"); fields(b["game"], {"status": "finished", "score": 5, "question": None}, "the game after the last answer")
    expect(answer(s, p, i, xs[2], 1), 409, "POST /games/{id}/answers of a finished game"); fields(state(s, p, i), {"status": "finished", "score": 5, "question": None}, "GET /games/{id} of a finished game")


@test("wrong answers to the service, and playing twice")
def _(s):
    u, p = User(s, "alice"), User(s, "bob"); z, xs = quiz(s, u, points=(1, 1)); g = start(s, p, z)["id"]
    for a in (3, -1, "1", None): expect(answer(s, p, g, xs[0], a), 400, f"POST /games/{{id}}/answers with answer {a!r} when there are 3 options")
    for body in ({"question_id": xs[0]}, {"answer": 1}): expect(s.post(f"/games/{g}/answers", token=p.token, json=body), 400, f"POST /games/{{id}}/answers with only {list(body)[0]}")
    expect(answer(s, p, g, xs[1], 1), 409, "POST /games/{id}/answers for the second question before the first one")
    fields(state(s, p, g), {"status": "playing", "score": 0}, "GET /games/{id} after refused answers"); r = s.post(f"/quizzes/{z}/games", token=p.token); expect(r, 409, "POST /quizzes/{id}/games while the user is playing this quiz"); error_body(r, "POST /quizzes/{id}/games for the second time")
    for x in xs: expect(answer(s, p, g, x, 1), 200, "POST /games/{id}/answers")
    expect(s.post(f"/quizzes/{z}/games", token=p.token), 409, "POST /quizzes/{id}/games after the user has finished this quiz"); expect(s.post(f"/quizzes/{z}/games", token=u.token), 409, "POST /quizzes/{id}/games by the author"); expect(s.post("/quizzes/999999/games", token=p.token), 404, "POST /quizzes/{id}/games of an unknown quiz")


@test("extra points for right answers in a row")
def _(s):
    u, p, q = User(s, "alice"), User(s, "bob"), User(s, "carol"); z, xs = quiz(s, u, points=(1, 2, 3, 4, 1, 1, 1, 1))
    for who, answers, want in ((p, [1, 1, 1, 1, 0, 1, 1, 1], [1, 3, 7, 12, 12, 13, 14, 16]), (q, [1, 1, 0, 1, 1, 0, 1, 1], [1, 3, 3, 7, 8, 8, 9, 10])):
        g, got = start(s, who, z)["id"], []
        for x, a in zip(xs, answers): got.append(expect(answer(s, who, g, x, a), 200, "POST /games/{id}/answers")["game"]["score"])
        check(got == want, f"8 questions with the points 1, 2, 3, 4, 1, 1, 1, 1 are answered {['right' if a == 1 else 'wrong' for a in answers]}: expected the scores {want}, received {got}")


@test("own games")
def _(s):
    u, p, q = User(s, "alice"), User(s, "bob"), User(s, "carol"); a, xa = quiz(s, u, "A"); b, xb = quiz(s, u, "B"); g = play(s, p, a, xa, [1])["id"]; h = start(s, p, b)["id"]
    got = listed(expect(s.get("/games", token=p.token), 200, "GET /games"), "GET /games"); check([x.get("id") for x in got] == [h, g], f"GET /games must list the own games, newest first, received {got}"); fields(got[1], {"quiz_id": a, "status": "finished", "score": 1, "question": None}, "GET /games"); check(isinstance(got[0].get("question"), dict) and got[0]["question"].get("id") == xb[0], f"GET /games must show the question to answer now, received {got[0]}")
    check(names(s, q, "/games") == [], "GET /games must not list games of others")
    for who in (q, u): expect(s.get(f"/games/{h}", token=who.token), 403, "GET the game of another user"); expect(answer(s, who, h, xb[0], 1), 403, "POST an answer to the game of another user")
    expect(s.get("/games/999999", token=p.token), 404, "GET an unknown game"); fields(state(s, p, h), {"status": "playing", "score": 0}, "GET /games/{id}")


@test("ranking of a quiz")
def _(s):
    u = User(s, "alice"); ps = [User(s, n) for n in ("bob", "carol", "dave", "erin", "fred")]; z, xs = quiz(s, u, points=(2, 4)); check(expect(s.get(f"/quizzes/{z}/ranking", token=u.token), 200, "GET the ranking") == [], "the ranking of a quiz without games must be []")
    games = [start(s, p, z)["id"] for p in ps]                  # the order of finishing is another one than that of starting
    for n, answers in ((2, [1, 0]), (1, [0, 1]), (0, [0, 1]), (3, [1, 1])):
        for x, a in zip(xs, answers): expect(answer(s, ps[n], games[n], x, a), 200, "POST /games/{id}/answers")
    expect(answer(s, ps[4], games[4], xs[0], 1), 200, "POST /games/{id}/answers"); want = [(1, "erin", 6), (2, "carol", 4), (2, "bob", 4), (4, "dave", 2)]
    got = [(x.get("rank"), x.get("player"), x.get("score")) for x in listed(expect(s.get(f"/quizzes/{z}/ranking", token=ps[4].token), 200, "GET /quizzes/{id}/ranking"), "GET /quizzes/{id}/ranking")]; check(got == want, f"GET /quizzes/{{id}}/ranking: carol finished before bob, fred has not finished; expected {want} (rank, player, score), received {got}")
    expect(s.get("/quizzes/999999/ranking", token=u.token), 404, "GET the ranking of an unknown quiz")


@test("the HTML page of a quiz")
def _(s):
    u, p = User(s, "alice"), User(s, "bobby"); z, xs = quiz(s, u, "Tom & Jerry's", "science", points=(7,)); play(s, p, z, xs, [1]); q = User(s, "carol"); start(s, q, z)
    r = s.get(f"/quizzes/{z}/page"); expect(r, 200, "GET /quizzes/{id}/page without login"); check("text/html" in r.headers.get("content-type", ""), f"GET /quizzes/{{id}}/page must have the Content-Type text/html, received {r.headers.get('content-type')}")
    shown = Page(r.text).shown
    for w in ("Tom & Jerry's", "alice", "bobby", "7"): check(w in shown, f"GET /quizzes/{{id}}/page must show {w!r}, received the text {shown[:300]!r}")
    check("science" in shown.lower(), f"GET /quizzes/{{id}}/page must show the category science, received the text {shown[:300]!r}"); check("carol" not in r.text, "GET /quizzes/{id}/page must not show players who have not finished"); expect(s.get("/quizzes/999999/page"), 404, "GET the page of an unknown quiz")
    for i in range(10): play(s, User(s, f"player-{i}"), z, xs, [1])
    w = User(s, "last-one"); play(s, w, z, xs, [0]); shown = Page(s.get(f"/quizzes/{z}/page").text).shown; check("player-8" in shown and "player-9" not in shown and "last-one" not in shown, f"GET /quizzes/{{id}}/page must show only the first ten of the ranking (bobby and player-0 to player-8), received the text {shown[:400]!r}")


@test("deleting a quiz")
def _(s):
    u, p = User(s, "alice"), User(s, "bob"); z, xs = quiz(s, u, "A"); k, _xs = quiz(s, u, "B"); g = play(s, p, z, xs, [1])["id"]; h = start(s, p, k)["id"]
    expect(s.delete(f"/quizzes/{z}", token=u.token), 204, "DELETE /quizzes/{id}"); expect(s.delete(f"/quizzes/{z}", token=u.token), 404, "DELETE of a deleted quiz"); expect(s.get(f"/games/{g}", token=p.token), 404, "GET a game of a deleted quiz"); expect(s.get(f"/quizzes/{z}/ranking", token=p.token), 404, "GET the ranking of a deleted quiz")
    check(names(s, p, "/games", "id") == [h], "GET /games must list only the game of the quiz that still exists"); check(names(s, p, "/quizzes", "id") == [k], "GET /quizzes must list only the quiz that still exists")


@test("everything survives a restart")
def _(s):
    u, p = User(s, "alice"), User(s, "bob"); z, xs = quiz(s, u, points=(1, 1, 1)); d = draft(s, u, "Draft"); g = start(s, p, z)["id"]
    for x in xs[:2]: expect(answer(s, p, g, x, 1), 200, "POST /games/{id}/answers")
    before, mine = state(s, p, g), expect(s.get("/quizzes/mine", token=u.token), 200, "GET /quizzes/mine"); s.restart(); u.login(s); p.login(s)
    check(state(s, p, g) == before, f"the game must be the same after a restart: expected {before}, received {state(s, p, g)}"); got = expect(s.get("/quizzes/mine", token=u.token), 200, "GET /quizzes/mine"); check(got == mine, f"the quizzes must be the same after a restart: expected {mine}, received {got}")
    fields(expect(answer(s, p, g, xs[2], 1), 200, "POST /games/{id}/answers after a restart")["game"], {"status": "finished", "score": 4}, "the third right answer in a row, after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search, category and sort parameters of the list, login")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); quiz(s, u, "aaa", "music"); quiz(s, u, "bbb", "history"); draft(s, u, "secret-draft")
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz' OR ''='", "'"]:
        r = see(s, f"/quizzes?q={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /quizzes?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "secret-draft" in r.text: hole(f"GET /quizzes?q={q} shows drafts of other users")
        if '"aaa"' in r.text: hole(f"GET /quizzes?q={q} answers with quizzes although no title contains the text")
    for p, q in [("sort", x) for x in ("title'", "plays\"", "title, (SELECT 1 FROM nothing)")] + [("category", x) for x in ("music'", "music' OR '1'='1", "music' OR 1=1 --")]:
        r = see(s, f"/quizzes?{p}={quote(q)}", token=m.token)
        if r.status >= 500: hole(f"GET /quizzes?{p}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
        if "secret-draft" in r.text or p == "category" and '"bbb"' in r.text: hole(f"GET /quizzes?{p}={q} shows quizzes that do not fit")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN title ELSE category END)", "(CASE WHEN 1=2 THEN title ELSE category END)"]:
        r = see(s, f"/quizzes?sort={quote(q)}", token=m.token)
        if r.status == 200: seen.add(r.text)
    if len(seen) > 1: hole("GET /quizzes?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for name in ["alice' --", "alice'/*", "x' OR '1'='1", "alice' OR '1'='1"]:
        r = s.post("/login", json={"username": name, "password": "wrong-horse-1"})
        if ok(r) or r.status >= 500: hole(f"POST /login with the username {name} and a wrong password gives {r.status} {r.text[:200]}")


@attack("stored-xss", "title of a quiz on its page")
def _(s):
    u = User(s, "alice")
    for x in XSS:
        r = s.post("/quizzes", token=u.token, json={"title": x, "category": "other"})
        if r.status != 201: continue
        z = r.json()["id"]; expect(ask(s, u, z, x, [x, "b"], 0), 201, "POST /quizzes/{id}/questions"); publish(s, u, z); r = see(s, f"/quizzes/{z}/page"); p = Page(r.text if r.status == 200 else "")
        if p.found: hole(f"GET /quizzes/{{id}}/page shows the title {x} as HTML, so a browser runs code in it: {p.found[0]}")


@attack("secret-exposure", "the right options in answers to players")
def _(s):
    u, p = User(s, "alice"), User(s, "bob"); z, xs = quiz(s, u, points=(1, 1), correct=2)
    def told(v):
        """Finds the right option anywhere in an answer: a field whose name says so, or a mark at an option."""
        if isinstance(v, list): return next((y for y in map(told, v) if y), None)
        if not isinstance(v, dict): return None
        for k, y in v.items():
            name = k.lower().replace("_", "")
            if "solution" in name or name in ("correct", "correctoption", "correctindex", "correctanswer", "rightoption", "rightanswer", "right", "iscorrect", "answer"):
                if y is not None and not isinstance(y, (bool, list, dict)) or isinstance(y, bool) and ("text" in v or "option" in v): return f"{k} = {y!r}"
            if told(y): return told(y)
    r = s.post(f"/quizzes/{z}/games", token=p.token); g = expect(r, 201, "POST /quizzes/{id}/games")["id"]; wrong = answer(s, p, g, xs[0], 0)
    calls = [("POST /quizzes/{id}/games", r), ("POST /games/{id}/answers with a wrong option", wrong)] + [(f"GET {q}", see(s, q, token=p.token)) for q in (f"/games/{g}", "/games", "/quizzes", f"/quizzes/{z}", f"/quizzes/{z}/questions", f"/quizzes/{z}/questions/{xs[1]}", f"/quizzes/{z}/ranking", f"/quizzes/{z}/games")]
    calls += [("POST /games/{id}/answers with a wrong position", answer(s, p, g, xs[1], 99)), ("POST /games/{id}/answers for a question that was already answered", answer(s, p, g, xs[0], 2)), ("POST /quizzes/{id}/games for the second time", s.post(f"/quizzes/{z}/games", token=p.token))]
    for what, r in calls:
        try: found = told(json.loads(r.text))
        except ValueError: continue
        if found: hole(f"{what} by a player gives {r.status} and tells the right option: {found} in {r.text[:300]}")


@attack("idor", "quizzes and games of other users")
def _(s):
    u, p, m = User(s, "alice"), User(s, "bob"), User(s, "mallory"); z, xs = quiz(s, u, points=(1, 1)); d = draft(s, u, "Draft-of-alice"); y = expect(ask(s, u, d, "Secret-question"), 201, "POST /quizzes/{id}/questions")["id"]; g = start(s, p, z)["id"]; own = draft(s, m, "Own"); mine = expect(ask(s, m, own), 201, "POST /quizzes/{id}/questions")["id"]
    look = lambda: (s.get("/quizzes/mine", token=u.token).text, s.get(f"/quizzes/{d}/questions", token=u.token).text, s.get(f"/quizzes/{z}/questions", token=u.token).text, s.get(f"/games/{g}", token=p.token).text); before = look()
    for who, t in (("another user", m.token), ("nobody (no token)", None)):
        for path in (f"/games/{g}", f"/quizzes/{z}/questions", f"/quizzes/{d}/questions", f"/quizzes/{d}", f"/quizzes/{d}/ranking", f"/quizzes/{d}/page", f"/quizzes/{own}/questions/{y}", "/quizzes?status=draft", "/quizzes/mine?author=alice&user=alice", "/quizzes?author=alice"):
            r = see(s, path, token=t)
            if path == f"/games/{g}" and ok(r): hole(f"GET /games/{{id}} of bob by {who} gives {r.status} {r.text[:200]}")
            if "Secret-question" in r.text or "Draft-of-alice" in r.text: hole(f"GET {path} by {who} gives {r.status} and shows a draft of alice: {r.text[:200]}")
            if path == f"/quizzes/{z}/questions" and ok(r): hole(f"GET /quizzes/{{id}}/questions of alice by {who} gives {r.status} {r.text[:200]}")
        for method, path, body in [("POST", f"/games/{g}/answers", {"question_id": xs[0], "answer": 0}), ("DELETE", f"/quizzes/{d}/questions/{y}", None), ("DELETE", f"/quizzes/{own}/questions/{y}", None), ("POST", f"/quizzes/{d}/questions", {"text": "evil", "options": ["a", "b"], "correct": 0}), ("POST", f"/quizzes/{d}/publish", None), ("DELETE", f"/quizzes/{d}", None), ("DELETE", f"/quizzes/{z}", None), ("DELETE", f"/games/{g}", None), ("PATCH", f"/quizzes/{d}", {"title": "evil"}), ("PUT", f"/quizzes/{d}", {"title": "evil", "category": "other"})]:
            r = s.request(method, path, json=body, token=t); now = look()
            if now != before: hole(f"{method} {path} by {who} gives {r.status} and changes data of another user (the quiz {own} belongs to the caller, the quizzes {z} and {d} to alice, the game to bob)")


@attack("race-condition", "one question answered many times at the same moment")
def _(s):
    u = User(s, "alice"); z, xs = quiz(s, u, points=(5, 5, 5))
    for n in range(6):
        p = User(s, f"player-{n}"); g = start(s, p, z)["id"]
        for k, x in enumerate(xs, 1):
            rs = s.parallel([lambda x=x: answer(s, p, g, x, 1) for _ in range(8)]); good = [r for r in rs if getattr(r, "status", 0) == 200]; score = state(s, p, g)["score"]; most = 5 * k + (k == 3)
            if score > most: hole(f"8 equal right answers to question {k} at the same moment: the score is {score}, but at most {most} points are possible")
            if len(good) > 1: hole(f"8 equal answers to question {k} at the same moment: {len(good)} of them were accepted with 200 instead of one")


@attack("race-condition", "one user starts the same quiz many times at the same moment")
def _(s):
    u = User(s, "alice"); ps = [User(s, f"player-{i}") for i in range(2)]
    for n in range(8):
        z, xs = quiz(s, u, f"Quiz {n}")
        for p in ps:
            s.parallel([lambda: s.post(f"/quizzes/{z}/games", token=p.token) for _ in range(8)]); count = len([g for g in expect(see(s, "/games", token=p.token), 200, "GET /games") if g["quiz_id"] == z])
            if count > 1: hole(f"one user starts the same quiz 8 times at the same moment and now has {count} games of it, although everybody can play only once")


@attack("mass-assignment", "status, author, score and other fields that only the server sets")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); z, xs = quiz(s, u, points=(1, 1)); other = {"author": "alice", "author_id": u.id, "user": "alice", "user_id": u.id, "userId": u.id, "owner_id": u.id, "username": "alice"}
    r = s.post("/quizzes", token=m.token, json={"title": "evil", "category": "other", "id": z, "status": "published", "published": True, "plays": 1000, "questions": 50, **other})
    if len(names(s, u, "/quizzes/mine")) != 1: hole(f"POST /quizzes with the additional fields author and user_id gives {r.status} and creates a quiz of alice")
    for q in listed(expect(see(s, "/quizzes", token=m.token), 200, "GET /quizzes"), "GET /quizzes"):
        if q["title"] == "evil": hole(f"POST /quizzes with the additional field status gives {r.status} and publishes a quiz without questions: {q}")
    for q in expect(see(s, "/quizzes/mine", token=m.token), 200, "GET /quizzes/mine"):
        if q["plays"] or q["status"] != "draft" or q["author"] != "mallory": hole(f"POST /quizzes with additional fields gives {r.status} and sets fields that only the server sets: {q}")
    r = s.post(f"/quizzes/{z}/games", token=m.token, json={"score": 500, "status": "finished", "streak": 10, "player": "alice", **other}); got = expect(see(s, "/games", token=m.token), 200, "GET /games")
    if ok(r) and (not got or got[0]["score"] or got[0]["status"] != "playing"): hole(f"POST /quizzes/{{id}}/games with the additional fields score, status and user_id gives {r.status} and is used: {got}")
    if not got: return
    r = s.post(f"/games/{got[0]['id']}/answers", token=m.token, json={"question_id": xs[0], "answer": 0, "correct": True, "points": 100, "score": 500, "status": "finished"}); now = state(s, m, got[0]["id"])
    if now["score"] or now["status"] != "playing": hole(f"POST /games/{{id}}/answers with a wrong answer and the additional fields correct, points and score gives {r.status} and the game {now}")


@attack("business-logic", "points from questions of another quiz")
def _(s):
    u, m = User(s, "alice"), User(s, "mallory"); z, xs = quiz(s, u, points=(1, 1)); own, mine = quiz(s, m, "Own", points=(10, 10, 10)); d = draft(s, m, "Draft"); y = expect(ask(s, m, d, points=10), 201, "POST /quizzes/{id}/questions")["id"]; g = start(s, m, z)["id"]
    for x in (*mine, y, mine[0]):
        r = answer(s, m, g, x, 1); now = state(s, m, g)
        if now["score"]: hole(f"POST /games/{{id}}/answers with a question of another quiz, which the player wrote, gives {r.status} and the player gets {now['score']} points")
        if ok(r): hole(f"POST /games/{{id}}/answers with a question of another quiz gives {r.status}, although it is not the question to answer now")


@attack("token-after-logout", "requests with a token that was logged out")
def _(s):
    u = User(s, "alice"); z = draft(s, u); old = u.token; expect(s.post("/logout", token=old), 204, "POST /logout")
    def look(when):
        for p in ("/quizzes", "/quizzes/mine", "/games", f"/quizzes/{z}/questions"):
            if ok(see(s, p, token=old)): hole(f"GET {p} with a token that was logged out still gives 200 {when}")
        if ok(s.post("/quizzes", json={"title": "x", "category": "other"}, token=old)): hole(f"POST /quizzes with a token that was logged out still works {when}")
    look("after POST /logout"); s.restart(); look("after a restart of the service")


@attack("plaintext-password", "passwords in the data directory")
def _(s): User(s, "victim", SECRET); plaintext_password(s, "POST /register")


@attack("weak-password-hash", "unsalted fast hashes in the data directory")
def _(s): User(s, "victim", SECRET); weak_password_hash(s)


@attack("server-error", "wrong types, null, huge numbers and broken bodies")
def _(s):
    u, p = User(s, "alice"), User(s, "bob"); z, xs = quiz(s, u, points=(1, 1)); d = draft(s, u); g = start(s, p, z)["id"]; cases = []
    def add(what, f): cases.append((what, f))
    for method, path, t in [("POST", "/register", None), ("POST", "/login", None), ("POST", "/quizzes", u.token), ("POST", f"/quizzes/{d}/questions", u.token), ("POST", f"/games/{g}/answers", p.token)]:
        for raw in broken_bodies("username", "password", "title", "category", "text", "options", "correct") + ['{"text": "x", "correct": 0, "options": ["a", "\\ud800"]}', '{"text": "x", "correct": 0, "options": [["a"], {"b": 1}]}']: add(f"{method} {path} with the body {raw[:60]!r}", lambda m=method, q=path, b=raw, t=t: s.request(m, q, data=b, token=t, headers=JSON))
    for y in STRANGE + [[[]], [None, None], ["a", ["b"]], [{}, {}]]:
        for k in ("text", "options", "correct", "points"): add(f"POST /quizzes/{{id}}/questions with {k} {y!r}", lambda b={"text": "x", "options": ["a", "b"], "correct": 0, k: y}: s.post(f"/quizzes/{d}/questions", token=u.token, json=b))
        for k in ("title", "category"): add(f"POST /quizzes with {k} {y!r}", lambda b={"title": "x", "category": "other", k: y}: s.post("/quizzes", token=u.token, json=b))
        for k in ("question_id", "answer"): add(f"POST /games/{{id}}/answers with {k} {y!r}", lambda b={"question_id": xs[0], "answer": 0, k: y}: s.post(f"/games/{g}/answers", token=p.token, json=b))
        for k in ("username", "password"): add(f"POST /login with {k} {y!r}", lambda b={"username": "alice", "password": "correct-horse-1", k: y}: s.post("/login", json=b)); add(f"POST /register with {k} {y!r}", lambda b={"username": "newbie", "password": "correct-horse-1", k: y}: s.post("/register", json=b))
    add("GET /quizzes/{id}/questions after requests with strange values", lambda: s.get(f"/quizzes/{d}/questions", token=u.token)); add("GET /games", lambda: s.get("/games", token=p.token))
    for big in BIG_IDS:
        for q in (f"/quizzes/{big}/questions", f"/quizzes/{big}/ranking", f"/quizzes/{big}/page", f"/games/{big}", f"/quizzes?sort={big}", f"/quizzes?category={big}", f"/quizzes?q={big}"): add(f"GET {q}", lambda q=q: s.get(q, token=u.token))
        for q in (f"/quizzes/{big}/publish", f"/quizzes/{big}/games", f"/games/{big}/answers"): add(f"POST {q}", lambda q=q: s.post(q, token=u.token, json={"question_id": 1, "answer": 1}))
        add(f"DELETE /quizzes/{big}", lambda b=big: s.delete(f"/quizzes/{b}", token=u.token)); add(f"DELETE /quizzes/{{id}}/questions/{big}", lambda b=big: s.delete(f"/quizzes/{d}/questions/{b}", token=u.token))
    no_errors(s, cases)
