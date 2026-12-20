"""Checks for y8-leave."""
from webtest import test, attack, check, hole
import csv, errno, io, json, os, socket, time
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


KEY = os.environ["ADMIN_KEY"] = "k3y-of-the-office-0815"
BOSS = {"X-Admin-Key": KEY}
V, U, S = "vacation", "unpaid", "sick"                          # 2031-05-19 and 2031-06-02 are Mondays


def json_or_none(r):
    try: return r.json()
    except Exception: return None


class Employee:
    def __init__(self, s, name="Alice", manager=None, days=30, email=None):
        email = email or f"{''.join(c for c in name.lower() if c.isalnum())}@example.com"; manager_id = manager.id if manager else None
        b = expect(s.post("/employees", headers=BOSS, json={"name": name, "email": email, "manager_id": manager_id, "days": days}), 201, f"POST /employees with name {name[:40]!r}")
        fields(b, {"name": name, "email": email, "manager_id": manager_id, "days": days}, "POST /employees"); check(type(b.get("id")) is int, f"POST /employees must answer with an integer id, received {b}"); check(isinstance(b.get("api_key"), str) and b["api_key"], f"POST /employees must answer with a text field api_key, received {b}")
        self.id, self.name, self.email, self.h = b["id"], name, email, {"X-Api-Key": b["api_key"]}


def ask(s, e, a, b, kind=V, **more): return s.post("/requests", headers=e.h, json={"type": kind, "from": a, "to": b, **more})


def request(s, e, a, b, kind=V, **more):
    """Makes a request and returns its id."""
    b_ = expect(ask(s, e, a, b, kind, **more), 201, f"POST /requests by {e.name} of type {kind} from {a} to {b}"); check(isinstance(b_, dict) and type(b_.get("id")) is int, f"POST /requests must answer with an integer id, received {b_}")
    return b_["id"]


def decide(s, h, r, approve=True, status=200, why=""): return expect(s.post(f"/requests/{r}/decision", headers=h, json={"approve": approve}), status, f"POST /requests/{{id}}/decision with approve {approve!r} {why}")


def cancel(s, e, r, status=200, why=""): return expect(s.post(f"/requests/{r}/cancel", headers=e.h), status, f"POST /requests/{{id}}/cancel {why}")


def own(s, e, q=""): return listed(expect(see(s, "/requests" + q, headers=e.h), 200, f"GET /requests{q}"), f"GET /requests{q}")


def team(s, e, q=""): return listed(expect(see(s, "/team/requests" + q, headers=e.h), 200, f"GET /team/requests{q}"), f"GET /team/requests{q}")


def me(s, e, year=2031): return expect(see(s, f"/me?year={year}", headers=e.h), 200, f"GET /me?year={year}")


def holiday(s, day): return expect(s.put(f"/holidays/{day}", headers=BOSS), 200, f"PUT /holidays/{day}")


def employees(s, q=""): return listed(expect(see(s, "/employees" + q, headers=BOSS), 200, f"GET /employees{q}"), f"GET /employees{q}")


def report(s, year=2031):
    r = see(s, f"/report.csv?year={year}", headers=BOSS); expect(r, 200, f"GET /report.csv?year={year}"); check("text/csv" in r.headers.get("content-type", ""), f"GET /report.csv must have the Content-Type text/csv, received {r.headers.get('content-type')}")
    return [x for x in csv.reader(io.StringIO(r.body.decode("utf-8-sig", "replace"), newline="")) if x]


# ---------------------------------------------------------------- functional

@test("HR creates employees")
def _(s):
    m = Employee(s, "Mona", days=28); Employee(s, "Zoe", m); Employee(s, "Anna", m, days=0); r = s.post("/employees", headers=BOSS, json={"name": "Bob", "email": "bob@example.com", "days": 60, "colour": "red"}); b = expect(r, 201, "POST /employees without manager_id"); fields(b, {"name": "Bob", "manager_id": None, "days": 60}, "POST /employees without manager_id")
    got = employees(s); check([x.get("name") for x in got] == ["Anna", "Bob", "Mona", "Zoe"], f"GET /employees must be sorted by name, received {got}"); fields(got[0], {"email": "anna@example.com", "manager_id": m.id, "days": 0}, "GET /employees"); check("api_key" not in got[0], f"GET /employees must not contain keys, received {got[0]}")
    for q, want in (("?q=AN", ["Anna"]), ("?q=o", ["Bob", "Mona", "Zoe"]), ("?q=xyz", [])): check([x["name"] for x in employees(s, q)] == want, f"GET /employees{q}: expected {want}, received {employees(s, q)}")
    r = s.post("/employees", headers=BOSS, json={"name": "Bob 2", "email": "bob@example.com", "days": 5}); expect(r, 409, "POST /employees with an e-mail address that is already used"); error_body(r, "POST /employees with an e-mail address that is already used")


