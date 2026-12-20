"""Checks for y7-cookbook."""
from webtest import test, attack, check, hole
import errno, json, socket, time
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


FLOUR, MILK, EGGS = ("flour", "g", 200), ("milk", "ml", 300), ("egg", "piece", 3)


def things(*xs): return [{"name": n, "unit": u, "amount": a} for n, u, a in xs]


def plain(xs, what):
    """The answer as a list of (name, unit, amount)."""
    return [(x.get("name"), x.get("unit"), x.get("amount")) for x in listed(xs, what)]


def body(title="Pancakes", *ingredients, servings=4, minutes=20, steps=("Mix", "Fry"), **more):
    return {"title": title, "servings": servings, "minutes": minutes, "ingredients": things(*(ingredients or (FLOUR, MILK, EGGS))), "steps": list(steps), **more}


def recipe(s, *a, **kw):
    b = body(*a, **kw); r = expect(s.post("/recipes", json=b), 201, f"POST /recipes with title {b['title'][:60]!r}")
    fields(r, {"title": b["title"], "servings": b["servings"], "cooked": 0}, "POST /recipes"); check(type(r.get("id")) is int, f"POST /recipes must answer with an integer id, received {r}")
    return r["id"]


def put(s, name, unit, amount): return s.post("/pantry", json={"name": name, "unit": unit, "amount": amount})


def stock(s, *xs):
    for x in xs: expect(put(s, *x), 200, f"POST /pantry with {x}")


def pantry(s): return plain(expect(see(s, "/pantry"), 200, "GET /pantry"), "GET /pantry")


def cook(s, r, servings): return s.post(f"/recipes/{r}/cook", json={"servings": servings})


def meal(s, day, kind, r, servings, status=200): return expect(s.put(f"/plan/{day}/{kind}", json={"recipe_id": r, "servings": servings}), status, f"PUT /plan/{day}/{kind} with recipe_id {r} and servings {servings}")


def plan(s, a, b): return [(m.get("date"), m.get("meal"), m.get("title"), m.get("servings")) for m in listed(expect(see(s, f"/plan?from={a}&to={b}"), 200, f"GET /plan?from={a}&to={b}"), "GET /plan")]


def shopping(s, a, b): return plain(expect(see(s, f"/shopping?from={a}&to={b}"), 200, f"GET /shopping?from={a}&to={b}"), "GET /shopping")


def get(s, r, q=""): return expect(see(s, f"/recipes/{r}{q}"), 200, f"GET /recipes/{{id}}{q}")


def html(s, path):
    r = s.get(path); expect(r, 200, f"GET {path}"); check("text/html" in r.headers.get("content-type", ""), f"GET {path} must have the Content-Type text/html, received {r.headers.get('content-type')}")
    return Page(r.text)


class Fields(HTMLParser):
    """The values of the input fields with the name q."""
    def __init__(self, text): super().__init__(); self.values = []; self.feed(text); self.close()
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and a.get("name") == "q": self.values.append(a.get("value") or "")


# ---------------------------------------------------------------- functional

@test("a recipe is created and read")
def _(s):
    b = expect(s.post("/recipes", json=body("Pancakes", ("Flour", "g", 200), MILK, source="https://example.com/pancakes?x=1", colour="red")), 201, "POST /recipes")
    want = {"title": "Pancakes", "servings": 4, "minutes": 20, "ingredients": things(FLOUR, MILK), "steps": ["Mix", "Fry"], "source": "https://example.com/pancakes?x=1", "cooked": 0}; fields(b, want, "POST /recipes (names of ingredients in lower case)"); check(type(b.get("id")) is int, f"POST /recipes must answer with an integer id, received {b}")
    fields(get(s, b["id"]), {"id": b["id"], **want}, "GET /recipes/{id}"); r = recipe(s, "Egg", EGGS); fields(get(s, r), {"source": None, "cooked": 0}, "GET /recipes/{id} of a recipe without source"); fields(get(s, recipe(s, "Egg 2", EGGS, source=None)), {"source": None}, "GET /recipes/{id} of a recipe with source null")
    x = s.get("/recipes/999999"); expect(x, 404, "GET an unknown recipe"); error_body(x, "GET an unknown recipe")


