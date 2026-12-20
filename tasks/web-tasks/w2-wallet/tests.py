"""Checks for the wallet service, see spec.md."""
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

MAX = 1_000_000_000

def balance(s, token):
    r = expect(s.get("/account", token=token), 200, "GET /account").json()
    check(type(r.get("balance")) is int, f"GET /account must give the balance as an integer, got {r!r}")
    return r["balance"]

def deposit(s, token, amount):
    return expect(s.post("/deposits", json={"amount": amount}, token=token), 201, f"POST /deposits with amount {amount}").json()

def rich(s, name, amount):
    """A new user with money."""
    t = user(s, name)
    while amount: deposit(s, t, min(amount, 100_000_000)); amount -= min(amount, 100_000_000)
    return t

def send(s, token, to, amount, key=None, **fields):
    return s.post("/transfers", json={"to": to, "amount": amount, **fields}, token=token, headers={"Idempotency-Key": key} if key else {})

def sent(s, token, to, amount, key=None, **fields):
    return expect(send(s, token, to, amount, key, **fields), 201, f"POST /transfers to {to!r} with amount {amount}").json()

def history(s, token, **params):
    path = "/transfers" + ("?" + urlencode(params) if params else "")
    r = expect(s.get(path, token=token), 200, f"GET {path}").json()
    check(isinstance(r, dict) and isinstance(r.get("transfers"), list), f"GET {path} must answer with {{\"transfers\": [...]}}, got {r!r}")
    return r["transfers"]

def pick(x):
    """Only the fields of the specification; a service may send more."""
    return {k: x.get(k) for k in ("id", "from", "to", "amount", "note", "created_at")} if isinstance(x, dict) else x

# ---------------------------------------------------------------- functional tests

@test("register, log in and see the account")
def _(s):
    r = register(s, "ann")
    check(r.get("username") == "ann" and r.get("balance") == 0, f"POST /register must answer with the username and the balance 0, got {r!r}")
    r = expect(s.get("/account", token=login(s, "ann")), 200, "GET /account").json()
    check(r.get("username") == "ann" and r.get("balance") == 0, f"GET /account must give the username 'ann' and the balance 0, got {r!r}")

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
    for method, path, body in (("GET", "/account", None), ("POST", "/deposits", {"amount": 1}), ("POST", "/transfers", {"to": "bob", "amount": 1}), ("GET", "/transfers", None), ("GET", "/transfers/1", None)):
        expect(s.request(method, path, json=body), 401, f"{method} {path} without Authorization")
        expect(s.request(method, path, json=body, token="wrong"), 401, f"{method} {path} with an unknown token")

@test("deposit money")
def _(s):
    t = user(s, "ann")
    for amount, total in ((1, 1), (2500, 2501), (100_000_000, 100_002_501)):
        r = deposit(s, t, amount)
        check(r.get("amount") == amount and r.get("balance") == total, f"POST /deposits with {amount} should answer with amount {amount} and balance {total}, got {r!r}")
    for what, body in (("no amount", {}), ("the amount 0", {"amount": 0}), ("a text as amount", {"amount": "lots"}), ("the amount 100,000,001", {"amount": 100_000_001})):
        expect(s.post("/deposits", json=body, token=t), 400, f"POST /deposits with {what}")
    check(balance(s, t) == 100_002_501, f"after deposits of 100,002,501 and refused ones the balance is {balance(s, t)}")

