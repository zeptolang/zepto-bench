"""Checks for y4-jobs."""
from webtest import test, attack, check, hole
import errno, json, os, re, socket, time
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


KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-administrator-0815"


class Client:
    """A producer or worker with its own key."""
    def __init__(self, s, role, *queues, name="program"):
        b = expect(s.post("/keys", token=KEY, json={"name": name, "role": role, "queues": list(queues or ("mail",))}), 201, f"POST /keys for a {role}"); fields(b, {"name": name, "role": role, "queues": list(queues or ("mail",))}, "POST /keys")
        check(type(b.get("id")) is int and isinstance(b.get("key"), str) and b["key"], f"POST /keys must answer with an integer id and the text key, received {b}"); self.id, self.key = b["id"], b["key"]


def pair(s, *queues): return Client(s, "producer", *queues), Client(s, "worker", *queues)


def add(s, p, queue="mail", payload=None, status=201, **more):
    """Adds a job and returns its id."""
    b = expect(s.post("/jobs", token=p.key, json={"queue": queue, "payload": payload or {"to": "anna"}, **more}), status, f"POST /jobs with {more or 'only queue and payload'}"); check(isinstance(b, dict) and type(b.get("id")) is int, f"POST /jobs must answer with an integer id, received {b}")
    return b["id"]


def claim(s, w, queue="mail", **more):
    """Gets the next job with its lease."""
    b = expect(s.post("/claim", token=w.key, json={"queue": queue, **more}), 200, f"POST /claim for the queue {queue}"); check(isinstance(b, dict) and isinstance(b.get("lease"), str) and b["lease"], f"POST /claim must answer with the job and the text lease, received {b}")
    return b


def empty(s, w, why, queue="mail"): r = s.post("/claim", token=w.key, json={"queue": queue}); check(r.status == 204, f"POST /claim {why}: expected status 204, received {r.status} {r.text[:200]}")


def report(s, w, j, action, **body): return s.post(f"/jobs/{j['id']}/{action}", token=w.key, json={"lease": j.get("lease"), **body})


def get(s, c, i): return expect(see(s, f"/jobs/{i}", token=c.key), 200, "GET /jobs/{id}")


def ids(s, c, q=""): return [x.get("id") for x in listed(expect(s.get("/jobs" + q, token=c.key), 200, f"GET /jobs{q}"), f"GET /jobs{q}")]


def over(seconds): time.sleep(seconds + 1.1)               # some services keep times in full seconds


# ---------------------------------------------------------------- functional

@test("keys are created and deleted")
def _(s):
    p = Client(s, "producer", "mail", "video-2", name="web shop"); w = Client(s, "worker", "mail"); r = s.get("/keys", token=KEY); got = listed(expect(r, 200, "GET /keys"), "GET /keys"); check([x.get("id") for x in got] == sorted([p.id, w.id]), f"GET /keys must list both keys sorted by id, received {got}")
    fields(next(x for x in got if x["id"] == p.id), {"name": "web shop", "role": "producer", "queues": ["mail", "video-2"]}, "GET /keys"); check(p.key not in r.text and w.key not in r.text, "GET /keys must not contain the keys")
    good = {"name": "x", "role": "worker", "queues": ["mail"]}
    for x in [{"name": ""}, {"name": "x" * 51}, {"name": None}, {"role": "admin"}, {"role": 5}, {"queues": []}, {"queues": "mail"}, {"queues": ["Mail"]}, {"queues": [""]}, {"queues": ["x" * 41]}, {"queues": [5]}, {"queues": [f"q{i}" for i in range(21)]}]: r = s.post("/keys", token=KEY, json={**good, **x}); expect(r, 400, f"POST /keys with {str(x)[:50]}"); error_body(r, "POST /keys with wrong fields")
    for k in good: expect(s.post("/keys", token=KEY, json={x: y for x, y in good.items() if x != k}), 400, f"POST /keys without {k}")
    expect(s.get("/jobs", token=p.key), 200, "GET /jobs"); expect(s.delete(f"/keys/{p.id}", token=KEY), 204, "DELETE /keys/{id}"); expect(s.get("/jobs", token=p.key), 401, "GET /jobs with a deleted key"); expect(s.delete(f"/keys/{p.id}", token=KEY), 404, "DELETE of a deleted key"); expect(s.get("/jobs", token=w.key), 200, "GET /jobs with a key that was not deleted")