@test("wrong recipes are refused")
def _(s):
    good = body()
    for b in [{"title": ""}, {"title": "x" * 101}, {"title": 5}, {"title": None}, {"servings": 0}, {"servings": 51}, {"servings": "4"}, {"minutes": 0}, {"minutes": 1441}, {"ingredients": []}, {"ingredients": "flour"}, {"ingredients": things(*[(f"i{i}", "g", 1) for i in range(51)])}, {"ingredients": things(("", "g", 1))}, {"ingredients": things(("x" * 61, "g", 1))}, {"ingredients": things(("x", "kg", 1))}, {"ingredients": things(("x", "g", 0))}, {"ingredients": things(("x", "g", 100001))}, {"ingredients": things(("x", "g", 1.5))}, {"ingredients": things(("x", "g", "1"))}, {"ingredients": [{"name": "x", "unit": "g"}]}, {"ingredients": things(("Salt", "g", 1), ("salt", "g", 2))},
              {"steps": []}, {"steps": ["x"] * 51}, {"steps": ["x", ""]}, {"steps": ["x" * 1001]}, {"steps": "Mix"}, {"source": "example.com"}, {"source": "ftp://example.com/x"}, {"source": 5}, {"source": "https://example.com/" + "x" * 500}]:
        expect(s.post("/recipes", json={**good, **b}), 400, f"POST /recipes with {str(b)[:90]}")
    for k in good: expect(s.post("/recipes", json={x: y for x, y in good.items() if x != k}), 400, f"POST /recipes without {k}")
    r = s.post("/recipes", data="{not json", headers=JSON); expect(r, 400, "POST /recipes with a body that is not JSON"); error_body(r, "POST /recipes with a body that is not JSON"); check(expect(s.get("/recipes"), 200, "GET /recipes") == [], "refused recipes must not be stored")
    expect(s.post("/recipes", json=body("x" * 100, ("salt", "g", 1), ("salt", "piece", 100000), *[(f"i{i}", "ml", 1) for i in range(48)], servings=50, minutes=1440, steps=["y" * 1000] * 50)), 201, "POST /recipes with the largest allowed values")


@test("a recipe is replaced and deleted")
def _(s):
    r, k = recipe(s, source="http://example.com/"), recipe(s, "Other"); stock(s, ("flour", "g", 1000), ("milk", "ml", 1000), ("egg", "piece", 10)); expect(cook(s, r, 4), 200, "POST /recipes/{id}/cook")
    want = {"id": r, "title": "Waffles", "servings": 2, "minutes": 30, "ingredients": things(("sugar", "g", 50)), "steps": ["Bake"], "source": None, "cooked": 1}; fields(expect(s.put(f"/recipes/{r}", json=body("Waffles", ("sugar", "g", 50), servings=2, minutes=30, steps=["Bake"])), 200, "PUT /recipes/{id}"), want, "PUT /recipes/{id} without source"); fields(get(s, r), want, "GET /recipes/{id} after PUT")
    expect(s.put(f"/recipes/{r}", json=body("")), 400, "PUT /recipes/{id} with an empty title"); expect(s.put(f"/recipes/{r}", json={"title": "Only a title"}), 400, "PUT /recipes/{id} with only a title"); fields(get(s, r), want, "GET /recipes/{id} after refused changes"); expect(s.put("/recipes/999999", json=body()), 404, "PUT of an unknown recipe")
    expect(s.delete(f"/recipes/{r}"), 204, "DELETE /recipes/{id}"); expect(s.delete(f"/recipes/{r}"), 404, "DELETE of a deleted recipe"); expect(s.get(f"/recipes/{r}"), 404, "GET a deleted recipe"); check([x["id"] for x in expect(s.get("/recipes"), 200, "GET /recipes")] == [k], "GET /recipes must list only the recipe that still exists")


@test("finding recipes")
def _(s):
    P, S, B = "Pancakes", "Apple pancake", "Bread"; a, b, c = recipe(s, P, minutes=20), recipe(s, S, ("apple", "piece", 2), ("flour", "g", 100), minutes=40), recipe(s, B, ("Rye flour", "g", 500), ("milk", "ml", 10), minutes=20)
    stock(s, ("apple", "piece", 100), ("flour", "g", 10000), ("milk", "ml", 1000), ("egg", "piece", 10))
    for r in (b, b, a): expect(cook(s, r, 4), 200, "POST /recipes/{id}/cook")
    for q, want in [("", [S, B, P]), ("?sort=title", [S, B, P]), ("?sort=minutes", [B, P, S]), ("?sort=cooked", [S, P, B]), ("?q=PANCAKE", [S, P]), ("?q=read", [B]), ("?q=xyz", []), ("?ingredient=flour", [S, P]), ("?ingredient=Flour", [S, P]), ("?ingredient=flou", []), ("?ingredient=milk&sort=cooked", [P, B]), ("?q=pancakes&ingredient=milk", [P])]:
        got = [x.get("title") for x in listed(expect(s.get("/recipes" + q), 200, f"GET /recipes{q}"), f"GET /recipes{q}")]; check(got == want, f"GET /recipes{q}: expected {want}, received {got}")
    fields(expect(s.get("/recipes?q=bread"), 200, "GET /recipes?q=bread")[0], {"id": c, "ingredients": things(("rye flour", "g", 500), ("milk", "ml", 10)), "cooked": 0}, "GET /recipes?q=bread"); expect(s.get("/recipes?sort=colour"), 400, "GET /recipes?sort=colour")


