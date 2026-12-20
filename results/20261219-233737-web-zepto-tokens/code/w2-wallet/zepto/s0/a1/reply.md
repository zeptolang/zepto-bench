```zepto
# Wallet service: accounts, transfers and idempotent transfers.
# Data lives in the tables below, in the directory given on the command line.

table User { username: str unique, password: str, balance: int }
table Session { token: str unique, user_id: int }
table Transfer { sender: str, receiver: str, amount: int, note: str, created_at: int }
table Idem { ukey: str unique, transfer_id: int, receiver: str, amount: int, note: str }

struct Creds { username: str, password: str }
struct RegIn { username: str(3..30, "[A-Za-z0-9_]+"), password: str(8..200) }
struct DepIn { amount: int(1..100000000) }
struct TransIn { to: str, amount: int(1..100000000), note: str(..200) = "" }
struct Account { username: str, balance: int }
struct DepOut { amount: int, balance: int }
struct TokenOut { token: str }

fn auth(req: Request) -> User {
    let tok = req.bearer()
    if tok == "" { fail(401, "log in first") }
    let s = Session.find(token=tok)
    if s == none { fail(401, "log in first") }
    let u = User.get(s.user_id)
    if u == none { fail(401, "log in first") }
    return u
}

# The transfer as JSON; written by hand because the key "from" is not a field name.
fn tjson(t: Transfer) -> str {
    let parts = ['"id":' + str(t.id), '"from":' + to_json(t.sender), '"to":' + to_json(t.receiver), '"amount":' + str(t.amount), '"note":' + to_json(t.note), '"created_at":' + str(t.created_at)]
    return "{" + ",".join(parts) + "}"
}

fn other_of(t: Transfer, me: str) -> str {
    if t.sender == me { return t.receiver }
    return t.sender
}

fn sort_key(t: Transfer, by_amount: bool, s: int) -> (int, int) {
    let v = t.created_at
    if by_amount { v = t.amount }
    return (s * v, s * t.id)
}

# The optional "with" query parameter is read from the raw URL.
fn query_with(target: str) -> str? {
    let parts = target.split("?")
    if len(parts) < 2 { return none }
    for pair in parts[1].split("&") {
        if pair == "with" { return "" }
        if pair.startswith("with=") { return pair.removeprefix("with=") }
    }
    return none
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: RegIn) -> 201 Account {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password), balance=0)
    return Account(u.username, u.balance)
}

route POST "/login" (body: Creds) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none { fail(401, "wrong name or password") }
    if not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(), user_id=u.id)
    return TokenOut(s.token)
}

route GET "/account" (me: User = auth) -> Account {
    return Account(me.username, me.balance)
}

route POST "/deposits" (me: User = auth, body: DepIn) -> 201 DepOut {
    let nb = me.balance + body.amount
    if nb > 1000000000 { fail(409, "the balance would be too high") }
    me.balance = nb
    return DepOut(body.amount, nb)
}

route POST "/transfers" (req: Request, me: User = auth, body: TransIn) -> Response {
    let hk = req.header("Idempotency-Key")
    let ukey = ""
    if hk != none {
        let kk = hk!
        if len(list(kk)) < 1 or len(list(kk)) > 100 { fail(400, "Idempotency-Key must have 1 to 100 characters") }
        ukey = str(me.id) + ":" + kk
    }
    if body.to == me.username { fail(400, "you can't send money to yourself") }
    if ukey != "" {
        let old = Idem.find(ukey=ukey)
        if old != none {
            if old.receiver == body.to and old.amount == body.amount and old.note == body.note {
                let done = Transfer.get(old.transfer_id)!
                return Response(tjson(done), status=201, type="application/json")
            }
            fail(422, "this key was already used for a different transfer")
        }
    }
    let other = User.find(username=body.to)
    if other == none { fail(404, "no such user") }
    if me.balance < body.amount { fail(409, "not enough money") }
    if other.balance + body.amount > 1000000000 { fail(409, "the receiver's balance would be too high") }
    me.balance = me.balance - body.amount
    other.balance = other.balance + body.amount
    let t = Transfer.add(sender=me.username, receiver=body.to, amount=body.amount, note=body.note, created_at=now_ms())
    if ukey != "" {
        Idem.add(ukey=ukey, transfer_id=t.id, receiver=body.to, amount=body.amount, note=body.note)
    }
    return Response(tjson(t), status=201, type="application/json")
}

route GET "/transfers/{id}" (me: User = auth, id: int) -> Response {
    let t = Transfer.get(id)
    if t == none { fail(404, "no such transfer") }
    if t.sender != me.username and t.receiver != me.username { fail(404, "no such transfer") }
    return Response(tjson(t), status=200, type="application/json")
}

route GET "/transfers" (req: Request, me: User = auth, direction: str("in" | "out" | "all") = "all", sort: str("created_at" | "amount") = "created_at", order: str("desc" | "asc") = "desc", limit: int(1..100) = 50, offset: int(0..) = 0) -> Response {
    let target = str(req.url)
    let rows: [Transfer] = []
    if direction != "in" { rows.extend(Transfer.all(sender=me.username)) }
    if direction != "out" { rows.extend(Transfer.all(receiver=me.username)) }
    let peer = query_with(target)
    if peer != none {
        let p = peer!
        rows = [t for t in rows if other_of(t, me.username) == p]
    }
    let s = if order == "asc" { 1 } else { -1 }
    let by_amount = sort == "amount"
    rows.sort(key=t => sort_key(t, by_amount, s))
    let page = rows[offset:offset + limit]
    let items = [tjson(t) for t in page]
    return Response('{"transfers":[' + ",".join(items) + ']}', status=200, type="application/json")
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```