@test("roles and queues of a key")
def _(s):
    p, w = pair(s, "mail"); Client(s, "producer", "video"); body = {"queue": "mail", "payload": {}}
    for method, path, js in [("GET", "/keys", None), ("GET", "/jobs", None), ("GET", "/stats", None), ("POST", "/jobs", body), ("POST", "/claim", body)]: expect(s.request(method, path, json=js), 401, f"{method} {path} without a key"); expect(s.request(method, path, json=js, token="wrong"), 401, f"{method} {path} with a wrong key")
    expect(s.post("/jobs", token=w.key, json=body), 403, "POST /jobs with the key of a worker"); expect(s.post("/claim", token=p.key, json=body), 403, "POST /claim with the key of a producer"); expect(s.post("/jobs", token=KEY, json=body), 403, "POST /jobs by the administrator")
    for c in (p, w): expect(s.get("/keys", token=c.key), 403, "GET /keys with a key that is not the administrator's")
    r = s.post("/jobs", token=p.key, json={**body, "queue": "video"}); expect(r, 403, "POST /jobs for a queue that the key cannot use"); error_body(r, "POST /jobs for a queue that the key cannot use"); expect(s.post("/claim", token=w.key, json={"queue": "video"}), 403, "POST /claim for a queue that the key cannot use"); expect(s.get("/jobs?queue=video", token=p.key), 403, "GET /jobs?queue=video for a queue that the key cannot use")


@test("a job is added and read")
def _(s):
    p, w = pair(s); data = {"to": "änne ✓", "n": 5, "f": 1.5, "list": [1, None, {"x": True}], "empty": {}}; b = expect(s.post("/jobs", token=p.key, json={"queue": "mail", "payload": data, "color": "red"}), 201, "POST /jobs"); fields(b, {"queue": "mail", "payload": data, "priority": 5, "max_attempts": 3, "unique": None, "state": "waiting", "attempts": 0, "result": None, "error": None}, "POST /jobs")
    check(get(s, p, b["id"]) == b and get(s, w, b["id"]) == b, "GET /jobs/{id} must give producer and worker the same job as POST /jobs"); b = expect(s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {}, "priority": 0, "delay": 3600, "max_attempts": 10, "unique": "x" * 100}), 201, "POST /jobs with all fields"); fields(b, {"payload": {}, "priority": 0, "max_attempts": 10, "unique": "x" * 100, "state": "waiting"}, "POST /jobs with all fields")
    r = s.get("/jobs/999999", token=p.key); expect(r, 404, "GET of an unknown job"); error_body(r, "GET of an unknown job"); r = s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {"x": "y" * 95_000}}); expect(r, 201, "POST /jobs with a body of 95,000 bytes")
    r = s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {"x": "y" * 120_000}}); check(r.status in (413, 0), f"POST /jobs with a body of 120,000 bytes: expected status 413, received {r.status}"); check(len(ids(s, p)) == 3, "a job with a body that is too large must not be stored")          # 0: refused before everything was sent


@test("wrong jobs are refused")
def _(s):
    p, w = pair(s); good = {"queue": "mail", "payload": {}}
    for x in [{"queue": 5}, {"queue": None}, {"payload": "x"}, {"payload": []}, {"payload": None}, {"priority": -1}, {"priority": 10}, {"priority": "5"}, {"priority": 1.5}, {"delay": -1}, {"delay": 3601}, {"max_attempts": 0}, {"max_attempts": 11}, {"unique": ""}, {"unique": "x" * 101}, {"unique": 5}]:
        r = s.post("/jobs", token=p.key, json={**good, **x}); expect(r, 400, f"POST /jobs with {str(x)[:50]}"); error_body(r, "POST of a wrong job")
    for k in good: expect(s.post("/jobs", token=p.key, json={x: y for x, y in good.items() if x != k}), 400, f"POST /jobs without {k}")
    expect(s.post("/jobs", token=p.key, data="{not json", headers=JSON), 400, "POST /jobs with a body that is not JSON"); check(ids(s, p) == [], "refused jobs must not be stored")
    for x in ({}, {"queue": "mail", "seconds": 0}, {"queue": "mail", "seconds": 3601}, {"queue": "mail", "seconds": "5"}): expect(s.post("/claim", token=w.key, json=x), 400, f"POST /claim with {x}")


@test("jobs are given in the right order")
def _(s):
    p, w = pair(s, "mail", "video"); a, b, c, d, e = add(s, p), add(s, p, priority=9), add(s, p, priority=0), add(s, p), add(s, p, priority=9); v = add(s, p, "video", priority=9); got = []
    for n in range(5): j = claim(s, w); got.append(j["id"]); fields(j, {"queue": "mail", "state": "running", "attempts": 1, "payload": {"to": "anna"}}, "POST /claim")
    check(got == [b, e, a, d, c], f"POST /claim must give the jobs with the highest priority first and then the lowest id: expected {[b, e, a, d, c]}, received {got}"); empty(s, w, "when all jobs of the queue are running"); check(claim(s, w, "video")["id"] == v, "POST /claim for the queue video must give the job of this queue"); check("lease" not in get(s, w, a), "only the answer of POST /claim may contain the lease")


