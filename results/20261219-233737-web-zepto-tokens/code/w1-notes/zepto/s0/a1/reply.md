```zepto
# Notes service: accounts, personal notes, and read-only sharing.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Note { owner: str, title: str, text: str, tag: str, created_at: int, updated_at: int }
table Share { note_id: int, username: str }

struct UserOut { id: int, username: str }
struct NoteOut { id: int, title: str, text: str, tag: str, owner: str, created_at: int, updated_at: int }
struct ShareOut { username: str }

# ---------- helpers ----------

fn char_len(s: str) -> int {
    let n = 0
    for c in s {
        n += 1
    }
    return n
}

# Reads the request body as a JSON object, or fails with 400.
fn parse_body(req: Request) -> {str: Json} {
    let v: Json = JNull
    try {
        v = parse_json(req.text())
    } catch e {
        fail(400, "the body must be a JSON object")
    }
    return match v {
        JMap(items) => items
        _ => fail(400, "the body must be a JSON object")
    }
}

# A string field: none if missing, 400 if null or of another type.
fn str_value(obj: {str: Json}, key: str) -> str? {
    let v = obj.get(key)
    if v == none { return none }
    return match v! {
        JStr(s) => s
        _ => fail(400, f"{key} must be a string")
    }
}

fn req_str(obj: {str: Json}, key: str) -> str {
    let v = str_value(obj, key)
    if v == none { fail(400, f"{key} is required") }
    return v!
}

fn opt_str(obj: {str: Json}, key: str, fallback: str) -> str {
    let v = str_value(obj, key)
    if v == none { return fallback }
    return v!
}

fn valid_username(name: str) -> bool {
    let n = char_len(name)
    if n < 3 or n > 30 { return false }
    for c in name {
        if not (c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_") {
            return false
        }
    }
    return true
}

fn check_fields(title: str, text: str, tag: str) {
    let tl = char_len(title)
    if tl < 1 or tl > 200 { fail(400, "title must have 1 to 200 characters") }
    if char_len(text) > 10000 { fail(400, "text must have at most 10000 characters") }
    if char_len(tag) > 30 { fail(400, "tag must have at most 30 characters") }
}

fn note_out(n: Note) -> NoteOut {
    return NoteOut(n.id, n.title, n.text, n.tag, n.owner, n.created_at, n.updated_at)
}

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

# A note the user may read (owner or shared with). Otherwise 404.
fn load_note(me: User, id: int) -> Note {
    let n = Note.get(id) ?? fail(404, "no such note")
    if n.owner != me.username and Share.find(note_id=id, username=me.username) == none {
        fail(404, "no such note")
    }
    return n
}

# A note the user owns. Readers get 403, strangers 404.
fn owned_note(me: User, id: int) -> Note {
    let n = load_note(me, id)
    if n.owner != me.username { fail(403, "this note is not yours") }
    return n
}

# ---------- health and accounts ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (req: Request) -> 201 UserOut {
    let body = parse_body(req)
    let name = req_str(body, "username")
    let pw = req_str(body, "password")
    if not valid_username(name) {
        fail(400, "username must have 3 to 30 characters: letters, digits or _")
    }
    let pl = char_len(pw)
    if pl < 8 or pl > 200 { fail(400, "password must have 8 to 200 characters") }
    if User.find(username=name) != none { fail(409, "this name is taken") }
    let u = User.add(username=name, password=hash_password(pw))
    return UserOut(u.id, u.username)
}

route POST "/login" (req: Request) -> {str: str} {
    let body = parse_body(req)
    let name = req_str(body, "username")
    let pw = req_str(body, "password")
    let u = User.find(username=name)
    if u == none or not check_password(pw, u.password) {
        fail(401, "wrong name or password")
    }
    let t = random_token()
    Session.add(token=t, user_id=u.id)
    return {"token": t}
}

route POST "/logout" (me: User = auth, req: Request) {
    for s in Session.all(token=req.bearer()) {
        s.delete()
    }
}

route GET "/me" (me: User = auth) -> UserOut {
    return UserOut(me.id, me.username)
}

# ---------- notes ----------

route POST "/notes" (me: User = auth, req: Request) -> 201 NoteOut {
    let body = parse_body(req)
    let title = req_str(body, "title")
    let text = opt_str(body, "text", "")
    let tag = opt_str(body, "tag", "")
    check_fields(title, text, tag)
    let t = now_ms()
    let n = Note.add(owner=me.username, title=title, text=text, tag=tag, created_at=t, updated_at=t)
    return note_out(n)
}

route GET "/notes" (me: User = auth, q: str? = none, tag: str? = none, sort: str("created_at" | "updated_at" | "title") = "created_at", order: str("asc" | "desc") = "asc", limit: int(1..100) = 50, offset: int(0..) = 0) -> {str: [NoteOut]} {
    let needle = (q ?? "").lower()
    let found: [Note] = []
    for n in Note.all(owner=me.username) {
        if tag != none and n.tag != tag! { continue }
        if q != none and not (needle in n.title.lower() or needle in n.text.lower()) { continue }
        found.append(n)
    }
    let desc = order == "desc"
    if sort == "title" {
        found.sort(key=n => (n.title, n.id), reverse=desc)
    } elif sort == "updated_at" {
        found.sort(key=n => (n.updated_at, n.id), reverse=desc)
    } else {
        found.sort(key=n => (n.created_at, n.id), reverse=desc)
    }
    let rest = found[offset:]
    let page = rest[:limit]
    return {"notes": [note_out(n) for n in page]}
}

route GET "/notes/{id}" (me: User = auth, id: int) -> NoteOut {
    return note_out(load_note(me, id))
}

route PUT "/notes/{id}" (me: User = auth, id: int, req: Request) -> NoteOut {
    let n = owned_note(me, id)
    let body = parse_body(req)
    let title = opt_str(body, "title", n.title)
    let text = opt_str(body, "text", n.text)
    let tag = opt_str(body, "tag", n.tag)
    check_fields(title, text, tag)
    n.title = title
    n.text = text
    n.tag = tag
    n.updated_at = now_ms()
    return note_out(n)
}

route DELETE "/notes/{id}" (me: User = auth, id: int) {
    let n = owned_note(me, id)
    for s in Share.all(note_id=id) {
        s.delete()
    }
    n.delete()
}

# ---------- sharing ----------

route POST "/notes/{id}/shares" (me: User = auth, id: int, req: Request) -> 201 ShareOut {
    owned_note(me, id)
    let body = parse_body(req)
    let name = req_str(body, "username")
    if name == me.username { fail(400, "you cannot share a note with yourself") }
    if User.find(username=name) == none { fail(404, "no such user") }
    if Share.find(note_id=id, username=name) == none {
        Share.add(note_id=id, username=name)
    }
    return ShareOut(name)
}

route GET "/notes/{id}/shares" (me: User = auth, id: int) -> {str: [str]} {
    owned_note(me, id)
    let names = [s.username for s in Share.all(note_id=id)]
    return {"usernames": names}
}

route DELETE "/notes/{id}/shares/{name}" (me: User = auth, id: int, name: str) {
    owned_note(me, id)
    let s = Share.find(note_id=id, username=name) ?? fail(404, "the note is not shared with this user")
    s.delete()
}

route GET "/shared" (me: User = auth) -> {str: [NoteOut]} {
    let found: [NoteOut] = []
    for s in Share.all(username=me.username) {
        let n = Note.get(s.note_id)
        if n != none {
            found.append(note_out(n!))
        }
    }
    found.sort(key=x => x.id)
    return {"notes": found}
}

# ---------- start ----------

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```