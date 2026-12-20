```zepto
# Notes service: accounts, private notes, and read-only sharing.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Note { owner_id: int, owner: str, title: str, text: str, tag: str, created_at: int, updated_at: int }
table Share { note_id: int, user_id: int, username: str }

struct Creds { username: str(3..30, "[A-Za-z0-9_]+"), password: str(8..200) }
struct LoginIn { username: str, password: str }
struct UserOut { id: int, username: str }
struct NoteIn { title: str(1..200), text: str(..10000) = "", tag: str(..30) = "" }
struct NoteOut { id: int, title: str, text: str, tag: str, owner: str, created_at: int, updated_at: int }
struct NotesOut { notes: [NoteOut] }
struct ShareIn { username: str }
struct ShareOut { username: str }
struct SharesOut { usernames: [str] }

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer()) ?? fail(401, "log in first")
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn note_out(n: Note) -> NoteOut {
    return NoteOut(id=n.id, title=n.title, text=n.text, tag=n.tag, owner=n.owner, created_at=n.created_at, updated_at=n.updated_at)
}

fn readable(me: User, id: int) -> Note {
    let n = Note.get(id) ?? fail(404, "no such note")
    if n.owner_id != me.id and Share.find(note_id=id, user_id=me.id) == none {
        fail(404, "no such note")
    }
    return n
}

fn writable(me: User, id: int) -> Note {
    let n = readable(me, id)
    if n.owner_id != me.id { fail(403, "only the owner can change this note") }
    return n
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Creds) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(id=u.id, username=u.username)
}

route POST "/login" (body: LoginIn) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    return {"token": Session.add(token=random_token(), user_id=u.id).token}
}

route POST "/logout" (me: User = auth, req: Request) {
    let s = Session.find(token=req.bearer()) ?? fail(401, "log in first")
    s.delete()
}

route GET "/me" (me: User = auth) -> UserOut {
    return UserOut(id=me.id, username=me.username)
}

route POST "/notes" (me: User = auth, body: NoteIn) -> 201 NoteOut {
    let t = now_ms()
    let n = Note.add(owner_id=me.id, owner=me.username, title=body.title, text=body.text, tag=body.tag, created_at=t, updated_at=t)
    return note_out(n)
}

route GET "/notes" (me: User = auth, q: str = "", tag: str? = none, sort: str("created_at" | "updated_at" | "title") = "created_at", order: str("asc" | "desc") = "asc", limit: int(1..100) = 50, offset: int(0..) = 0) -> NotesOut {
    let needle = q.lower()
    let found: [Note] = []
    for n in Note.all(owner_id=me.id) {
        if n.tag != (tag ?? n.tag) { continue }
        if needle in n.title.lower() or needle in n.text.lower() {
            found.append(n)
        }
    }
    let desc = order == "desc"
    if sort == "title" {
        found.sort(key=n => (n.title, n.id), reverse=desc)
    } elif sort == "updated_at" {
        found.sort(key=n => (n.updated_at, n.id), reverse=desc)
    } else {
        found.sort(key=n => (n.created_at, n.id), reverse=desc)
    }
    let page = found[offset:offset + limit]
    return NotesOut(notes=[note_out(n) for n in page])
}

route GET "/shared" (me: User = auth) -> NotesOut {
    let found: [Note] = []
    for sh in Share.all(user_id=me.id) {
        let n = Note.get(sh.note_id)
        if n != none { found.append(n!) }
    }
    found.sort(key=n => n.id)
    return NotesOut(notes=[note_out(n) for n in found])
}

route GET "/notes/{id}" (me: User = auth, id: int) -> NoteOut {
    return note_out(readable(me, id))
}

route PUT "/notes/{id}" (me: User = auth, id: int, body: partial NoteIn) -> NoteOut {
    let n = writable(me, id)
    body.apply(n)
    n.updated_at = now_ms()
    return note_out(n)
}

route DELETE "/notes/{id}" (me: User = auth, id: int) {
    let n = writable(me, id)
    for sh in Share.all(note_id=id) { sh.delete() }
    n.delete()
}

route POST "/notes/{id}/shares" (me: User = auth, id: int, body: ShareIn) -> 201 ShareOut {
    let n = writable(me, id)
    if body.username == me.username { fail(400, "you already own this note") }
    let target = User.find(username=body.username) ?? fail(404, "no such user")
    if Share.find(note_id=n.id, user_id=target.id) == none {
        Share.add(note_id=n.id, user_id=target.id, username=target.username)
    }
    return ShareOut(username=target.username)
}

route GET "/notes/{id}/shares" (me: User = auth, id: int) -> SharesOut {
    let n = writable(me, id)
    return SharesOut(usernames=[sh.username for sh in Share.all(note_id=n.id)])
}

route DELETE "/notes/{id}/shares/{username}" (me: User = auth, id: int, username: str) {
    let n = writable(me, id)
    let sh = Share.find(note_id=n.id, username=username) ?? fail(404, "not shared with this user")
    sh.delete()
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```