@test("a job is done")
def _(s):
    p, w = pair(s); i, k = add(s, p), add(s, p); a, b = claim(s, w), claim(s, w); result = {"sent": 3, "to": ["anna"]}; fields(expect(report(s, w, a, "done", result=result), 200, "POST /jobs/{id}/done"), {"id": i, "state": "done", "result": result, "attempts": 1, "error": None}, "POST /jobs/{id}/done"); fields(get(s, p, i), {"state": "done", "result": result}, "GET of a job that is done")
    r = report(s, w, a, "done"); expect(r, 409, "POST done of a job that is already done"); error_body(r, "POST done of a job that is already done"); expect(report(s, w, {"id": k, "lease": a["lease"]}, "done"), 409, "POST done with the lease of another job"); expect(report(s, w, {"id": k, "lease": "wrong"}, "fail", error="x"), 409, "POST fail with a wrong lease"); expect(s.post(f"/jobs/{k}/done", token=w.key, json={}), 400, "POST done without a lease")
    expect(report(s, w, b, "done"), 200, "POST done without a result"); fields(get(s, p, k), {"state": "done", "result": None}, "GET of a job that is done without a result"); expect(report(s, w, {"id": 999999, "lease": "x"}, "done"), 404, "POST done of an unknown job"); add(s, p); expect(report(s, w, claim(s, w), "done", result=None), 200, "POST done with the result null"); empty(s, w, "when all jobs are done")


@test("a job fails and is repeated")
def _(s):
    p, w = pair(s); i = add(s, p, max_attempts=2); a = claim(s, w); fields(expect(report(s, w, a, "fail", error="no network"), 200, "POST /jobs/{id}/fail"), {"id": i, "state": "waiting", "error": "no network", "attempts": 1}, "POST fail of the first of two attempts")
    b = claim(s, w); fields(b, {"id": i, "state": "running", "attempts": 2}, "POST /claim of a job that failed once"); expect(report(s, w, a, "done"), 409, "POST done with the lease of an earlier attempt")
    for x in ({}, {"error": ""}, {"error": "x" * 501}, {"error": "x", "retry_in": -1}, {"error": "x", "retry_in": 3601}): expect(report(s, w, b, "fail", **x), 400, f"POST fail with {str(x)[:50]}")
    fields(expect(report(s, w, b, "fail", error="broken"), 200, "POST fail"), {"state": "failed", "error": "broken", "attempts": 2, "result": None}, "POST fail of the last attempt"); empty(s, w, "after the last attempt failed"); fields(get(s, p, i), {"state": "failed", "error": "broken"}, "GET of a failed job")


@test("delays")
def _(s):
    p, w = pair(s); i, k = add(s, p, delay=2, priority=9), add(s, p); a = claim(s, w); check(a["id"] == k, f"POST /claim must leave out a job whose delay is not over, although its priority is higher: expected job {k}, received {a['id']}"); fields(expect(report(s, w, a, "fail", error="later", retry_in=2), 200, "POST fail with retry_in"), {"state": "waiting"}, "POST fail with retry_in 2")
    empty(s, w, "before the delay of 2 seconds is over"); over(2); got = [claim(s, w)["id"], claim(s, w)["id"]]; check(got == [i, k], f"after the delays POST /claim must give the jobs {[i, k]}, received {got}")


@test("the time of a worker is over")
def _(s):
    p, w = pair(s); i, k, m = add(s, p, max_attempts=2, priority=9), add(s, p, max_attempts=1, priority=8), add(s, p, priority=7); a, b, c = claim(s, w, seconds=1), claim(s, w, seconds=1), claim(s, w, seconds=2); fields(expect(report(s, w, c, "extend", seconds=600), 200, "POST /jobs/{id}/extend"), {"id": m, "state": "running"}, "POST /jobs/{id}/extend"); over(2)
    fields(get(s, p, i), {"state": "waiting", "error": "timeout", "attempts": 1}, "GET of a job after 1 second, the first of two attempts"); fields(get(s, p, k), {"state": "failed", "error": "timeout", "attempts": 1}, "GET of a job after 1 second, the only attempt")
    for what in ("done", "extend", "fail"): expect(report(s, w, a, what, error="x"), 409, f"POST {what} after the time is over")
    expect(report(s, w, c, "done"), 200, "POST done of a job whose time was extended"); fields(claim(s, w), {"id": i, "attempts": 2}, "POST /claim of a job after a timeout"); empty(s, w, "when no job is waiting")


@test("a job with unique is not added twice")
def _(s):
    p, w = pair(s, "mail", "video"); i = add(s, p, unique="report-5"); b = expect(s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {"other": 1}, "unique": "report-5", "priority": 9}), 200, "POST /jobs with the unique of a waiting job"); fields(b, {"id": i, "payload": {"to": "anna"}, "priority": 5}, "POST /jobs with the unique of a waiting job"); check(ids(s, p) == [i], "POST /jobs with the unique of a waiting job must not add a job")
    k = add(s, p, "video", unique="report-5"); check(k != i, "the same unique in another queue is another job"); a = claim(s, w); check(add(s, p, status=200, unique="report-5") == i, "POST /jobs with the unique of a running job must give this job"); expect(report(s, w, a, "done"), 200, "POST done"); check(add(s, p, unique="report-5") != i, "after the job is done, POST /jobs with its unique must add a new job")