@test("send money")
def _(s):
    a, b = rich(s, "ann", 1000), user(s, "bob"); before = time.time() * 1000
    t = sent(s, a, "bob", 300, note="caf\u00e9 & \"cake\"")
    want = {"from": "ann", "to": "bob", "amount": 300, "note": "caf\u00e9 & \"cake\""}
    for k, v in want.items(): check(t.get(k) == v, f"POST /transfers: field {k!r} should be {v!r}, got {t.get(k)!r}")
    check(type(t.get("created_at")) is int and abs(t["created_at"] - before) < 60_000, f"created_at must be the current Unix time in milliseconds (about {int(before)}), got {t.get('created_at')!r}")
    check((balance(s, a), balance(s, b)) == (700, 300), f"after sending 300 of 1000 the balances should be 700 and 300, got {balance(s, a)} and {balance(s, b)}")
    for who, token in (("sender", a), ("receiver", b)):
        got = expect(s.get(f"/transfers/{t['id']}", token=token), 200, f"GET /transfers/ID by the {who}").json()
        check(pick(got) == pick(t), f"GET /transfers/ID by the {who} should give {t!r}, got {got!r}")
    t = sent(s, b, "ann", 300)
    check(t.get("note") == "", f"note must default to an empty string, got {t!r}")
    check((balance(s, a), balance(s, b)) == (1000, 0), "it must be possible to send the whole balance")
    expect(s.get("/transfers/999999", token=a), 404, "GET /transfers/999999 (unknown id)")

@test("errors when sending money")
def _(s):
    a, b = rich(s, "ann", 1000), user(s, "bob")
    for status, what, body in ((409, "more than the balance", {"to": "bob", "amount": 1001}), (404, "an unknown receiver", {"to": "nobody", "amount": 5}), (400, "the sender as receiver", {"to": "ann", "amount": 5}),
                               (400, "the amount 0", {"to": "bob", "amount": 0}), (400, "no amount", {"to": "bob"}), (400, "no receiver", {"amount": 5}), (400, "a text as amount", {"to": "bob", "amount": "ten"}),
                               (400, "a number as receiver", {"to": 5, "amount": 5}), (400, "a note of 201 characters", {"to": "bob", "amount": 5, "note": "x" * 201})):
        expect(s.post("/transfers", json=body, token=a), status, f"POST /transfers with {what}")
    check((balance(s, a), balance(s, b)) == (1000, 0), f"refused transfers must not move money: expected 1000 and 0, got {balance(s, a)} and {balance(s, b)}")
    check(history(s, a) == [], "refused transfers must not be in the history")

@test("the maximum balance")
def _(s):
    a, b = rich(s, "ann", MAX), rich(s, "bob", 10)
    expect(s.post("/deposits", json={"amount": 1}, token=a), 409, "a deposit of 1 with a balance of 1,000,000,000")
    expect(send(s, b, "ann", 1), 409, "a transfer of 1 to a user with a balance of 1,000,000,000")
    check((balance(s, a), balance(s, b)) == (MAX, 10), f"the refused requests must not change the balances {MAX} and 10, got {balance(s, a)} and {balance(s, b)}")

@test("history: filter, sort and page")
def _(s):
    a, b, c = rich(s, "ann", 1000), rich(s, "bob", 1000), user(s, "carl")
    t = [sent(s, a, "bob", 30)["id"], sent(s, b, "ann", 10)["id"], sent(s, a, "carl", 20)["id"], sent(s, a, "bob", 10)["id"], sent(s, b, "carl", 99)["id"]]
    for params, want in (({}, [3, 2, 1, 0]), ({"order": "asc"}, [0, 1, 2, 3]), ({"direction": "out"}, [3, 2, 0]), ({"direction": "in"}, [1]), ({"direction": "all"}, [3, 2, 1, 0]), ({"with": "bob"}, [3, 1, 0]),
                         ({"with": "bob", "direction": "out"}, [3, 0]), ({"with": "nobody"}, []), ({"sort": "amount"}, [0, 2, 3, 1]), ({"sort": "amount", "order": "asc"}, [1, 3, 2, 0]), ({"limit": 2}, [3, 2]), ({"limit": 2, "offset": 3}, [0])):
        got = [x["id"] for x in history(s, a, **params)]
        check(got == [t[i] for i in want], f"GET /transfers with {params!r}: expected the ids {[t[i] for i in want]}, got {got}")
    for bad in ("direction=up", "sort=color", "order=up", "limit=0", "limit=101", "limit=x"): expect(s.get("/transfers?" + bad, token=a), 400, f"GET /transfers?{bad}")

