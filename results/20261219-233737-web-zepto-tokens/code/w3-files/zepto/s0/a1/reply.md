```zepto
# File store: every user has a small private folder of files.
# Files live at DATADIR/files/USERNAME/NAME; users, sessions and file details are tables.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table StoredFile { user_id: int, name: str, size: int, modified_at: int, ctype: str }

struct Register { username: str, password: str }
struct Creds { username: str, password: str }
struct RenameBody { new_name: str }

struct FileInfo { name: str, size: int, modified_at: int }
struct FileList { files: [FileInfo], used: int, limit: int }

let data_dir = ""
let limit_bytes = 1000000

fn char_len(s: str) -> int {
    let n = 0
    for c in s {
        n += 1
    }
    return n
}

fn valid_name(name: str) -> bool {
    let n = char_len(name)
    if n < 1 or n > 100 { return false }
    if name == "." or name == ".." { return false }
    for c in name {
        let o = ord(c)
        if c == "/" or c == "\\" or c == "\"" { return false }
        if o < 32 or (o >= 127 and o <= 159) { return false }
    }
    return true
}

fn valid_username(name: str) -> bool {
    let n = len(name)
    if n < 3 or n > 30 { return false }
    for c in name {
        let o = ord(c)
        let ok = (o >= 48 and o <= 57) or (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 95
        if not ok { return false }
    }
    return true
}

fn session_of(req: Request) -> Session {
    return Session.find(token=req.bearer()) ?? fail(401, "log in first")
}

fn auth(req: Request) -> User {
    let s = session_of(req)
    return User.get(s.user_id)!
}

fn user_dir(username: str) -> str {
    return data_dir + "/files/" + username
}

fn file_path(username: str, name: str) -> str {
    return user_dir(username) + "/" + name
}

fn ensure_dir(me: User) {
    let base = data_dir + "/files"
    if not is_dir(base) { make_dir(base) }
    if not is_dir(user_dir(me.username)) { make_dir(user_dir(me.username)) }
}

fn used_bytes(me: User) -> int {
    let total = 0
    for f in StoredFile.all(user_id=me.id) {
        total += f.size
    }
    return total
}

fn disposition(name: str) -> str {
    let plain = ""
    for c in name {
        if ord(c) < 128 { plain += c } else { plain += "_" }
    }
    return "attachment; filename=\"" + plain + "\"; filename*=UTF-8''" + quote_url(name)
}

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Register) -> 201 {str: str} {
    if not valid_username(body.username) {
        fail(400, "username must be 3 to 30 characters: A-Z, a-z, 0-9, _")
    }
    let pw = char_len(body.password)
    if pw < 8 or pw > 200 { fail(400, "password must be 8 to 200 characters") }
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    User.add(username=body.username, password=hash_password(body.password))
    return {"username": body.username}
}

route POST "/login" (body: Creds) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) {
        fail(401, "wrong name or password")
    }
    let s = Session.add(token=random_token(), user_id=u.id)
    return {"token": s.token}
}

route POST "/logout" (req: Request) {
    let s = session_of(req)
    s.delete()
}

route PUT "/files/{name}" (me: User = auth, name: str, req: Request) -> Response {
    if not valid_name(name) { fail(400, "invalid file name") }
    let content = req.text()
    let ctype = req.header("Content-Type") ?? "application/octet-stream"
    let size = len(content)
    let old = StoredFile.find(user_id=me.id, name=name)
    let used = used_bytes(me)
    let old_size = 0
    if old != none { old_size = old.size }
    if used - old_size + size > limit_bytes {
        fail(413, "your files would be over the 1000000 byte limit")
    }
    ensure_dir(me)
    write_file(file_path(me.username, name), content)
    let now = now_ms()
    let info = FileInfo(name=name, size=size, modified_at=now)
    if old == none {
        StoredFile.add(user_id=me.id, name=name, size=size, modified_at=now, ctype=ctype)
        return Response(to_json(info), status=201, type="application/json")
    }
    old.size = size
    old.modified_at = now
    old.ctype = ctype
    return Response(to_json(info), status=200, type="application/json")
}

route GET "/files/{name}" (me: User = auth, name: str) -> Response {
    if not valid_name(name) { fail(400, "invalid file name") }
    let f = StoredFile.find(user_id=me.id, name=name) ?? fail(404, "no such file")
    let content = read_file(file_path(me.username, name))
    return Response(content, status=200, type=f.ctype, headers={"Content-Disposition": disposition(name)})
}

route DELETE "/files/{name}" (me: User = auth, name: str) {
    if not valid_name(name) { fail(400, "invalid file name") }
    let f = StoredFile.find(user_id=me.id, name=name) ?? fail(404, "no such file")
    remove_file(file_path(me.username, name))
    f.delete()
}

route POST "/files/{name}/rename" (me: User = auth, name: str, body: RenameBody) -> FileInfo {
    if not valid_name(name) { fail(400, "invalid file name") }
    if not valid_name(body.new_name) { fail(400, "invalid new name") }
    let f = StoredFile.find(user_id=me.id, name=name) ?? fail(404, "no such file")
    if body.new_name == name {
        return FileInfo(name=name, size=f.size, modified_at=f.modified_at)
    }
    if StoredFile.find(user_id=me.id, name=body.new_name) != none {
        fail(409, "you already have a file with this name")
    }
    let content = read_file(file_path(me.username, name))
    write_file(file_path(me.username, body.new_name), content)
    remove_file(file_path(me.username, name))
    f.name = body.new_name
    return FileInfo(name=f.name, size=f.size, modified_at=f.modified_at)
}

route GET "/files" (me: User = auth, sort: str("name" | "size" | "modified_at") = "name", order: str("asc" | "desc") = "asc") -> FileList {
    let files: [FileInfo] = []
    let used = 0
    for f in StoredFile.all(user_id=me.id) {
        files.append(FileInfo(name=f.name, size=f.size, modified_at=f.modified_at))
        used += f.size
    }
    let desc = order == "desc"
    let sign = 1
    if desc { sign = -1 }
    if sort == "size" {
        files.sort(key=f => (sign * f.size, f.name))
    } elif sort == "modified_at" {
        files.sort(key=f => (sign * f.modified_at, f.name))
    } else {
        files.sort(key=f => f.name, reverse=desc)
    }
    return FileList(files=files, used=used, limit=limit_bytes)
}

fn main() {
    data_dir = args()[1]
    serve(port=int(args()[0]), data=data_dir)
}
```