```zepto
table User { username: str unique, password: str, balance: int = 0 }
table Session { token: str unique, username: str }
table Transfer { sender: str, receiver: str, amount: int, note: str, created_at: int, idem_key: str = "" }

struct Creds { username: str(3..30, "[A-Za-z0-9_]+"), password: str(8..200) }
struct LoginIn { username: str, password: str }
struct Deposit { amount: int(1..100000000) }
struct TransferIn { to: str, amount: int(1..100000000), note: str(..200) = "" }

struct UserOut { username: str, balance: int }
struct DepositOut { amount: int, balance: int }
struct TokenOut { token: str }
struct TransferOut { id: int, from: str, to: str, amount: int, note: str, created_at: int }
struct TransferList { transfers: [TransferOut] }

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.find(username=s.username) ?? fail(401, "log in first")
}

fn view(t: Transfer) -> TransferOut {
    return TransferOut(t.id, t.sender, t.receiver, t.amount, t.note, t.created_at)
}

fn other_party(t: Transfer, me: str) -> str {
    if t.sender == me { return t.receiver }
    return t.sender
}

fn sort_key(t: Transfer, by: str) -> (int, int) {
    if by == "amount" { return (t.amount, t.id) }
    return (t.created_at, t.id)
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Creds) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    User.add(username=body.username, password=hash_password(body.password))
    return UserOut(body.username, 0)
}

route POST "/login" (body: LoginIn) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let token = random_token(length=48)
    Session.add(token=token, username=body.username)
    return TokenOut(token)
}

route GET "/account" (me: User = auth) -> UserOut {
    return UserOut(me.username, me.balance)
}

route POST "/deposits" (me: User = auth, body: Deposit) -> 201 DepositOut {
    if me.balance + body.amount > 1000000000 { fail(409, "the balance would be too high") }
    me.balance = me.balance + body.amount
    return DepositOut(body.amount, me.balance)
}

route POST "/transfers" (me: User = auth, req: Request, body: TransferIn) -> 201 TransferOut {
    let key = ""
    let hdr = req.header("Idempotency-Key")
    if hdr != none {
        key = hdr!
        if len(key) < 1 or len(key) > 100 { fail(400, "Idempotency-Key must have 1 to 100 characters") }
    }
    if key != "" {
        let prev = Transfer.find(sender=me.username, idem_key=key)
        if prev != none {
            let p = prev!
            if p.receiver == body.to and p.amount == body.amount and p.note == body.note { return view(p) }
            fail(422, "this key was used for a different transfer")
        }
    }
    if body.to == me.username { fail(400, "you can't send money to yourself") }
    let receiver = User.find(username=body.to) ?? fail(404, "no such user")
    if me.balance < body.amount { fail(409, "not enough money") }
    if receiver.balance + body.amount > 1000000000 { fail(409, "the receiver's balance would be too high") }
    me.balance = me.balance - body.amount
    receiver.balance = receiver.balance + body.amount
    let t = Transfer.add(sender=me.username, receiver=receiver.username, amount=body.amount, note=body.note, created_at=now_ms(), idem_key=key)
    return view(t)
}

route GET "/transfers/{id}" (me: User = auth, id: int) -> TransferOut {
    let t = Transfer.get(id) ?? fail(404, "no such transfer")
    if t.sender != me.username and t.receiver != me.username { fail(404, "no such transfer") }
    return view(t)
}

route GET "/transfers" (me: User = auth, direction: str("in" | "out" | "all") = "all", with: str? = none, sort: str("created_at" | "amount") = "created_at", order: str("desc" | "asc") = "desc", limit: int(1..100) = 50, offset: int(0..) = 0) -> TransferList {
    let rows: [Transfer] = []
    if direction != "out" { rows.extend(Transfer.all(receiver=me.username)) }
    if direction != "in" { rows.extend(Transfer.all(sender=me.username)) }
    if with != none {
        let other = with!
        rows = [t for t in rows if other_party(t, me.username) == other]
    }
    let desc = order == "desc"
    rows.sort(key=t => sort_key(t, sort), reverse=desc)
    let page = rows[offset:offset + limit]
    return TransferList([view(t) for t in page])
}

fn main() { serve(port=int(args()[0]), data=args()[1]) }
```