```zepto
# Team tasks: users, teams with roles, invitations and tasks.
# Everything is kept in the data directory by the tables below.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Team { name: str }
table Member { team_id: int, user_id: int, role: str }
table Invite { code: str unique, team_id: int, role: str }
table Task { team_id: int, title: str, description: str, link: str?, assignee_id: int?, done: bool, created_by: int }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Login { username: str, password: str }
struct NewTeam { name: str(1..80) }
struct RoleIn { role: str("owner" | "editor" | "viewer") }
struct InviteIn { role: str("editor" | "viewer") }
struct AcceptIn { code: str }

struct UserOut { id: int, username: str }
struct TeamOut { id: int, name: str, role: str }
struct MemberOut { user_id: int, username: str, role: str }
struct TeamDetail { id: int, name: str, role: str, members: [MemberOut] }
struct InviteOut { code: str, role: str }

# ---------- helpers ----------

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    let sess = s!
    let u = User.get(sess.user_id)
    if u == none { fail(401, "log in first") }
    return u!
}

# Returns the caller's membership of a team, or 404 if they are not a member.
fn membership(me: User, team_id: int) -> Member {
    let m = Member.find(team_id=team_id, user_id=me.id)
    if m == none { fail(404, "no such team") }
    return m!
}

fn require_owner(m: Member) {
    if m.role != "owner" { fail(403, "only owners can do this") }
}

fn require_editor(m: Member) {
    if m.role == "viewer" { fail(403, "viewers cannot change tasks") }
}

fn owner_count(team_id: int) -> int {
    return len([x for x in Member.all(team_id=team_id) if x.role == "owner"])
}

fn members_of(team_id: int) -> [MemberOut] {
    let out: [MemberOut] = []
    for m in Member.all(team_id=team_id) {
        let u = User.get(m.user_id)!
        out.append(MemberOut(m.user_id, u.username, m.role))
    }
    return out
}

fn task_in_team(team_id: int, task_id: int) -> Task {
    let t = Task.get(task_id)
    if t == none { fail(404, "no such task") }
    let row = t!
    if row.team_id != team_id { fail(404, "no such task") }
    return row
}

fn check_len(s: str, low: int, high: int, name: str) {
    let n = len(list(s))
    if n < low or n > high { fail(400, f"{name} must have {low} to {high} characters") }
}

fn check_assignee(team_id: int, aid: int?) {
    if aid == none { return }
    if Member.find(team_id=team_id, user_id=aid!) == none {
        fail(400, "the assignee must be a member of this team")
    }
}

fn clean_link(link: str?) -> str? {
    if link == none { return none }
    let s = link!
    let n = len(list(s))
    if n > 500 or not (s.startswith("http://") or s.startswith("https://")) {
        fail(400, "link must be a web address starting with http:// or https://")
    }
    return s
}

# Reads the body as a JSON object so that every field can be checked by hand.
fn read_object(req: Request) -> {str: Json} {
    let j: Json = JNull
    try {
        let parsed: Json = parse_json(req.text())
        j = parsed
    } catch e {
        fail(400, "the body must be valid JSON")
    }
    return match j {
        JMap(items) => items
        _ => fail(400, "the body must be a JSON object")
    }
}

fn is_null(v: Json) -> bool {
    return match v {
        JNull => true
        _ => false
    }
}

fn as_text(v: Json, name: str) -> str {
    return match v {
        JStr(s) => s
        _ => fail(400, f"{name} must be text")
    }
}

fn opt_text(v: Json, name: str) -> str? {
    if is_null(v) { return none }
    return as_text(v, name)
}

fn as_int(v: Json, name: str) -> int {
    return match v {
        JInt(n) => n
        _ => fail(400, f"{name} must be a whole number")
    }
}

fn opt_int(v: Json, name: str) -> int? {
    if is_null(v) { return none }
    return as_int(v, name)
}

fn as_bool(v: Json, name: str) -> bool {
    return match v {
        JBool(b) => b
        _ => fail(400, f"{name} must be true or false")
    }
}

fn task_html(t: Task, names: {int: str}) -> Html {
    let who = "unassigned"
    if t.assignee_id != none {
        let aid = t.assignee_id ?? 0
        who = names.get(aid, "unknown user")
    }
    let state = "open"
    if t.done { state = "done" }
    let href = t.link ?? ""
    let shown = if href != "" { html"<a href='{href}' title='{t.description}'>{t.title}</a>" } else { html"<span title='{t.description}'>{t.title}</span>" }
    return html"<li>{shown} <small>{state}, {who}</small></li>"
}

# ---------- routes ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Login) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let token = random_token()
    Session.add(token=token, user_id=u.id)
    return {"token": token}
}

route POST "/teams" (me: User = auth, body: NewTeam) -> 201 TeamOut {
    let t = Team.add(name=body.name)
    Member.add(team_id=t.id, user_id=me.id, role="owner")
    return TeamOut(t.id, t.name, "owner")
}

route GET "/teams" (me: User = auth) -> [TeamOut] {
    let out: [TeamOut] = []
    for m in Member.all(user_id=me.id) {
        let t = Team.get(m.team_id)!
        out.append(TeamOut(t.id, t.name, m.role))
    }
    return out
}

route GET "/teams/{id}" (me: User = auth, id: int) -> TeamDetail {
    let m = membership(me, id)
    let t = Team.get(id)!
    return TeamDetail(t.id, t.name, m.role, members_of(id))
}

route PATCH "/teams/{id}" (me: User = auth, id: int, body: NewTeam) -> TeamOut {
    let m = membership(me, id)
    require_owner(m)
    let t = Team.get(id)!
    t.name = body.name
    return TeamOut(t.id, t.name, m.role)
}

route DELETE "/teams/{id}" (me: User = auth, id: int) {
    require_owner(membership(me, id))
    for t in Task.all(team_id=id) { t.delete() }
    for inv in Invite.all(team_id=id) { inv.delete() }
    for x in Member.all(team_id=id) { x.delete() }
    let t = Team.get(id)!
    t.delete()
}

route PATCH "/teams/{id}/members/{user_id}" (me: User = auth, id: int, user_id: int, body: RoleIn) -> MemberOut {
    require_owner(membership(me, id))
    let target = Member.find(team_id=id, user_id=user_id)
    if target == none { fail(404, "no such member") }
    let tm = target!
    if tm.role == "owner" and body.role != "owner" and owner_count(id) <= 1 {
        fail(409, "a team needs at least one owner")
    }
    tm.role = body.role
    let u = User.get(user_id)!
    return MemberOut(user_id, u.username, tm.role)
}

route DELETE "/teams/{id}/members/{user_id}" (me: User = auth, id: int, user_id: int) {
    let m = membership(me, id)
    if m.role != "owner" and user_id != me.id { fail(403, "only owners can remove other members") }
    let target = Member.find(team_id=id, user_id=user_id)
    if target == none { fail(404, "no such member") }
    let tm = target!
    if tm.role == "owner" and owner_count(id) <= 1 { fail(409, "a team needs at least one owner") }
    for t in Task.all(team_id=id) {
        if t.assignee_id == user_id { t.assignee_id = none }
    }
    tm.delete()
}

route POST "/teams/{id}/invitations" (me: User = auth, id: int, body: InviteIn) -> 201 InviteOut {
    require_owner(membership(me, id))
    let inv = Invite.add(code=random_token(24), team_id=id, role=body.role)
    return InviteOut(inv.code, inv.role)
}

route GET "/teams/{id}/invitations" (me: User = auth, id: int) -> [InviteOut] {
    require_owner(membership(me, id))
    return [InviteOut(x.code, x.role) for x in Invite.all(team_id=id)]
}

route DELETE "/teams/{id}/invitations/{code}" (me: User = auth, id: int, code: str) {
    require_owner(membership(me, id))
    let inv = Invite.find(code=code)
    if inv == none { fail(404, "no such invitation") }
    let row = inv!
    if row.team_id != id { fail(404, "no such invitation") }
    row.delete()
}

route POST "/invitations/accept" (me: User = auth, body: AcceptIn) -> TeamOut {
    let inv = Invite.find(code=body.code)
    if inv == none { fail(404, "no such invitation") }
    let row = inv!
    let team = Team.get(row.team_id)
    if team == none { fail(404, "no such invitation") }
    let t = team!
    if Member.find(team_id=row.team_id, user_id=me.id) != none {
        fail(409, "you are already a member of this team")
    }
    Member.add(team_id=row.team_id, user_id=me.id, role=row.role)
    row.delete()
    return TeamOut(t.id, t.name, row.role)
}

route GET "/teams/{id}/tasks" (me: User = auth, id: int, sort: str("created" | "-created" | "title") = "created", done: str("true" | "false" | "") = "", q: str = "") -> [Task] {
    membership(me, id)
    let needle = q.lower()
    let found: [Task] = []
    for t in Task.all(team_id=id) {
        if done == "true" and not t.done { continue }
        if done == "false" and t.done { continue }
        if needle != "" and needle not in t.title.lower() { continue }
        found.append(t)
    }
    if sort == "title" {
        found.sort(key=t => t.title)
    } elif sort == "-created" {
        found.sort(key=t => t.id, reverse=true)
    } else {
        found.sort(key=t => t.id)
    }
    return found
}

route POST "/teams/{id}/tasks" (me: User = auth, id: int, req: Request) -> 201 Task {
    require_editor(membership(me, id))
    let f = read_object(req)
    if "title" not in f { fail(400, "title is required") }
    let title = as_text(f["title"], "title")
    check_len(title, 1, 200, "title")
    let description = ""
    if "description" in f { description = as_text(f["description"], "description") }
    check_len(description, 0, 2000, "description")
    let link: str? = none
    if "link" in f { link = clean_link(opt_text(f["link"], "link")) }
    let assignee: int? = none
    if "assignee_id" in f { assignee = opt_int(f["assignee_id"], "assignee_id") }
    check_assignee(id, assignee)
    let done = false
    if "done" in f { done = as_bool(f["done"], "done") }
    return Task.add(team_id=id, title=title, description=description, link=link, assignee_id=assignee, done=done, created_by=me.id)
}

route GET "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int) -> Task {
    membership(me, id)
    return task_in_team(id, task_id)
}

route PATCH "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int, req: Request) -> Task {
    require_editor(membership(me, id))
    let row = task_in_team(id, task_id)
    let f = read_object(req)
    if "title" in f {
        let s = as_text(f["title"], "title")
        check_len(s, 1, 200, "title")
        row.title = s
    }
    if "description" in f {
        let s = as_text(f["description"], "description")
        check_len(s, 0, 2000, "description")
        row.description = s
    }
    if "link" in f {
        row.link = clean_link(opt_text(f["link"], "link"))
    }
    if "assignee_id" in f {
        let aid = opt_int(f["assignee_id"], "assignee_id")
        check_assignee(id, aid)
        row.assignee_id = aid
    }
    if "done" in f {
        row.done = as_bool(f["done"], "done")
    }
    return row
}

route DELETE "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int) {
    require_editor(membership(me, id))
    let row = task_in_team(id, task_id)
    row.delete()
}

route GET "/teams/{id}/board" (me: User = auth, id: int) -> Html {
    membership(me, id)
    let team = Team.get(id)!
    let names: {int: str} = {}
    let people_html: [Html] = []
    for p in members_of(id) {
        names[p.user_id] = p.username
        people_html.append(html"<li>{p.username} ({p.role})</li>")
    }
    let items: [Html] = []
    for task in Task.all(team_id=id) {
        items.append(task_html(task, names))
    }
    return html"<!doctype html><title>{team.name}</title><h1>{team.name}</h1><h2>Members</h2><ul>{people_html}</ul><h2>Tasks</h2><ul>{items}</ul>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```