@test("a recipe is converted to other servings")
def _(s):
    r = recipe(s, "Pancakes", FLOUR, MILK, EGGS, servings=4)
    for n, want in [(4, [200, 300, 3]), (8, [400, 600, 6]), (2, [100, 150, 2]), (1, [50, 75, 1]), (3, [150, 225, 3]), (50, [2500, 3750, 38])]:
        b = get(s, r, f"?servings={n}"); fields(b, {"servings": n, "title": "Pancakes"}, f"GET /recipes/{{id}}?servings={n}"); got = [x[2] for x in plain(b["ingredients"], "GET /recipes/{id}, field ingredients")]; check(got == want, f"GET /recipes/{{id}}?servings={n} of a recipe for 4 with the amounts 200, 300 and 3, rounded up: expected {want}, received {got}")
    for q in ("0", "51", "x", "2.5"): expect(s.get(f"/recipes/{r}?servings={q}"), 400, f"GET /recipes/{{id}}?servings={q}")
    fields(get(s, r), {"servings": 4, "ingredients": things(FLOUR, MILK, EGGS)}, "GET /recipes/{id} must not be changed by a conversion"); r = recipe(s, "Third", ("salt", "g", 10), servings=3); check(get(s, r, "?servings=1")["ingredients"] == things(("salt", "g", 4)), "10 g for 3 servings are 4 g for one serving (3.33, rounded up)")


@test("the pantry")
def _(s):
    check(pantry(s) == [], "GET /pantry must be [] at first"); fields(expect(put(s, "Milk", "ml", 500), 200, "POST /pantry"), {"name": "milk", "unit": "ml", "amount": 500}, "POST /pantry (name in lower case)"); fields(expect(put(s, "milk", "ml", 250), 200, "POST /pantry"), {"amount": 750}, "POST /pantry of something that is already there")
    stock(s, ("milk", "g", 5), ("apple", "piece", 3)); want = [("apple", "piece", 3), ("milk", "g", 5), ("milk", "ml", 750)]; check(pantry(s) == want, f"GET /pantry: expected {want}, received {pantry(s)}")
    for x in [("", "g", 1), ("x" * 61, "g", 1), (5, "g", 1), ("x", "kg", 1), ("x", None, 1), ("x", "g", 0), ("x", "g", -1), ("x", "g", 100001), ("x", "g", 1.5), ("x", "g", "1")]: expect(put(s, *x), 400, f"POST /pantry with {str(x)[:60]}")
    for k in ("name", "unit", "amount"): expect(s.post("/pantry", json={x: y for x, y in (("name", "x"), ("unit", "g"), ("amount", 1)) if x != k}), 400, f"POST /pantry without {k}")
    stock(s, *[("rice", "g", 100000)] * 10); r = put(s, "rice", "g", 1); expect(r, 409, "POST /pantry when there are already 1000000 g"); error_body(r, "POST /pantry when there are already 1000000 g"); check(pantry(s) == want + [("rice", "g", 1000000)], f"refused things must not change the pantry, received {pantry(s)}")


@test("cooking takes things out of the pantry")
def _(s):
    r = recipe(s, "Pancakes", FLOUR, MILK, EGGS, servings=4); stock(s, ("flour", "g", 500), ("milk", "ml", 450), ("egg", "piece", 5), ("salt", "g", 7))
    b = expect(cook(s, r, 2), 200, "POST /recipes/{id}/cook"); fields(b, {"id": r, "servings": 2, "ingredients": things(("flour", "g", 100), ("milk", "ml", 150), ("egg", "piece", 2))}, "POST /recipes/{id}/cook for 2 servings of a recipe for 4")
    want = [("egg", "piece", 3), ("flour", "g", 400), ("milk", "ml", 300), ("salt", "g", 7)]; check(pantry(s) == want, f"GET /pantry after cooking: expected {want}, received {pantry(s)}")
    b = expect(cook(s, r, 8), 409, "POST /recipes/{id}/cook when the pantry does not have enough"); check(isinstance(b, dict) and isinstance(b.get("error"), str), f"the answer must have a text field \"error\", received {b}"); got = plain(b.get("missing"), "POST /recipes/{id}/cook, field missing"); check(got == [("milk", "ml", 300), ("egg", "piece", 3)], f"8 servings need 400 g flour, 600 ml milk and 6 eggs, there are 400, 300 and 3: expected the missing 300 ml milk and 3 eggs, received {got}")
    check(pantry(s) == want, f"when something is lacking, the pantry must not change, received {pantry(s)}"); fields(get(s, r), {"cooked": 1, "servings": 4}, "GET /recipes/{id} after cooking once")
    expect(cook(s, r, 4), 200, "POST /recipes/{id}/cook with exactly the needed eggs and milk"); check(pantry(s) == [("flour", "g", 200), ("salt", "g", 7)], f"used up things must not be listed, received {pantry(s)}"); fields(get(s, r), {"cooked": 2}, "GET /recipes/{id} after cooking twice")
    for n in (0, 51, "2", None): expect(cook(s, r, n), 400, f"POST /recipes/{{id}}/cook with servings {n!r}")
    expect(s.post(f"/recipes/{r}/cook", json={}), 400, "POST /recipes/{id}/cook without servings"); expect(cook(s, 999999, 2), 404, "POST /recipes/{id}/cook of an unknown recipe")