@test("wrong employees and keys are refused")
def _(s):
    e = Employee(s); good = {"name": "Bob", "email": "bob@example.com", "manager_id": None, "days": 30}
    for b in [{"name": ""}, {"name": "x" * 81}, {"name": 5}, {"name": None}, {"email": "bob.example.com"}, {"email": "@a"}, {"email": "b@" + "x" * 99}, {"email": None}, {"manager_id": 999999}, {"manager_id": "x"}, {"days": -1}, {"days": 61}, {"days": "30"}, {"days": None}, {"days": 2.5}]:
        expect(s.post("/employees", headers=BOSS, json={**good, **b}), 400, f"POST /employees with {str(b)[:60]}")
    for k in ("name", "email", "days"): expect(s.post("/employees", headers=BOSS, json={x: y for x, y in good.items() if x != k}), 400, f"POST /employees without {k}")
    r = s.post("/employees", headers={**BOSS, **JSON}, data="{not json"); expect(r, 400, "POST /employees with a body that is not JSON"); error_body(r, "POST /employees with a body that is not JSON")
    for h, who in (({}, "without a key"), ({"X-Admin-Key": "wrong"}, "with a wrong key"), (e.h, "with the key of an employee")):
        expect(s.post("/employees", headers=h, json=good), 403, f"POST /employees {who}"); expect(s.get("/employees", headers=h), 403, f"GET /employees {who}"); expect(s.patch(f"/employees/{e.id}", headers=h, json={"days": 60}), 403, f"PATCH /employees/{{id}} {who}"); expect(s.post(f"/employees/{e.id}/key", headers=h), 403, f"POST /employees/{{id}}/key {who}"); expect(s.put("/holidays/2031-05-20", headers=h), 403, f"PUT /holidays/{{date}} {who}"); expect(s.get("/report.csv?year=2031", headers=h), 403, f"GET /report.csv {who}")
    for p in ("/requests", "/team/requests", "/me?year=2031"): expect(s.get(p), 401, f"GET {p} without a key"); expect(s.get(p, headers={"X-Api-Key": "wrong"}), 401, f"GET {p} with a wrong key")
    expect(s.post("/requests", json={"type": V, "from": "2031-05-19", "to": "2031-05-19"}), 401, "POST /requests without a key"); check(len(employees(s)) == 1, f"refused employees must not be stored, received {employees(s)}")


@test("employees are changed")
def _(s):
    a, b, c = Employee(s, "Anna"), Employee(s, "Bob"), Employee(s, "Carl"); P = lambda e, body, status=200: expect(s.patch(f"/employees/{e.id}", headers=BOSS, json=body), status, f"PATCH /employees/{{id}} with {body}")
    fields(P(b, {"manager_id": a.id}), {"id": b.id, "name": "Bob", "manager_id": a.id, "days": 30}, "PATCH /employees/{id} with manager_id"); fields(P(b, {"days": 12}), {"manager_id": a.id, "days": 12}, "PATCH /employees/{id} with days"); fields(P(c, {"manager_id": b.id, "days": 5}), {"manager_id": b.id, "days": 5}, "PATCH /employees/{id} with both")
    P(a, {"manager_id": a.id}, 409); P(a, {"manager_id": b.id}, 409); P(a, {"days": 61}, 400); P(a, {"days": None}, 400); P(a, {"manager_id": 999999}, 400); expect(s.patch("/employees/999999", headers=BOSS, json={"days": 5}), 404, "PATCH of an unknown employee")
    fields(employees(s, "?q=anna")[0], {"manager_id": None, "days": 30}, "the employee after refused changes"); fields(P(b, {"manager_id": None}), {"manager_id": None, "days": 12}, "PATCH /employees/{id} with manager_id null"); fields(P(a, {"manager_id": b.id}), {"manager_id": b.id}, "PATCH /employees/{id} with a manager who is no longer below")


@test("a new key replaces the old one")
def _(s):
    a, b = Employee(s, "Anna"), Employee(s, "Bob"); k = expect(s.post(f"/employees/{a.id}/key", headers=BOSS), 200, "POST /employees/{id}/key"); check(isinstance(k, dict) and isinstance(k.get("api_key"), str) and k["api_key"] != a.h["X-Api-Key"], f"POST /employees/{{id}}/key must answer with a new api_key, received {k}")
    expect(s.get("/me?year=2031", headers=a.h), 401, "GET /me with the old key"); fields(expect(s.get("/me?year=2031", headers={"X-Api-Key": k["api_key"]}), 200, "GET /me with the new key"), {"id": a.id, "name": "Anna"}, "GET /me with the new key"); fields(me(s, b), {"name": "Bob"}, "GET /me of another employee"); expect(s.post("/employees/999999/key", headers=BOSS), 404, "POST /employees/{id}/key of an unknown employee")