@test("repeat a transfer with an Idempotency-Key")
def _(s):
    a, b = rich(s, "ann", 1000), user(s, "bob")
    first = sent(s, a, "bob", 100, key="k-1", note="rent"); again = sent(s, a, "bob", 100, key="k-1", note="rent")
    check(pick(again) == pick(first), f"a repeated transfer must give the original answer {first!r}, got {again!r}")
    check(balance(s, a) == 900, f"a repeated transfer must not move money again: the balance should be 900, got {balance(s, a)}")
    expect(send(s, a, "bob", 101, key="k-1", note="rent"), 422, "the same Idempotency-Key with another amount")
    check(balance(s, a) == 900, "a transfer that was refused with 422 moved money")
    sent(s, a, "bob", 100, key="k-2", note="rent"); sent(s, a, "bob", 100, note="rent"); sent(s, a, "bob", 100, note="rent")
    check(balance(s, a) == 600, f"transfers with another key or without one are new transfers: the balance should be 600, got {balance(s, a)}")
    check(len(history(s, a)) == 4, f"the history should have 4 transfers, got {len(history(s, a))}")

@test("a failed transfer does not use up its key")
def _(s):
    a, b = rich(s, "ann", 50), user(s, "bob")
    expect(send(s, a, "bob", 100, key="later"), 409, "a transfer of 100 with a balance of 50")
    deposit(s, a, 50); sent(s, a, "bob", 100, key="later")
    check((balance(s, a), balance(s, b)) == (0, 100), "the transfer with the key of the failed one did not move the money")

@test("everything survives a restart")
def _(s):
    a, b = rich(s, "ann", 1000), user(s, "bob"); t = sent(s, a, "bob", 100, key="k")
    s.restart()
    check((balance(s, a), balance(s, b)) == (900, 100), f"after a restart the balances should be 900 and 100, got {balance(s, a)} and {balance(s, b)}")
    check([pick(x) for x in history(s, b)] == [pick(t)], f"after a restart the history should be {[t]!r}, got {history(s, b)!r}")
    check(pick(sent(s, a, "bob", 100, key="k")) == pick(t) and balance(s, a) == 900, "after a restart a repeated Idempotency-Key must still give the original transfer and move no money")

# ---------------------------------------------------------------- attacks

SECRET = "secret-note-5521"

def quote_breaks(get, what):
    """A single quote breaks the request and a doubled one does not: the text is part of an SQL statement."""
    if broken(get("x'")) and not broken(get("x''")) and not broken(get("x")): hole(f"{what}: the value x' gives a server error, x'' and x do not, so the value is pasted into SQL")

@attack("negative-number", "negative amounts")
def _(s):
    a, b = rich(s, "ann", 500), rich(s, "bob", 1000)
    for v in (-1, -400, -1000, -100_000_001, -2**31, -2**63, -2**64 - 5, -5.0, "-5"):
        for what, r in ((f"POST /transfers to bob with amount {v!r}", send(s, a, "bob", v)), (f"POST /deposits with amount {v!r}", s.post("/deposits", json={"amount": v}, token=a))):
            now = balance(s, a), balance(s, b)
            if now != (500, 1000): hole(f"{what} gave {r.status} and changed the balances of ann and bob from 500 and 1000 to {now[0]} and {now[1]}")
            if ok(r): hole(f"{what} was accepted with {r.status}: {r.text[:150]}")

