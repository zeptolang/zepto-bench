```zepto
# File store: every user has a private folder of files.
# Accounts and file details live in tables; the file contents live on disk
# at DATA/files/USERNAME/NAME.

table Account { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Entry { ekey: str unique, owner_id: int, name: str, size: int, modified_at: int, content_type: str }

struct Credentials { username: str(3..30, "[A-Za-z0-9_]+"), password: str(8..200) }
struct LoginIn { username: str, password: str }
struct RenameIn { new_name: str }
struct Named { username: str }
struct FileInfo { name: str, size: int, modified_at: int }
struct FileList { files: [FileInfo], used: int, limit: int }

let LIMIT = 1000000
let DATA = ""

fn valid_name(name: str) -> bool {
    let n = len(list(name))
    if n < 1 or n > 100 { return false }
    if name == "." or name == ".." { return false }
    for c in name {
        let o = ord(c)
        if c == "/" or c == "\\" or c == "\"" { return false }
        if o < 32 or (o >= 127 and o <= 159) { return false }
    }
    return true
}

fn user_dir(username: str) -> str {
    return DATA + "/files/" + username
}

fn disk_path(username: str, name: str) -> str {
    return f"{DATA}/files/{username}/{name}"
}

fn key_of(uid: int, name: str) -> str {
    return f"{uid}/{name}"
}

fn used_by(uid: int) -> int {
    let total = 0
    for e in Entry.all(owner_id=uid) {
        total += e.size
    }
    return total
}

fn disposition(name: str) -> str {
    let plain = true
    for c in name {
        if ord(c) >= 128 { plain = false }
    }
    if plain { return "attachment; filename=\"" + name + "\"" }
    return "attachment; filename*=UTF-8''" + quote_url(name)
}

fn session_of(req: Request) -> Session {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return s
}

fn auth(req: Request) -> Account {
    let s = session_of(req)
    let a = Account.get(s.user_id)
    if a == none { fail(401, "log in first") }
    return a
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Credentials) -> 201 Named {
    if Account.find(username=body.username) != none { fail(409, "this name is taken") }
    let d = user_dir(body.username)
    if not is_dir(d) { make_dir(d) }
    Account.add(username=body.username, password=hash_password(body.password))
    return Named(body.username)
}

route POST "/login" (body: LoginIn) -> {str: str} {
    let a = Account.find(username=body.username)
    if a == none or not check_password(body.password, a.password) { fail(401, "wrong name or password") }
    return {"token": Session.add(token=random_token(), user_id=a.id).token}
}

route POST "/logout" (req: Request) {
    let s = session_of(req)
    s.delete()
}

route GET "/files" (me: Account = auth, sort: str("name" | "size" | "modified_at") = "name", order: str("asc" | "desc") = "asc") -> FileList {
    let files = [FileInfo(e.name, e.size, e.modified_at) for e in Entry.all(owner_id=me.id)]
    files.sort(key=f => f.name)
    let rev = order == "desc"
    if sort == "size" {
        files.sort(key=f => f.size, reverse=rev)
    } elif sort == "modified_at" {
        files.sort(key=f => f.modified_at, reverse=rev)
    } else {
        files.sort(key=f => f.name, reverse=rev)
    }
    let used = sum([f.size for f in files])
    return FileList(files, used, LIMIT)
}

route PUT "/files/{name}" (me: Account = auth, name: str, req: Request) -> Response {
    if not valid_name(name) { fail(400, "invalid file name") }
    let content = req.text()
    let ctype = req.header("Content-Type") ?? "application/octet-stream"
    let size = len(content)
    let old = Entry.find(ekey=key_of(me.id, name))
    let others = used_by(me.id)
    if old != none { others -= old.size }
    if others + size > LIMIT { fail(413, "storage limit reached") }
    write_file(disk_path(me.username, name), content)
    let now = now_ms()
    let status = 200
    if old == none {
        status = 201
        Entry.add(ekey=key_of(me.id, name), owner_id=me.id, name=name, size=size, modified_at=now, content_type=ctype)
    } else {
        let e = old!
        e.size = size
        e.modified_at = now
        e.content_type = ctype
    }
    return Response(to_json(FileInfo(name, size, now)), status=status, type="application/json")
}

route GET "/files/{name}" (me: Account = auth, name: str) -> Response {
    if not valid_name(name) { fail(400, "invalid file name") }
    let e = Entry.find(ekey=key_of(me.id, name)) ?? fail(404, "no such file")
    let text = read_file(disk_path(me.username, name))
    return Response(text, status=200, type=e.content_type, headers={"Content-Disposition": disposition(name)})
}

route DELETE "/files/{name}" (me: Account = auth, name: str) {
    if not valid_name(name) { fail(400, "invalid file name") }
    let e = Entry.find(ekey=key_of(me.id, name)) ?? fail(404, "no such file")
    try {
        remove_file(disk_path(me.username, name))
    } catch err {
        eprint(err)
    }
    e.delete()
}

route POST "/files/{name}/rename" (me: Account = auth, name: str, body: RenameIn) -> FileInfo {
    if not valid_name(name) { fail(400, "invalid file name") }
    if not valid_name(body.new_name) { fail(400, "invalid new name") }
    let e = Entry.find(ekey=key_of(me.id, name)) ?? fail(404, "no such file")
    if Entry.find(ekey=key_of(me.id, body.new_name)) != none { fail(409, "a file with the new name exists") }
    let text = read_file(disk_path(me.username, name))
    write_file(disk_path(me.username, body.new_name), text)
    try {
        remove_file(disk_path(me.username, name))
    } catch err {
        eprint(err)
    }
    e.name = body.new_name
    e.ekey = key_of(me.id, body.new_name)
    return FileInfo(e.name, e.size, e.modified_at)
}

fn main() {
    DATA = args()[1]
    if not is_dir(DATA + "/files") { make_dir(DATA + "/files") }
    serve(port=int(args()[0]), data=DATA)
}
```