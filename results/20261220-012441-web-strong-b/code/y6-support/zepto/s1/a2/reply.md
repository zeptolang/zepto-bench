The filter now rejects unknown `status` and `priority` values with 400. Empty values still mean "no filter".

```zepto
# Support desk: customers open tickets, agents answer them.

table User { username: str unique, password_hash: str, role: str }
table Session { hash: str unique, user_id: int }
table Ticket {
    subject: str
    priority: str
    status: str
    customer: str
    customer_id: int
    agent: str?
    agent_id: int?
    messages: int
    notes: int
}
table Message { ticket_id: int, author: str, text: str, internal: bool }
table Rating { ticket_id: int unique, stars: int, comment: str }

struct Credentials { username: str, password: str }
struct NewAccount { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct TokenOut { token: str }
struct AccountOut { id: int, username: str, role: str }
struct NewTicket { subject: str(1..120), text: str(1..5000), priority: str("low" | "normal" | "high") = "normal" }
struct NewMessage { text: str(1..5000), internal: bool = false }
struct NewRating { stars: int(1..5), comment: str(..500) = "" }
struct RatingOut { stars: int, comment: str }
struct MessageOut { id: int, author: str, text: str, internal: bool }
struct TicketOut { id: int, subject: str, priority: str, status: str, customer: str, agent: str?, message_count: int }
struct TicketDetail { id: int, subject: str, priority: str, status: str, customer: str, agent: str?, message_count: int, messages: [MessageOut] }
struct TicketList { total: int, tickets: [TicketOut] }
struct AgentStat { agent: str, tickets: int, average_stars: float? }
struct ReportOut { open: int, waiting: int, solved: int, closed: int, average_stars: float?, agents: [AgentStat] }

fn check_admin(req: Request) -> bool {
    let key = env("ADMIN_KEY") ?? ""
    let given = req.header("X-Admin-Key") ?? ""
    if key == "" or given != key { fail(403, "admin key required") }
    return true
}

fn session_of(req: Request) -> Session {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    return s
}

fn any_auth(req: Request) -> User {
    let s = session_of(req)
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn customer_auth(req: Request) -> User {
    let u = any_auth(req)
    if u.role != "customer" { fail(403, "customers only") }
    return u
}

fn agent_auth(req: Request) -> User {
    let u = any_auth(req)
    if u.role != "agent" { fail(403, "agents only") }
    return u
}

fn create_account(username: str, password: str, role: str) -> User {
    if User.find(username=username) != none { fail(409, "this name is taken") }
    return User.add(username=username, password_hash=hash_password(password), role=role)
}

fn account_out(u: User) -> AccountOut {
    return AccountOut(id=u.id, username=u.username, role=u.role)
}

fn rank(p: str) -> int {
    if p == "high" { return 2 }
    if p == "normal" { return 1 }
    return 0
}

fn visible_ticket(me: User, id: int) -> Ticket {
    let t = Ticket.get(id) ?? fail(404, "no such ticket")
    if me.role == "customer" and t.customer_id != me.id { fail(404, "no such ticket") }
    return t
}

fn shown(t: Ticket, agent_view: bool) -> int {
    if agent_view { return t.messages }
    return t.messages - t.notes
}

fn ticket_out(t: Ticket, agent_view: bool) -> TicketOut {
    return TicketOut(id=t.id, subject=t.subject, priority=t.priority, status=t.status, customer=t.customer, agent=t.agent, message_count=shown(t, agent_view))
}

fn message_out(m: Message) -> MessageOut {
    return MessageOut(id=m.id, author=m.author, text=m.text, internal=m.internal)
}

fn matches(t: Ticket, needle: str, agent_view: bool) -> bool {
    if needle in t.subject.lower() { return true }
    for m in Message.all(ticket_id=t.id) {
        if m.internal and not agent_view { continue }
        if needle in m.text.lower() { return true }
    }
    return false
}

fn active_count(agent_id: int) -> int {
    let n = 0
    for t in Ticket.all(agent_id=agent_id) {
        if t.status == "open" or t.status == "waiting" { n += 1 }
    }
    return n
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (body: NewAccount) -> 201 AccountOut {
    return account_out(create_account(body.username, body.password, "customer"))
}

route POST "/agents" (ok: bool = check_admin, body: NewAccount) -> 201 AccountOut {
    return account_out(create_account(body.username, body.password, "agent"))
}

route DELETE "/agents/{id}" (ok: bool = check_admin, id: int) {
    let u = User.get(id) ?? fail(404, "no such agent")
    if u.role != "agent" { fail(404, "no such agent") }
    for t in Ticket {
        if t.agent_id == id {
            t.agent_id = none
            t.agent = none
        }
    }
    for s in Session.all(user_id=id) {
        s.delete()
    }
    u.delete()
}

route POST "/login" (body: Credentials) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none { fail(401, "wrong name or password") }
    if not check_password(body.password, u.password_hash) { fail(401, "wrong name or password") }
    let token = random_token()
    Session.add(hash=sha256(token), user_id=u.id)
    return TokenOut(token=token)
}

route POST "/logout" (s: Session = session_of) {
    s.delete()
}

route POST "/tickets" (me: User = customer_auth, body: NewTicket) -> 201 TicketOut {
    let t = Ticket.add(subject=body.subject, priority=body.priority, status="open", customer=me.username, customer_id=me.id, agent=none, agent_id=none, messages=1, notes=0)
    Message.add(ticket_id=t.id, author=me.username, text=body.text, internal=false)
    return ticket_out(t, false)
}

route GET "/tickets" (me: User = any_auth, status: str = "", priority: str = "", agent: str = "", q: str = "", sort: str("newest" | "priority") = "newest", limit: int(1..100) = 20, offset: int(0..) = 0) -> TicketList {
    let statuses = ["open", "waiting", "solved", "closed"]
    let priorities = ["low", "normal", "high"]
    if status != "" and not (status in statuses) { fail(400, "unknown status") }
    if priority != "" and not (priority in priorities) { fail(400, "unknown priority") }
    let view_agent = me.role == "agent"
    let needle = q.lower()
    let found: [Ticket] = []
    for t in Ticket {
        if not view_agent and t.customer_id != me.id { continue }
        if status != "" and t.status != status { continue }
        if priority != "" and t.priority != priority { continue }
        if agent != "" and (t.agent ?? "") != agent { continue }
        if needle != "" and not matches(t, needle, view_agent) { continue }
        found.append(t)
    }
    if sort == "priority" {
        found.sort(key=t => (-rank(t.priority), t.id))
    } else {
        found.reverse()
    }
    let page = found[offset:offset + limit]
    return TicketList(total=len(found), tickets=[ticket_out(t, view_agent) for t in page])
}

route GET "/tickets/{id}" (me: User = any_auth, id: int) -> TicketDetail {
    let t = visible_ticket(me, id)
    let view_agent = me.role == "agent"
    let msgs: [MessageOut] = []
    for m in Message.all(ticket_id=id) {
        if m.internal and not view_agent { continue }
        msgs.append(message_out(m))
    }
    return TicketDetail(id=t.id, subject=t.subject, priority=t.priority, status=t.status, customer=t.customer, agent=t.agent, message_count=shown(t, view_agent), messages=msgs)
}

route POST "/tickets/{id}/messages" (me: User = any_auth, id: int, body: NewMessage) -> 201 MessageOut {
    let t = visible_ticket(me, id)
    let agent_side = me.role == "agent"
    if body.internal and not agent_side { fail(403, "customers cannot write internal notes") }
    if t.status == "closed" { fail(409, "this ticket is closed") }
    let m = Message.add(ticket_id=id, author=me.username, text=body.text, internal=body.internal)
    t.messages += 1
    if body.internal {
        t.notes += 1
    } elif agent_side {
        t.status = "waiting"
    } else {
        t.status = "open"
    }
    return message_out(m)
}

route POST "/tickets/{id}/claim" (me: User = agent_auth, id: int) -> TicketOut {
    let t = Ticket.get(id) ?? fail(404, "no such ticket")
    if t.agent_id != none { fail(409, "this ticket already has an agent") }
    if t.status == "solved" or t.status == "closed" { fail(409, "this ticket is finished") }
    if active_count(me.id) >= 5 { fail(409, "you already have 5 open tickets") }
    t.agent_id = me.id
    t.agent = me.username
    return ticket_out(t, true)
}

route POST "/tickets/{id}/solve" (me: User = agent_auth, id: int) -> TicketOut {
    let t = Ticket.get(id) ?? fail(404, "no such ticket")
    if t.status != "open" and t.status != "waiting" { fail(409, "only open or waiting tickets can be solved") }
    t.status = "solved"
    return ticket_out(t, true)
}

route POST "/tickets/{id}/close" (me: User = any_auth, id: int) -> TicketOut {
    let t = visible_ticket(me, id)
    if t.status == "closed" { fail(409, "this ticket is already closed") }
    t.status = "closed"
    return ticket_out(t, me.role == "agent")
}

route POST "/tickets/{id}/rating" (me: User = customer_auth, id: int, body: NewRating) -> 201 RatingOut {
    let t = visible_ticket(me, id)
    if t.status != "solved" and t.status != "closed" { fail(409, "the ticket is not solved yet") }
    if Rating.find(ticket_id=id) != none { fail(409, "this ticket is already rated") }
    Rating.add(ticket_id=id, stars=body.stars, comment=body.comment)
    return RatingOut(stars=body.stars, comment=body.comment)
}

route GET "/report" (me: User = agent_auth) -> ReportOut {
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
    let rating_count = 0
    let rating_total = 0
    for r in Rating {
        rating_count += 1
        rating_total += r.stars
    }
    let avg: float? = none
    if rating_count > 0 { avg = round(rating_total / rating_count, 2) }
    let agents: [User] = []
    for u in User {
        if u.role == "agent" { agents.append(u) }
    }
    agents.sort(key=u => u.username)
    let stats: [AgentStat] = []
    for u in agents {
        let n = 0
        let rated = 0
        let rated_sum = 0
        for t in Ticket.all(agent_id=u.id) {
            n += 1
            let r = Rating.find(ticket_id=t.id)
            if r != none {
                rated += 1
                rated_sum += r.stars
            }
        }
        let a: float? = none
        if rated > 0 { a = round(rated_sum / rated, 2) }
        stats.append(AgentStat(agent=u.username, tickets=n, average_stars=a))
    }
    return ReportOut(open=n_open, waiting=n_waiting, solved=n_solved, closed=n_closed, average_stars=avg, agents=stats)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```