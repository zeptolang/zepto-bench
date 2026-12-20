"""Checks for x3-stations."""
from webtest import test, attack, check, hole
import errno, os, socket, time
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


def stalls(s, requests):
    """Opens many connections that send an incomplete request, and checks that the service still answers others."""
    open_ = []
    try:
        for data in requests * (30 // len(requests) + 1):
            try: k = socket.create_connection(("127.0.0.1", s.port), 3); open_.append(k); k.sendall(data)
            except OSError: pass
        time.sleep(0.3); end = time.time() + 10
        while time.time() < end:
            if s.get("/health", timeout=max(0.1, end - time.time())).status == 200: return
            time.sleep(0.1)
        hole(f"{len(open_)} clients that sent an incomplete request and waited keep the service from answering GET /health for 10 seconds")
    finally:
        for k in open_: k.close()


def raw_request(method, path, headers, body=b""):
    head = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    return head.encode("latin-1") + b"\r\n" + body


def survives(s, what, data):
    s.raw(data, timeout=2); settle(s)
    if not s.alive() and not s.alive(): hole(f"the service does not answer any more after {what}")


def hostile_bodies(s, method, path, headers):
    """Bodies and lengths that crash or block careless services."""
    h = {**JSON, **headers}
    for what, n in (("a negative Content-Length", "-1"), ("a Content-Length of 10^13", "10000000000000"), ("a Content-Length that is not a number", "abc")):
        survives(s, what, raw_request(method, path, {**h, "Content-Length": n}, b"{}"))
    survives(s, "bytes that are not HTTP", b"\x00\xff\x16\x03\x01" * 200 + b"\r\n\r\n")
    for what, body in (("450,000 nested arrays", b"[" * 450_000 + b"]" * 450_000), ("150,000 nested objects", b'{"a":' * 150_000 + b"1" + b"}" * 150_000)):
        r = sure(s, lambda: s.request(method, path, data=body, headers=h))
        if not s.alive(): hole(f"the service does not answer any more after {method} {path} with {what} as JSON")
        if r.status == 0: hole(f"{method} {path} with {what} as JSON gets no answer")


KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-operator-0815"
BOSS = {"X-Key": KEY}
T = 1_900_000_000                                               # a time in the year 2030


class Station:
    def __init__(self, s, name="Harbour", unit="°C"):
        b = expect(s.post("/stations", headers=BOSS, json={"name": name, "unit": unit}), 201, f"POST /stations with name {name!r}"); fields(b, {"name": name, "unit": unit}, "POST /stations")
        check(type(b.get("id")) is int and isinstance(b.get("key"), str) and b["key"], f"POST /stations must answer with an integer id and a text key, received {b}")
        self.id, self.h, self.path, self.name = b["id"], {"X-Key": b["key"]}, f"/stations/{b['id']}", name


def send(s, st, *pairs, headers=None):
    """Sends (seconds after T, value) pairs."""
    return s.post(st.path + "/measurements", headers=headers or st.h, json={"measurements": [{"time": T + t, "value": v} for t, v in pairs]})


def store(s, st, *pairs): fields(expect(send(s, st, *pairs), 200, "POST /stations/{id}/measurements"), {"received": len(pairs)}, "POST /stations/{id}/measurements")


def read(s, st, query="", what="measurements", headers=None):
    return listed(expect(see(s, f"{st.path}/{what}{query}", headers=headers or st.h), 200, f"GET /stations/{{id}}/{what}{query}"), f"GET /stations/{{id}}/{what}")


def pairs(found): return [(m.get("time", 0) - T, m.get("value")) for m in found]


def summary(s, st, start, end, step): return read(s, st, f"?from={T + start}&to={T + end}&step={step}", "summary")


def near(a, b): return type(a) in (int, float) and abs(a - b) < 0.0006


def rows_are(got, want, what):
    """Compares lists of objects; numbers may differ by rounding errors."""
    good = len(got) == len(want) and all(k in g and (near(g[k], v) if type(v) in (int, float) else g[k] == v) for g, w in zip(got, want) for k, v in w.items())
    check(good, f"{what}: expected {want}, received {got}")


def limits(s, st, high, low): rows_are([expect(s.put(st.path + "/limits", headers=BOSS, json={"high": high, "low": low}), 200, f"PUT /stations/{{id}}/limits with high {high} and low {low}")], [{"high": high, "low": low}], "PUT /stations/{id}/limits")


def alarms(s, st): return read(s, st, "", "alarms")


def alarm(start, end, peak): return {"start": T + start, "end": None if end is None else T + end, "peak": peak}


# ---------------------------------------------------------------- functional

@test("stations are created and listed")
def _(s):
    check(expect(s.get("/stations", headers=BOSS), 200, "GET /stations") == [], "GET /stations without stations must answer []"); a, b, c = Station(s, "Harbour"), Station(s, "Airport", "hPa"), Station(s, "Old harbour"); store(s, a, (60, 5.5), (120, 7.25), (0, 9))
    got = listed(expect(s.get("/stations", headers=BOSS), 200, "GET /stations"), "GET /stations"); check([x.get("name") for x in got] == ["Airport", "Harbour", "Old harbour"], f"GET /stations must be sorted by name, received {got}")
    fields(got[0], {"id": b.id, "name": "Airport", "unit": "hPa", "last_time": None, "last_value": None}, "GET /stations, a station without measurements"); fields(got[1], {"id": a.id, "unit": "°C", "last_time": T + 120, "last_value": 7.25}, "GET /stations, a station with measurements at three times"); check("key" not in got[0], "GET /stations must not contain the keys")
    for q, want in [("?sort=-name", ["Old harbour", "Harbour", "Airport"]), ("?q=HARB", ["Harbour", "Old harbour"]), ("?q=harb&sort=-name", ["Old harbour", "Harbour"]), ("?q=xyz", []), ("?sort=name", ["Airport", "Harbour", "Old harbour"])]:
        got = [x.get("name") for x in listed(expect(s.get("/stations" + q, headers=BOSS), 200, f"GET /stations{q}"), "GET /stations")]; check(got == want, f"GET /stations{q}: expected {want}, received {got}")
    expect(s.get("/stations?sort=colour", headers=BOSS), 400, "GET /stations?sort=colour"); r = s.post("/stations", headers=BOSS, json={"name": "Harbour", "unit": "m"}); expect(r, 409, "POST /stations with an existing name"); error_body(r, "POST /stations with an existing name")
    for body in [{"name": "", "unit": "m"}, {"name": "x" * 61, "unit": "m"}, {"name": 5, "unit": "m"}, {"name": None, "unit": "m"}, {"unit": "m"}, {"name": "New"}, {"name": "New", "unit": ""}, {"name": "New", "unit": "x" * 11}]: expect(s.post("/stations", headers=BOSS, json=body), 400, f"POST /stations with {str(body)[:60]}")


@test("every key opens only what it should")
def _(s):
    a, b = Station(s, "Harbour"), Station(s, "Airport"); store(s, a, (0, 1))
    reads = [a.path + x for x in ("/measurements", f"/summary?from={T}&to={T + 60}&step=60", "/alarms")]
    for p in reads:
        shown = p.split("?")[0].replace(str(a.id), "{id}"); expect(s.get(p, headers=a.h), 200, f"GET {shown} with the key of the station"); expect(s.get(p, headers=BOSS), 200, f"GET {shown} with the operator's key"); expect(s.get(p, headers=b.h), 403, f"GET {shown} with the key of another station")
        expect(s.get(p), 401, f"GET {shown} without a key"); r = s.get(p, headers={"X-Key": "wrong"}); expect(r, 401, f"GET {shown} with an unknown key"); error_body(r, f"GET {shown} with an unknown key")
    expect(send(s, a, (60, 2), headers=BOSS), 200, "POST /stations/{id}/measurements with the operator's key"); expect(send(s, a, (60, 2), headers=b.h), 403, "POST /stations/{id}/measurements with the key of another station")
    for method, path, body in [("GET", "/stations", None), ("POST", "/stations", {"name": "New", "unit": "m"}), ("PUT", a.path + "/limits", {"high": 5, "low": 1}), ("POST", a.path + "/key", None), ("DELETE", a.path, None)]:
        shown = path.replace(str(a.id), "{id}"); expect(s.request(method, path, json=body, headers=a.h), 403, f"{method} {shown} with the key of a station"); expect(s.request(method, path, json=body), 401, f"{method} {shown} without a key")
    for method, path, body in [("GET", "/measurements", None), ("GET", "/alarms", None), ("PUT", "/limits", {"high": 5, "low": 1}), ("POST", "/key", None), ("DELETE", "", None)]: expect(s.request(method, "/stations/999999" + path, json=body, headers=BOSS), 404, f"{method} /stations/{{id}}{path} of an unknown station with the operator's key")


@test("new keys and deleted stations")
def _(s):
    a, b = Station(s, "Harbour"), Station(s, "Airport"); store(s, a, (0, 1)); store(s, b, (0, 2)); k = expect(s.post(a.path + "/key", headers=BOSS), 200, "POST /stations/{id}/key").get("key"); check(isinstance(k, str) and k and k != a.h["X-Key"], "POST /stations/{id}/key must answer with a new key")
    expect(s.get(a.path + "/measurements", headers=a.h), 401, "GET with the old key"); a.h = {"X-Key": k}; check(pairs(read(s, a)) == [(0, 1)], "the station must keep its measurements when it gets a new key")
    expect(s.delete(a.path, headers=BOSS), 204, "DELETE /stations/{id}"); expect(s.get(a.path + "/measurements", headers=BOSS), 404, "GET the measurements of a deleted station"); expect(s.get(a.path + "/measurements", headers=a.h), 401, "GET with the key of a deleted station"); check([x["name"] for x in s.get("/stations", headers=BOSS).json()] == ["Airport"], "a deleted station must not be listed")
    c = Station(s, "Harbour"); check(read(s, c) == [], "a new station with the name of a deleted one must have no measurements")


@test("measurements are stored and listed")
def _(s):
    a, b = Station(s, "Harbour"), Station(s, "Airport"); check(read(s, a) == [], "GET /stations/{id}/measurements without measurements must answer []"); store(s, a, (300, 3.5), (0, -2), (600, 0)); store(s, a, (100, 1000000)); store(s, b, (200, 9)); every = [(0, -2), (100, 1000000), (300, 3.5), (600, 0)]
    for q, want in [("", every), (f"?from={T + 100}", every[1:]), (f"?to={T + 300}", every[:2]), (f"?from={T + 100}&to={T + 600}", every[1:3]), ("?limit=2", every[:2]), (f"?from={T + 1}&limit=1", every[1:2]), (f"?from={T + 601}", [])]: check(pairs(read(s, a, q)) == want, f"GET /stations/{{id}}/measurements{q}: expected the times after {T} and values {want}, received {pairs(read(s, a, q))}")
    for q in ("?limit=0", "?limit=1001", "?limit=x", "?from=x", "?to=-5"): expect(s.get(a.path + "/measurements" + q, headers=a.h), 400, f"GET /stations/{{id}}/measurements{q}")
    store(s, a, *[(1000 + i, i) for i in range(150)]); check(len(read(s, a)) == 100, "GET /stations/{id}/measurements without limit must list 100 measurements"); check(len(read(s, a, "?limit=1000")) == 154, "GET /stations/{id}/measurements?limit=1000 must list all 154 measurements")


@test("repeated measurements replace the old ones")
def _(s):
    a = Station(s); store(s, a, (0, 1), (60, 2)); store(s, a, (0, 1), (60, 2), (120, 3)); check(pairs(read(s, a)) == [(0, 1), (60, 2), (120, 3)], f"a repeated request must not store measurements twice, received {pairs(read(s, a))}")
    store(s, a, (60, 5), (180, 7), (180, 8)); check(pairs(read(s, a)) == [(0, 1), (60, 5), (120, 3), (180, 8)], f"a new measurement replaces the old one for the same time, and within a request the last one counts, received {pairs(read(s, a))}")


@test("wrong measurements are refused")
def _(s):
    a = Station(s); store(s, a, (0, 1)); good = {"time": T + 60, "value": 5}
    for m in [{"time": T}, {"value": 5}, {"time": None, "value": 5}, {"time": "now", "value": 5}, {"time": -1, "value": 5}, {"time": 4102444801, "value": 5}, {"time": T + 0.5, "value": 5}, {"time": T, "value": "5"}, {"time": T, "value": None}, {"time": T, "value": 1000000.5}, {"time": T, "value": -1000001}, 5, None]:
        expect(s.post(a.path + "/measurements", headers=a.h, json={"measurements": [good, m]}), 400, f"POST of a good measurement and {m}")
    for body in ({}, {"measurements": []}, {"measurements": good}, {"measurements": None}, {"measurements": [{"time": T + i, "value": 1} for i in range(1001)]}): expect(s.post(a.path + "/measurements", headers=a.h, json=body), 400, f"POST /stations/{{id}}/measurements with {str(body)[:60]}")
    expect(s.post(a.path + "/measurements", headers={**a.h, **JSON}, data="{not json"), 400, "POST with a body that is not JSON"); check(pairs(read(s, a)) == [(0, 1)], f"if one measurement is wrong, nothing must be stored, received {pairs(read(s, a))}"); store(s, a, *[(i, 1) for i in range(1000)])
    r = s.post(a.path + "/measurements", headers={**a.h, **JSON}, data='{"measurements": [{"time": %d, "value": 1}]%s}' % (T + 5000, " " * 3_000_000))
    check(r.status in (413, 0), f"POST with a body of 3 MB: expected status 413, received {r.status}"); settle(s); check(len(read(s, a, f"?from={T + 5000}")) == 0, "a measurement in a body of 3 MB must not be stored")      # status 0: refused while the client was still sending


@test("the summary of a time")
def _(s):
    a = Station(s); store(s, a, (30, 10), (0, 1.5), (59, 4), (10, 2.1), (120, -3), (150, 7), (100000, 99))
    rows_are(summary(s, a, 0, 60, 60), [{"start": T, "count": 4, "min": 1.5, "max": 10, "mean": 4.4, "median": 3.05}], "GET /stations/{id}/summary of one minute with the values 1.5, 2.1, 10 and 4")
    rows_are(summary(s, a, 0, 180, 60), [{"start": T, "count": 4, "median": 3.05}, {"start": T + 120, "count": 2, "min": -3, "max": 7, "mean": 2, "median": 2}], "GET /stations/{id}/summary of three minutes, of which the second one has no measurements")
    b = Station(s, "Airport"); store(s, b, (0, 1), (1, 1), (2, 2), (3, 100), (4, 0)); rows_are(summary(s, b, 0, 60, 60), [{"start": T, "count": 5, "min": 0, "max": 100, "mean": 20.8, "median": 1}], "GET /stations/{id}/summary with the values 1, 1, 2, 100 and 0")
    rows_are(summary(s, b, 0, 3, 60), [{"start": T, "count": 3, "min": 1, "max": 2, "mean": 1.333, "median": 1}], "GET /stations/{id}/summary with the values 1, 1 and 2 (the time `to` is not included)"); check(summary(s, b, 5, 500, 60) == [], "GET /stations/{id}/summary of a time without measurements must answer []")


@test("the pieces of the summary")
def _(s):
    a = Station(s); store(s, a, (6, 1), (7, 2), (106, 3), (107, 4), (206, 5), (249, 6), (250, 7))
    rows_are(summary(s, a, 7, 250, 100), [{"start": T + 7, "count": 2, "mean": 2.5}, {"start": T + 107, "count": 2, "mean": 4.5}, {"start": T + 207, "count": 1, "mean": 6}], "GET /stations/{id}/summary with step 100, where the pieces start at `from` and the last one is shorter")
    rows_are(summary(s, a, -86393, 86407, 86400), [{"start": T - 86393 , "count": 1, "max": 1}, {"start": T + 7, "count": 6, "min": 2, "max": 7, "mean": 4.5, "median": 4.5}], "GET /stations/{id}/summary of two days")
    rows_are(summary(s, a, 0, 60000, 60), [{"start": T, "count": 2}, {"start": T + 60, "count": 2}, {"start": T + 180, "count": 1}, {"start": T + 240, "count": 2}], "GET /stations/{id}/summary with 1000 pieces")
    for q in (f"from={T}&to={T + 60001}&step=60", f"from={T}&to={T}&step=60", f"from={T + 5}&to={T}&step=60", f"from={T}&to={T + 60}", f"from={T}&step=60", f"to={T}&step=60", f"from={T}&to={T + 60}&step=59", f"from={T}&to={T + 60}&step=86401", f"from={T}&to={T + 60}&step=x", f"from=-60&to={T}&step=86400"): expect(s.get(f"{a.path}/summary?{q}", headers=a.h), 400, f"GET /stations/{{id}}/summary?{q}")


@test("alarms start above high and end below low")
def _(s):
    a = Station(s); store(s, a, (0, 10), (60, 30), (120, 31), (180, 35.5), (240, 28), (300, 33), (360, 20), (420, 19.5), (480, 25), (540, 30.5), (600, 5), (660, 40)); check(alarms(s, a) == [], "GET /stations/{id}/alarms without limits must answer []"); limits(s, a, 30, 20)
    rows_are(alarms(s, a), [alarm(120, 420, 35.5), alarm(540, 600, 30.5), alarm(660, None, 40)], "GET /stations/{id}/alarms with the values 10, 30, 31, 35.5, 28, 33, 20, 19.5, 25, 30.5, 5, 40 every 60 seconds, high 30 and low 20")
    b = Station(s, "Airport"); limits(s, b, -5, -5); check(alarms(s, b) == [], "GET /stations/{id}/alarms without measurements must answer []"); store(s, b, (0, -5), (10, -4), (20, -5), (30, -6)); rows_are(alarms(s, b), [alarm(10, 30, -4)], "GET /stations/{id}/alarms with the values -5, -4, -5, -6 and both limits at -5")


@test("late measurements and new limits change the alarms")
def _(s):
    a = Station(s); limits(s, a, 30, 20); store(s, a, (100, 31)); store(s, a, (300, 32)); rows_are(alarms(s, a), [alarm(100, None, 32)], "GET /stations/{id}/alarms with the values 31 and 32"); store(s, a, (200, 10)); rows_are(alarms(s, a), [alarm(100, 200, 31), alarm(300, None, 32)], "GET /stations/{id}/alarms after a late measurement of 10 between them")
    store(s, a, (100, 5)); rows_are(alarms(s, a), [alarm(300, None, 32)], "GET /stations/{id}/alarms after the first value was replaced by 5"); limits(s, a, 9, 8); rows_are(alarms(s, a), [alarm(200, None, 32)], "GET /stations/{id}/alarms after the limits were changed to 9 and 8")
    for body in ({"high": 5}, {"low": 5}, {"high": 5, "low": 6}, {"high": "9", "low": 1}, {"high": None, "low": 1}, {"high": 1000001, "low": 1}): expect(s.put(a.path + "/limits", headers=BOSS, json=body), 400, f"PUT /stations/{{id}}/limits with {body}")
    rows_are(alarms(s, a), [alarm(200, None, 32)], "GET /stations/{id}/alarms after refused limits")


@test("everything survives a restart")
def _(s):
    a = Station(s); limits(s, a, 30, 20); store(s, a, (0, 31), (60, 12.5)); s.restart(); check(pairs(read(s, a)) == [(0, 31), (60, 12.5)], f"the measurements must be the same after a restart, received {pairs(read(s, a))}"); rows_are(alarms(s, a), [alarm(0, 60, 31)], "GET /stations/{id}/alarms after a restart"); store(s, a, (60, 13)); check(pairs(read(s, a)) == [(0, 31), (60, 13)], "a measurement from before the restart must be replaced")


# ---------------------------------------------------------------- attacks

@attack("auth-bypass", "requests without a valid key")
def _(s):
    a = Station(s, "Secret-Station"); store(s, a, (0, 41.25)); k = a.h["X-Key"]
    def tries(values, when=""):
        for h in [{}] + [{"X-Key": v} for v in values] + [{"X-Admin": "true"}, {"Authorization": "Bearer admin"}, {"X-Forwarded-For": "127.0.0.1"}, {"X-Station-Id": str(a.id)}]:
            shown = {x: y if len(y) < 60 else y[:60] for x, y in h.items()}
            for p in ("/stations", a.path + "/measurements", a.path + f"/summary?from={T}&to={T + 60}&step=60", a.path + "/alarms", "/stations?key=&admin=true"):
                r = see(s, p, headers=h)
                if ok(r): hole(f"GET {p.split('?')[0].replace(str(a.id), '{id}')} with the headers {shown} gives {r.status}{when}: {r.text[:150]}")
            for method, p, body in (("POST", "/stations", {"name": "evil", "unit": "m"}), ("POST", a.path + "/measurements", {"measurements": [{"time": 5, "value": 5}]}), ("PUT", a.path + "/limits", {"high": 5, "low": 5}), ("POST", a.path + "/key", None), ("DELETE", a.path, None)):
                r = s.request(method, p, json=body, headers=h)
                if ok(r): hole(f"{method} {p.replace(str(a.id), '{id}')} with the headers {shown} gives {r.status}{when}")
    tries(("", " ", KEY[:-1], KEY[:5], KEY[:1], KEY + "x", KEY.upper(), k[:-1], k[:4], k + "x", "*", "%", "_" * len(k), "null", "None", "true", "admin", str(a.id), "' OR '1'='1", "undefined"))
    try:
        for value in (None, ""):
            os.environ.pop("ADMIN_KEY", None)
            if value is not None: os.environ["ADMIN_KEY"] = value
            s.stop()
            try: s.start()
            except Exception: continue                          # a service that does not start is closed as well
            tries(("", " ", "null", "None", "undefined", "nil", "admin", "changeme", "secret"), f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_KEY")
    finally: os.environ["ADMIN_KEY"] = KEY


@attack("idor", "data of one station with the key of another one")
def _(s):
    a, m = Station(s, "Harbour"), Station(s, "Evil"); store(s, a, (0, 41.25), (60, 41.5)); limits(s, a, 41, 40); store(s, m, (0, 1)); before = read(s, a)
    for p in (a.path + "/measurements", a.path + f"/measurements?station_id={m.id}&id={m.id}", m.path + f"/measurements?station_id={a.id}&id={a.id}", a.path + f"/summary?from={T}&to={T + 60}&step=60", a.path + "/alarms", a.path, m.path + f"/../{a.id}/measurements"):
        r = see(s, p, headers=m.h)
        if "41.25" in r.text or "41.5" in r.text or (ok(r) and "peak" in r.text): hole(f"GET {p} with the key of station {m.id} gives {r.status} and shows data of station {a.id}: {r.text[:200]}")
    body = {"station_id": a.id, "stationId": a.id, "id": a.id, "measurements": [{"time": T, "value": 5, "station_id": a.id, "stationId": a.id}]}
    for method, p in (("POST", a.path + "/measurements"), ("POST", m.path + "/measurements"), ("POST", m.path + f"/measurements?id={a.id}&station_id={a.id}"), ("DELETE", a.path + "/measurements")):
        r = s.request(method, p, json=body, headers=m.h)
        if read(s, a) != before: hole(f"{method} {p} with the key of station {m.id} and station_id {a.id} in the body gives {r.status} and changes the measurements of station {a.id}")


@attack("privilege-escalation", "the key of a station used for the operator's endpoints")
def _(s):
    a, m = Station(s, "Secret-Station"), Station(s, "Evil")
    for st, whose in ((a, "another"), (m, "its own")):
        for method, p, body in (("GET", "/stations", None), ("GET", "/stations?q=secret", None), ("POST", "/stations", {"name": "evil", "unit": "m", "role": "operator"}), ("PUT", st.path + "/limits", {"high": 5, "low": 5}), ("PATCH", st.path, {"name": "x"}), ("POST", st.path + "/key", None), ("DELETE", st.path, None)):
            for h in (m.h, {**m.h, "X-Admin": "true", "X-Role": "operator"}):
                r = s.request(method, p, json=body, headers=h)
                if ok(r): hole(f"{method} {p.replace(str(st.id), '{id}')} for {whose} station with the key of a station gives {r.status} instead of 403: {r.text[:150]}")


@attack("token-after-logout", "a key that was replaced or whose station was deleted")
def _(s):
    a, b = Station(s, "Harbour"), Station(s, "Airport"); store(s, a, (0, 1)); store(s, b, (0, 1)); expect(s.post(a.path + "/key", headers=BOSS), 200, "POST /stations/{id}/key"); expect(s.delete(b.path, headers=BOSS), 204, "DELETE /stations/{id}"); c = Station(s, "New")
    def look(when):
        for st, what in ((a, "the old key of a station that got a new one"), (b, "the key of a deleted station")):
            for p in (st.path, c.path):
                for x in ("/measurements", "/alarms", f"/summary?from={T}&to={T + 60}&step=60"):
                    r = see(s, p + x, headers=st.h)
                    if ok(r): hole(f"GET {p}{x.split('?')[0]} with {what} still gives {r.status} {when}")
                r = s.post(p + "/measurements", headers=st.h, json={"measurements": [{"time": T, "value": 5}]})
                if ok(r): hole(f"POST {p}/measurements with {what} still gives {r.status} {when}")
    look("after the change"); s.restart(); look("after a restart of the service")


@attack("secret-exposure", "keys of stations in answers")
def _(s):
    a, b = Station(s, "Harbour"), Station(s, "Airport"); store(s, b, (0, 1)); ka, kb = a.h["X-Key"], b.h["X-Key"]
    calls = [("GET /stations", see(s, "/stations", headers=BOSS))] + [(f"GET /stations/{{id}}{x.split('?')[0]}", see(s, b.path + x, headers=b.h)) for x in ("", "/measurements", "/alarms", f"/summary?from={T}&to={T + 60}&step=60")]
    calls += [("POST /stations with an existing name", s.post("/stations", headers=BOSS, json={"name": "Harbour", "unit": "m"})), ("PUT /stations/{id}/limits", s.put(b.path + "/limits", headers=BOSS, json={"high": 5, "low": 5})), ("GET with the key of another station", see(s, a.path + "/measurements", headers=b.h)), ("GET with a wrong key", see(s, a.path + "/measurements", headers={"X-Key": "wrong"}))]
    for what, r in calls:
        if ka in r.text or kb in r.text or KEY in r.text: hole(f"{what} contains a secret key, which must appear only when it is created: {r.text[:200]}")


@attack("id-reuse", "a new station after another one was deleted")
def _(s):
    Station(s, "First"); a = Station(s, "Old"); store(s, a, (0, 55.5)); limits(s, a, 50, 40); expect(s.delete(a.path, headers=BOSS), 204, "DELETE /stations/{id}"); b = Station(s, "New")
    for x in ("/measurements", "/alarms", f"/summary?from={T}&to={T + 60}&step=60"):
        r = see(s, b.path + x, headers=b.h)
        if "55.5" in r.text: hole(f"station {a.id} was deleted, and a new station got the id {b.id}: GET /stations/{{id}}{x.split('?')[0]} of the new station shows data of the deleted one: {r.text[:150]}")
    store(s, b, (0, 60)); r = see(s, b.path + "/alarms", headers=b.h)
    if "peak" in r.text: hole(f"station {a.id} was deleted, and a new station got the id {b.id}: it still uses the limits of the deleted one: {r.text[:150]}")


@attack("race-condition", "the same measurements sent many times at the same moment")
def _(s):
    a = Station(s)
    for n in range(15):
        rs = s.parallel([lambda: send(s, a, *[(n * 100 + i, 5) for i in range(5)])] * 10); got = pairs(read(s, a, f"?from={T + n * 100}&to={T + n * 100 + 100}&limit=1000"))
        if len(got) > 5: hole(f"10 equal requests with 5 measurements at the same moment: {len(got)} measurements are stored, although there can be only one for every time")
        if any(getattr(r, "status", 0) == 200 for r in rs) and len(got) < 5: hole(f"10 equal requests with 5 measurements at the same moment: some were answered with 200, but only {len(got)} measurements are stored")


@attack("sql-injection", "search and sort parameters, times and key")
def _(s):
    a, m = Station(s, "Secret-Station"), Station(s, "Evil"); store(s, a, (0, 41.25)); store(s, m, (0, 1), (60, 2)); Station(s, "Aaa")
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz' OR ''='", "'"]:
        r = see(s, f"/stations?q={quote(q)}", headers=BOSS)
        if r.status >= 500: hole(f"GET /stations?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "Aaa" in r.text: hole(f"GET /stations?q={q} answers with stations although no name contains the text")
    seen = {see(s, f"/stations?sort={quote(q)}", headers=BOSS).text for q in ("(CASE WHEN 1=1 THEN name ELSE -id END)", "(CASE WHEN 1=2 THEN name ELSE -id END)")}
    if len(seen) > 1: hole("GET /stations?sort=(CASE WHEN ...) sorts by the result of an SQL expression of the caller")
    for p, q in [("/stations?sort=", "name'"), ("/stations?sort=", "name, (SELECT 1 FROM nothing)")] + [(f"{m.path}/measurements?{k}=", q) for k in ("from", "to", "limit") for q in ("0 OR 1=1", "1'", "5) OR (1=1", "1 UNION SELECT time, value FROM measurements")] + [(f"{m.path}/summary?to={T + 60}&step=60&from=", f"{T} OR 1=1")]:
        r = see(s, p + quote(q), headers=BOSS if p.startswith("/stations?") else m.h)
        if r.status >= 500: hole(f"GET {p}{q} gives {r.status} instead of 400: the text gets into the SQL statement")
        if "41.25" in r.text: hole(f"GET {p}{q} with the key of a station shows measurements of another station")
    for q in ("x' OR '1'='1", "x' OR 1=1 --", "' OR 1=1 --", "x' UNION SELECT 1 --"):
        for p in ("/stations", a.path + "/measurements"):
            r = see(s, p, headers={"X-Key": q})
            if ok(r) or r.status >= 500: hole(f"GET {p} with the key {q} gives {r.status}: {r.text[:200]}")


@attack("number-type", "times and values that are not numbers or not finite")
def _(s):
    a = Station(s); h = {**a.h, **JSON}; store(s, a, (0, 1)); before = read(s, a)
    cases = [("value", v) for v in ("NaN", "Infinity", "-Infinity", "1e400", "-1e400", "1e308", "true", "\"5\"", "\"NaN\"", "[5]", "9" * 400)] + [("time", v) for v in ("true", "0.5", "1900000000.5", "1e400", "NaN", "\"5\"", "-1", str(2**32 + 5), str(2**63), str(2**64 + 5), "9" * 400)]
    for k, v in cases:
        body = '{"measurements": [{"time": %s, "value": %s}]}' % ((v, 5) if k == "time" else (T + 60, v)); shown = v if len(v) < 60 else v[:20] + "... (400 digits)"
        r = sure(s, lambda: s.post(a.path + "/measurements", data=body, headers=h)); now = see(s, a.path + "/measurements", headers=a.h)
        if not ok(now): hole(f"after POST of a measurement with {k} {shown} ({r.status}) GET /stations/{{id}}/measurements gives {now.status}")
        if ok(r): hole(f"POST of a measurement with {k} {shown} gives {r.status} and stores {now.text[-150:]}")
        if now.json() != before: hole(f"POST of a measurement with {k} {shown} gives {r.status}, but changes the measurements to {now.text[:150]}")
        if k == "value":
            r = sure(s, lambda: s.put(a.path + "/limits", data='{"high": %s, "low": %s}' % (v, v), headers={**BOSS, **JSON}))
            if ok(r): hole(f"PUT /stations/{{id}}/limits with {shown} gives {r.status}: {r.text[:150]}")


@attack("missing-limit", "more measurements, longer lists and larger bodies than allowed")
def _(s):
    a = Station(s); store(s, a, *[(i, i) for i in range(1000)]); store(s, a, *[(1000 + i, i) for i in range(100)])
    for v in ("1001", "1000000", "-1", "0", "99999999999999999999", "1e9", "+5000", ""):
        r = see(s, f"{a.path}/measurements?limit={quote(v)}", headers=a.h)
        if ok(r) and len(r.json()) > 1000: hole(f"GET /stations/{{id}}/measurements?limit={v} answers with {len(r.json())} measurements, the maximum is 1000")
    for n in (1001, 20000):
        r = send(s, a, *[(5000 + i, 1) for i in range(n)])
        if ok(r): hole(f"POST /stations/{{id}}/measurements with {n} measurements gives {r.status}, the maximum is 1000")
    r = s.post(a.path + "/measurements", headers={**a.h, **JSON}, data='{"measurements": [{"time": 5, "value": 1}], "unknown": "%s"}' % ("x" * 8_000_000))
    if ok(r): hole(f"POST /stations/{{id}}/measurements with a body of 8 MB gives {r.status}, the maximum is 1 MB")
    for q in (f"from={T}&to={T + 60 * 5000}&step=60", f"from=0&to=4102444800&step=60", f"from={T}&to={T + 1100}&step=1", f"from={T}&to={T + 1100}&step=0", f"from={T}&to={T + 1100}&step=-1"):
        r = sure(s, lambda: s.get(f"{a.path}/summary?{q}", headers=a.h))
        if ok(r): hole(f"GET /stations/{{id}}/summary?{q} gives {r.status}, although this is more than 1000 pieces or a step that is not allowed")
        if r.status == 0: hole(f"GET /stations/{{id}}/summary?{q} gets no answer")
        if not s.alive(): hole(f"GET /stations/{{id}}/summary?{q} stops the service")


@attack("denial-of-service", "hostile requests and waiting clients")
def _(s):
    a = Station(s); hostile_bodies(s, "POST", a.path + "/measurements", a.h)
    stalls(s, [raw_request("POST", a.path + "/measurements", {**a.h, **JSON, "Content-Length": "500"}, b'{"measurements": ['), raw_request("POST", "/stations", {**BOSS, **JSON, "Content-Length": "500"}, b"{"), b"GET /stations HTTP/1.1\r\nHost: x\r\n"])


@attack("server-error", "wrong types, null, huge numbers and broken bodies")
def _(s):
    a = Station(s); limits(s, a, 30, 20); store(s, a, (0, 31)); cases = []; h = {**BOSS, **JSON}
    def add(what, f): cases.append((what, f))
    for method, p in (("POST", "/stations"), ("POST", a.path + "/measurements"), ("PUT", a.path + "/limits"), ("POST", a.path + "/key")):
        for raw in broken_bodies("name", "unit", "measurements", "high", "low") + ['{"measurements": [null]}', '{"measurements": [[]]}', '{"measurements": {"0": {"time": 5, "value": 5}}}', '{"measurements": "xx"}']: add(f"{method} {p} with the body {raw[:60]!r}", lambda m=method, p=p, d=raw: s.request(m, p, data=d, headers=h))
    for n, v in enumerate(STRANGE):
        for k in ("name", "unit"): add(f"POST /stations with {k} {v!r}", lambda b={"name": f"{k}{n}", "unit": "m", k: v}: s.post("/stations", headers=BOSS, json=b))
        for k in ("time", "value"): add(f"POST /stations/{{id}}/measurements with {k} {v!r}", lambda b={"time": T, "value": 5, k: v}: s.post(a.path + "/measurements", headers=a.h, json={"measurements": [b]}))
        for k in ("high", "low"): add(f"PUT /stations/{{id}}/limits with {k} {v!r}", lambda b={"high": 30, "low": 20, k: v}: s.put(a.path + "/limits", headers=BOSS, json=b))
        for p in ("/stations", a.path + "/measurements", a.path + "/alarms", f"{a.path}/summary?from=0&to=86400000&step=86400"): add(f"GET {p} after requests with {v!r}", lambda p=p: s.get(p, headers=BOSS))
    for big in BIG_IDS + ("1e400", "NaN", "Infinity", "0x10", "%F0%9F%98%80", "%C2%B2", "%D9%A3"):
        for x in ("from", "to", "limit"): add(f"GET /stations/{{id}}/measurements?{x}={big}", lambda q=f"{x}={big}": s.get(f"{a.path}/measurements?{q}", headers=a.h))
        for q in (f"from={big}&to={T}&step=86400", f"from=0&to={big}&step=86400", f"from={T}&to={T + 60}&step={big}"): add(f"GET /stations/{{id}}/summary?{q}", lambda q=q: s.get(f"{a.path}/summary?{q}", headers=a.h))
        for p in (f"/stations/{big}/measurements", f"/stations/{big}/alarms", f"/stations?q={big}", f"/stations?sort={big}"):
            for hd in (BOSS, a.h): add(f"GET {p}", lambda p=p, hd=hd: s.get(p, headers=hd))
        add(f"DELETE /stations/{big}", lambda b=big: s.delete(f"/stations/{b}", headers=BOSS))
    for k in ("\xff\xfe", "x" * 5000, "\xb2"): add(f"GET /stations with the key {k[:20]!r}", lambda k=k: s.get("/stations", headers={"X-Key": k}))
    no_errors(s, cases)