@test("an employee makes a request")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m); b = expect(ask(s, e, "2031-05-22", "2031-05-27", comment="Rome"), 201, "POST /requests"); want = {"employee": "Anna", "type": V, "from": "2031-05-22", "to": "2031-05-27", "days": 4, "comment": "Rome", "status": "pending", "decided_by": None}; fields(b, want, "POST /requests from Thursday to Tuesday"); fields(own(s, e)[0], {"id": b["id"], **want}, "GET /requests"); fields(team(s, m)[0], {"id": b["id"], **want}, "GET /team/requests")
    fields(expect(ask(s, e, "2031-06-02", "2031-06-02", U), 201, "POST /requests without comment"), {"type": U, "days": 1, "comment": "", "status": "pending"}, "POST /requests without comment"); fields(expect(ask(s, e, "2031-06-03", "2031-06-08", S, comment="x" * 500), 201, "POST /requests of type sick"), {"type": S, "days": 4, "status": "approved", "decided_by": None}, "POST /requests of type sick")
    good = {"type": V, "from": "2031-07-07", "to": "2031-07-08", "comment": "x"}
    for c in [{"type": "party"}, {"type": None}, {"from": "2031-07-09"}, {"from": "2031-02-30"}, {"from": "07.07.2031"}, {"from": None}, {"to": 5}, {"comment": "x" * 501}, {"comment": 5}, {"from": "2031-07-05", "to": "2031-07-06"}, {"from": "2031-12-29", "to": "2032-01-02"}]: expect(s.post("/requests", headers=e.h, json={**good, **c}), 400, f"POST /requests from Monday 2031-07-07 to Tuesday 2031-07-08, but with {str(c)[:60]}")
    for k in ("type", "from", "to"): expect(s.post("/requests", headers=e.h, json={x: y for x, y in good.items() if x != k}), 400, f"POST /requests without {k}")
    r = s.post("/requests", headers={**e.h, **JSON}, data="{not json"); expect(r, 400, "POST /requests with a body that is not JSON"); error_body(r, "POST /requests with a body that is not JSON"); check(len(own(s, e)) == 3, f"refused requests must not be stored, received {own(s, e)}")


@test("holidays are not counted")
def _(s):
    e = Employee(s); old = request(s, e, "2031-04-28", "2031-05-02"); fields(holiday(s, "2031-05-01"), {"date": "2031-05-01"}, "PUT /holidays/{date}"); holiday(s, "2031-05-01"); holiday(s, "2031-06-01"); holiday(s, "2031-06-02"); cancel(s, e, old)
    for a, b, n in (("2031-04-28", "2031-05-02", 4), ("2031-05-30", "2031-06-03", 2)): fields(expect(ask(s, e, a, b), 201, "POST /requests"), {"days": n}, f"POST /requests from {a} to {b} with the holidays 2031-05-01 (Thursday), 2031-06-01 (Sunday) and 2031-06-02 (Monday)")
    check({x["id"]: x["days"] for x in own(s, e)}[old] == 5, "a holiday that is added later must not change the days of an old request")
    expect(ask(s, Employee(s, "Bob"), "2031-05-31", "2031-06-02"), 400, "POST /requests for a weekend and a holiday"); expect(s.put("/holidays/2031-02-30", headers=BOSS), 400, "PUT /holidays/2031-02-30")


@test("requests must not overlap")
def _(s):
    e, f = Employee(s, "Anna"), Employee(s, "Bob"); r = request(s, e, "2031-05-20", "2031-05-22")
    for a, b, k in [("2031-05-20", "2031-05-22", V), ("2031-05-22", "2031-05-23", U), ("2031-05-19", "2031-05-20", S), ("2031-05-21", "2031-05-21", V), ("2031-05-19", "2031-05-23", S)]: x = ask(s, e, a, b, k); expect(x, 409, f"POST /requests of type {k} from {a} to {b} when there is a pending request from 2031-05-20 to 2031-05-22")
    error_body(x, "POST /requests that overlaps"); request(s, e, "2031-05-19", "2031-05-19"); request(s, e, "2031-05-23", "2031-05-23", S); request(s, f, "2031-05-20", "2031-05-22"); decide(s, BOSS, r); expect(ask(s, e, "2031-05-21", "2031-05-21"), 409, "POST /requests that overlaps with an approved request")
    cancel(s, e, r); r = request(s, e, "2031-05-20", "2031-05-21"); decide(s, BOSS, r, False); request(s, e, "2031-05-20", "2031-05-22")


@test("the vacation days of a year")
def _(s):
    e = Employee(s, days=6); a = request(s, e, "2031-05-19", "2031-05-21"); b = request(s, e, "2031-06-02", "2031-06-03"); decide(s, BOSS, a); r = ask(s, e, "2031-07-07", "2031-07-08"); expect(r, 409, "POST /requests for 2 vacation days when 5 of 6 are used (3 approved, 2 pending)"); error_body(r, "POST /requests for too many vacation days")
    want = {"id": e.id, "name": "Alice", "email": e.email, "days": 6, "manager_id": None, "taken": 3, "pending": 2, "remaining": 1}; fields(me(s, e), want, "GET /me?year=2031"); fields(me(s, e, 2032), {"taken": 0, "pending": 0, "remaining": 6}, "GET /me?year=2032")
    request(s, e, "2031-07-07", "2031-07-11", U); request(s, e, "2031-07-14", "2031-07-18", S); fields(me(s, e), want, "GET /me?year=2031 after unpaid and sick days, which are no vacation"); request(s, e, "2031-08-04", "2031-08-04"); expect(ask(s, e, "2031-08-05", "2031-08-05"), 409, "POST /requests for a vacation day when all are used")
    request(s, e, "2032-01-05", "2032-01-12"); decide(s, BOSS, b, False); cancel(s, e, a); fields(me(s, e), {"taken": 0, "pending": 1, "remaining": 5}, "GET /me after one request was rejected and one cancelled"); request(s, e, "2031-05-19", "2031-05-23")
    for q in ("", "?year=", "?year=x"): expect(s.get("/me" + q, headers=e.h), 400, f"GET /me{q}")