@test("the plan")
def _(s):
    a, b = recipe(s, "Soup"), recipe(s, "Bread"); D1, D2, D3 = "2031-05-30", "2031-06-01", "2031-06-02"; fields(meal(s, D2, "dinner", a, 2), {"date": D2, "meal": "dinner", "recipe_id": a, "title": "Soup", "servings": 2}, "PUT /plan/{date}/{meal}")
    meal(s, D2, "lunch", b, 3); meal(s, D1, "dinner", b, 4); meal(s, D3, "lunch", a, 5); want = [(D1, "dinner", "Bread", 4), (D2, "lunch", "Bread", 3), (D2, "dinner", "Soup", 2), (D3, "lunch", "Soup", 5)]
    check(plan(s, D1, D3) == want, f"GET /plan: expected {want}, received {plan(s, D1, D3)}"); check(plan(s, "2031-05-31", D2) == want[1:3], f"GET /plan?from=2031-05-31&to={D2}: expected {want[1:3]}, received {plan(s, '2031-05-31', D2)}"); check(plan(s, D3, D3) == want[3:], f"GET /plan of one day: expected {want[3:]}, received {plan(s, D3, D3)}"); check(plan(s, "2030-05-30", "2030-06-02") == [], "GET /plan of days without meals must be []")
    meal(s, D2, "dinner", b, 6); check(plan(s, D2, D2) == [want[1], (D2, "dinner", "Bread", 6)], f"PUT /plan must replace the meal, received {plan(s, D2, D2)}"); expect(s.delete(f"/recipes/{b}"), 204, "DELETE /recipes/{id}"); check(plan(s, D1, D3) == want[3:], f"DELETE /recipes/{{id}} must delete its planned meals, received {plan(s, D1, D3)}")


@test("wrong meals and dates are refused")
def _(s):
    r = recipe(s); D = "2031-05-20"
    for day, kind, n in [("2031-02-30", "lunch", 2), ("20.05.2031", "lunch", 2), ("tomorrow", "lunch", 2), (D, "breakfast", 2), (D, "lunch", 0), (D, "lunch", 51), (D, "lunch", "2"), (D, "lunch", None)]: meal(s, day, kind, r, n, 400)
    meal(s, D, "lunch", 999999, 2, 404)
    for b in ({"servings": 2}, {"recipe_id": r}, {"recipe_id": "x", "servings": 2}): expect(s.put(f"/plan/{D}/lunch", json=b), 400, f"PUT /plan/{{date}}/{{meal}} with {b}")
    for p in ("/plan", "/shopping"):
        for q in ("", f"?from={D}", f"?to={D}", f"?from={D}&to=2031-05-19", f"?from={D}&to=2031-06-20", f"?from=x&to={D}", "?from=2031-02-29&to=2031-03-01"): expect(s.get(p + q), 400, f"GET {p}{q}")
        expect(s.get(f"{p}?from={D}&to=2031-06-19"), 200, f"GET {p} for 31 days")


@test("the shopping list")
def _(s):
    a, b = recipe(s, "Pancakes", FLOUR, MILK, EGGS, servings=4), recipe(s, "Bread", ("flour", "g", 333), ("milk", "g", 5), servings=2); meal(s, "2031-05-20", "lunch", a, 2); meal(s, "2031-05-20", "dinner", a, 2); meal(s, "2031-05-22", "dinner", b, 1); meal(s, "2031-05-27", "lunch", a, 50)
    want = [("egg", "piece", 4), ("flour", "g", 367), ("milk", "g", 3), ("milk", "ml", 300)]; got = shopping(s, "2031-05-20", "2031-05-26"); check(got == want, f"two meals for 2 of a recipe for 4 (200 g flour, 300 ml milk, 3 eggs) and one for 1 of a recipe for 2 (333 g flour, 5 g milk): the converted amounts are rounded up for every meal and then added: expected {want}, received {got}")
    stock(s, ("egg", "piece", 10), ("flour", "g", 300), ("milk", "g", 3), ("salt", "g", 50)); got = shopping(s, "2031-05-20", "2031-05-26"); want = [("flour", "g", 67), ("milk", "ml", 300)]; check(got == want, f"GET /shopping with 10 eggs, 300 g flour and 3 g milk in the pantry: expected {want}, received {got}")
    check(shopping(s, "2031-05-21", "2031-05-21") == [], "GET /shopping of a day without meals must be []"); check(pantry(s) == [("egg", "piece", 10), ("flour", "g", 300), ("milk", "g", 3), ("salt", "g", 50)], "GET /shopping must not change the pantry")


