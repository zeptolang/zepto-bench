```zepto
# Wallet service: accounts, transfers and deposits, stored in tables under DATADIR.

table User { username: str unique, password_hash: str, balance: int = 0 }
table Session { token: str unique, user_id: int }
table Transfer { from_id: int, to_id: int, amount: int, note: str, created_at: int, ikey: str = "" }

struct Credentials { username: str(3..30, "[A-Za-z0-9_]+"), password: str(8..200) }
struct LoginIn { username: str, password: str }
struct AmountIn { amount: int(1..100000000) }
struct TransferIn { to: str, amount: int(1..100000000), note: str(..200) = "" }
struct AccountOut { username: str, balance: int }
struct TokenOut { token: str }
struct DepositOut { amount: int, balance: int }

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer()) ?? fail(401, "log in first")
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn json_response(body: str, status: int) -> Response {
    return Response(body, status=status, type="application/json")
}

# Builds the JSON object by hand, because the key "from" is written as is.
fn transfer_json(t: Transfer) -> str {
    let sender = User.get(t.from_id) ?? fail(500, "broken transfer")
    let receiver = User.get(t.to_id) ?? fail(500, "broken transfer")
    return '{"id": ' + str(t.id) + ', "from": ' + to_json(sender.username) + ', "to": ' + to_json(receiver.username) + ', "amount": ' + str(t.amount) + ', "note": ' + to_json(t.note) + ', "created_at": ' + str(t.created_at) + '}'
}

fn transfer_response(t: Transfer, status: int) -> Response {
    return json_response(transfer_json(t), status)
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Credentials) -> 201 AccountOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password_hash=hash_password(body.password), balance=0)
    return AccountOut(u.username, u.balance)
}

route POST "/login" (body: LoginIn) -> TokenOut {
    let u = User.find(username=body.username) ?? fail(401, "wrong name or password")
    if not check_password(body.password, u.password_hash) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(length=48), user_id=u.id)
    return TokenOut(s.token)
}

route GET "/account" (me: User = auth) -> AccountOut {
    return AccountOut(me.username, me.balance)
}

route POST "/deposits" (me: User = auth, body: AmountIn) -> 201 DepositOut {
    if me.balance + body.amount > 1000000000 { fail(409, "the balance would be too high") }
    me.balance += body.amount
    return DepositOut(body.amount, me.balance)
}

route POST "/transfers" (me: User = auth, req: Request, body: TransferIn) -> Response {
    let key = req.header("Idempotency-Key")
    if key != none {
        let k = key!
        if len(k) < 1 or len(k) > 100 { fail(400, "Idempotency-Key must have 1 to 100 characters") }
    }
    if body.to == me.username { fail(400, "you can't send money to yourself") }
    let receiver = User.find(username=body.to)
    if key != none {
        let old = Transfer.find(from_id=me.id, ikey=key!)
        if old != none {
            let o = old!
            if receiver != none and o.to_id == receiver!.id and o.amount == body.amount and o.note == body.note {
                return transfer_response(o, 201)
            }
            fail(422, "this key was used for another transfer")
        }
    }
    let r = receiver ?? fail(404, "no such user")
    if me.balance < body.amount { fail(409, "not enough money") }
    if r.balance + body.amount > 1000000000 { fail(409, "the receiver's balance would be too high") }
    me.balance -= body.amount
    r.balance += body.amount
    let t = Transfer.add(from_id=me.id, to_id=r.id, amount=body.amount, note=body.note, created_at=now_ms(), ikey=key ?? "")
    return transfer_response(t, 201)
}

route GET "/transfers/{id}" (me: User = auth, id: int) -> Response {
    let t = Transfer.get(id) ?? fail(404, "no such transfer")
    if t.from_id != me.id and t.to_id != me.id { fail(404, "no such transfer") }
    return json_response(transfer_json(t), 200)
}

route GET "/transfers" (me: User = auth, direction: str("in" | "out" | "all") = "all", with: str? = none, sort: str("created_at" | "amount") = "created_at", order: str("desc" | "asc") = "desc", limit: int(1..100) = 50, offset: int(0..) = 0) -> Response {
    let filter = with != none
    let other_id = -1
    if filter {
        let o = User.find(username=with!)
        if o == none { return json_response('{"transfers": []}', 200) }
        other_id = o!.id
    }
    let cands: [Transfer] = []
    if direction != "in" { cands.extend(Transfer.all(from_id=me.id)) }
    if direction != "out" { cands.extend(Transfer.all(to_id=me.id)) }
    let found: [Transfer] = []
    for c in cands {
        if filter and c.from_id != other_id and c.to_id != other_id { continue }
        found.append(c)
    }
    found.sort(key=x => if sort == "amount" { (x.amount, x.id) } else { (x.created_at, x.id) }, reverse=(order == "desc"))
    let items: [str] = []
    for c in found[offset:offset + limit] {
        items.append(transfer_json(c))
    }
    return json_response('{"transfers": [' + ", ".join(items) + ']}', 200)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```