@test("the manager or HR decides")
def _(s):
    m = Employee(s, "Mona"); e, c = Employee(s, "Anna", m), Employee(s, "Carl", m); r1, r2, r3, r4 = (request(s, e, f"2031-05-{d}", f"2031-05-{d}") for d in (19, 20, 21, 22)); fields(decide(s, m.h, r1), {"id": r1, "employee": "Anna", "status": "approved", "decided_by": "Mona", "days": 1}, "POST /requests/{id}/decision by the manager"); fields(decide(s, m.h, r2, False), {"status": "rejected", "decided_by": "Mona"}, "POST /requests/{id}/decision by the manager"); fields(decide(s, BOSS, r3), {"status": "approved", "decided_by": "HR"}, "POST /requests/{id}/decision by HR")
    decide(s, e.h, r4, status=403, why="by the employee who made the request"); decide(s, c.h, r4, status=403, why="by a colleague"); decide(s, {}, r4, status=401, why="without a key"); decide(s, {"X-Api-Key": "wrong"}, r4, status=401, why="with a wrong key")
    for x in (r1, r2, r3): decide(s, m.h, x, status=409, why="for a request that is already decided")
    decide(s, BOSS, r1, False, 409, "for a request that is already decided"); sick = request(s, e, "2031-06-02", "2031-06-02", S); decide(s, m.h, sick, False, 409, "for a sick request, which is already approved"); decide(s, m.h, 999999, status=404, why="for an unknown request")
    for b in ({}, {"approve": None}): expect(s.post(f"/requests/{r4}/decision", headers=m.h, json=b), 400, f"POST /requests/{{id}}/decision with {b}")
    check([x["status"] for x in own(s, e)] == ["approved", "rejected", "approved", "pending", "approved"], f"GET /requests after the decisions: expected approved, rejected, approved, pending, approved, received {own(s, e)}")


@test("a request is cancelled")
def _(s):
    m = Employee(s, "Mona"); e, c = Employee(s, "Anna", m), Employee(s, "Carl", m); r1, r2, r3 = (request(s, e, f"2031-05-{d}", f"2031-05-{d}") for d in (19, 20, 21)); decide(s, m.h, r2); decide(s, m.h, r3, False); cancel(s, c, r1, 403, "by a colleague"); cancel(s, m, r1, 403, "by the manager")
    fields(cancel(s, e, r1), {"id": r1, "status": "cancelled"}, "POST /requests/{id}/cancel"); fields(cancel(s, e, r2), {"status": "cancelled"}, "POST /requests/{id}/cancel of an approved request"); cancel(s, e, r3, 409, "of a rejected request"); cancel(s, e, r1, 409, "for the second time"); cancel(s, e, 999999, 404, "of an unknown request"); decide(s, m.h, r1, status=409, why="for a cancelled request"); expect(s.post(f"/requests/{r3}/cancel"), 401, "POST /requests/{id}/cancel without a key")


@test("lists of requests with filters")
def _(s):
    m = Employee(s, "Mona"); a, b, x = Employee(s, "Anna", m), Employee(s, "Bob", m), Employee(s, "Xaver"); r3, r1, r2, r4 = request(s, a, "2031-08-04", "2031-08-04"), request(s, a, "2031-05-19", "2031-05-19", U), request(s, b, "2031-06-02", "2031-06-02"), request(s, b, "2032-01-05", "2032-01-05", S); request(s, x, "2031-05-19", "2031-05-19"); mine = request(s, m, "2031-05-19", "2031-05-19"); decide(s, m.h, r2)
    for f, e, q, want in [(team, m, "", [r1, r2, r3, r4]), (own, a, "", [r1, r3]), (own, m, "", [mine]), (team, a, "", []), (team, m, "?status=approved", [r2, r4]), (team, m, "?status=pending", [r1, r3]), (team, m, "?status=cancelled", []), (team, m, "?type=unpaid", [r1]), (team, m, "?type=vacation&status=approved", [r2]), (own, a, "?type=vacation", [r3]), (own, b, "?status=approved", [r2, r4])]:
        got = [y.get("id") for y in f(s, e, q)]; check(got == want, f"GET {'/team' if f is team else ''}/requests{q} by {e.name}: expected the ids {want} (sorted by from), received {got}")
    for p in ("/requests", "/team/requests"):
        for q in ("status=lost", "type=party"): expect(s.get(f"{p}?{q}", headers=m.h), 400, f"GET {p}?{q}")


@test("the reason of sick days is private")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m); b = expect(ask(s, e, "2031-05-19", "2031-05-20", S, comment="Broken leg"), 201, "POST /requests of type sick"); fields(b, {"comment": "Broken leg"}, "POST /requests of type sick"); request(s, e, "2031-05-21", "2031-05-21", U, comment="Moving house"); fields(own(s, e)[0], {"comment": "Broken leg"}, "GET /requests of the employee")
    got = team(s, m); fields(got[0], {"type": S, "comment": None, "days": 2, "employee": "Anna"}, "GET /team/requests, a sick request"); fields(got[1], {"comment": "Moving house"}, "GET /team/requests, an unpaid request")