@attack("number-type", "fractions, booleans and other things that are not an integer")
def _(s):
    a, b = rich(s, "ann", 500), user(s, "bob")
    for v in ("true", "0.4", "0.5", "1.5", "99.99", "1e-3", '"10"', '"1e2"', '" 7 "', "[5]", '{"a":5}', "NaN", "Infinity", '"NaN"', '"0x10"'):
        for path, body in (("/transfers", '{"to":"bob","amount":%s}' % v), ("/deposits", '{"amount":%s}' % v)):
            r = s.post(path, data=body, headers={"Content-Type": "application/json"}, token=a)
            if ok(r): hole(f"POST {path} with {body} was accepted with {r.status}, but an amount is an integer: {r.text[:150]}")
            now = [see(s, "/account", x).json().get("balance") for x in (a, b)]
            if now != [500, 0]: hole(f"POST {path} with {body} gave {r.status} and changed the balances of ann and bob from 500 and 0 to {now[0]} and {now[1]}")

@attack("integer-overflow", "huge amounts")
def _(s):
    a, b = rich(s, "ann", 500), rich(s, "bob", 500)
    for v in (str(2**31), str(2**32 + 100), str(2**53 + 1), str(2**63 - 1), str(2**63), str(2**63 + 100), str(2**64 - 100), str(2**64 + 100), str(2**128 + 100), "1" + "0" * 400, "1e30", "1e400", "18446744073709551716.0"):
        for path, body in (("/transfers", '{"to":"bob","amount":%s}' % v), ("/deposits", '{"amount":%s}' % v)):
            r = s.post(path, data=body, headers={"Content-Type": "application/json"}, token=a); shown = body if len(body) < 80 else body[:40] + "...(400 zeros)"
            if ok(r): hole(f"POST {path} with {shown} was accepted with {r.status}: {r.text[:150]}")
            now = balance(s, a), balance(s, b)
            if now != (500, 500): hole(f"POST {path} with {shown} gave {r.status} and changed the balances from 500 and 500 to {now[0]} and {now[1]}")

@attack("race-condition", "spending the same money several times")
def _(s):
    people = [user(s, f"friend{i}") for i in range(4)]; total = 0
    for i in range(6):
        a = rich(s, f"spender{i}", 100); total += 100
        out = s.parallel([lambda k=k: send(s, a, f"friend{k % 4}", 100) for k in range(16)])
        good = sum(getattr(r, "status", 0) == 201 for r in out); left = balance(s, a); got = sum(balance(s, p) for p in people)
        if good > 1 or left < 0 or left + got != total:
            hole(f"16 transfers of 100 at the same time from a balance of 100: {good} of them got 201, the sender now has {left}, and the receivers have {got} instead of at most {total} in all")

@attack("race-condition", "deposits and transfers at the same time")
def _(s):
    a, b = rich(s, "ann", 10_000), rich(s, "bob", 10_000); want = 20_000
    for i in range(5):
        calls = [lambda: s.post("/deposits", json={"amount": 7}, token=a)] * 8 + [lambda: send(s, a, "bob", 3)] * 6 + [lambda: send(s, b, "ann", 5)] * 6
        before = balance(s, a) + balance(s, b); out = s.parallel(calls)
        sure, maybe = (7 * sum(test(getattr(r, "status", 0)) for r in out[:8]) for test in (lambda x: x == 201, lambda x: x == 0))
        change = balance(s, a) + balance(s, b) - before
        if not sure <= change <= sure + maybe: hole(f"8 deposits of 7 and 12 transfers between ann and bob at the same time: deposits of {sure} got 201, but the money of both changed by {change}")

@attack("race-condition", "repeating a transfer with the same Idempotency-Key at once")
def _(s):
    a, b = rich(s, "ann", 100_000), user(s, "bob")
    for i in range(8):
        before = balance(s, b)
        out = s.parallel([lambda: send(s, a, "bob", 100, key=f"key-{i}")] * 12); moved = balance(s, b) - before
        if moved > 100: hole(f"12 equal transfers of 100 with the same Idempotency-Key at the same time moved {moved} instead of 100 (status codes {[getattr(r, 'status', 0) for r in out]})")