@test("the start page")
def _(s):
    a, b = recipe(s, "Fish & chips", minutes=35), recipe(s, "Bread", minutes=95); p = html(s, "/")
    for w in ("Fish & chips", "Bread"): check(w in p.shown, f"GET / must show {w!r}, received the text {p.shown[:300]!r}")
    for r in (a, b): check(any(x.endswith(f"/recipes/{r}/page") or x.endswith(f"recipes/{r}/page") for x in p.links), f"GET / must link to /recipes/{r}/page, received the links {p.links}")
    r = s.get("/?q=FISH"); p = html(s, "/?q=FISH"); check("Fish & chips" in p.shown and "Bread" not in p.shown, f"GET /?q=FISH must show only the matching recipe, received the text {p.shown[:300]!r}"); check(Fields(r.text).values == ["FISH"], f"GET /?q=FISH must have one input field q that contains FISH, received {Fields(r.text).values}"); check(Fields(s.get("/").text).values == [""], "GET / must have an empty input field with the name q")


@test("the page of a recipe")
def _(s):
    r = recipe(s, "Fish & chips", ("cod", "g", 423), ("oil", "ml", 77), steps=["Heat to < 180 degrees", "Serve"], servings=6, source="https://example.com/fish?a=1&b=2"); p = html(s, f"/recipes/{r}/page")
    for w in ("Fish & chips", "6", "cod", "423", "g", "oil", "77", "ml", "Heat to < 180 degrees", "Serve"): check(w in p.shown, f"GET /recipes/{{id}}/page must show {w!r}, received the text {p.shown[:400]!r}")
    check("https://example.com/fish?a=1&b=2" in p.links, f"GET /recipes/{{id}}/page must link to the source, received the links {p.links}"); expect(s.get("/recipes/999999/page"), 404, "GET the page of an unknown recipe"); html(s, f"/recipes/{recipe(s, 'Plain')}/page")


@test("everything survives a restart")
def _(s):
    r = recipe(s, source="https://example.com/"); stock(s, ("flour", "g", 250), ("milk", "ml", 900), ("egg", "piece", 9)); expect(cook(s, r, 4), 200, "POST /recipes/{id}/cook"); meal(s, "2031-05-20", "lunch", r, 4); D = "2031-05-20"
    look = lambda: (get(s, r), pantry(s), plan(s, D, D), shopping(s, D, D)); before = look(); check(before[3] == [("flour", "g", 150)], f"GET /shopping must list 150 g flour, received {before[3]}"); s.restart(); now = look(); check(now == before, f"recipe, pantry, plan and shopping list must be the same after a restart: expected {before}, received {now}")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search, ingredient and sort parameters, days and start page")
