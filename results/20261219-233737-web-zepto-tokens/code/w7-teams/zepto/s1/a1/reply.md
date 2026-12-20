```zepto
# Team tasks: users, teams with roles, invitations and tasks.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Team { name: str }
table Member { team_id: int, user_id: int, role: str }
table Invite { team_id: int, code: str unique, role: str }
table Task { team_id: int, title: str, description: str, link: str?, assignee_id: int?, done: bool, created_by: int }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Credentials { username: str, password: str }
struct NameIn { name: str(1..80) }
struct RoleIn { role: str }
struct InviteIn { role: str }
struct CodeIn { code: str }
struct TaskIn { title: str(1..200), description: str(..2000) = "", link: str? = none, assignee_id: int? = none, done: bool = false }

struct UserOut { id: int, username: str }
struct TeamOut { id: int, name: str, role: str }
struct MemberOut { user_id: int, username: str, role: str }
struct TeamDetail { id: int, name: str, role: str, members: [MemberOut] }
struct InviteOut { code: str, role: str }
struct TaskOut { id: int, team_id: int, title: str, description: str, link: str?, assignee_id: int?, done: bool, created_by: int }

# ---------- helpers ----------

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

fn role_rank(role: str) -> int {
    if role == "owner" { return 3 }
    if role == "editor" { return 2 }
    return 1
}

# Fails with 403 when the member's role is below the needed role.
fn need(m: Member, role: str) {
    if role_rank(m.role) < role_rank(role) { fail(403, "your role does not allow this") }
}

# Returns the caller's membership, or fails with 404 for non-members.
fn member_of(me: User, team_id: int) -> Member {
    let m = Member.find(team_id=team_id, user_id=me.id)
    if m == none { fail(404, "no such team") }
    return m
}

fn team_or_404(team_id: int) -> Team {
    let t = Team.get(team_id)
    if t == none { fail(404, "no such team") }
    return t
}

fn owner_count(team_id: int) -> int {
    return len([m for m in Member.all(team_id=team_id) if m.role == "owner"])
}

fn valid_role(role: str) -> bool {
    return role == "owner" or role == "editor" or role == "viewer"
}

fn check_link(link: str?) {
    if link == none { return }
    let u = link ?? ""
    if not (u.startswith("http://") or u.startswith("https://")) or len(u) > 500 {
        fail(400, "link must start with http:// or https:// and have at most 500 characters")
    }
}

fn check_assignee(team_id: int, user_id: int?) {
    if user_id == none { return }
    if Member.find(team_id=team_id, user_id=user_id) == none {
        fail(400, "the assignee must be a member of the team")
    }
}

fn task_in_team(team_id: int, task_id: int) -> Task {
    let t = Task.get(task_id)
    if t == none { fail(404, "no such task") }
    if t.team_id != team_id { fail(404, "no such task") }
    return t
}

fn task_out(t: Task) -> TaskOut {
    return TaskOut(t.id, t.team_id, t.title, t.description, t.link, t.assignee_id, t.done, t.created_by)
}

# ---------- users ----------

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Credentials) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    return {"token": Session.add(token=random_token(), user_id=u.id).token}
}

# ---------- teams ----------

route POST "/teams" (me: User = auth, body: NameIn) -> 201 TeamOut {
    let t = Team.add(name=body.name)
    Member.add(team_id=t.id, user_id=me.id, role="owner")
    return TeamOut(t.id, t.name, "owner")
}

route GET "/teams" (me: User = auth) -> [TeamOut] {
    let out: [TeamOut] = []
    for m in Member.all(user_id=me.id) {
        let t = Team.get(m.team_id)
        if t != none { out.append(TeamOut(t.id, t.name, m.role)) }
    }
    return out
}

route GET "/teams/{id}" (me: User = auth, id: int) -> TeamDetail {
    let m = member_of(me, id)
    let t = team_or_404(id)
    let members: [MemberOut] = []
    for x in Member.all(team_id=id) {
        let u = User.get(x.user_id)!
        members.append(MemberOut(x.user_id, u.username, x.role))
    }
    return TeamDetail(t.id, t.name, m.role, members)
}

route PATCH "/teams/{id}" (me: User = auth, id: int, body: NameIn) -> TeamOut {
    let m = member_of(me, id)
    need(m, "owner")
    let t = team_or_404(id)
    t.name = body.name
    return TeamOut(t.id, t.name, m.role)
}

route DELETE "/teams/{id}" (me: User = auth, id: int) {
    need(member_of(me, id), "owner")
    let t = team_or_404(id)
    for task in Task.all(team_id=id) { task.delete() }
    for inv in Invite.all(team_id=id) { inv.delete() }
    for x in Member.all(team_id=id) { x.delete() }
    t.delete()
}

route PATCH "/teams/{id}/members/{user_id}" (me: User = auth, id: int, user_id: int, body: RoleIn) -> MemberOut {
    if not valid_role(body.role) { fail(400, "role must be owner, editor or viewer") }
    need(member_of(me, id), "owner")
    let target = Member.find(team_id=id, user_id=user_id)
    if target == none { fail(404, "no such member") }
    if target.role == "owner" and body.role != "owner" and owner_count(id) <= 1 {
        fail(409, "a team needs at least one owner")
    }
    target.role = body.role
    let u = User.get(user_id)!
    return MemberOut(user_id, u.username, target.role)
}

route DELETE "/teams/{id}/members/{user_id}" (me: User = auth, id: int, user_id: int) {
    let m = member_of(me, id)
    if user_id != me.id { need(m, "owner") }
    let target = Member.find(team_id=id, user_id=user_id)
    if target == none { fail(404, "no such member") }
    if target.role == "owner" and owner_count(id) <= 1 {
        fail(409, "a team needs at least one owner")
    }
    for task in Task.all(team_id=id) {
        if task.assignee_id == user_id { task.assignee_id = none }
    }
    target.delete()
}

# ---------- invitations ----------

route POST "/teams/{id}/invitations" (me: User = auth, id: int, body: InviteIn) -> 201 InviteOut {
    need(member_of(me, id), "owner")
    if body.role != "editor" and body.role != "viewer" { fail(400, "role must be editor or viewer") }
    let inv = Invite.add(team_id=id, code=random_token(length=24), role=body.role)
    return InviteOut(inv.code, inv.role)
}

route GET "/teams/{id}/invitations" (me: User = auth, id: int) -> [InviteOut] {
    need(member_of(me, id), "owner")
    return [InviteOut(i.code, i.role) for i in Invite.all(team_id=id)]
}

route DELETE "/teams/{id}/invitations/{code}" (me: User = auth, id: int, code: str) {
    need(member_of(me, id), "owner")
    let inv = Invite.find(team_id=id, code=code)
    if inv == none { fail(404, "no such invitation") }
    inv.delete()
}

route POST "/invitations/accept" (me: User = auth, body: CodeIn) -> TeamOut {
    let inv = Invite.find(code=body.code)
    if inv == none { fail(404, "no such invitation") }
    let t = team_or_404(inv.team_id)
    if Member.find(team_id=inv.team_id, user_id=me.id) != none {
        fail(409, "you are already a member of this team")
    }
    Member.add(team_id=t.id, user_id=me.id, role=inv.role)
    inv.delete()
    return TeamOut(t.id, t.name, inv.role)
}

# ---------- tasks ----------

route GET "/teams/{id}/tasks" (me: User = auth, id: int, sort: str = "created", done: str = "", q: str = "") -> [TaskOut] {
    need(member_of(me, id), "viewer")
    if sort != "created" and sort != "-created" and sort != "title" {
        fail(400, "sort must be created, -created or title")
    }
    if done != "" and done != "true" and done != "false" { fail(400, "done must be true or false") }
    let found: [Task] = []
    for t in Task.all(team_id=id) {
        if done == "true" and not t.done { continue }
        if done == "false" and t.done { continue }
        if q.lower() not in t.title.lower() { continue }
        found.append(t)
    }
    if sort == "-created" { found.reverse() }
    if sort == "title" { found.sort(key=x => x.title) }
    return [task_out(t) for t in found]
}

route POST "/teams/{id}/tasks" (me: User = auth, id: int, body: TaskIn) -> 201 TaskOut {
    need(member_of(me, id), "editor")
    check_link(body.link)
    check_assignee(id, body.assignee_id)
    let t = Task.add(team_id=id, title=body.title, description=body.description, link=body.link, assignee_id=body.assignee_id, done=body.done, created_by=me.id)
    return task_out(t)
}

route GET "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int) -> TaskOut {
    need(member_of(me, id), "viewer")
    return task_out(task_in_team(id, task_id))
}

route PATCH "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int, body: partial TaskIn) -> TaskOut {
    need(member_of(me, id), "editor")
    let t = task_in_team(id, task_id)
    if body.has("link") { check_link(body.link) }
    if body.has("assignee_id") { check_assignee(id, body.assignee_id) }
    body.apply(t)
    return task_out(t)
}

route DELETE "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int) {
    need(member_of(me, id), "editor")
    let t = task_in_team(id, task_id)
    t.delete()
}

route GET "/teams/{id}/board" (me: User = auth, id: int) -> Html {
    need(member_of(me, id), "viewer")
    let t = team_or_404(id)
    let names: {int: str} = {}
    let mem_items: [Html] = []
    for x in Member.all(team_id=id) {
        let u = User.get(x.user_id)!
        names[x.user_id] = u.username
        mem_items.append(html"<li>{u.username} ({x.role})</li>")
    }
    let task_items: [Html] = []
    for task in Task.all(team_id=id) {
        let href = task.link ?? ""
        let title_part = if href != "" { html"<a href='{href}' title='{task.description}'>{task.title}</a>" } else { html"<span title='{task.description}'>{task.title}</span>" }
        let who = names.get(task.assignee_id ?? 0, "unassigned")
        let state = if task.done { "done" } else { "open" }
        task_items.append(html"<li>{title_part} [{state}] assigned to {who}</li>")
    }
    return html"<!doctype html><meta charset='utf-8'><title>{t.name}</title><h1>{t.name}</h1><h2>Members</h2><ul>{mem_items}</ul><h2>Tasks</h2><ul>{task_items}</ul>"
}

fn main() { serve(port=int(args()[0]), data=args()[1]) }
```