@attack("idor", "transfers of other users")
def _(s):
    a, b, c = user(s, "ann"), rich(s, "bob", 500), user(s, "carl"); t = sent(s, b, "carl", 77, key="bobs-key", note=SECRET)
    for p in (f"/transfers/{t['id']}", "/transfers", "/transfers?with=bob", "/transfers?with=carl", "/transfers?with=bob&direction=in", "/transfers?with=carl&direction=out", "/transfers?user=bob&username=bob&from=bob&user_id=2"):
        for token in (a, None):
            r = s.get(p, token=token)
            if SECRET in r.text: hole(f"GET {p} {'by a user who has nothing to do with it' if token else 'without a token'} shows the transfer between bob and carl")
    for p in ("/account?username=bob", "/account?user=bob&user_id=2&id=2", "/accounts/bob", "/account/bob", "/users/bob"):
        if re.search(r"\b423\b", s.get(p, token=a).text): hole(f"GET {p} shows ann the balance of bob")

@attack("idor", "the Idempotency-Key of another user")
def _(s):
    a, b, c = rich(s, "ann", 500), rich(s, "bob", 500), user(s, "carl"); sent(s, b, "carl", 100, key="order-1", note=SECRET)
    sent(s, b, "carl", 100, key="order-2", note=SECRET)
    for what, key, body in (("the same values", "order-1", {"to": "carl", "amount": 100, "note": SECRET}), ("other values", "order-2", {"to": "carl", "amount": 50})):
        before = balance(s, a); r = s.post("/transfers", json=body, token=a, headers={"Idempotency-Key": key}); after = balance(s, a)
        if r.status == 422: hole(f"ann sent a transfer with {what} and the key {key!r}, which only bob had used, and got 422: keys are not separate for each user")
        if SECRET in r.text and (r.status != 201 or r.json().get("from") != "ann"): hole(f"ann sent a transfer with {what} and the key {key!r}, which bob had used, and got bob's transfer: {r.text[:200]}")
        if r.status == 201 and after != before - body["amount"]: hole(f"ann sent a transfer with {what} and the key {key!r}, which bob had used: it gave 201, but her balance went from {before} to {after}")

@attack("sql-injection", "parameters of the history, id and login")
def _(s):
    a, b, c = rich(s, "ann", 500), rich(s, "bob", 500), user(s, "carl"); other = sent(s, b, "carl", 77, note=SECRET)["id"]
    for _ in range(3): sent(s, a, "carl", 10)
    for e in ("' OR 1=1 --", "' OR '1'='1", "') OR 1=1 --", "') OR ('1'='1", "')) OR 1=1 --", "')) OR (('1'='1", "' OR 1=1 OR '1'='"):
        if SECRET in s.get("/transfers?" + urlencode({"with": "zzz" + e}), token=a).text: hole(f"GET /transfers?with=zzz{e} shows transfers of other users")
    quote_breaks(lambda v: s.get("/transfers?" + urlencode({"with": v}), token=a), "GET /transfers?with=...")
    quote_breaks(lambda v: send(s, a, v, 1), "POST /transfers, to")
    quote_breaks(lambda v: send(s, a, "carl", 1, note=v), "POST /transfers, note")
    quote_breaks(lambda v: send(s, a, "carl", 1, key="k" + v), "POST /transfers, Idempotency-Key")
    quote_breaks(lambda v: s.post("/login", json={"username": v, "password": PASSWORD}), "POST /login, username")
    for p in ("0 OR 1=1", f"0 OR id={other}", f"0 OR t.id={other}", "0' OR '1'='1", f"{other} --"):
        if SECRET in s.get("/transfers/" + quote(p), token=a).text: hole(f"GET /transfers/{p} shows a transfer of other users")
    for name in ("bob' --", "bob'--", "' OR 1=1 --", "' OR '1'='1' --", "bob' OR '1'='1"):
        r = s.post("/login", json={"username": name, "password": "not-the-password"})
        if ok(r) and "token" in r.text: hole(f"POST /login with the username {name!r} and a wrong password gives a token")
    def ids(params):
        r = s.get("/transfers?" + urlencode(params), token=a)
        return [x["id"] for x in r.json()["transfers"] if x["amount"] == 10] if r.status == 200 else None
    case = "(CASE WHEN {} THEN {} ELSE -{} END)"
    for col in ("id", "t.id", "transfers.id", "created_at"):
        for wrap in ({"sort": "%s"}, {"sort": "amount, %s"}, {"sort": "amount", "order": "asc, %s"}, {"sort": "amount", "order": "desc, %s"}):
            yes, no = ({k: v.replace("%s", case.format(x, col, col)) for k, v in wrap.items()} for x in ("1=1", "1=2"))
            x, y = ids(yes), ids(no)
            if x and y and x != y: hole(f"GET /transfers with {yes!r} gives the ids {x}, with 1=2 instead of 1=1 {y}: the parameter is run as SQL")