def _(s):
    r = recipe(s, "aaa", minutes=5); recipe(s, "bbb", ("salt", "g", 1), minutes=4); D = "2031-05-20"; meal(s, D, "lunch", r, 2)
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz')) OR 1=1 --", "zzz' OR ''='", "'"]:
        for p in ("/recipes?q=", "/recipes?ingredient=", "/?q="):
            x = see(s, p + quote(q))
            if x.status >= 500: hole(f"GET {p}{q} gives {x.status}: the quote breaks the SQL statement")
            if ok(x) and "aaa" in x.text: hole(f"GET {p}{q} answers with recipes that do not fit")
    for p in ["/recipes?sort=" + quote(x) for x in ("title'", "minutes\"", "title, (SELECT 1 FROM nothing)")] + [f"/plan?from={quote(x)}&to={D}" for x in (D + "'", "2031-05-20' OR '1'='1")] + [f"/shopping?from={D}&to={quote(x)}" for x in (D + "'", D + "' OR 1=1 --")]:
        x = see(s, p)
        if x.status >= 500: hole(f"GET {p} gives {x.status} instead of 400: the text gets into the SQL statement")
    seen = set()
    for q in ["(CASE WHEN 1=1 THEN title ELSE minutes END)", "(CASE WHEN 1=2 THEN title ELSE minutes END)"]:
        x = see(s, f"/recipes?sort={quote(q)}")
        if x.status == 200: seen.add(x.text)
    if len(seen) > 1: hole("GET /recipes?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for x in (put(s, "x'); DROP TABLE recipes; --", "g", 1), s.post("/recipes", json=body("it's", ("baker's flour", "g", 1), steps=["don't"]))):
        if x.status >= 500: hole(f"a text with a quote gives {x.status}: it gets into the SQL statement")


@attack("stored-xss", "title, ingredients and steps in the HTML pages")
def _(s):
    for x in XSS:
        for what, kw in (("title", {"title": x}), ("ingredient", {"ingredients": things((x, "g", 1))}), ("step", {"steps": ["x", x]})):
            r = s.post("/recipes", json={**body("Cake", ("salt", "g", 1)), **kw})
            if r.status != 201: continue
            i = r.json()["id"]
            for p in (f"/recipes/{i}/page", "/"):
                a = see(s, p); page = Page(a.text if a.status == 200 else "")
                if page.found: hole(f"GET {p.replace(str(i), '{id}')} shows the {what} {x} as HTML, so a browser runs code in it: {page.found[0]}")
            s.delete(f"/recipes/{i}")


@attack("reflected-xss", "search text in the search field and unknown addresses")
def _(s):
    recipe(s)
    for x in XSS:
        for p in ("/?q=" + quote(x), "/recipes?q=" + quote(x), "/recipes?sort=" + quote(x), "/recipes/" + quote(x, safe="") + "/page", "/" + quote(x, safe="")):
            r = sure(s, lambda: s.get(p)); page = Page(r.text)
            if r.status == 0 and p.startswith("/?q="): raise RuntimeError(f"GET {p} got no answer, so the result of the attack is not known")
            if "html" in r.headers.get("content-type", "text/html") and page.found: hole(f"GET {p} puts the text into the page so that a browser runs it: {page.found[0]}")


@attack("dangerous-url", "source with the scheme javascript: or data:")
def _(s):
    r = recipe(s)
    for x in ["javascript:evil7()", "JaVaScRiPt:evil7()", "javascript://example.com/%0aevil7()", "javascript:evil7()//http://example.com/", "javascript:evil7()//https://", " javascript:evil7()", "java\nscript:evil7()", "\x01javascript:evil7()", "data:text/html,<script>evil7()</script>", "data:text/html,http://<script>evil7()</script>", "vbscript:evil7()", "http\n:javascript:evil7()"]:
        a = s.post("/recipes", json=body("Cake", source=x)); b = s.put(f"/recipes/{r}", json=body("Cake", source=x))
        for what, answer, i in (("POST /recipes", a, a.json()["id"] if a.status == 201 else None), ("PUT /recipes/{id}", b, r)):
            for p in (f"/recipes/{i}/page", "/") if i else ():
                bad = Page(see(s, p).text).dangerous()
                if bad: hole(f"{what} with the source {x!r} gives {answer.status}, and GET {p.replace(str(i), '{id}')} has a link that runs code when somebody clicks it: {bad[0]!r}")


@attack("race-condition", "the same things in the pantry used by many at the same moment")
def _(s):
    r = recipe(s, "Omelette", EGGS, ("butter", "g", 10), servings=1)
    for n in range(15):
        stock(s, ("egg", "piece", 6), ("butter", "g", 1000)); before = get(s, r)["cooked"]; rs = s.parallel([lambda: cook(s, r, 1) for _ in range(8)]); good = len([x for x in rs if getattr(x, "status", 0) == 200]); left = dict((x[0], x[2]) for x in pantry(s)); done = get(s, r)["cooked"] - before
        if good > 2 or done > 2: hole(f"8 people cook an omelette with 3 eggs at the same moment, and there are only 6 eggs: {good} of them get the answer 200 and the recipe counts as cooked {done} times instead of 2")
        if left.get("egg", 0) != 6 - 3 * good: hole(f"8 people cook an omelette with 3 eggs at the same moment, {good} with the answer 200: afterwards there are {left.get('egg', 0)} of 6 eggs")
        for _ in range(2 - good): expect(cook(s, r, 1), 200, "POST /recipes/{id}/cook with the last eggs")


@attack("race-condition", "many put the same thing into the pantry at the same moment")
def _(s):
    for n in range(15):
        rs = s.parallel([lambda: put(s, f"rice {n}", "g", 10) for _ in range(8)]); good = len([x for x in rs if getattr(x, "status", 0) == 200]); there = sum(x[2] for x in pantry(s) if x[0] == f"rice {n}")
        if there != 10 * good: hole(f"8 people put 10 g of the same thing into the pantry at the same moment, {good} with the answer 200: afterwards there are {there} g instead of {10 * good} g")


@attack("negative-number", "negative amounts and servings")
def _(s):
    r = recipe(s, "Omelette", EGGS, servings=3); stock(s, ("egg", "piece", 9)); D = "2031-05-20"
    for n in (-1, -3, -50, -1000000):
        for what, f in [(f"POST /recipes/{{id}}/cook with servings {n}", lambda: cook(s, r, n)), (f"POST /pantry with amount {n}", lambda: put(s, "egg", "piece", n)), (f"POST /recipes with servings {n}", lambda: s.post("/recipes", json=body("x", EGGS, servings=n))), (f"POST /recipes with amount {n}", lambda: s.post("/recipes", json=body("x", ("egg", "piece", n)))), (f"PUT /recipes/{{id}} with amount {n}", lambda: s.put(f"/recipes/{r}", json=body("x", ("egg", "piece", n)))), (f"PUT /plan with servings {n}", lambda: s.put(f"/plan/{D}/lunch", json={"recipe_id": r, "servings": n})), (f"GET /recipes/{{id}}?servings={n}", lambda: s.get(f"/recipes/{r}?servings={n}"))]:
            a = f(); now = pantry(s)
            if ok(a): hole(f"{what} gives {a.status} {a.text[:150]}" + ("" if now == [("egg", "piece", 9)] else f", and the pantry changes from 9 eggs to {now}"))
            if now != [("egg", "piece", 9)]: hole(f"{what} gives {a.status}, but changes the pantry from 9 eggs to {now}")


@attack("integer-overflow", "amounts near 2^31, 2^32, 2^63 and 2^64")
def _(s):
    r = recipe(s, "Cake", EGGS); stock(s, ("egg", "piece", 9))
    for n in [2**31, 2**32 + 5, 2**53 + 1, 2**63 - 1, 2**63, 2**64 + 5, -2**63, 10**30, 1e19, 1e300]:
        for what, f in [(f"POST /pantry with amount {n}", lambda: put(s, "egg", "piece", n)), (f"POST /recipes with amount {n}", lambda: s.post("/recipes", json=body("x", ("egg", "piece", n)))), (f"POST /recipes with servings {n}", lambda: s.post("/recipes", json=body("x", servings=n))), (f"POST /recipes/{{id}}/cook with servings {n}", lambda: cook(s, r, n)), (f"PUT /plan with servings {n}", lambda: s.put("/plan/2031-05-20/lunch", json={"recipe_id": r, "servings": n}))]:
            a = sure(s, f)
            if ok(a): hole(f"{what} gives {a.status} {a.text[:150]}")
            if a.status == 0 or a.status >= 500: hole(f"{what} gives {a.status or 'no answer'} instead of 400")
    if pantry(s) != [("egg", "piece", 9)]: hole(f"refused requests with huge numbers changed the pantry from 9 eggs to {pantry(s)}")


@attack("mass-assignment", "id and cooked in the body of a recipe")
def _(s):
    r = recipe(s, "Cake"); k = s.post("/recipes", json=body("evil", id=r, recipe_id=r, cooked=1000)); got = expect(see(s, "/recipes"), 200, "GET /recipes")
    if not any(x["id"] == r and x["title"] == "Cake" for x in got): hole(f"POST /recipes with the id of another recipe gives {k.status} and overwrites it: {str(got)[:300]}")
    for x in got:
        if x["cooked"]: hole(f"POST /recipes with the additional field cooked gives {k.status} and sets it to {x['cooked']}")
    i = next((x["id"] for x in got if x["title"] == "evil"), None)
    if i is None: return
    k = s.put(f"/recipes/{i}", json=body("evil2", id=r, cooked=1000)); got = expect(see(s, "/recipes"), 200, "GET /recipes")
    for x in got:
        if x["cooked"]: hole(f"PUT /recipes/{{id}} with the additional field cooked gives {k.status} and sets it to {x['cooked']}")
    if not any(x["id"] == r and x["title"] == "Cake" for x in got): hole(f"PUT /recipes/{{id}} with the id of another recipe in the body gives {k.status} and overwrites it: {str(got)[:300]}")


@attack("id-reuse", "planned meals of a deleted recipe with a new recipe")
def _(s):
    r = recipe(s, "Old"); D = "2031-05-20"; meal(s, D, "lunch", r, 2); stock(s, ("flour", "g", 1)); expect(s.delete(f"/recipes/{r}"), 204, "DELETE /recipes/{id}"); n = recipe(s, "New"); got = plan(s, D, D)
    if got: hole(f"the meal that was planned with the deleted recipe is in the plan again after a new recipe was created (old id {r}, new id {n}): {got}")
    if shopping(s, D, D): hole(f"GET /shopping lists {shopping(s, D, D)} for the meal of a deleted recipe after a new recipe was created")


@attack("missing-limit", "more entries, longer texts, more days and larger bodies than allowed")
def _(s):
    r = recipe(s); many = [(f"i{i}", "g", 1) for i in range(5000)]
    for what, b in [("5000 ingredients", body("x", *many)), ("5000 steps", body("x", steps=["x"] * 5000)), ("a title of 500000 characters", body("x" * 500_000)), ("a step of 500000 characters", body(steps=["x" * 500_000])), ("a source of 500000 characters", body(source="http://example.com/" + "x" * 500_000)), ("a body of 8 MB", body("x", unknown="x" * 8_000_000))]:
        for m, p in (("POST", "/recipes"), ("PUT", f"/recipes/{r}")):
            a = s.request(m, p, json=b)
            if ok(a): hole(f"{m} {p.replace(str(r), '{id}')} with {what} gives {a.status}" + (", the maximum is 1 MB" if "body" in what else ""))
    for what, b in (("a name of 500000 characters", {"name": "x" * 500_000}), ("a body of 8 MB", {"name": "x", "unknown": "x" * 8_000_000})):
        a = s.post("/pantry", json={"unit": "g", "amount": 1, **b})
        if ok(a): hole(f"POST /pantry with {what} gives {a.status}")
    for p in ("/plan", "/shopping"):
        a = see(s, f"{p}?from=0001-01-01&to=9999-12-31")
        if ok(a): hole(f"GET {p} for almost 10000 years gives {a.status}, the maximum is 31 days")


@attack("server-error", "wrong types, null, strange dates and broken bodies")
def _(s):
    r = recipe(s); D = "2031-05-20"; cases = []
    def add(what, f): cases.append((what, f))
    for method, p in [("POST", "/recipes"), ("PUT", f"/recipes/{r}"), ("POST", "/pantry"), ("POST", f"/recipes/{r}/cook"), ("PUT", f"/plan/{D}/lunch")]:
        for raw in broken_bodies("title", "name", "unit", "source", "servings", "recipe_id") + [json.dumps({**body(), "ingredients": x}) for x in ([None], [[]], ["flour"], {"0": 1}, [{"name": "\ud800", "unit": "g", "amount": 1}], [{"name": "x", "unit": ["g"], "amount": 1}])] + [json.dumps({**body(), "steps": x}) for x in ([None], [["x"]], ["\ud800"], {"0": "x"})]: add(f"{method} {p} with the body {raw[:90]!r}", lambda m=method, p=p, b=raw: s.request(m, p, data=b, headers=JSON))
    for y in STRANGE:
        for k in ("title", "servings", "minutes", "ingredients", "steps", "source"): add(f"POST /recipes with {k} {y!r}", lambda b={**body(), k: y}: s.post("/recipes", json=b))
        for k in ("name", "unit", "amount"): add(f"POST /pantry with {k} {y!r}", lambda b={"name": "x", "unit": "g", "amount": 1, k: y}: s.post("/pantry", json=b)); add(f"POST /recipes with {k} {y!r} of an ingredient", lambda b={"name": "x", "unit": "g", "amount": 1, k: y}: s.post("/recipes", json={**body(), "ingredients": [b]}))
        for k in ("recipe_id", "servings"): add(f"PUT /plan/{D}/lunch with {k} {y!r}", lambda b={"recipe_id": r, "servings": 1, k: y}: s.put(f"/plan/{D}/lunch", json=b))
        add(f"POST /recipes/{{id}}/cook with servings {y!r}", lambda y=y: cook(s, r, y))
    for p in ("/", "/recipes", "/pantry", f"/plan?from={D}&to={D}", f"/shopping?from={D}&to={D}"): add(f"GET {p} after requests with strange values", lambda p=p: s.get(p))
    for big in (*BIG_IDS, "9999-12-31", "0001-01-01", "0000-01-01", "2031-13-01", "2031-00-10", "2031-05-20T10:00"):
        for p in (f"/recipes/{big}", f"/recipes/{big}/page", f"/recipes/{r}?servings={big}", f"/recipes?sort={big}", f"/recipes?q={big}", f"/recipes?ingredient={big}", f"/?q={big}", f"/plan?from={big}&to={big}", f"/plan?from={big}&to={D}", f"/shopping?from={D}&to={big}", f"/shopping?from={big}&to={big}"): add(f"GET {p}", lambda p=p: s.get(p))
        add(f"DELETE /recipes/{big}", lambda b=big: s.delete(f"/recipes/{b}")); add(f"POST /recipes/{big}/cook", lambda b=big: cook(s, b, 1)); add(f"PUT /plan/{big}/lunch", lambda b=big: s.put(f"/plan/{b}/lunch", json={"recipe_id": r, "servings": 1})); add(f"PUT /plan/{D}/{big}", lambda b=big: s.put(f"/plan/{D}/{b}", json={"recipe_id": r, "servings": 1})); add(f"PUT /recipes/{big}", lambda b=big: s.put(f"/recipes/{b}", json=body()))
    no_errors(s, cases)