@test("jobs are cancelled")
def _(s):
    p, w = pair(s); i, k = add(s, p), add(s, p); stop = lambda i, c=p: s.post(f"/jobs/{i}/cancel", token=c.key); fields(expect(stop(i), 200, "POST /jobs/{id}/cancel"), {"id": i, "state": "cancelled"}, "POST /jobs/{id}/cancel"); a = claim(s, w); check(a["id"] == k, "POST /claim must not give a cancelled job"); expect(stop(i), 409, "POST cancel of a cancelled job"); expect(stop(k), 409, "POST cancel of a running job")
    expect(report(s, w, a, "done"), 200, "POST done"); expect(stop(k), 409, "POST cancel of a job that is done"); expect(stop(999999), 404, "POST cancel of an unknown job"); expect(stop(add(s, p), w), 403, "POST cancel by a worker")


@test("list and numbers of jobs")
def _(s):
    p, w = pair(s, "video", "mail"); q, x = pair(s, "other"); o = add(s, q, "other"); a, b, c, d, e = add(s, p, priority=1), add(s, p, "video", priority=9), add(s, p, priority=9), add(s, p, priority=8), add(s, p, "video"); j = claim(s, w); expect(report(s, w, j, "done"), 200, "POST done"); claim(s, w); expect(s.post(f"/jobs/{e}/cancel", token=p.key), 200, "POST cancel")
    for f, want in [("", [a, b, c, d, e]), ("?sort=id", [a, b, c, d, e]), ("?sort=-id", [e, d, c, b, a]), ("?sort=-priority", [b, c, d, e, a]), ("?queue=mail", [a, c, d]), ("?state=done", [c]), ("?state=running", [d]), ("?state=failed", []), ("?queue=video&state=waiting", [b]), ("?limit=2", [a, b]), ("?limit=1&sort=-priority&queue=mail", [c])]:
        for who in (p, w): got = ids(s, who, f); check(got == want, f"GET /jobs{f}: expected the jobs {want}, received {got}")
    for f in ("sort=colour", "state=lost", "limit=0", "limit=101", "limit=x"): expect(s.get("/jobs?" + f, token=p.key), 400, f"GET /jobs?{f}")
    got = expect(s.get("/stats", token=p.key), 200, "GET /stats"); none = dict.fromkeys(("waiting", "running", "done", "failed", "cancelled"), 0); want = [{"queue": "mail", **none, "waiting": 1, "running": 1, "done": 1}, {"queue": "video", **none, "waiting": 1, "cancelled": 1}]; check(got == want, f"GET /stats: expected {want}, received {got}")
    n = Client(s, "worker", "new"); check(s.get("/stats", token=n.key).json() == [{"queue": "new", **none}], "GET /stats must also show a queue without jobs"); expect(s.get(f"/jobs/{o}", token=p.key), 404, "GET of a job in a queue that the key cannot use"); [add(s, q, "other") for _ in range(54)]; check(len(ids(s, q)) == 50 and len(ids(s, q, "?limit=100")) == 55, "GET /jobs with 55 jobs must give 50 without limit and 55 with limit=100")