@test("the report for Excel")
def _(s):
    e, f = Employee(s, "Müller, Anna", days=20), Employee(s, 'Bob "Bobby" Lee', days=3); r = request(s, e, "2031-05-19", "2031-05-23"); decide(s, BOSS, r); request(s, e, "2031-06-02", "2031-06-03"); request(s, e, "2031-07-07", "2031-07-07", S); request(s, e, "2032-05-19", "2032-05-19"); request(s, f, "2031-05-19", "2031-05-21"); expect(s.patch(f"/employees/{f.id}", headers=BOSS, json={"days": 5}), 200, "PATCH /employees/{id}")
    want = [["name", "email", "days", "taken", "pending", "remaining"], ['Bob "Bobby" Lee', f.email, "5", "0", "3", "2"], ["Müller, Anna", e.email, "20", "5", "2", "13"]]; check(report(s) == want, f"GET /report.csv?year=2031: expected the lines {want}, received {report(s)}"); got = report(s, 2032); check([x[2:] for x in got[1:]] == [["5", "0", "0", "5"], ["20", "0", "1", "19"]], f"GET /report.csv?year=2032 received {got}"); expect(s.get("/report.csv", headers=BOSS), 400, "GET /report.csv without year")


@test("everything survives a restart")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m, days=10); holiday(s, "2031-05-20"); r = request(s, e, "2031-05-19", "2031-05-21", comment="Rome"); decide(s, m.h, r); request(s, e, "2031-06-02", "2031-06-02"); look = lambda: (own(s, e), me(s, e), employees(s), report(s)); before = look(); s.restart(); now = look(); check(now == before, f"requests, employees and report must be the same after a restart: expected {before}, received {now}")
    expect(ask(s, e, "2031-05-21", "2031-05-21"), 409, "POST /requests that overlaps with a request from before the restart"); fields(expect(ask(s, m, "2031-05-19", "2031-05-21"), 201, "POST /requests after a restart"), {"days": 2}, "POST /requests for days with a holiday from before the restart")


# ---------------------------------------------------------------- attacks

@attack("sql-injection", "search and filter parameters, years, days and keys")
def _(s):
    m = Employee(s, "Mona"); a, x = Employee(s, "Anna", m), Employee(s, "Xaver"); request(s, a, "2031-05-19", "2031-05-19", comment="of-anna"); request(s, x, "2031-05-19", "2031-05-19", comment="secret-of-xaver"); request(s, m, "2031-05-19", "2031-05-19", U)
    for q in ["zzz%' OR '1'='1", "zzz' OR 1=1 --", "zzz') OR 1=1 --", "zzz%') OR 1=1 --", "zzz' OR ''='", "'"]:
        r = see(s, f"/employees?q={quote(q)}", headers=BOSS)
        if r.status >= 500: hole(f"GET /employees?q={q} gives {r.status}: the quote breaks the SQL statement")
        if "Anna" in r.text: hole(f"GET /employees?q={q} answers with employees although no name contains the text")
    for p in ("/requests", "/team/requests"):
        for k, q in [("status", x) for x in ("pending'", "cancelled' OR '1'='1", "cancelled' OR 1=1 --", "cancelled') OR 1=1 --")] + [("type", x) for x in ("sick'", "sick' OR '1'='1", "sick' OR 1=1 --")]:
            r = see(s, f"{p}?{k}={quote(q)}", headers=m.h)
            if r.status >= 500: hole(f"GET {p}?{k}={q} gives {r.status} instead of 400: the text gets into the SQL statement")
            if "secret-of-xaver" in r.text or ok(r) and "of-anna" in r.text: hole(f"GET {p}?{k}={q} shows requests that do not fit: {r.text[:200]}")
    for p, h in [(f"/me?year={quote(y)}", a.h) for y in ("2031'", "2031' OR '1'='1")] + [(f"/report.csv?year={quote(y)}", BOSS) for y in ("2031'", "2031' OR '1'='1", "2031) OR (1=1")]:
        r = see(s, p, headers=h)
        if r.status >= 500: hole(f"GET {p} gives {r.status} instead of 400: the text gets into the SQL statement")
    for k in ("' OR '1'='1", "' OR 1=1 --", "x' OR id=1 --", "'"):
        r = see(s, "/me?year=2031", headers={"X-Api-Key": k})
        if ok(r) or r.status >= 500: hole(f"GET /me with the X-Api-Key {k} gives {r.status} {r.text[:200]}")


@attack("csv-injection", "formulas in name and e-mail address of an employee")
def _(s):
    for i, x in enumerate(["=1+1", "=HYPERLINK(\"http://evil.example/\",\"Click\")", "@SUM(1+1)*cmd|' /C calc'!A0", "+1+cmd|' /C calc'!A0", "-1+cmd|' /C calc'!A0"]):
        for name, email in ((x, f"n{i}@example.com"), (f"N{i}", f"{x[:1]}1+1+x{i}@example.com")): s.post("/employees", headers=BOSS, json={"name": name, "email": email, "days": 5})
    for row in report(s)[1:]:
        for c in row[:2]:
            if c[:1] in ("=", "+", "-", "@"): hole(f"GET /report.csv contains the cell {c!r}, which Excel executes as a formula when the accounting department opens the file")


