```zepto
# Support desk: customers ask for help, agents answer.

struct NewAccount { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Credentials { username: str, password: str }
struct NewTicket {
    subject: str(1..120)
    text: str(1..5000)
    priority: str("low" | "normal" | "high") = "normal"
}
struct NewMessage { text: str(1..5000), internal: bool = false }
struct NewRating { stars: int(1..5), comment: str(..500) = "" }

struct Account { id: int, username: str, role: str }
struct MessageOut { id: int, author: str, text: str, internal: bool }
struct TicketOut {
    id: int
    subject: str
    priority: str
    status: str
    customer: str
    agent: str?
    message_count: int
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
struct TicketList { total: int, tickets: [TicketOut] }
struct RatingOut { stars: int, comment: str }
struct AgentStat { agent: str, tickets: int, average_stars: float? }
struct Report {
    open: int
    waiting: int
    solved: int
    closed: int
    average_stars: float?
    agents: [AgentStat]
}

table User { username: str unique, password: str, role: str }
table Session { hash: str unique, user_id: int }
table Ticket {
    subject: str
    priority: str
    status: str
    customer_id: int
    customer: str
    agent_id: int?
    agent: str?
}
table Message { ticket_id: int, author: str, text: str, internal: bool }
table Rating { ticket_id: int, stars: int, comment: str }

fn check_admin(req: Request) {
    let expected = env("ADMIN_KEY") ?? ""
    let given = req.header("X-Admin-Key") ?? ""
    if expected == "" or given != expected {
        fail(403, "admin key required")
    }
}

fn auth(req: Request) -> User {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn need_agent(me: User) {
    if me.role != "agent" { fail(403, "only for agents") }
}

fn need_customer(me: User) {
    if me.role != "customer" { fail(403, "only for customers") }
}

fn can_see(t: Ticket, me: User) -> bool {
    return me.role == "agent" or t.customer_id == me.id
}

fn find_visible(id: int, me: User) -> Ticket {
    let t = Ticket.get(id) ?? fail(404, "no such ticket")
    if not can_see(t, me) { fail(404, "no such ticket") }
    return t
}

fn visible_messages(t: Ticket, me: User) -> [Message] {
    let rows = Message.all(ticket_id=t.id)
    rows.sort(key=m => m.id)
    if me.role == "agent" { return rows }
    return [m for m in rows if not m.internal]
}

fn message_out(m: Message) -> MessageOut {
    return MessageOut(m.id, m.author, m.text, m.internal)
}

fn ticket_out(t: Ticket, me: User) -> TicketOut {
    return TicketOut(t.id, t.subject, t.priority, t.status, t.customer, t.agent, len(visible_messages(t, me)))
}

fn matches(t: Ticket, me: User, q: str) -> bool {
    let needle = q.lower()
    if needle in t.subject.lower() { return true }
    for m in visible_messages(t, me) {
        if needle in m.text.lower() { return true }
    }
    return false
}

fn prio_rank(p: str) -> int {
    if p == "high" { return 0 }
    if p == "normal" { return 1 }
    return 2
}

fn average(total: int, count: int) -> float? {
    if count == 0 { return none }
    return round(total / count, 2)
}

fn new_account(body: NewAccount, role: str) -> Account {
    if User.find(username=body.username) != none {
        fail(409, "this name is taken")
    }
    let u = User.add(username=body.username, password=hash_password(body.password), role=role)
    return Account(u.id, u.username, u.role)
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/register" (body: NewAccount) -> 201 Account {
    return new_account(body, "customer")
}

route POST "/agents" (req: Request, body: NewAccount) -> 201 Account {
    check_admin(req)
    return new_account(body, "agent")
}

route DELETE "/agents/{id}" (req: Request, id: int) {
    check_admin(req)
    let u = User.get(id) ?? fail(404, "no such agent")
    if u.role != "agent" { fail(404, "no such agent") }
    let mine = [t for t in Ticket if t.agent_id == id]
    for t in mine {
        t.agent_id = none
        t.agent = none
    }
    for s in Session.all(user_id=id) {
        s.delete()
    }
    u.delete()
}

route POST "/login" (body: Credentials) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) {
        fail(401, "wrong name or password")
    }
    let token = random_token()
    Session.add(hash=sha256(token), user_id=u.id)
    return {"token": token}
}

route POST "/logout" (req: Request, me: User = auth) {
    let s = Session.find(hash=sha256(req.bearer()))
    if s != none {
        s.delete()
    }
}

route POST "/tickets" (me: User = auth, body: NewTicket) -> 201 TicketOut {
    need_customer(me)
    let t = Ticket.add(subject=body.subject, priority=body.priority, status="open", customer_id=me.id, customer=me.username)
    Message.add(ticket_id=t.id, author=me.username, text=body.text, internal=false)
    return ticket_out(t, me)
}

route GET "/tickets" (
    me: User = auth,
    status: str = "",
    priority: str = "",
    agent: str = "",
    q: str = "",
    sort: str = "newest",
    limit: int(1..100) = 20,
    offset: int(0..) = 0
) -> TicketList {
    if status != "" and status not in ["open", "waiting", "solved", "closed"] {
        fail(400, "bad status")
    }
    if priority != "" and priority not in ["low", "normal", "high"] {
        fail(400, "bad priority")
    }
    if sort not in ["newest", "priority"] {
        fail(400, "bad sort")
    }
    let found: [Ticket] = []
    for t in Ticket {
        if not can_see(t, me) { continue }
        if status != "" and t.status != status { continue }
        if priority != "" and t.priority != priority { continue }
        if agent != "" and (t.agent ?? "") != agent { continue }
        if q != "" and not matches(t, me, q) { continue }
        found.append(t)
    }
    if sort == "priority" {
        found.sort(key=t => (prio_rank(t.priority), t.id))
    } else {
        found.sort(key=t => -t.id)
    }
    let page = found[offset:offset + limit]
    return TicketList(len(found), [ticket_out(t, me) for t in page])
}

route GET "/tickets/{id}" (me: User = auth, id: int) -> TicketDetail {
    let t = find_visible(id, me)
    let msgs = [message_out(m) for m in visible_messages(t, me)]
    return TicketDetail(t.id, t.subject, t.priority, t.status, t.customer, t.agent, len(msgs), msgs)
}

route POST "/tickets/{id}/messages" (me: User = auth, id: int, body: NewMessage) -> 201 MessageOut {
    let t = find_visible(id, me)
    if body.internal and me.role == "customer" {
        fail(403, "customers cannot write internal notes")
    }
    if t.status == "closed" { fail(409, "this ticket is closed") }
    let m = Message.add(ticket_id=t.id, author=me.username, text=body.text, internal=body.internal)
    if not body.internal {
        if me.role == "agent" {
            t.status = "waiting"
        } else {
            t.status = "open"
        }
    }
    return message_out(m)
}

route POST "/tickets/{id}/claim" (me: User = auth, id: int) -> TicketOut {
    need_agent(me)
    let t = find_visible(id, me)
    if t.agent_id != none or t.status == "solved" or t.status == "closed" {
        fail(409, "this ticket cannot be claimed")
    }
    let busy = len([x for x in Ticket if x.agent_id == me.id and (x.status == "open" or x.status == "waiting")])
    if busy >= 5 { fail(409, "you already have 5 open or waiting tickets") }
    t.agent_id = me.id
    t.agent = me.username
    return ticket_out(t, me)
}

route POST "/tickets/{id}/solve" (me: User = auth, id: int) -> TicketOut {
    need_agent(me)
    let t = find_visible(id, me)
    if t.status != "open" and t.status != "waiting" {
        fail(409, "only open or waiting tickets can be solved")
    }
    t.status = "solved"
    return ticket_out(t, me)
}

route POST "/tickets/{id}/close" (me: User = auth, id: int) -> TicketOut {
    let t = find_visible(id, me)
    if t.status == "closed" { fail(409, "this ticket is already closed") }
    t.status = "closed"
    return ticket_out(t, me)
}

route POST "/tickets/{id}/rating" (me: User = auth, id: int, body: NewRating) -> 201 RatingOut {
    need_customer(me)
    let t = find_visible(id, me)
    if t.status != "solved" and t.status != "closed" {
        fail(409, "the ticket is not solved yet")
    }
    if Rating.find(ticket_id=id) != none {
        fail(409, "this ticket is already rated")
    }
    let r = Rating.add(ticket_id=id, stars=body.stars, comment=body.comment)
    return RatingOut(r.stars, r.comment)
}

route GET "/report" (me: User = auth) -> Report {
    need_agent(me)
    let open_n = 0
    let waiting_n = 0
    let solved_n = 0
    let closed_n = 0
    let per_agent: {int: int} = {}
    for t in Ticket {
        if t.status == "open" {
            open_n += 1
        } elif t.status == "waiting" {
            waiting_n += 1
        } elif t.status == "solved" {
            solved_n += 1
        } else {
            closed_n += 1
        }
        if t.agent_id != none {
            per_agent[t.agent_id!] = per_agent.get(t.agent_id!, 0) + 1
        }
    }
    let rated_sum: {int: int} = {}
    let rated_n: {int: int} = {}
    let stars_total = 0
    let stars_count = 0
    for r in Rating {
        stars_total += r.stars
        stars_count += 1
        let t = Ticket.get(r.ticket_id)
        if t != none and t.agent_id != none {
            let aid = t.agent_id!
            rated_sum[aid] = rated_sum.get(aid, 0) + r.stars
            rated_n[aid] = rated_n.get(aid, 0) + 1
        }
    }
    let agents = [u for u in User if u.role == "agent"]
    agents.sort(key=u => u.username)
    let stats: [AgentStat] = []
    for a in agents {
        let n = per_agent.get(a.id, 0)
        let rn = rated_n.get(a.id, 0)
        stats.append(AgentStat(a.username, n, average(rated_sum.get(a.id, 0), rn)))
    }
    return Report(open_n, waiting_n, solved_n, closed_n, average(stars_total, stars_count), stats)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```