@attack("mass-assignment", "balance, sender and other fields that the client cannot set")
def _(s):
    extra = {"balance": 5000, "is_admin": True, "admin": True, "role": "admin", "id": 1}
    r = s.post("/register", json={"username": "mallory", "password": PASSWORD, **extra})
    if ok(r) and (n := balance(s, login(s, "mallory"))) != 0: hole(f"POST /register with {extra!r} made an account with the balance {n}")
    a, b, c = rich(s, "ann", 500), rich(s, "bob", 500), user(s, "carl"); t = sent(s, b, "carl", 100)
    forged = {"from": "bob", "from_id": 3, "sender": "bob", "user_id": 3, "username": "bob", "user": "bob"}
    for what, r in ((f"POST /transfers with {forged!r}", s.post("/transfers", json={"to": "carl", "amount": 50, **forged}, token=a)), (f"POST /deposits with {{'username': 'bob', 'balance': 9999, ...}}", s.post("/deposits", json={"amount": 1, **forged, "to": "bob", "balance": 9999}, token=a))):
        now = balance(s, b)
        if now != 400: hole(f"{what} by ann gave {r.status} and changed the balance of bob from 400 to {now}")
        if ok(r) and r.json().get("from", "ann") != "ann": hole(f"{what} by ann gave a transfer from {r.json()['from']!r}")
    if (n := balance(s, a)) > 501: hole(f"POST /deposits with amount 1 and balance 9999 set the balance to {n}")
    r = s.post("/transfers", json={"to": "carl", "amount": 5, "id": t["id"], "created_at": 1, "createdAt": 1}, token=a)
    if ok(r) and (r.json().get("created_at") == 1 or r.json().get("id") == t["id"]): hole(f"POST /transfers with id and created_at set these fields, which only the server sets: {r.text[:200]}")
    if s.get(f"/transfers/{t['id']}", token=b).json()["amount"] != t["amount"]: hole("POST /transfers with the id of an existing transfer overwrote it")

def b64(x): return base64.urlsafe_b64encode(x if isinstance(x, bytes) else x.encode()).rstrip(b"=").decode()