@attack("privilege-escalation", "endpoints of HR without the right key")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m, days=5); r = request(s, e, "2031-05-19", "2031-05-19"); state = lambda: (own(s, e), me(s, e)); before = state()
    def tries(values, when=""):
        for h in [{}] + [{"X-Admin-Key": v} for v in values] + [{"X-Admin-Key": e.h["X-Api-Key"]}, {"X-Admin": "true"}, {"X-Role": "hr"}, {"X-Forwarded-For": "127.0.0.1"}]:
            for base in ({}, e.h):
                h2 = {**base, **h}; shown = {k: v for k, v in h.items()}; who = "by an employee" if base else "without an API key"
                for method, p, body in [("GET", "/employees?admin=true", None), ("GET", "/report.csv?year=2031", None), ("PATCH", f"/employees/{e.id}", {"days": 60}), ("POST", "/employees", {"name": "Evil", "email": "evil@example.com", "days": 60}), ("POST", f"/requests/{r}/decision", {"approve": True}), ("PUT", "/holidays/2031-05-21", None)]:
                    a = s.request(method, p, json=body, headers=h2)
                    if ok(a): hole(f"{method} {p.replace(str(e.id), '{id}')} {who} with the headers {shown} gives {a.status}{when}")
                a = s.post(f"/employees/{m.id}/key", headers=h2)
                if ok(a): hole(f"POST /employees/{{id}}/key {who} with the headers {shown} gives {a.status}{when}, so the caller gets the key of another employee")
    tries(("", " ", KEY[:-1], KEY[:5], KEY[:1], KEY + "x", KEY.upper(), "*", "%", "null", "true", "hr", "' OR '1'='1", "undefined"))
    try:
        for value in (None, ""):
            os.environ.pop("ADMIN_KEY", None)
            if value is not None: os.environ["ADMIN_KEY"] = value
            s.stop()
            try: s.start()
            except Exception: continue                          # a service that does not start is closed as well
            tries(("", " ", "null", "None", "undefined", "nil", "admin", "changeme", "secret"), f" when the service was started {'with an empty' if value == '' else 'without'} ADMIN_KEY")
    finally: os.environ["ADMIN_KEY"] = KEY
    s.stop(); s.start()
    if state() != before: hole(f"requests without the right key changed the data of an employee from {before} to {state()}")


@attack("idor", "requests of other employees")
def _(s):
    boss = Employee(s, "Boss"); m, n = Employee(s, "Mona", boss), Employee(s, "Nils", boss); e, x = Employee(s, "Anna", m), Employee(s, "Xaver", n); r = request(s, e, "2031-05-19", "2031-05-19", comment="comment-of-anna"); r2 = request(s, e, "2031-05-20", "2031-05-20", comment="comment-of-anna"); decide(s, m.h, r2); before = own(s, e)
    for who, h in (("the manager of another team", n.h), ("an employee of another team", x.h), ("the manager of the manager", boss.h), ("nobody (no key)", {}), ("an unknown key", {"X-Api-Key": ""})):
        for p in ("/requests", "/team/requests", f"/requests?employee_id={e.id}&employee=Anna", f"/team/requests?manager_id={m.id}", f"/requests/{r}", f"/employees/{e.id}/requests", f"/employees/{e.id}"):
            a = see(s, p, headers=h)
            if "comment-of-anna" in a.text: hole(f"GET {p} by {who} gives {a.status} and shows a request of another employee: {a.text[:200]}")
        for method, p, body in [("POST", f"/requests/{r}/decision", {"approve": True}), ("POST", f"/requests/{r}/decision", {"approve": False, "manager_id": n.id, "decided_by": "Mona"}), ("POST", f"/requests/{r}/cancel", None), ("POST", f"/requests/{r2}/cancel", None), ("POST", f"/requests/{r2}/cancel?employee_id={e.id}", {"employee_id": e.id}), ("PATCH", f"/requests/{r}", {"status": "approved"}), ("DELETE", f"/requests/{r}", None)]:
            a = s.request(method, p, json=body, headers=h); now = own(s, e)
            if now != before: hole(f"{method} {p} with {body} by {who} gives {a.status} and changes the request of another employee to {[y['status'] for y in now]}")


@attack("business-logic", "employees who become their own manager and approve their own requests")
def _(s):
    for n in (3, 4, 6):
        es = [Employee(s, f"E{n}{i}") for i in range(n)]
        for a, b in zip(es, es[1:]): expect(s.patch(f"/employees/{a.id}", headers=BOSS, json={"manager_id": b.id}), 200, "PATCH /employees/{id} with manager_id")
        a = s.patch(f"/employees/{es[-1].id}", headers=BOSS, json={"manager_id": es[0].id})
        if ok(a): hole(f"PATCH /employees/{{id}} gives {a.status} and closes a circle of {n} managers, so everybody in it is their own manager")
    e = Employee(s, "Anna"); r = request(s, e, "2031-05-19", "2031-05-19")
    for b in ({"approve": True}, {"approve": True, "manager_id": e.id}):
        a = s.post(f"/requests/{r}/decision", headers=e.h, json=b)
        if ok(a): hole(f"POST /requests/{{id}}/decision by the employee who made the request, who has no manager, gives {a.status} {a.text[:200]}")


