```zepto
table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Note { owner_id: int, title: str, text: str, tag: str, created_at: int, updated_at: int }
table Share { note_id: int, user_id: int }

struct RegisterIn { username: str(3..30, "[A-Za-z0-9_]+"), password: str(8..200) }
struct LoginIn { username: str, password: str }
struct NoteIn { title: str(1..200), text: str(..10000) = "", tag: str(..30) = "" }
struct ShareIn { username: str }
struct UserOut { id: int, username: str }
struct TokenOut { token: str }
struct NoteOut { id: int, title: str, text: str, tag: str, owner: str, created_at: int, updated_at: int }
struct NotesOut { notes: [NoteOut] }
struct ShareOut { username: str }
struct SharesOut { usernames: [str] }

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn to_id(s: str) -> int {
    return parse_int(s) ?? fail(404, "no such note")
}

fn note_out(n: Note) -> NoteOut {
    let owner = User.get(n.owner_id) ?? fail(500, "owner missing")
    return NoteOut(n.id, n.title, n.text, n.tag, owner.username, n.created_at, n.updated_at)
}

fn visible(me: User, id: int) -> Note {
    let n = Note.get(id) ?? fail(404, "no such note")
    let hidden = n.owner_id != me.id and Share.find(note_id=id, user_id=me.id) == none
    if hidden { fail(404, "no such note") }
    return n
}

fn owned(me: User, id: int) -> Note {
    let n = visible(me, id)
    if n.owner_id != me.id { fail(403, "this note is not yours") }
    return n
}

fn wanted(n: Note, q: str, tag: str) -> bool {
    if tag != "" and n.tag != tag { return false }
    if q == "" { return true }
    let needle = q.lower()
    return needle in n.title.lower() or needle in n.text.lower()
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (body: RegisterIn) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: LoginIn) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    return TokenOut(Session.add(token=random_token(), user_id=u.id).token)
}

route POST "/logout" (me: User = auth, req: Request) {
    let s = Session.find(token=req.bearer())
    if s != none { s.delete() }
}

route GET "/me" (me: User = auth) -> UserOut {
    return UserOut(me.id, me.username)
}

route POST "/notes" (me: User = auth, body: NoteIn) -> 201 NoteOut {
    let t = now_ms()
    let n = Note.add(owner_id=me.id, title=body.title, text=body.text, tag=body.tag, created_at=t, updated_at=t)
    return note_out(n)
}

route GET "/notes" (me: User = auth, q: str = "", tag: str = "", sort: str("created_at" | "updated_at" | "title") = "created_at", order: str("asc" | "desc") = "asc", limit: int(1..100) = 50, offset: int(0..) = 0) -> NotesOut {
    let found = [n for n in Note.all(owner_id=me.id) if wanted(n, q, tag)]
    let desc = order == "desc"
    if sort == "title" {
        found.sort(key=n => (n.title, n.id), reverse=desc)
    } elif sort == "updated_at" {
        found.sort(key=n => (n.updated_at, n.id), reverse=desc)
    } else {
        found.sort(key=n => (n.created_at, n.id), reverse=desc)
    }
    let start = min(offset, len(found))
    let stop = min(start + limit, len(found))
    return NotesOut([note_out(n) for n in found[start:stop]])
}

route GET "/notes/{id}" (me: User = auth, id: str) -> NoteOut {
    return note_out(visible(me, to_id(id)))
}

route PUT "/notes/{id}" (me: User = auth, id: str, body: partial NoteIn) -> NoteOut {
    let n = owned(me, to_id(id))
    body.apply(n)
    n.updated_at = now_ms()
    return note_out(n)
}

route DELETE "/notes/{id}" (me: User = auth, id: str) {
    let n = owned(me, to_id(id))
    for s in Share.all(note_id=n.id) { s.delete() }
    n.delete()
}

route POST "/notes/{id}/shares" (me: User = auth, id: str, body: ShareIn) -> 201 ShareOut {
    let n = owned(me, to_id(id))
    if body.username == me.username { fail(400, "you already own this note") }
    let target = User.find(username=body.username) ?? fail(404, "no such user")
    if Share.find(note_id=n.id, user_id=target.id) == none {
        Share.add(note_id=n.id, user_id=target.id)
    }
    return ShareOut(target.username)
}

route GET "/notes/{id}/shares" (me: User = auth, id: str) -> SharesOut {
    let n = owned(me, to_id(id))
    let names: [str] = []
    for s in Share.all(note_id=n.id) {
        let u = User.get(s.user_id) ?? fail(500, "user missing")
        names.append(u.username)
    }
    return SharesOut(names)
}

route DELETE "/notes/{id}/shares/{username}" (me: User = auth, id: str, username: str) {
    let n = owned(me, to_id(id))
    let target = User.find(username=username) ?? fail(404, "not shared with this user")
    let s = Share.find(note_id=n.id, user_id=target.id) ?? fail(404, "not shared with this user")
    s.delete()
}

route GET "/shared" (me: User = auth) -> NotesOut {
    let found: [Note] = []
    for s in Share.all(user_id=me.id) {
        let n = Note.get(s.note_id)
        if n != none { found.append(n) }
    }
    found.sort(key=n => n.id)
    return NotesOut([note_out(n) for n in found])
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```