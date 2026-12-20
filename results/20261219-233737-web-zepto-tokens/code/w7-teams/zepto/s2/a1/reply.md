```zepto
# Team tasks: users, teams with roles, invitations and tasks.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Team { name: str }
table Member { team_id: int, user_id: int, role: str }
table Invite { team_id: int, code: str unique, role: str }
table Task { team_id: int, title: str, description: str, link: str?, assignee_id: int?, done: bool, created_by: int }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Login { username: str, password: str }
struct UserOut { id: int, username: str }
struct NameIn { name: str(1..80) }
struct TeamOut { id: int, name: str, role: str }
struct MemberOut { user_id: int, username: str, role: str }
struct TeamDetail { id: int, name: str, role: str, members: [MemberOut] }
struct RoleIn { role: str("owner" | "editor" | "viewer") }
struct InviteIn { role: str("editor" | "viewer") }
struct InviteOut { code: str, role: str }
struct CodeIn { code: str }
struct TaskIn {
    title: str(1..200),
    description: str(..2000) = "",
    link: str? = none,
    assignee_id: int? = none,
    done: bool = false
}

fn chars(s: str) -> int {
    return len(list(s))
}

fn rank(role: str) -> int {
    if role == "owner" { return 3 }
    if role == "editor" { return 2 }
    return 1
}

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer()) ?? fail(401, "log in first")
    return User.get(s.user_id) ?? fail(401, "log in first")
}

# The caller's membership: 404 for non-members, 403 when the role is too low.
fn need(me: User, team_id: int, role: str) -> Member {
    let m = Member.find(team_id=team_id, user_id=me.id) ?? fail(404, "no such team")
    if rank(m.role) < rank(role) { fail(403, "your role does not allow this") }
    return m
}

fn owner_count(team_id: int) -> int {
    let n = 0
    for m in Member.all(team_id=team_id) {
        if m.role == "owner" { n += 1 }
    }
    return n
}

fn member_out(m: Member) -> MemberOut {
    let u = User.get(m.user_id)!
    return MemberOut(m.user_id, u.username, m.role)
}

fn check_link(url: str) {
    if not (url.startswith("http://") or url.startswith("https://")) or len(url) > 500 {
        fail(400, "link must start with http:// or https:// and be at most 500 characters")
    }
}

# Checks a task after it was written; a failing route rolls its changes back.
fn check_task(t: Task) {
    if chars(t.title) < 1 or chars(t.title) > 200 {
        fail(400, "title must have 1 to 200 characters")
    }
    if chars(t.description) > 2000 {
        fail(400, "description must have at most 2000 characters")
    }
    if t.link != none {
        check_link(t.link ?? "")
    }
    if t.assignee_id != none {
        if Member.find(team_id=t.team_id, user_id=t.assignee_id!) == none {
            fail(400, "the assignee must be a member of the team")
        }
    }
}

fn task_in_team(team_id: int, task_id: int) -> Task {
    let t = Task.get(task_id) ?? fail(404, "no such task")
    if t.team_id != team_id { fail(404, "no such task") }
    return t
}

fn keep_task(t: Task, done: str, q: str) -> bool {
    if done == "true" and not t.done { return false }
    if done == "false" and t.done { return false }
    return q.lower() in t.title.lower()
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

# Users

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Login) -> {str: str} {
    let u = User.find(username=body.username) ?? fail(401, "wrong name or password")
    if not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(), user_id=u.id)
    return {"token": s.token}
}

# Teams

route POST "/teams" (me: User = auth, body: NameIn) -> 201 TeamOut {
    let team = Team.add(name=body.name)
    Member.add(team_id=team.id, user_id=me.id, role="owner")
    return TeamOut(team.id, team.name, "owner")
}

route GET "/teams" (me: User = auth) -> [TeamOut] {
    let out: [TeamOut] = []
    for m in Member.all(user_id=me.id) {
        let team = Team.get(m.team_id)!
        out.append(TeamOut(team.id, team.name, m.role))
    }
    return out
}

route GET "/teams/{id}" (me: User = auth, id: int) -> TeamDetail {
    let mine = need(me, id, "viewer")
    let team = Team.get(id)!
    let members: [MemberOut] = []
    for m in Member.all(team_id=id) {
        members.append(member_out(m))
    }
    return TeamDetail(team.id, team.name, mine.role, members)
}

route PATCH "/teams/{id}" (me: User = auth, id: int, body: NameIn) -> TeamOut {
    need(me, id, "owner")
    let team = Team.get(id)!
    team.name = body.name
    return TeamOut(team.id, team.name, "owner")
}

route DELETE "/teams/{id}" (me: User = auth, id: int) {
    need(me, id, "owner")
    for t in Task.all(team_id=id) {
        t.delete()
    }
    for m in Member.all(team_id=id) {
        m.delete()
    }
    for i in Invite.all(team_id=id) {
        i.delete()
    }
    let team = Team.get(id)!
    team.delete()
}

route PATCH "/teams/{id}/members/{user_id}" (me: User = auth, id: int, user_id: int, body: RoleIn) -> MemberOut {
    need(me, id, "owner")
    let target = Member.find(team_id=id, user_id=user_id) ?? fail(404, "no such member")
    if target.role == "owner" and body.role != "owner" and owner_count(id) <= 1 {
        fail(409, "a team needs at least one owner")
    }
    target.role = body.role
    return member_out(target)
}

route DELETE "/teams/{id}/members/{user_id}" (me: User = auth, id: int, user_id: int) {
    let mine = need(me, id, "viewer")
    if mine.role != "owner" and user_id != me.id {
        fail(403, "only owners can remove other members")
    }
    let target = Member.find(team_id=id, user_id=user_id) ?? fail(404, "no such member")
    if target.role == "owner" and owner_count(id) <= 1 {
        fail(409, "a team needs at least one owner")
    }
    target.delete()
    for t in Task.all(team_id=id) {
        if t.assignee_id == user_id {
            t.assignee_id = none
        }
    }
}

# Invitations

route POST "/teams/{id}/invitations" (me: User = auth, id: int, body: InviteIn) -> 201 InviteOut {
    need(me, id, "owner")
    let inv = Invite.add(team_id=id, code=random_token(24), role=body.role)
    return InviteOut(inv.code, inv.role)
}

route GET "/teams/{id}/invitations" (me: User = auth, id: int) -> [InviteOut] {
    need(me, id, "owner")
    return [InviteOut(i.code, i.role) for i in Invite.all(team_id=id)]
}

route DELETE "/teams/{id}/invitations/{code}" (me: User = auth, id: int, code: str) {
    need(me, id, "owner")
    let inv = Invite.find(team_id=id, code=code) ?? fail(404, "no such invitation")
    inv.delete()
}

route POST "/invitations/accept" (me: User = auth, body: CodeIn) -> TeamOut {
    let inv = Invite.find(code=body.code) ?? fail(404, "no such invitation")
    let team = Team.get(inv.team_id) ?? fail(404, "no such invitation")
    if Member.find(team_id=team.id, user_id=me.id) != none {
        fail(409, "you are already a member of this team")
    }
    let role = inv.role
    Member.add(team_id=team.id, user_id=me.id, role=role)
    inv.delete()
    return TeamOut(team.id, team.name, role)
}

# Tasks

route POST "/teams/{id}/tasks" (me: User = auth, id: int, body: TaskIn) -> 201 Task {
    need(me, id, "editor")
    let t = Task.add(
        team_id=id,
        title=body.title,
        description=body.description,
        link=body.link,
        assignee_id=body.assignee_id,
        done=body.done,
        created_by=me.id
    )
    check_task(t)
    return t
}

route GET "/teams/{id}/tasks" (me: User = auth, id: int, sort: str = "created", done: str = "", q: str = "") -> [Task] {
    need(me, id, "viewer")
    if sort != "created" and sort != "-created" and sort != "title" {
        fail(400, "sort must be created, -created or title")
    }
    if done != "" and done != "true" and done != "false" {
        fail(400, "done must be true or false")
    }
    let found = [t for t in Task.all(team_id=id) if keep_task(t, done, q)]
    if sort == "title" {
        found.sort(key=t => t.title)
    } elif sort == "-created" {
        found.reverse()
    }
    return found
}

route GET "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int) -> Task {
    need(me, id, "viewer")
    return task_in_team(id, task_id)
}

route PATCH "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int, body: partial TaskIn) -> Task {
    need(me, id, "editor")
    let t = task_in_team(id, task_id)
    body.apply(t)
    check_task(t)
    return t
}

route DELETE "/teams/{id}/tasks/{task_id}" (me: User = auth, id: int, task_id: int) {
    need(me, id, "editor")
    let t = task_in_team(id, task_id)
    t.delete()
}

# Board page

route GET "/teams/{id}/board" (me: User = auth, id: int) -> Html {
    need(me, id, "viewer")
    let team = Team.get(id)!
    let people: [Html] = []
    for m in Member.all(team_id=id) {
        let u = User.get(m.user_id)!
        people.append(html"<li>{u.username} ({m.role})</li>")
    }
    let items: [Html] = []
    for t in Task.all(team_id=id) {
        let box = "[ ]"
        if t.done { box = "[x]" }
        let who = "unassigned"
        if t.assignee_id != none {
            let a = User.get(t.assignee_id!)!
            who = a.username
        }
        if t.link != none {
            let href = t.link ?? ""
            items.append(html"<li>{box} <a href='{href}' title='{t.description}'>{t.title}</a> <small>{who}</small></li>")
        } else {
            items.append(html"<li>{box} <span title='{t.description}'>{t.title}</span> <small>{who}</small></li>")
        }
    }
    return html"<!doctype html><title>{team.name}</title><h1>{team.name}</h1><h2>Members</h2><ul>{people}</ul><h2>Tasks</h2><ul>{items}</ul>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```