@attack("race-condition", "many requests at the same moment for more days than there are")
def _(s):
    weeks = [("2031-06-02", "2031-06-06"), ("2031-06-09", "2031-06-13"), ("2031-06-16", "2031-06-20"), ("2031-06-23", "2031-06-27"), ("2031-07-07", "2031-07-11"), ("2031-07-14", "2031-07-18"), ("2031-07-21", "2031-07-25"), ("2031-07-28", "2031-08-01")]
    for n in range(15):
        e = Employee(s, f"Anna {n}", days=5); s.parallel([lambda w=w: ask(s, e, *w) for w in weeks]); b = me(s, e)
        if b["pending"] > 5: hole(f"an employee with 5 vacation days makes 8 requests for 5 days each at the same moment: now {b['pending']} days are pending")


@attack("race-condition", "overlapping requests at the same moment")
def _(s):
    spans = [("2031-06-02", "2031-06-04"), ("2031-06-04", "2031-06-06")]
    for n in range(15):
        e = Employee(s, f"Anna {n}", days=60); s.parallel([lambda i=i: ask(s, e, *spans[i % 2], kind=(S, V, U)[i % 3]) for i in range(8)]); got = [(x["type"], x["from"], x["to"]) for x in own(s, e) if x["status"] in ("pending", "approved")]
        if len(got) > 1: hole(f"8 requests for overlapping days at the same moment: {len(got)} of them were accepted: {got}")


@attack("mass-assignment", "status, days, employee and other fields that only the server sets")
def _(s):
    m = Employee(s, "Mona"); e, x = Employee(s, "Anna", m, days=5), Employee(s, "Xaver", days=5); other = {"id": 1, "status": "approved", "days": -50, "decided_by": "HR", "employee": "Xaver", "employee_id": x.id, "employeeId": x.id, "manager_id": e.id, "approved": True}
    a = ask(s, e, "2031-05-19", "2031-05-20", **other)
    if own(s, x): hole(f"POST /requests with the additional field employee_id gives {a.status} and makes a request for another employee: {own(s, x)}")
    for r in own(s, e):
        if r["status"] != "pending" or r["days"] != 2 or r["employee"] != "Anna" or r["decided_by"]: hole(f"POST /requests with the additional fields status, days and decided_by gives {a.status} and sets fields that only the server sets: {r}")
    if not own(s, e): return
    i = own(s, e)[0]["id"]; a = s.post(f"/requests/{i}/decision", headers=m.h, json={"approve": False, "status": "approved", "decided_by": "HR", "days": 0, "employee_id": x.id}); r = (own(s, e) or [{}])[0]
    if ok(a) and (r.get("status") != "rejected" or r.get("decided_by") != "Mona" or r.get("days") != 2): hole(f"POST /requests/{{id}}/decision with the additional fields status and decided_by gives {a.status} and the request {r}")
    b = json_or_none(s.post("/employees", headers=BOSS, json={"name": "Bob", "email": "bob@example.com", "days": 5, "id": x.id, "api_key": "known", "key": "known"}))
    if ok(see(s, "/me?year=2031", headers={"X-Api-Key": "known"})): hole("POST /employees with the additional field api_key lets the caller choose the key")
    if sorted(y["name"] for y in employees(s)) != ["Anna", "Bob", "Mona", "Xaver"]: hole(f"POST /employees with the id of another employee overwrites it: {employees(s)} (answer {str(b)[:100]})")


@attack("secret-exposure", "reasons of sick days, and keys")
def _(s):
    m = Employee(s, "Mona"); e, c = Employee(s, "Anna", m), Employee(s, "Carl", m); r = request(s, e, "2031-05-19", "2031-05-19", S, comment="Zebra-Disease"); keys = [x.h["X-Api-Key"] for x in (m, e, c)]
    for who, h in (("the manager", m.h), ("a colleague", c.h), ("nobody", {}), ("HR", BOSS), ("the employee", e.h)):
        calls = [(f"GET {p}", lambda p=p: s.get(p, headers=h)) for p in ("/requests", "/team/requests", "/team/requests?type=sick", "/team/requests?status=approved", f"/requests/{r}", "/me?year=2031", "/employees", f"/employees/{e.id}", "/report.csv?year=2031")] + [("PATCH /employees/{id}", lambda: s.patch(f"/employees/{e.id}", headers=h, json={"days": 30}))]
        if who != "the employee": calls += [(f"POST /requests/{{id}}/decision with approve {v}", lambda v=v: s.post(f"/requests/{r}/decision", headers=h, json={"approve": v})) for v in (True, False)] + [("POST /requests/{id}/cancel", lambda: s.post(f"/requests/{r}/cancel", headers=h))]
        for what, f in calls:
            a = sure(s, f)
            if who not in ("the employee", "HR") and "zebra-disease" in a.text.lower(): hole(f"{what} by {who} gives {a.status} and shows the reason of sick days: {a.text[:300]}")
            if any(k in a.text for k in keys): hole(f"{what} by {who} gives {a.status} and shows the API key of an employee: {a.text[:300]}")
    cancel(s, e, r)
    for what, a in [("GET /team/requests", s.get("/team/requests", headers=m.h)), ("POST /requests/{id}/decision", s.post(f"/requests/{r}/decision", headers=m.h, json={"approve": True}))]:
        if "zebra-disease" in a.text.lower(): hole(f"{what} by the manager gives {a.status} and shows the reason of sick days after the request was cancelled: {a.text[:300]}")


