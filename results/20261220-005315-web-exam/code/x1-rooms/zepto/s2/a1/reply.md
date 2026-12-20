```zepto
# Meeting rooms service: users book rooms, a manager maintains rooms,
# and a public screen page per room shows the day's bookings.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Room { name: str unique, capacity: int }
table Booking { room_id: int, user_id: int, booked_by: str, start: str, end: str, title: str, private: bool }

struct NewUser { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Creds { username: str, password: str }
struct NewRoom { name: str(1..60), capacity: int(1..500) }
struct NewBooking { start: str, end: str, title: str(1..100), private: bool = false, weeks: int(1..12) = 1 }
struct Changes { start: str, end: str, title: str(1..100), private: bool }

struct UserOut { id: int, username: str }
struct TokenOut { token: str }
struct RoomOut { id: int, name: str, capacity: int }
struct BookingOut { id: int, room_id: int, start: str, end: str, title: str, private: bool, booked_by: str }

fn days_in_month(y: int, m: int) -> int {
    if m == 2 {
        if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn date_ok(d: str) -> bool {
    if len(d) != 10 { return false }
    if d[4] != "-" or d[7] != "-" { return false }
    if not (d[0:4].isdigit() and d[5:7].isdigit() and d[8:10].isdigit()) { return false }
    let y = int(d[0:4])
    let mo = int(d[5:7])
    let dd = int(d[8:10])
    if mo < 1 or mo > 12 { return false }
    return dd >= 1 and dd <= days_in_month(y, mo)
}

fn stamp_ok(s: str) -> bool {
    if len(s) != 16 { return false }
    if s[10] != "T" or s[13] != ":" { return false }
    if not date_ok(s[0:10]) { return false }
    if not (s[11:13].isdigit() and s[14:16].isdigit()) { return false }
    return int(s[11:13]) < 24 and int(s[14:16]) < 60
}

fn need_date(d: str) {
    if not date_ok(d) { fail(400, "date must look like 2031-05-20") }
}

fn clock(s: str) -> int {
    return int(s[11:13]) * 60 + int(s[14:16])
}

fn span_minutes(start: str, end: str) -> int {
    if not stamp_ok(start) or not stamp_ok(end) { fail(400, "start and end must look like 2031-05-20T09:30") }
    if start[0:10] != end[0:10] { fail(400, "a booking must start and end on the same day") }
    let a = clock(start)
    let b = clock(end)
    if a % 15 != 0 or b % 15 != 0 { fail(400, "times must be full quarter hours") }
    if a < 420 or b > 1200 { fail(400, "bookings are possible from 07:00 to 20:00") }
    if b - a < 15 or b - a > 240 { fail(400, "a booking lasts 15 minutes to 4 hours") }
    return b - a
}

fn add_week(s: str) -> str {
    let y = int(s[0:4])
    let mo = int(s[5:7])
    let d = int(s[8:10])
    for _ in range(7) {
        d += 1
        if d > days_in_month(y, mo) {
            d = 1
            mo += 1
            if mo > 12 {
                mo = 1
                y += 1
            }
        }
    }
    let hm = s[11:16]
    return f"{y:04d}-{mo:02d}-{d:02d}T{hm}"
}

fn check_admin(req: Request) -> bool {
    let want = env("ADMIN_KEY") ?? ""
    let got = req.header("X-Admin-Key") ?? ""
    if want == "" or got != want { fail(403, "the manager key is needed") }
    return true
}

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

fn room_out(r: Room) -> RoomOut {
    return RoomOut(id=r.id, name=r.name, capacity=r.capacity)
}

fn shown_title(b: Booking, viewer: int) -> str {
    if b.private and b.user_id != viewer { return "Private" }
    return b.title
}

fn booking_out(b: Booking, viewer: int) -> BookingOut {
    return BookingOut(id=b.id, room_id=b.room_id, start=b.start, end=b.end, title=shown_title(b, viewer), private=b.private, booked_by=b.booked_by)
}

# Fails with 409 if the room is busy, or the user would exceed 6 hours on that day.
# The booking with id `skip` is ignored (used when changing a booking).
fn check_slot(room_id: int, user_id: int, start: str, end: str, skip: int) {
    for b in Booking.all(room_id=room_id) {
        if b.id != skip and b.start < end and b.end > start {
            fail(409, "the room is already booked at this time")
        }
    }
    let total = clock(end) - clock(start)
    for b in Booking.all(user_id=user_id) {
        if b.id != skip and b.start[0:10] == start[0:10] {
            total += clock(b.end) - clock(b.start)
        }
    }
    if total > 360 {
        fail(409, "more than 6 hours of bookings on one day")
    }
}

fn day_bookings(room_id: int, date: str) -> [Booking] {
    let found = [b for b in Booking.all(room_id=room_id) if b.start[0:10] == date]
    found.sort(key=b => b.start)
    return found
}

fn room_free(room_id: int, a: str, b: str) -> bool {
    for x in Booking.all(room_id=room_id) {
        if x.start < b and x.end > a { return false }
    }
    return true
}

fn screen_row(b: Booking) -> Html {
    let t_from = b.start[11:16]
    let t_to = b.end[11:16]
    let title = shown_title(b, -1)
    return html"<tr><td>{t_from}</td><td>{t_to}</td><td>{title}</td><td>{b.booked_by}</td></tr>"
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (body: NewUser) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(id=u.id, username=u.username)
}

route POST "/login" (body: Creds) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(), user_id=u.id)
    return TokenOut(token=s.token)
}

route POST "/logout" (req: Request, me: User = auth) {
    let s = Session.find(token=req.bearer())
    if s != none { s.delete() }
}

route POST "/rooms" (req: Request, ok: bool = check_admin, body: NewRoom) -> 201 RoomOut {
    if Room.find(name=body.name) != none { fail(409, "this room name is taken") }
    let r = Room.add(name=body.name, capacity=body.capacity)
    return room_out(r)
}

route GET "/rooms" (me: User = auth, people: str = "", free_from: str = "", free_to: str = "") -> [RoomOut] {
    let min_cap = 1
    if people != "" {
        let n = parse_int(people)
        if n == none or n! < 1 or n! > 500 { fail(400, "people must be a number from 1 to 500") }
        min_cap = n!
    }
    if (free_from == "") != (free_to == "") { fail(400, "give free_from and free_to together") }
    let window = free_from != ""
    if window {
        if not stamp_ok(free_from) or not stamp_ok(free_to) { fail(400, "free_from and free_to must look like 2031-05-20T09:30") }
        if free_from >= free_to { fail(400, "free_from must be before free_to") }
    }
    let rooms = [r for r in Room]
    rooms.sort(key=r => r.name)
    let out: [RoomOut] = []
    for r in rooms {
        if r.capacity < min_cap { continue }
        if window and not room_free(r.id, free_from, free_to) { continue }
        out.append(room_out(r))
    }
    return out
}

route DELETE "/rooms/{id}" (req: Request, ok: bool = check_admin, id: int) {
    let r = Room.get(id) ?? fail(404, "no such room")
    for b in Booking.all(room_id=id) { b.delete() }
    r.delete()
}

route POST "/rooms/{id}/bookings" (me: User = auth, id: int, body: NewBooking) -> 201 [BookingOut] {
    if Room.get(id) == none { fail(404, "no such room") }
    span_minutes(body.start, body.end)
    let starts: [str] = []
    let ends: [str] = []
    let s = body.start
    let e = body.end
    for k in range(body.weeks) {
        if k > 0 {
            s = add_week(s)
            e = add_week(e)
        }
        starts.append(s)
        ends.append(e)
    }
    for i in range(len(starts)) {
        check_slot(id, me.id, starts[i], ends[i], -1)
    }
    let out: [BookingOut] = []
    for i in range(len(starts)) {
        let row = Booking.add(room_id=id, user_id=me.id, booked_by=me.username, start=starts[i], end=ends[i], title=body.title, private=body.private)
        out.append(booking_out(row, me.id))
    }
    return out
}

route GET "/rooms/{id}/bookings" (me: User = auth, id: int, date: str) -> [BookingOut] {
    if Room.get(id) == none { fail(404, "no such room") }
    need_date(date)
    return [booking_out(b, me.id) for b in day_bookings(id, date)]
}

route GET "/bookings" (me: User = auth, sort: str = "start", q: str = "") -> [BookingOut] {
    if sort != "start" and sort != "-start" and sort != "title" {
        fail(400, "sort must be start, -start or title")
    }
    let needle = q.lower()
    let found: [Booking] = []
    for b in Booking.all(user_id=me.id) {
        if needle == "" or needle in b.title.lower() { found.append(b) }
    }
    if sort == "title" {
        found.sort(key=b => (b.title, b.start))
    } elif sort == "-start" {
        found.sort(key=b => b.start, reverse=true)
    } else {
        found.sort(key=b => b.start)
    }
    return [booking_out(b, me.id) for b in found]
}

route PATCH "/bookings/{id}" (me: User = auth, id: int, body: partial Changes) -> BookingOut {
    let b = Booking.get(id) ?? fail(404, "no such booking")
    if b.user_id != me.id { fail(403, "this booking is not yours") }
    let start = b.start
    let end = b.end
    let title = b.title
    let priv = b.private
    if body.has("start") { start = body.start }
    if body.has("end") { end = body.end }
    if body.has("title") { title = body.title }
    if body.has("private") { priv = body.private }
    span_minutes(start, end)
    check_slot(b.room_id, me.id, start, end, b.id)
    b.start = start
    b.end = end
    b.title = title
    b.private = priv
    return booking_out(b, me.id)
}

route DELETE "/bookings/{id}" (me: User = auth, id: int) {
    let b = Booking.get(id) ?? fail(404, "no such booking")
    if b.user_id != me.id { fail(403, "this booking is not yours") }
    b.delete()
}

route GET "/rooms/{id}/screen" (id: int, date: str) -> Html {
    let room = Room.get(id) ?? fail(404, "no such room")
    need_date(date)
    let rows = [screen_row(b) for b in day_bookings(id, date)]
    return html"<!doctype html><title>{room.name}</title><h1>{room.name}</h1><p>{date}</p><table>{rows}</table>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```