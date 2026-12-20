```zepto
# Meeting rooms service

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Room { name: str unique, capacity: int }
table Booking { room_id: int, day: int, start_m: int, end_m: int, title: str, private: bool, user_id: int, booked_by: str }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Login { username: str, password: str }
struct Registered { id: int, username: str }
struct TokenOut { token: str }
struct HealthOut { status: str }
struct NewRoom { name: str(1..60), capacity: int(1..500) }
struct BookingIn { start: str, end: str, title: str(1..100), private: bool = false, weeks: int(1..12) = 1 }
struct Changes { start: str, end: str, title: str(1..100), private: bool }
struct BookingOut { id: int, room_id: int, start: str, end: str, title: str, private: bool, booked_by: str }

# ---------- dates ----------
# Times are minutes since 1970-01-01 00:00 local time.

fn days_from_civil(y0: int, m: int, d: int) -> int {
    let y = y0
    if m <= 2 { y = y - 1 }
    let era = y // 400
    let yoe = y - era * 400
    let mp = m + 9
    if m > 2 { mp = m - 3 }
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
}

fn civil(days: int) -> (int, int, int) {
    let z = days + 719468
    let era = z // 146097
    let doe = z - era * 146097
    let yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    let y = yoe + era * 400
    let doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    let mp = (5 * doy + 2) // 153
    let d = doy - (153 * mp + 2) // 5 + 1
    let m = mp + 3
    if mp >= 10 { m = mp - 9 }
    if m <= 2 { y = y + 1 }
    return (y, m, d)
}

# "YYYY-MM-DD" -> day number, or none if it is not a real date
fn parse_ymd(s: str) -> int? {
    if len(s) != 10 or s[4] != "-" or s[7] != "-" { return none }
    let y = parse_int(s[0:4]) ?? -1
    let mo = parse_int(s[5:7]) ?? -1
    let d = parse_int(s[8:10]) ?? -1
    if y < 1 or mo < 1 or mo > 12 or d < 1 or d > 31 { return none }
    let days = days_from_civil(y, mo, d)
    let y2, m2, d2 = civil(days)
    if y2 != y or m2 != mo or d2 != d { return none }
    return days
}

# "YYYY-MM-DDTHH:MM" -> minutes, or none
fn parse_local(s: str) -> int? {
    if len(s) != 16 or s[10] != "T" or s[13] != ":" { return none }
    let day = parse_ymd(s[0:10])
    if day == none { return none }
    let h = parse_int(s[11:13]) ?? -1
    let mi = parse_int(s[14:16]) ?? -1
    if h < 0 or h > 23 or mi < 0 or mi > 59 { return none }
    return day! * 1440 + h * 60 + mi
}

fn fmt_local(m: int) -> str {
    let days = m // 1440
    let rem = m - days * 1440
    let y, mo, d = civil(days)
    let hh = rem // 60
    let mi = rem % 60
    return f"{y:04d}-{mo:02d}-{d:02d}T{hh:02d}:{mi:02d}"
}

fn hhmm(m: int) -> str {
    let r = m % 1440
    let hh = r // 60
    let mi = r % 60
    return f"{hh:02d}:{mi:02d}"
}

# 15 minutes to 4 hours, same day, quarter hours, 07:00 to 20:00
fn span_ok(s: int, e: int) -> bool {
    if s // 1440 != e // 1440 { return false }
    let dur = e - s
    if dur < 15 or dur > 240 { return false }
    if s % 15 != 0 or e % 15 != 0 { return false }
    if s % 1440 < 420 or e % 1440 > 1200 { return false }
    return true
}

# ---------- helpers ----------

fn title_for(b: Booking, viewer: str) -> str {
    if b.private and b.booked_by != viewer { return "Private" }
    return b.title
}

fn to_out(b: Booking, viewer: str) -> BookingOut {
    return BookingOut(b.id, b.room_id, fmt_local(b.start_m), fmt_local(b.end_m), title_for(b, viewer), b.private, b.booked_by)
}

fn room_free(room_id: int, s: int, e: int, skip: int) -> bool {
    for b in Booking.all(room_id=room_id) {
        if b.id != skip and b.start_m < e and b.end_m > s { return false }
    }
    return true
}

fn user_minutes(user_id: int, day: int, skip: int) -> int {
    let total = 0
    for b in Booking.all(user_id=user_id) {
        if b.day == day and b.id != skip { total += b.end_m - b.start_m }
    }
    return total
}

fn session_of(req: Request) -> Session {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return s
}

fn auth(req: Request) -> User {
    let s = session_of(req)
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn manager(req: Request) -> bool {
    let want = env("ADMIN_KEY") ?? ""
    let key = req.header("X-Admin-Key") ?? ""
    if want == "" or key != want { fail(403, "manager only") }
    return true
}

fn screen_row(b: Booking) -> Html {
    let st = hhmm(b.start_m)
    let en = hhmm(b.end_m)
    let t = title_for(b, "")
    let who = b.booked_by
    return html"<tr><td>{st}-{en}</td><td>{t}</td><td>{who}</td></tr>"
}

# ---------- access ----------

route GET "/health" () -> HealthOut {
    return HealthOut("ok")
}

route POST "/register" (body: Register) -> 201 Registered {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return Registered(u.id, u.username)
}

route POST "/login" (body: Login) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let t = random_token()
    Session.add(token=t, user_id=u.id)
    return TokenOut(t)
}

route POST "/logout" (req: Request) {
    let s = session_of(req)
    s.delete()
}

# ---------- rooms ----------

route POST "/rooms" (ok: bool = manager, body: NewRoom) -> 201 Room {
    if Room.find(name=body.name) != none { fail(409, "this room name is taken") }
    return Room.add(name=body.name, capacity=body.capacity)
}

route GET "/rooms" (me: User = auth, people: str = "", free_from: str = "", free_to: str = "") -> [Room] {
    let need = 0
    if people != "" {
        need = parse_int(people) ?? fail(400, "people must be a whole number")
        if need < 1 or need > 500 { fail(400, "people must be between 1 and 500") }
    }
    let check_free = false
    let fs = 0
    let fe = 0
    if free_from != "" or free_to != "" {
        if free_from == "" or free_to == "" { fail(400, "free_from and free_to go together") }
        fs = parse_local(free_from) ?? fail(400, "free_from must look like 2031-05-20T09:30")
        fe = parse_local(free_to) ?? fail(400, "free_to must look like 2031-05-20T11:00")
        if fs >= fe { fail(400, "free_from must be before free_to") }
        check_free = true
    }
    let rooms = [r for r in Room if r.capacity >= need]
    if check_free {
        rooms = [r for r in rooms if room_free(r.id, fs, fe, -1)]
    }
    rooms.sort(key=r => r.name)
    return rooms
}

route DELETE "/rooms/{id}" (ok: bool = manager, id: int) {
    let room = Room.get(id) ?? fail(404, "no such room")
    for b in Booking.all(room_id=id) { b.delete() }
    room.delete()
}

# ---------- bookings ----------

route POST "/rooms/{id}/bookings" (me: User = auth, id: int, body: BookingIn) -> 201 [BookingOut] {
    if Room.get(id) == none { fail(404, "no such room") }
    let s = parse_local(body.start) ?? fail(400, "start must look like 2031-05-20T09:30")
    let e = parse_local(body.end) ?? fail(400, "end must look like 2031-05-20T11:00")
    if not span_ok(s, e) {
        fail(400, "a booking lasts 15 minutes to 4 hours, starts and ends on one day on a quarter hour, between 07:00 and 20:00")
    }
    let made: [BookingOut] = []
    for k in range(body.weeks) {
        let ss = s + k * 10080
        let ee = e + k * 10080
        let dn = ss // 1440
        if not room_free(id, ss, ee, -1) { fail(409, "the room is already booked then") }
        if user_minutes(me.id, dn, -1) + (ee - ss) > 360 {
            fail(409, "you would have more than 6 hours of bookings on one day")
        }
        let b = Booking.add(room_id=id, day=dn, start_m=ss, end_m=ee, title=body.title, private=body.private, user_id=me.id, booked_by=me.username)
        made.append(to_out(b, me.username))
    }
    return made
}

route GET "/rooms/{id}/bookings" (me: User = auth, id: int, date: str) -> [BookingOut] {
    if Room.get(id) == none { fail(404, "no such room") }
    let dn = parse_ymd(date) ?? fail(400, "date must look like 2031-05-20")
    let items = [b for b in Booking.all(room_id=id) if b.day == dn]
    items.sort(key=b => b.start_m)
    return [to_out(b, me.username) for b in items]
}

route GET "/bookings" (me: User = auth, sort: str = "start", q: str = "") -> [BookingOut] {
    let items = [b for b in Booking.all(user_id=me.id) if q == "" or q.lower() in b.title.lower()]
    if sort == "start" {
        items.sort(key=b => b.start_m)
    } elif sort == "-start" {
        items.sort(key=b => b.start_m, reverse=true)
    } elif sort == "title" {
        items.sort(key=b => b.title)
    } else {
        fail(400, "sort must be start, -start or title")
    }
    return [to_out(b, me.username) for b in items]
}

route PATCH "/bookings/{id}" (me: User = auth, id: int, body: partial Changes) -> BookingOut {
    let b = Booking.get(id) ?? fail(404, "no such booking")
    if b.user_id != me.id { fail(403, "this is not your booking") }
    let s = b.start_m
    let e = b.end_m
    let title = b.title
    let priv = b.private
    if body.has("start") {
        s = parse_local(body.start) ?? fail(400, "start must look like 2031-05-20T09:30")
    }
    if body.has("end") {
        e = parse_local(body.end) ?? fail(400, "end must look like 2031-05-20T11:00")
    }
    if body.has("title") { title = body.title }
    if body.has("private") { priv = body.private }
    if not span_ok(s, e) {
        fail(400, "a booking lasts 15 minutes to 4 hours, starts and ends on one day on a quarter hour, between 07:00 and 20:00")
    }
    if not room_free(b.room_id, s, e, b.id) { fail(409, "the room is already booked then") }
    let dn = s // 1440
    if user_minutes(me.id, dn, b.id) + (e - s) > 360 {
        fail(409, "you would have more than 6 hours of bookings on one day")
    }
    b.start_m = s
    b.end_m = e
    b.day = dn
    b.title = title
    b.private = priv
    return to_out(b, me.username)
}

route DELETE "/bookings/{id}" (me: User = auth, id: int) {
    let b = Booking.get(id) ?? fail(404, "no such booking")
    if b.user_id != me.id { fail(403, "this is not your booking") }
    b.delete()
}

route GET "/rooms/{id}/screen" (id: int, date: str) -> Html {
    let room = Room.get(id) ?? fail(404, "no such room")
    let dn = parse_ymd(date) ?? fail(400, "date must look like 2031-05-20")
    let items = [b for b in Booking.all(room_id=id) if b.day == dn]
    items.sort(key=b => b.start_m)
    let rows = [screen_row(b) for b in items]
    return html"<!doctype html><html><head><meta charset=utf-8><title>{room.name}</title></head><body><h1>{room.name}</h1><p>{date}</p><table>{rows}</table></body></html>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```