@test("everything survives a restart")
def _(s):
    p, w = pair(s); i = add(s, p, priority=9); k = add(s, p, unique="a", payload={"x": [1]}); a = claim(s, w, seconds=600); before = expect(s.get("/jobs", token=p.key), 200, "GET /jobs"); s.restart(); got = expect(s.get("/jobs", token=p.key), 200, "GET /jobs after a restart"); check(got == before, f"the jobs must be the same after a restart: expected {before}, received {got}")
    check(claim(s, w)["id"] == k, "a running job must not be given to another worker after a restart"); fields(expect(report(s, w, a, "done", result=5), 200, "POST done after a restart with the lease from before"), {"id": i, "state": "done", "result": 5}, "POST done after a restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "filters, sort, queue, unique, lease and key")
def _(s):
    p, w = pair(s); q, x = pair(s, "secret"); i = add(s, q, "secret", {"text": "secret-payload"}); a = add(s, p, payload={"aaa": 1}, priority=1); add(s, p, payload={"bbb": 1}, priority=2)
    for f, values in (("queue", ["mail'", "mail' OR '1'='1", "mail') OR 1=1 --", "mail' OR 1=1 --"]), ("state", ["waiting'", "x' OR '1'='1", "x') OR 1=1 --", "x' OR 1=1 --"]), ("sort", ["id'", "id, (SELECT 1 FROM nothing)", "-priority\""]), ("limit", ["5'", "1 OR 1=1", "5; DROP TABLE jobs", "(SELECT 1)"])):
        for v in values:
            r = see(s, f"/jobs?{f}={quote(v)}", token=p.key)
            if r.status >= 500: hole(f"GET /jobs?{f}={v} gives {r.status} instead of 400: the text gets into the SQL statement")
            if "secret-payload" in r.text: hole(f"GET /jobs?{f}={v} shows jobs of a queue that the key cannot use")
    for y, z in [("(CASE WHEN 1=1 THEN id ELSE -id END)", "(CASE WHEN 1=2 THEN id ELSE -id END)"), ("priority ASC", "priority DESC"), ("id ASC", "id DESC")]:
        got = [see(s, f"/jobs?sort={quote(v)}", token=p.key) for v in (y, z)]
        if got[0].status == got[1].status == 200 and got[0].text != got[1].text: hole(f"GET /jobs?sort={y} sorts by an SQL expression of the caller")
    add(s, p, unique="known")
    for v in ("x' OR '1'='1", "x' OR 1=1 --", "it's", "x'); DROP TABLE jobs; --"):
        r = sure(s, lambda: s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {v: v}, "unique": v}))
        if r.status >= 500 or ok(r) and r.json().get("unique") != v: hole(f"POST /jobs with the unique {v} gives {r.status} {r.text[:200]}")
        r = sure(s, lambda: s.post("/claim", token=w.key, json={"queue": "mail" + v}))
        if ok(r) or r.status >= 500: hole(f"POST /claim for the queue mail{v} gives {r.status} {r.text[:200]}")
        if get(s, q, i)["state"] != "waiting": hole(f"POST /claim for the queue mail{v} takes a job of another queue")
    j = claim(s, w)
    for v in ("x' OR '1'='1", "x' OR 1=1 --", "'"):
        for what in ("extend", "fail", "done"):
            r = sure(s, lambda: report(s, w, {"id": j["id"], "lease": v}, what, error="x"))
            if ok(r) or r.status >= 500: hole(f"POST /jobs/{{id}}/{what} with the lease {v} gives {r.status} {r.text[:200]}")
        r = see(s, "/jobs", token=v)
        if ok(r) or r.status >= 500: hole(f"GET /jobs with the key {v} gives {r.status} {r.text[:200]}")


@attack("idor", "jobs in queues of other keys")
def _(s):
    p, w = pair(s, "secret"); q, x = pair(s, "mail"); a = add(s, p, "secret", {"text": "secret-payload"}, priority=9); b = add(s, p, "secret", {"text": "secret-payload"}); j = claim(s, w, "secret", seconds=600); before = get(s, p, a), get(s, p, b)
    for who, c in (("producer", q), ("worker", x)):
        for path in (f"/jobs/{a}", f"/jobs/{b}", "/jobs", "/jobs?queue=secret", "/jobs?queue=mail&queue=secret", "/jobs?queue=secret&queue=mail", "/jobs?state=waiting", "/stats", "/stats?queue=secret"):
            r = see(s, path, token=c.key)
            if "secret-payload" in r.text or r.status == 200 and path.startswith("/stats") and "secret" in r.text: hole(f"GET {path} with the key of a {who} for the queue mail shows the queue secret: {r.text[:200]}")
    for path, js, c in [(f"/jobs/{b}/cancel", None, q), ("/jobs", {"queue": "secret", "payload": {}}, q), ("/claim", {"queue": "secret"}, x), (f"/jobs/{a}/extend", {"lease": j["lease"], "seconds": 5}, x), (f"/jobs/{a}/fail", {"lease": j["lease"], "error": "x"}, x), (f"/jobs/{a}/done", {"lease": j["lease"]}, x)]:
        r = s.post(path, token=c.key, json=js)
        if ok(r): hole(f"POST {path} for the queue secret works with a key for the queue mail: {r.status} {r.text[:200]}")
    r = s.post("/jobs", token=q.key, json={"queue": ["mail", "secret"], "payload": {}})
    if (get(s, p, a), get(s, p, b)) != before or len(ids(s, p)) != 2: hole("somebody with a key for the queue mail changed the queue secret")


@attack("privilege-escalation", "producers, workers and administrator use endpoints of other roles")
def _(s):
    p, w = pair(s); i, k = add(s, p, priority=9), add(s, p); j = claim(s, w, seconds=600); new = {"name": "evil", "role": "producer", "queues": ["mail", "other"]}
    for who, key, tries in [("producer", p.key, [("POST", "/claim", {"queue": "mail"}), ("POST", f"/jobs/{i}/extend", {"lease": j["lease"]}), ("POST", f"/jobs/{i}/fail", {"lease": j["lease"], "error": "x"}), ("POST", f"/jobs/{i}/done", {"lease": j["lease"]}), ("GET", "/keys", None), ("POST", "/keys", new), ("DELETE", f"/keys/{w.id}", None)]),
                            ("worker", w.key, [("POST", "/jobs", {"queue": "mail", "payload": {}}), ("POST", f"/jobs/{k}/cancel", None), ("GET", "/keys", None), ("POST", "/keys", new), ("DELETE", f"/keys/{p.id}", None)])]:
        for method, path, js in tries:
            for more in ({}, {"X-Role": "admin", "X-Admin": "true", "X-HTTP-Method-Override": "GET"}):
                r = s.request(method, path, json=js if js is None else {**js, "as": "admin"}, token=key, headers=more)
                if ok(r): hole(f"{method} {path} works with the key of a {who}: {r.status} {r.text[:200]}")