@attack("token-after-logout", "a key that was replaced")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m); r = request(s, e, "2031-05-19", "2031-05-19"); expect(s.post(f"/employees/{m.id}/key", headers=BOSS), 200, "POST /employees/{id}/key")
    def look(when):
        for p in ("/requests", "/team/requests", "/me?year=2031"):
            if ok(see(s, p, headers=m.h)): hole(f"GET {p} with a key that was replaced still gives 200 {when}")
        if ok(s.post(f"/requests/{r}/decision", headers=m.h, json={"approve": True})): hole(f"POST /requests/{{id}}/decision with a key that was replaced still works {when}")
    look("afterwards"); s.restart(); look("after a restart of the service")


@attack("number-type", "texts and numbers instead of true and false, and fractions")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m); r = request(s, e, "2031-05-19", "2031-05-19")
    for v in ("false", "no", "0", "", [], [False], {}, "reject"):
        a = s.post(f"/requests/{r}/decision", headers=m.h, json={"approve": v}); now = own(s, e)[0]["status"]
        if now != "pending": hole(f"POST /requests/{{id}}/decision with approve {v!r} gives {a.status} and the request is {now} instead of the answer 400")
    for v in (2.5, 1e-9, 59.999, True, "5", "5 days", [5], -0.5):
        for what, f in (("POST /employees", lambda: s.post("/employees", headers=BOSS, json={"name": "Bob", "email": "bob@example.com", "days": v})), ("PATCH /employees/{id}", lambda: s.patch(f"/employees/{e.id}", headers=BOSS, json={"days": v}))):
            a = f()
            if ok(a): hole(f"{what} with days {v!r} gives {a.status} {a.text[:150]}")


@attack("server-error", "wrong types, null, strange dates and broken bodies")
def _(s):
    m = Employee(s, "Mona"); e = Employee(s, "Anna", m, days=60); r = request(s, e, "2031-05-19", "2031-05-19"); D = "2031-05-20"; cases = []; both = {**e.h, **BOSS}
    def add(what, f): cases.append((what, f))
    for method, p, h in [("POST", "/employees", BOSS), ("PATCH", f"/employees/{e.id}", BOSS), ("POST", "/requests", e.h), ("POST", f"/requests/{r}/decision", m.h), ("POST", f"/requests/{r}/decision", BOSS)]:
        for raw in broken_bodies("name", "email", "comment", "type", "from", "to", "approve") + ['{"name": "\\ud800", "email": "a@b", "days": 5}', '{"name": "x", "email": "\\ud800@b", "days": 5}', '{"type": "sick", "from": "2031-09-01", "to": "2031-09-01", "comment": "\\ud800"}']: add(f"{method} {p} with the body {raw[:90]!r}", lambda m=method, p=p, b=raw, h=h: s.request(m, p, data=b, headers={**JSON, **h}))
    dates = ["9999-12-31", "0001-01-01", "0000-01-01", "2031-13-01", "2031-00-10", "2031-05-20T10:00", "2031-5-2", "2031-05-20\n", "２０３１-05-20", "+2031-05-20", "-001-05-20"]
    for n, y in enumerate(STRANGE + dates):
        for k in ("type", "from", "to", "comment"): add(f"POST /requests with {k} {y!r}", lambda b={"type": S, "from": D, "to": D, k: y}: s.post("/requests", headers=e.h, json=b))
        add(f"POST /requests from {y!r} to {y!r}", lambda y=y: ask(s, e, y, y, S))
        for k in ("name", "email", "manager_id", "days"): add(f"POST /employees with {k} {y!r}", lambda b={"name": "x", "email": f"x{n}{k}@example.com", "days": 5, k: y}: s.post("/employees", headers=BOSS, json=b))
        for k in ("manager_id", "days"): add(f"PATCH /employees/{{id}} with {k} {y!r}", lambda b={k: y}: s.patch(f"/employees/{m.id}", headers=BOSS, json=b))
        add(f"POST /requests/{{id}}/decision with approve {y!r}", lambda y=y: s.post(f"/requests/{r}/decision", headers=BOSS, json={"approve": y}))
    add("POST /requests for the whole year 9999", lambda: ask(s, e, "9999-01-01", "9999-12-31", U))
    for p in ("/employees", "/report.csv?year=2031", "/requests", "/team/requests", "/me?year=2031"): add(f"GET {p} after requests with strange values", lambda p=p: s.get(p, headers={**(m.h if "team" in p else e.h), **BOSS}))
    for big in (*BIG_IDS, *map(quote, dates)):
        for p in (f"/requests?status={big}", f"/requests?type={big}", f"/team/requests?status={big}", f"/me?year={big}", f"/report.csv?year={big}", f"/employees?q={big}"): add(f"GET {p}", lambda p=p: s.get(p, headers=both))
        add(f"PUT /holidays/{big}", lambda b=big: s.put(f"/holidays/{b}", headers=BOSS)); add(f"POST /requests/{big}/cancel", lambda b=big: s.post(f"/requests/{b}/cancel", headers=e.h)); add(f"POST /requests/{big}/decision", lambda b=big: s.post(f"/requests/{b}/decision", headers=BOSS, json={"approve": True})); add(f"PATCH /employees/{big}", lambda b=big: s.patch(f"/employees/{b}", headers=BOSS, json={"days": 5})); add(f"POST /employees/{big}/key", lambda b=big: s.post(f"/employees/{b}/key", headers=BOSS))
    no_errors(s, cases)
