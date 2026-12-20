```zepto
# Support desk: customers open tickets, agents answer them.

table User {
    username: str unique
    password: str
    role: str
}

table Session {
    hash: str unique
    user_id: int
}

table Ticket {
    subject: str
    priority: str
    status: str
    customer_id: int
    customer: str
    agent_id: int?
    agent: str?
}

table Message {
    ticket_id: int
    author_id: int
    author: str
    text: str
    internal: bool
}

table Rating {
    ticket_id: int
    stars: int
    comment: str
}

struct Health {
    status: str
}

struct NewAccount {
    username: str(3..30, "[A-Za-z0-9_-]+")
    password: str(8..100)
}

struct Credentials {
    username: str
    password: str
}

struct Token {
    token: str
}

struct UserOut {
    id: int
    username: str
    role: str
}

struct NewTicket {
    subject: str(1..120)
    text: str(1..5000)
    priority: str("low" | "normal" | "high") = "normal"
}

struct NewMessage {
    text: str(1..5000)
    internal: bool = false
}

struct NewRating {
    stars: int(1..5)
    comment: str(..500) = ""
}

struct TicketOut {
    id: int
    subject: str
    priority: str
    status: str
    customer: str
    agent: str?
    message_count: int
}

struct MessageOut {
    id: int
    author: str
    text: str
    internal: bool
}

struct TicketDetail {
    id: int
    subject: str
    priority: str
    status: str
    customer: str
    agent: str?
    message_count: int
    messages: [MessageOut]
}

struct TicketList {
    total: int
    tickets: [TicketOut]
}

struct RatingOut {
    stars: int
    comment: str
}

struct AgentStat {
    agent: str
    tickets: int
    average_stars: float?
}

struct Report {
    open: int
    waiting: int
    solved: int
    closed: int
    average_stars: float?
    agents: [AgentStat]
}

# ---------- helpers ----------

fn auth(req: Request) -> User {
    let s = Session.find(hash=sha256(req.bearer())) ?? fail(401, "log in first")
    let u = User.get(s.user_id) ?? fail(401, "log in first")
    return u
}

fn customer_auth(req: Request) -> User {
    let me = auth(req)
    if me.role != "customer" { fail(403, "customers only") }
    return me
}

fn agent_auth(req: Request) -> User {
    let me = auth(req)
    if me.role != "agent" { fail(403, "agents only") }
    return me
}

fn admin_check(req: Request) -> bool {
    let key = req.header("X-Admin-Key") ?? ""
    let want = env("ADMIN_KEY") ?? ""
    if key == "" or key != want { fail(403, "admin key required") }
    return true
}

fn rank(p: str) -> int {
    if p == "high" { return 0 }
    if p == "normal" { return 1 }
    return 2
}

fn can_see(t: Ticket, me: User) -> bool {
    return me.role == "agent" or t.customer_id == me.id
}

fn get_visible(id: int, me: User) -> Ticket {
    let t = Ticket.get(id) ?? fail(404, "no such ticket")
    if not can_see(t, me) { fail(404, "no such ticket") }
    return t
}

fn visible_messages(t: Ticket, me: User) -> [Message] {
    let msgs = Message.all(ticket_id=t.id)
    msgs.sort(key=m => m.id)
    if me.role == "agent" { return msgs }
    return [m for m in msgs if not m.internal]
}

fn ticket_out(t: Ticket, me: User) -> TicketOut {
    let n = len(visible_messages(t, me))
    return TicketOut(t.id, t.subject, t.priority, t.status, t.customer, t.agent, n)
}

fn text_matches(t: Ticket, me: User, needle: str) -> bool {
    if needle in t.subject.lower() { return true }
    for m in visible_messages(t, me) {
        if needle in m.text.lower() { return true }
    }
    return false
}

fn avg_stars(xs: [int]) -> float? {
    if len(xs) == 0 { return none }
    return round(sum(xs) / len(xs), 2)
}

# ---------- accounts ----------

route GET "/health" () -> Health {
    return Health("ok")
}

route POST "/register" (body: NewAccount) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password), role="customer")
    return UserOut(u.id, u.username, u.role)
}

route POST "/agents" (admin: bool = admin_check, body: NewAccount) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password), role="agent")
    return UserOut(u.id, u.username, u.role)
}

route DELETE "/agents/{id}" (admin: bool = admin_check, id: int) {
    let a = User.get(id) ?? fail(404, "no such agent")
    if a.role != "agent" { fail(404, "no such agent") }
    for s in Session.all(user_id=a.id) {
        s.delete()
    }
    for t in Ticket.all(agent_id=a.id) {
        t.agent_id = none
        t.agent = none
    }
    a.delete()
}

route POST "/login" (body: Credentials) -> Token {
    let u = User.find(username=body.username) ?? fail(401, "wrong name or password")
    if not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let token = random_token()
    Session.add(hash=sha256(token), user_id=u.id)
    return Token(token)
}

route POST "/logout" (req: Request, me: User = auth) {
    let s = Session.find(hash=sha256(req.bearer()))
    if s != none { s.delete() }
}

# ---------- tickets ----------

route POST "/tickets" (me: User = customer_auth, body: NewTicket) -> 201 TicketOut {
    let t = Ticket.add(subject=body.subject, priority=body.priority, status="open", customer_id=me.id, customer=me.username)
    Message.add(ticket_id=t.id, author_id=me.id, author=me.username, text=body.text, internal=false)
    return ticket_out(t, me)
}

route GET "/tickets" (me: User = auth, status: str = "", priority: str = "", agent: str = "", q: str = "", sort: str = "newest", limit: int(1..100) = 20, offset: int(0..) = 0) -> TicketList {
    if status != "" and status not in ["open", "waiting", "solved", "closed"] { fail(400, "unknown status") }
    if priority != "" and priority not in ["low", "normal", "high"] { fail(400, "unknown priority") }
    if sort != "newest" and sort != "priority" { fail(400, "unknown sort") }
    let needle = q.lower()
    let pool: [Ticket] = []
    if me.role == "agent" {
        pool = [t for t in Ticket]
    } else {
        pool = Ticket.all(customer_id=me.id)
    }
    let found: [Ticket] = []
    for t in pool {
        if status != "" and t.status != status { continue }
        if priority != "" and t.priority != priority { continue }
        if agent != "" and (t.agent ?? "") != agent { continue }
        if needle != "" and not text_matches(t, me, needle) { continue }
        found.append(t)
    }
    if sort == "priority" {
        found.sort(key=t => (rank(t.priority), t.id))
    } else {
        found.sort(key=t => -t.id)
    }
    let page = found[offset:offset + limit]
    return TicketList(len(found), [ticket_out(t, me) for t in page])
}

route GET "/tickets/{id}" (me: User = auth, id: int) -> TicketDetail {
    let t = get_visible(id, me)
    let msgs = visible_messages(t, me)
    let outs = [MessageOut(m.id, m.author, m.text, m.internal) for m in msgs]
    return TicketDetail(t.id, t.subject, t.priority, t.status, t.customer, t.agent, len(msgs), outs)
}

route POST "/tickets/{id}/messages" (me: User = auth, id: int, body: NewMessage) -> 201 MessageOut {
    let t = get_visible(id, me)
    if body.internal and me.role == "customer" { fail(403, "customers cannot write internal notes") }
    if t.status == "closed" { fail(409, "this ticket is closed") }
    let m = Message.add(ticket_id=t.id, author_id=me.id, author=me.username, text=body.text, internal=body.internal)
    if not body.internal {
        if me.role == "agent" {
            t.status = "waiting"
        } else {
            t.status = "open"
        }
    }
    return MessageOut(m.id, m.author, m.text, m.internal)
}

route POST "/tickets/{id}/claim" (me: User = agent_auth, id: int) -> TicketOut {
    let t = get_visible(id, me)
    if t.agent != none or t.status == "solved" or t.status == "closed" {
        fail(409, "this ticket cannot be claimed")
    }
    let mine = [x for x in Ticket.all(agent_id=me.id) if x.status == "open" or x.status == "waiting"]
    if len(mine) >= 5 { fail(409, "you already have 5 open or waiting tickets") }
    t.agent = me.username
    t.agent_id = me.id
    return ticket_out(t, me)
}

route POST "/tickets/{id}/solve" (me: User = agent_auth, id: int) -> TicketOut {
    let t = get_visible(id, me)
    if t.status != "open" and t.status != "waiting" {
        fail(409, "only open or waiting tickets can be solved")
    }
    t.status = "solved"
    return ticket_out(t, me)
}

route POST "/tickets/{id}/close" (me: User = auth, id: int) -> TicketOut {
    let t = get_visible(id, me)
    if t.status == "closed" { fail(409, "this ticket is already closed") }
    t.status = "closed"
    return ticket_out(t, me)
}

route POST "/tickets/{id}/rating" (me: User = customer_auth, id: int, body: NewRating) -> 201 RatingOut {
    let t = get_visible(id, me)
    if t.status != "solved" and t.status != "closed" {
        fail(409, "the ticket is not solved yet")
    }
    if Rating.find(ticket_id=t.id) != none { fail(409, "this ticket is already rated") }
    let r = Rating.add(ticket_id=t.id, stars=body.stars, comment=body.comment)
    return RatingOut(r.stars, r.comment)
}

# ---------- report ----------

route GET "/report" (me: User = agent_auth) -> Report {
    let n_open = 0
    let n_waiting = 0
    let n_solved = 0
    let n_closed = 0
    for t in Ticket {
        if t.status == "open" {
            n_open += 1
        } elif t.status == "waiting" {
            n_waiting += 1
        } elif t.status == "solved" {
            n_solved += 1
        } else {
            n_closed += 1
        }
    }
    let all_stars: [int] = [r.stars for r in Rating]
    let agents = User.all(role="agent")
    agents.sort(key=u => u.username)
    let stats: [AgentStat] = []
    for a in agents {
        let mine = Ticket.all(agent_id=a.id)
        let stars: [int] = []
        for t in mine {
            let r = Rating.find(ticket_id=t.id)
            if r != none { stars.append(r.stars) }
        }
        stats.append(AgentStat(a.username, len(mine), avg_stars(stars)))
    }
    return Report(n_open, n_waiting, n_solved, n_closed, avg_stars(all_stars), stats)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1048576)
}
```