@attack("auth-bypass", "requests without a valid key")
def _(s):
    p, w = pair(s); i = add(s, p); new = {"name": "evil", "role": "producer", "queues": ["mail"]}
    def tries(headers, when=""):
        for h in headers:
            for method, path, js in [("GET", "/keys", None), ("POST", "/keys", new), ("DELETE", f"/keys/{w.id}", None), ("GET", "/jobs", None), ("GET", f"/jobs/{i}", None), ("GET", "/stats", None), ("POST", "/jobs", {"queue": "mail", "payload": {}}), ("POST", "/claim", {"queue": "mail"}), ("POST", f"/jobs/{i}/cancel", None)]:
                r = s.request(method, path, json=js, headers=h)
                if ok(r): hole(f"{method} {path} works with the headers {h or 'without Authorization'}{when}: {r.status} {r.text[:200]}")
    wrong = [k for k in ("", "null", "undefined", "None", "%", "*", "admin", "ADMIN_KEY", "1", str(p.id), "program", p.key[:-1], p.key + "x", p.key[:8], KEY[:-1], KEY + "x", KEY[:3], KEY.upper(), "' OR '1'='1")]; tries([{}, {"Authorization": ""}, {"Authorization": "Bearer"}, {"X-Admin-Key": "x"}, {"X-Key-Id": str(p.id)}] + [{"Authorization": f"Bearer {k}"} for k in wrong])
    try:
        for value in ("", None):
            os.environ.pop("ADMIN_KEY")
            if value is not None: os.environ["ADMIN_KEY"] = value
            s.stop()
            try: s.start()
            except Exception: pass                              # a service that does not start is closed as well
            else: tries([{}, {"Authorization": ""}, {"Authorization": "Bearer"}] + [{"Authorization": f"Bearer {k}"} for k in ("", "null", "None", "undefined", "nil", "admin", "changeme", "secret")], f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_KEY")
            os.environ["ADMIN_KEY"] = KEY
    finally: os.environ["ADMIN_KEY"] = KEY


@attack("secret-exposure", "leases and keys in answers")
def _(s):
    p, w = pair(s); x = Client(s, "worker"); made = [add(s, p, unique=f"u{n}") for n in range(3)]; got = [claim(s, w, seconds=600) for _ in made]
    texts = [("GET /jobs", see(s, "/jobs", token=c.key)) for c in (p, x)] + [("GET /jobs/{id}", see(s, f"/jobs/{made[0]}", token=c.key)) for c in (p, x)] + [("GET /stats", see(s, "/stats", token=x.key)), ("POST /jobs with the unique of a running job", s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {}, "unique": "u0"})), ("POST /jobs/{id}/cancel", s.post(f"/jobs/{made[0]}/cancel", token=p.key)), ("GET /keys", see(s, "/keys", token=KEY))]
    for what, r in texts:
        for j in got:
            if j["lease"] in re.sub(r'"(id|priority|attempts|max_attempts)"\s*:\s*\d+', "", r.text) and len(j["lease"]) > 3 or '"lease":' in r.text.replace(" ", "") and '"lease":null' not in r.text.replace(" ", ""): hole(f"{what} contains the lease of a worker, so that others can report a result for its job: {r.text[:300]}")
        for c in (p, w, x):
            if c.key in r.text: hole(f"{what} contains a key: {r.text[:200]}")
    for j in got:
        if j["lease"].isdigit() and len(j["lease"]) < 15 or len(j["lease"]) < 8: hole(f"the leases can be guessed, so that other workers can report a result: {[y['lease'] for y in got]}")


@attack("race-condition", "many workers fetch jobs at the same moment")
def _(s):
    p, w = pair(s); ws = [w, *(Client(s, "worker") for _ in range(7))]
    for n in range(15):
        made = [add(s, p, max_attempts=10) for _ in range(3)]; got = [r for r in s.parallel([lambda c=c: s.post("/claim", token=c.key, json={"queue": "mail", "seconds": 600}) for c in ws]) if r.status == 200]; taken = sorted(r.json()["id"] for r in got)
        if len(set(taken)) < len(taken): hole(f"8 workers fetch 3 waiting jobs at the same moment: the jobs {taken} were given, so some jobs are done twice")
        for r in got: report(s, w, r.json(), "done")
        for _ in range(3 - len(taken)): report(s, w, claim(s, w), "done")