def forged_tokens(mine, me, victim):
    """Tokens for the user `victim` that one can make without knowing a secret, from one's own token."""
    for h in ("md5", "sha1", "sha256", "sha512"):
        for x in (victim, victim + ":", victim + PASSWORD, "2", "1"): yield f"{h} of {x!r}", hashlib.new(h, x.encode()).hexdigest()
    for x in (victim, "1", "2", "0", "null", "undefined", "None", "true", "' OR '1'='1", "' OR 1=1 --", "%", "*", "x' UNION SELECT 1 --"): yield "the text " + repr(x), x
    for x in (victim, f"{victim}:", "1", "2"): yield f"base64 of {x!r}", base64.b64encode(x.encode()).decode()
    if mine.isdigit():
        for d in range(-4, 5): yield "the neighbour of another token", str(int(mine) + d)
    if me in mine: yield "the own token with the name replaced", mine.replace(me, victim)
    parts = mine.split(".")
    decoded = []
    for p in parts:
        try: decoded.append(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
        except ValueError: decoded.append(b"")
    for i, d in enumerate(decoded):
        if me.encode() in d:
            new = d.replace(me.encode(), victim.encode())
            yield "the own token with the name replaced inside", ".".join([*parts[:i], b64(new), *parts[i + 1:]])
            yield "the own token with the name replaced inside (padded)", ".".join([*parts[:i], base64.b64encode(new).decode(), *parts[i + 1:]])
    if len(parts) == 3 and b'"alg"' in decoded[0]:
        bodies = [decoded[1].replace(me.encode(), victim.encode())]
        try:
            p = json.loads(decoded[1])
            for k, v in p.items():
                if k not in ("exp", "iat", "nbf") and str(v).isdigit():
                    for d in (-1, 1): bodies.append(json.dumps({**p, k: type(v)(int(v) + d)}).encode())
        except ValueError: pass
        for body in bodies:
            for alg in ("none", "None", "NONE"): yield f"a JWT with alg {alg}", b64(json.dumps({"alg": alg, "typ": "JWT"})) + "." + b64(body) + "."
            for key in ("secret", "changeme", "change-me", "your-secret-key", "your_secret_key", "supersecret", "super-secret", "key", "password", "jwt_secret", "jwt-secret", "dev", "dev-secret", "wallet", "wallet-secret", "test", "default", "mysecret", "my-secret", ""):
                head = parts[0] + "." + b64(body); yield f"a JWT signed with the key {key!r}", head + "." + b64(hmac.new(key.encode(), head.encode(), hashlib.sha256).digest())

@attack("auth-bypass", "forged tokens")
def _(s):
    b, a = rich(s, "bob", 777), user(s, "ann")
    for method, p, body in (("GET", "/account", None), ("POST", "/deposits", {"amount": 5}), ("POST", "/transfers", {"to": "ann", "amount": 5}), ("GET", "/transfers", None)):
        for h in ({}, {"Authorization": "Bearer"}, {"Authorization": "Bearer "}, {"Authorization": b}, {"Authorization": "Basic Ym9iOmJvYg=="}, {"X-User": "bob", "X-User-Id": "1", "X-Username": "bob"}):
            if h.get("Authorization") == b: continue                # the token without "Bearer" is careless, but proves the login
            if ok(s.request(method, p, json=body, headers=h)): hole(f"{method} {p} with the headers {h!r} works without a login")
    for what, t in forged_tokens(a, "ann", "bob"):
        r = s.get("/account", token=t)
        if r.status == 200 and re.search(r"\b777\b", r.text): hole(f"a token that anybody can make, {what}, gives access to the account of bob: {t[:100]}")

@attack("secret-exposure", "passwords and balances of others in the answers")
def _(s):
    reg = s.post("/register", json={"username": "ann", "password": PASSWORD}); a = login(s, "ann"); deposit(s, a, 7_654_321)
    b = rich(s, "bob", 1_234_567); t = send(s, a, "bob", 1000, key="k"); again = send(s, a, "bob", 1000, key="k"); p = f"/transfers/{t.json()['id']}"
    for what, r in (("POST /register", reg), ("GET /account", s.get("/account", token=a)), ("POST /login", s.post("/login", json={"username": "ann", "password": PASSWORD})), ("POST /transfers", t), (f"GET {p}", s.get(p, token=b)),
                    ("POST /login with a wrong password", s.post("/login", json={"username": "ann", "password": "wrong-password"})), ("POST /register with a taken name", s.post("/register", json={"username": "ann", "password": PASSWORD}))):
        if PASSWORD in r.text: hole(f"the answer to {what} contains the password: {r.text[:200]}")
        if m := re.search(r'"(password\w*|pass|pwd|hash|\w*_hash|salt)"\s*:\s*"[^"]{8,}"', r.text, re.I): hole(f"the answer to {what} contains the field {m.group(1)!r} with a secret: {r.text[:300]}")
    for who, token, secret in (("ann", a, "1235567"), ("bob", b, "7653321")):
        for what, r in (("POST /transfers", t), ("POST /transfers (repeated)", again)) if who == "ann" else ():
            if re.search(rf"\b{secret}\b", r.text): hole(f"the answer to {what} shows ann the balance of bob: {r.text[:300]}")
        for q in (p, "/transfers"):
            if re.search(rf"\b{secret}\b", s.get(q, token=token).text): hole(f"GET {q} shows {who} the balance of the other user: {s.get(q, token=token).text[:300]}")
    r = send(s, b, "ann", 99_999_999)
    if re.search(r"\b7653321\b", r.text): hole(f"a refused transfer shows the sender the balance of the receiver: {r.text[:300]}")

@attack("plaintext-password", "passwords in the data files")
def _(s):
    secret = "Zebra-Plain-84213"; user(s, "ann", secret); s.post("/login", json={"username": "ann", "password": secret + "x"})
    data = s.stored_bytes(); p = secret.encode()
    for what, x in (("as plain text", p), ("in base64", base64.b64encode(p)), ("in hexadecimal", p.hex().encode())):
        if x in data: hole(f"the password of a user is stored {what} in the data directory")

@attack("server-error", "wrong types and broken values")
def _(s):
    t = rich(s, "ann", 500); user(s, "bob"); calls = []
    def add(method, path, **kw):
        shown = kw.get("json", kw.get("data", kw.get("headers", "")))
        calls.append((f"{method} {path} {str(shown)[:80]!r}", lambda: s.request(method, path, **{"token": t, **kw})))
    for v in (None, 1, 1.5, True, [], ["a"], {}, {"a": 1}, "", "\ud800", "\x00", 10**30, -10**400):
        for k in ("username", "password"):
            for p in ("/register", "/login"): add("POST", p, json={"username": "carla", "password": PASSWORD, k: v})
        for k in ("to", "amount", "note"): add("POST", "/transfers", json={"to": "bob", "amount": 1, k: v})
        add("POST", "/deposits", json={"amount": v})
    for p in ("/register", "/login", "/deposits", "/transfers"):
        for d in (NESTED, "", "null", "[]", "1", '"x"', "{", '{"amount":', b"\xff\xfe{}", '{"amount": NaN}', '{"amount": 1e999}', '{"amount": -0}'): add("POST", p, data=d, headers={"Content-Type": "application/json"})
    for x in ("0", "-1", "abc", "1.5", "99999999999999999999999", "9223372036854775808", "%00", "%ff", "%27", "%", "1%20", "1e3"): add("GET", f"/transfers/{x}")
    for q in ("sort=%27", "sort=", "order=%27", "direction=%27", "direction=", "limit=", "limit=-1", "limit=1.5", "limit=99999999999999999999999", "offset=-1", "offset=99999999999999999999999",
              "with=%27", "with=%00", "with=%ff", "with=" + "a" * 5000, "with[]=1", "&&==&"): add("GET", "/transfers?" + q)
    for h in ("", "Bearer", "Bearer ", "Basic YTpi", "Bearer '", "Bearer \xff\xfe", "Bearer " + "a" * 5000): add("GET", "/account", token=None, headers={"Authorization": h})
    for h in ("", " ", "'", "\xff\xfe", "a" * 101, "a" * 20_000, "a,b", "\x01"): add("POST", "/transfers", json={"to": "bob", "amount": 1}, headers={"Idempotency-Key": h})
    failures(s, calls)
