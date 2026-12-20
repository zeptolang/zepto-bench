```zepto
# File store: every user has a small private folder of files.
# Files live at DATADIR/files/USERNAME/NAME; users, logins and file details are tables.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table FileRow { user_id: int, name: str, size: int, modified_at: int, content_type: str }

struct Creds { username: str, password: str }
struct RenameIn { new_name: str }
struct FileInfo { name: str, size: int, modified_at: int }
struct FileList { files: [FileInfo], used: int, limit: int }
struct RegOut { username: str }

let LIMIT = 1000000

fn char_len(s: str) -> int {
    return len(list(s))
}

fn valid_username(u: str) -> bool {
    if len(u) < 3 or len(u) > 30 { return false }
    for c in u {
        let o = ord(c)
        let ok = (o >= 48 and o <= 57) or (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        if not ok { return false }
    }
    return true
}

fn check_name(name: str) {
    let chars = char_len(name)
    if chars < 1 or chars > 100 { fail(400, "invalid file name") }
    if len(name) > 255 { fail(400, "invalid file name") }
    if name == "." or name == ".." { fail(400, "invalid file name") }
    for c in name {
        let o = ord(c)
        if c == "/" or c == "\\" or c == "\"" or o < 32 or (o >= 127 and o < 160) {
            fail(400, "invalid file name")
        }
    }
}

fn user_dir(username: str) -> str {
    return args()[1] + "/files/" + username
}

fn file_path(username: str, name: str) -> str {
    return user_dir(username) + "/" + name
}

fn disposition(name: str) -> str {
    let plain = ""
    for c in name {
        let o = ord(c)
        if o >= 32 and o < 127 and c != "\"" and c != "\\" {
            plain += c
        } else {
            plain += "_"
        }
    }
    return "attachment; filename=\"" + plain + "\"; filename*=UTF-8''" + quote_url(name)
}

fn used_bytes(user_id: int) -> int {
    return sum([f.size for f in FileRow.all(user_id=user_id)])
}

fn session_of(req: Request) -> Session {
    return Session.find(token=req.bearer()) ?? fail(401, "log in first")
}

fn auth(req: Request) -> User {
    let s = session_of(req)
    return User.get(s.user_id) ?? fail(401, "log in first")
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Creds) -> 201 RegOut {
    if not valid_username(body.username) { fail(400, "invalid username") }
    let plen = char_len(body.password)
    if plen < 8 or plen > 200 { fail(400, "password must have 8 to 200 characters") }
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    User.add(username=body.username, password=hash_password(body.password))
    return RegOut(username=body.username)
}

route POST "/login" (body: Creds) -> {str: str} {
    let u = User.find(username=body.username) ?? fail(401, "wrong name or password")
    if not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    return {"token": Session.add(token=random_token(), user_id=u.id).token}
}

route POST "/logout" (s: Session = session_of) {
    s.delete()
}

route PUT "/files/{name}" (me: User = auth, name: str, req: Request) -> Response {
    check_name(name)
    let content = req.text()
    let size = len(content)
    let kind = req.header("Content-Type") ?? "application/octet-stream"
    let old = FileRow.find(user_id=me.id, name=name)
    let before = 0
    if old != none { before = old.size }
    if used_bytes(me.id) - before + size > LIMIT { fail(413, "your files would be too big") }
    let dir = user_dir(me.username)
    if not is_dir(dir) { make_dir(dir) }
    let now = now_ms()
    write_file(file_path(me.username, name), content)
    let info = to_json(FileInfo(name=name, size=size, modified_at=now))
    if old == none {
        FileRow.add(user_id=me.id, name=name, size=size, modified_at=now, content_type=kind)
        return Response(info, status=201, type="application/json")
    }
    let row = old!
    row.size = size
    row.modified_at = now
    row.content_type = kind
    return Response(info, status=200, type="application/json")
}

route GET "/files/{name}" (me: User = auth, name: str) -> Response {
    check_name(name)
    let row = FileRow.find(user_id=me.id, name=name) ?? fail(404, "no such file")
    let body = read_file(file_path(me.username, name))
    return Response(body, status=200, type=row.content_type, headers={"Content-Disposition": disposition(name)})
}

route DELETE "/files/{name}" (me: User = auth, name: str) {
    check_name(name)
    let row = FileRow.find(user_id=me.id, name=name) ?? fail(404, "no such file")
    let path = file_path(me.username, name)
    if file_exists(path) { remove_file(path) }
    row.delete()
}

route POST "/files/{name}/rename" (me: User = auth, name: str, body: RenameIn) -> FileInfo {
    check_name(name)
    let row = FileRow.find(user_id=me.id, name=name) ?? fail(404, "no such file")
    check_name(body.new_name)
    if FileRow.find(user_id=me.id, name=body.new_name) != none { fail(409, "you already have a file with this name") }
    let src = file_path(me.username, name)
    let dst = file_path(me.username, body.new_name)
    write_file(dst, read_file(src))
    if file_exists(src) { remove_file(src) }
    row.name = body.new_name
    return FileInfo(name=row.name, size=row.size, modified_at=row.modified_at)
}

route GET "/files" (me: User = auth, sort: str("name" | "size" | "modified_at") = "name", order: str("asc" | "desc") = "asc") -> FileList {
    let rows = FileRow.all(user_id=me.id)
    rows.sort(key=f => f.name)
    if sort == "name" {
        if order == "desc" { rows.reverse() }
    } elif sort == "size" {
        rows.sort(key=f => if order == "asc" { f.size } else { -f.size })
    } else {
        rows.sort(key=f => if order == "asc" { f.modified_at } else { -f.modified_at })
    }
    let files = [FileInfo(name=f.name, size=f.size, modified_at=f.modified_at) for f in rows]
    let used = sum([f.size for f in rows])
    return FileList(files=files, used=used, limit=LIMIT)
}

fn main() {
    let data = args()[1]
    if not is_dir(data) { make_dir(data) }
    if not is_dir(data + "/files") { make_dir(data + "/files") }
    serve(port=int(args()[0]), data=data)
}
```