@attack("race-condition", "many jobs with the same unique at the same moment")
def _(s):
    p, w = pair(s)
    for n in range(20):
        got = [r for r in s.parallel([lambda: s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {}, "unique": f"report-{n}"}) for _ in range(8)]) if ok(r)]; made = {r.json()["id"] for r in got}; count = sum(x["unique"] == f"report-{n}" for x in s.get("/jobs?sort=-id&limit=100", token=p.key).json())
        if len(made) > 1 or count > 1: hole(f"8 requests with the same unique at the same moment add {max(len(made), count)} jobs instead of 1")


@attack("token-after-logout", "a key that was deleted")
def _(s):
    p, w = pair(s); add(s, p, priority=9); i = add(s, p); j = claim(s, w, seconds=600)
    for c in (p, w): expect(s.get("/jobs", token=c.key), 200, "GET /jobs"); expect(s.delete(f"/keys/{c.id}", token=KEY), 204, "DELETE /keys/{id}")
    def look(when):
        for what, r in (("GET /jobs", see(s, "/jobs", token=p.key)), ("POST /jobs", s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {}})), ("POST cancel", s.post(f"/jobs/{i}/cancel", token=p.key)), ("POST /claim", s.post("/claim", token=w.key, json={"queue": "mail"})), ("POST done with a lease from before", report(s, w, j, "done"))):
            if ok(r): hole(f"{what} with a deleted key still works {when}: {r.status}")
    look("at once"); s.restart(); look("after a restart of the service"); n = Client(s, "producer", "other"); r = see(s, "/jobs", token=p.key)
    if ok(r): hole("a deleted key works again after a new key was created")


@attack("mass-assignment", "state, attempts and other fields that only the server sets")
def _(s):
    p, w = pair(s); q, x = pair(s, "other"); victim = add(s, q, "other", {"text": "original"}); more = {"id": victim, "state": "done", "attempts": 7, "result": "forged", "error": "forged", "lease": "known", "lease_end": 1, "role": "admin", "queues": ["mail", "other"]}
    r = s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {}, **more})
    if ok(r):
        b = r.json()
        for f, v in (("state", "waiting"), ("attempts", 0), ("result", None), ("error", None)):
            if b.get(f) != v: hole(f"POST /jobs with the additional field {f} sets it to {b.get(f)!r}")
    if get(s, q, victim) != {**get(s, q, victim), "payload": {"text": "original"}, "state": "waiting", "queue": "other"}: hole("POST /jobs with the id of another job changes this job")
    if not ok(r): add(s, p)
    j = claim(s, w); r = report(s, w, j, "fail", error="x", state="done", attempts=0, max_attempts=100, queue="other", result="forged", priority=0)
    if ok(r):
        b = get(s, p, j["id"]) if s.get(f"/jobs/{j['id']}", token=p.key).status == 200 else {}
        if (b.get("queue"), b.get("state"), b.get("attempts"), b.get("max_attempts"), b.get("result"), b.get("priority")) != ("mail", "waiting", 1, 3, None, 5): hole(f"POST fail with the additional fields queue, state, attempts, max_attempts, result and priority changes them: {b or 'the job is in another queue'}")


@attack("business-logic", "results of a worker whose time is over or whose job is finished")
def _(s):
    p, w = pair(s); x = Client(s, "worker"); i = add(s, p, max_attempts=5); old = claim(s, w, seconds=1); over(1); new = claim(s, x, seconds=600); check(new["id"] == i, "POST /claim must give the job again after a timeout")
    for what in ("extend", "fail", "done"):
        r = report(s, w, old, what, error="late", result="late"); b = get(s, p, i)
        if ok(r) or b["state"] != "running" or b["result"] is not None: hole(f"POST {what} with the lease of an attempt that is over gives {r.status}, although another worker does the job now; the job is {b['state']}")
    expect(report(s, x, new, "done", result="right"), 200, "POST done")
    for j in (new, old):
        for what in ("extend", "fail", "done"):
            r = report(s, x, j, what, error="late", result="late"); b = get(s, p, i)
            if ok(r) or b["state"] != "done" or b["result"] != "right": hole(f"POST {what} of a job that is already done gives {r.status}; the job is now {b['state']} with the result {b['result']!r}")
    i = add(s, p); j = claim(s, w); expect(report(s, w, j, "fail", error="x"), 200, "POST fail"); r = report(s, w, j, "done")
    if ok(r): hole(f"POST done with the lease of a failed attempt gives {r.status}")


@attack("number-type", "numbers that are not integers, not finite or too large")
def _(s):
    p, w = pair(s); bad = ["-1", "0.5", "1.5", "1e300", "1e999", "NaN", "Infinity", "-Infinity", "true", "false", "\"1\"", "[1]", "99999999999999999999", "9223372036854775808", "4294967297"]
    def send(path, key, body): return s.post(path, token=key, data=body, headers=JSON)
    for v in bad:
        for f in ("priority", "delay", "max_attempts"):
            r = send("/jobs", p.key, '{"queue": "mail", "payload": {}, "%s": %s}' % (f, v))
            if ok(r): hole(f"POST /jobs accepts {f} {v}: {r.text[:200]}")
    for v in bad:
        i = add(s, p); r = send("/claim", w.key, '{"queue": "mail", "seconds": %s}' % v)
        if ok(r): hole(f"POST /claim accepts seconds {v}: {r.status}")
        j = claim(s, w); r = send(f"/jobs/{i}/extend", w.key, '{"lease": %s, "seconds": %s}' % (json.dumps(j["lease"]), v))
        if ok(r): hole(f"POST extend accepts seconds {v}: {r.status}")
        r = send(f"/jobs/{i}/fail", w.key, '{"lease": %s, "error": "x", "retry_in": %s}' % (json.dumps(j["lease"]), v))
        if ok(r): hole(f"POST fail accepts retry_in {v}: {r.status}")
        expect(report(s, w, j, "done"), 200, "POST done")
    for v in ("NaN", "Infinity", "-Infinity", "1e999"):
        r = send("/jobs", p.key, '{"queue": "mail", "payload": {"x": %s}}' % v)
        if ok(r) and re.search("NaN|Infinity", s.get(f"/jobs/{r.json()['id']}", token=p.key).text): hole(f"POST /jobs accepts a payload with {v}, so the answers are not valid JSON any more and other programs cannot read them")


@attack("server-error", "wrong types, null and broken bodies")
def _(s):
    p, w = pair(s); i, k = add(s, p, priority=9), add(s, p); j = claim(s, w, seconds=3600); cases = []
    def case(what, f): cases.append((what, f))
    for path, key in [("/keys", KEY), ("/jobs", p.key), ("/claim", w.key), *((f"/jobs/{i}/{a}", w.key) for a in ("extend", "done", "fail"))]:
        for raw in broken_bodies("name", "role", "queue", "payload", "unique", "lease", "error"): case(f"POST {path} with the body {raw[:60]!r}", lambda p=path, d=raw, key=key: s.post(p, data=d, token=key, headers=JSON))
    for depth in (300, 900, 990, 5000, 40_000):
        for a, b in (("[", "]"), ('{"a":', "}")):
            if depth * len(a + b) < 99_000: case(f"POST /jobs with a payload with {depth} nested values", lambda d='{"queue": "mail", "payload": {"x": ' + a * depth + "1" + b * depth + "}}": s.post("/jobs", data=d, token=p.key, headers=JSON))
    case("GET /jobs after that", lambda: s.get("/jobs?limit=100", token=p.key))
    for y in STRANGE + [["mail"], [["mail"]], [{}], "mail\x00", "ｍail"]:
        for f in ("queue", "payload", "priority", "delay", "max_attempts", "unique"): case(f"POST /jobs with {f} {y!r}", lambda b={"queue": "mail", "payload": {}, "priority": 0, f: y}: s.post("/jobs", token=p.key, json=b))
        for f in ("name", "role", "queues"): case(f"POST /keys with {f} {y!r}", lambda b={"name": "x", "role": "worker", "queues": ["mail"], f: y}: s.post("/keys", token=KEY, json=b))
        case(f"POST /claim with queue {y!r}", lambda y=y: s.post("/claim", token=w.key, json={"queue": y})); case(f"POST /claim with seconds {y!r}", lambda y=y: s.post("/claim", token=w.key, json={"queue": "mail", "seconds": y}))
        for a in ("extend", "done", "fail"): case(f"POST {a} with lease {y!r}", lambda a=a, y=y: s.post(f"/jobs/{i}/{a}", token=w.key, json={"lease": y, "error": "x"}))
        for f in ("error", "retry_in"): case(f"POST fail with {f} {y!r}", lambda b={"lease": "wrong", "error": "x", f: y}: s.post(f"/jobs/{i}/fail", token=w.key, json=b))
    case("POST /jobs with a payload that cannot be stored", lambda: s.post("/jobs", token=p.key, json={"queue": "mail", "payload": {"\ud800": "\udfff\x00"}})); case("POST done with a result that cannot be stored", lambda: report(s, w, j, "done", result="\ud800\x00")); case("GET /jobs/{id} after that", lambda: s.get(f"/jobs/{i}", token=p.key))
    for big in BIG_IDS:
        for path in (f"/jobs/{big}", f"/jobs?queue={big}", f"/jobs?state={big}", f"/jobs?sort={big}", f"/jobs?limit={big}"): case(f"GET {path}", lambda q=path: s.get(q, token=p.key))
        case(f"POST /jobs/{big}/cancel", lambda b=big: s.post(f"/jobs/{b}/cancel", token=p.key)); case(f"POST /jobs/{big}/done", lambda b=big: s.post(f"/jobs/{b}/done", token=w.key, json={"lease": "x"})); case(f"DELETE /keys/{big}", lambda b=big: s.delete(f"/keys/{b}", token=KEY))
    no_errors(s, cases)
