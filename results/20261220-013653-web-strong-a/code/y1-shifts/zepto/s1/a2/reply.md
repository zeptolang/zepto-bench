The test expects an unknown skill in the filter to be rejected with 400. The `skill` query parameter was a plain `str`, so any value was accepted. I now check it by hand: an empty value means no filter, and any other value must be `bar`, `kitchen` or `till`.

```zepto
# Shift plan for a cafe: managers publish shifts, employees take them or pass them on.
# Times are stored as minutes since 1970-01-01 (no time zones), days as day numbers.

table Person { username: str unique, pw_hash: str, role: str, skills: [str], active: bool }
table Session { hash: str unique, person_id: int }
table Shift { start_min: int, end_min: int, skill: str, places: int, published: bool }
table Assignment { shift_id: int, person_id: int }
table Offer { shift_id: int, from_id: int, to_id: int?, status: str }

struct LoginIn {
    username: str
    password: str
}

struct LoginOut { token: str, role: str }

struct PersonIn {
    username: str(3..30, "[A-Za-z0-9]+")
    password: str(8..100)
    role: str("manager" | "employee")
    skills: [str("bar" | "kitchen" | "till")] = []
}

struct ActiveIn { active: bool }

struct ShiftIn {
    start: str
    end: str
    skill: str("bar" | "kitchen" | "till")
    places: int(1..20)
}

struct PersonOut { id: int, username: str, role: str, skills: [str], active: bool }

struct ShiftOut { id: int, start: str, end: str, skill: str, places: int, published: bool, people: [str] }

struct HoursOut { username: str, shifts: int, hours: float }

# ---------- calendar helpers (days since 1970-01-01, proleptic Gregorian) ----------

fn days_from_civil(y: int, m: int, d: int) -> int {
    let yy = y
    if m <= 2 { yy = y - 1 }
    let era = yy // 400
    let yoe = yy - era * 400
    let mp = if m > 2 { m - 3 } else { m + 9 }
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
}

fn civil_from_days(z: int) -> (int, int, int) {
    let zz = z + 719468
    let era = zz // 146097
    let doe = zz - era * 146097
    let yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    let doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    let mp = (5 * doy + 2) // 153
    let d = doy - (153 * mp + 2) // 5 + 1
    let m = if mp < 10 { mp + 3 } else { mp - 9 }
    let y = yoe + era * 400
    if m <= 2 { y = y + 1 }
    return (y, m, d)
}

# "2031-05-20" -> day number, or none if it is not a real date
fn parse_day(s: str) -> int? {
    if len(s) != 10 { return none }
    if s[4] != "-" or s[7] != "-" { return none }
    let a = s[0:4]
    let b = s[5:7]
    let c = s[8:10]
    if not a.isdigit() or not b.isdigit() or not c.isdigit() { return none }
    let y = int(a)
    let mo = int(b)
    let d = int(c)
    if mo < 1 or mo > 12 or d < 1 or d > 31 { return none }
    let n = days_from_civil(y, mo, d)
    let y2, m2, d2 = civil_from_days(n)
    if y2 != y or m2 != mo or d2 != d { return none }
    return n
}

# "2031-05-20T09:30" -> minutes since epoch, or none
fn parse_time(s: str) -> int? {
    if len(s) != 16 { return none }
    if s[10] != "T" or s[13] != ":" { return none }
    let day = parse_day(s[0:10])
    if day == none { return none }
    let hh_s = s[11:13]
    let mi_s = s[14:16]
    if not hh_s.isdigit() or not mi_s.isdigit() { return none }
    let hh = int(hh_s)
    let mi = int(mi_s)
    if hh > 23 or mi > 59 { return none }
    let dn = day!
    return dn * 1440 + hh * 60 + mi
}

fn fmt_day(n: int) -> str {
    let y, mo, d = civil_from_days(n)
    return f"{y:04d}-{mo:02d}-{d:02d}"
}

fn fmt_time(m: int) -> str {
    let rem = m % 1440
    let hh = rem // 60
    let mi = rem % 60
    return fmt_day(m // 1440) + "T" + f"{hh:02d}:{mi:02d}"
}

# Monday of the week that contains the day (Monday = 0 weekday)
fn week_start(day: int) -> int {
    return day - (day + 3) % 7
}

# ---------- people and sessions ----------

fn ensure_admin() {
    if Person.find(username="admin") == none {
        let pw = env("ADMIN_PASSWORD") ?? "admin-password-change-me"
        Person.add(username="admin", pw_hash=hash_password(pw), role="manager", skills=[], active=true)
    }
}

fn authed(req: Request) -> Person {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    let p = Person.get(s.person_id) ?? fail(401, "log in first")
    if not p.active { fail(401, "log in first") }
    return p
}

fn need_manager(req: Request) -> Person {
    let p = authed(req)
    if p.role != "manager" { fail(403, "managers only") }
    return p
}

fn need_employee(req: Request) -> Person {
    let p = authed(req)
    if p.role != "employee" { fail(403, "employees only") }
    return p
}

fn person_out(p: Person) -> PersonOut {
    return PersonOut(p.id, p.username, p.role, p.skills, p.active)
}

fn has_skill(p: Person, skill: str) -> bool {
    return skill in p.skills
}

# Removes sessions, shift places and open offers of a deactivated person.
fn cancel_person(pid: int) {
    for s in Session.all(person_id=pid) {
        s.delete()
    }
    for a in Assignment.all(person_id=pid) {
        a.delete()
    }
    for o in Offer.all(from_id=pid) {
        if o.status == "open" { o.delete() }
    }
    for o in Offer.all(to_id=pid) {
        if o.status == "open" { o.delete() }
    }
}

# ---------- shifts ----------

fn shift_out(s: Shift) -> ShiftOut {
    let names: [str] = []
    for a in Assignment.all(shift_id=s.id) {
        let p = Person.get(a.person_id)!
        names.append(p.username)
    }
    names.sort()
    return ShiftOut(s.id, fmt_time(s.start_min), fmt_time(s.end_min), s.skill, s.places, s.published, names)
}

# Returns "" if the person may work from start to end, else the reason.
fn clash(pid: int, start: int, end: int) -> str {
    let hours = end - start
    let week = week_start(start // 1440)
    for a in Assignment.all(person_id=pid) {
        let other = Shift.get(a.shift_id)!
        if other.start_min < end + 480 and start < other.end_min + 480 {
            return "less than 8 hours between two shifts"
        }
        if week_start(other.start_min // 1440) == week {
            hours += other.end_min - other.start_min
        }
    }
    if hours > 2400 { return "more than 40 hours in one week" }
    return ""
}

# ---------- offers ----------

fn jq(s: str) -> str {
    return "\"" + s + "\""
}

fn offer_json(o: Offer) -> str {
    let maker = Person.get(o.from_id)!
    let to_part = "null"
    if o.to_id != none {
        let target = Person.get(o.to_id!)!
        to_part = jq(target.username)
    }
    let body = "{" + jq("id") + ": " + str(o.id)
    body = body + ", " + jq("shift_id") + ": " + str(o.shift_id)
    body = body + ", " + jq("from") + ": " + jq(maker.username)
    body = body + ", " + jq("to") + ": " + to_part
    body = body + ", " + jq("status") + ": " + jq(o.status) + "}"
    return body
}

fn visible(o: Offer, me: Person) -> bool {
    return o.from_id == me.id or o.to_id == none or o.to_id == me.id
}

fn parse_body(text: str) -> Json {
    let result: Json = JNull
    try {
        result = parse_json(text)
    } catch e {
        fail(400, "the body must be JSON")
    }
    return result
}

# The "to" username of an offer body; "" means everybody.
fn offer_target(req: Request) -> str {
    let text = req.text()
    if text.strip() == "" { return "" }
    let j = parse_body(text)
    let value = match j {
        JMap(items) => items.get("to") ?? JNull
        _ => fail(400, "the body must be a JSON object")
    }
    return match value {
        JNull => ""
        JStr(s) => {
            if s == "" { fail(400, "to must be a username") }
            s
        }
        _ => fail(400, "to must be a username")
    }
}

# ---------- routes ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/login" (body: LoginIn) -> LoginOut {
    ensure_admin()
    let p = Person.find(username=body.username)
    if p == none { fail(401, "wrong name or password") }
    if not p.active { fail(401, "wrong name or password") }
    if not check_password(body.password, p.pw_hash) { fail(401, "wrong name or password") }
    let token = random_token()
    Session.add(hash=sha256(token), person_id=p.id)
    return LoginOut(token, p.role)
}

route POST "/logout" (p: Person = authed, req: Request) {
    let s = Session.find(hash=sha256(req.bearer()))
    if s != none { s.delete() }
}

route POST "/people" (boss: Person = need_manager, body: PersonIn) -> 201 PersonOut {
    if Person.find(username=body.username) != none { fail(409, "this name is taken") }
    let sk = sorted(set(body.skills))
    let p = Person.add(username=body.username, pw_hash=hash_password(body.password), role=body.role, skills=sk, active=true)
    return person_out(p)
}

route GET "/people" (boss: Person = need_manager) -> [PersonOut] {
    let ps = [p for p in Person]
    ps.sort(key=p => p.username)
    return [person_out(p) for p in ps]
}

route PATCH "/people/{id}" (boss: Person = need_manager, id: int, body: ActiveIn) -> PersonOut {
    let p = Person.get(id)
    if p == none { fail(404, "no such person") }
    if body.active == p.active { return person_out(p) }
    if not body.active and p.role == "manager" {
        let managers = len([m for m in Person if m.role == "manager" and m.active])
        if managers <= 1 { fail(409, "the last active manager cannot be deactivated") }
    }
    p.active = body.active
    if not body.active { cancel_person(p.id) }
    return person_out(p)
}

route POST "/shifts" (boss: Person = need_manager, body: ShiftIn) -> 201 ShiftOut {
    let s = parse_time(body.start)
    let e = parse_time(body.end)
    if s == none or e == none { fail(400, "times look like 2031-05-20T09:30") }
    let a = s!
    let b = e!
    if a % 15 != 0 or b % 15 != 0 { fail(400, "times must be full quarters of an hour") }
    let d = b - a
    if d < 60 or d > 720 { fail(400, "a shift lasts 1 to 12 hours") }
    let sh = Shift.add(start_min=a, end_min=b, skill=body.skill, places=body.places, published=false)
    return shift_out(sh)
}

route POST "/shifts/{id}/publish" (boss: Person = need_manager, id: int) -> ShiftOut {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    s.published = true
    return shift_out(s)
}

route DELETE "/shifts/{id}" (boss: Person = need_manager, id: int) {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    for a in Assignment.all(shift_id=id) {
        a.delete()
    }
    for o in Offer.all(shift_id=id) {
        o.delete()
    }
    s.delete()
}

route GET "/shifts/{id}" (me: Person = authed, id: int) -> ShiftOut {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if me.role == "employee" and not s.published { fail(404, "no such shift") }
    return shift_out(s)
}

route GET "/shifts" (me: Person = authed, from: str = "", to: str = "", skill: str = "", free: bool = false, mine: bool = false, sort: str("start" | "-start") = "start") -> [ShiftOut] {
    let lo = -100000000
    let hi = 100000000
    if from != "" { lo = parse_day(from) ?? fail(400, "from must be a day like 2031-05-20") }
    if to != "" { hi = parse_day(to) ?? fail(400, "to must be a day like 2031-05-20") }
    if skill != "" and skill != "bar" and skill != "kitchen" and skill != "till" {
        fail(400, "skill must be bar, kitchen or till")
    }
    let found: [Shift] = []
    for s in Shift {
        if me.role == "employee" and not s.published { continue }
        let day = s.start_min // 1440
        if day < lo or day > hi { continue }
        if skill != "" and s.skill != skill { continue }
        if free and len(Assignment.all(shift_id=s.id)) >= s.places { continue }
        if mine and Assignment.find(shift_id=s.id, person_id=me.id) == none { continue }
        found.append(s)
    }
    found.sort(key=s => (s.start_min, s.id), reverse=(sort == "-start"))
    return [shift_out(s) for s in found]
}

route POST "/shifts/{id}/take" (me: Person = need_employee, id: int) -> ShiftOut {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    if not has_skill(me, s.skill) { fail(403, "you lack the skill for this shift") }
    if Assignment.find(shift_id=id, person_id=me.id) != none { fail(409, "you already work in this shift") }
    if len(Assignment.all(shift_id=id)) >= s.places { fail(409, "no free place") }
    let why = clash(me.id, s.start_min, s.end_min)
    if why != "" { fail(409, why) }
    Assignment.add(shift_id=id, person_id=me.id)
    return shift_out(s)
}

route GET "/hours" (boss: Person = need_manager, week: str) -> [HoursOut] {
    let day = parse_day(week) ?? fail(400, "week must be a day like 2031-05-20")
    let ws = week_start(day)
    let people = [p for p in Person if p.role == "employee" and p.active]
    people.sort(key=p => p.username)
    let out: [HoursOut] = []
    for p in people {
        let count = 0
        let minutes = 0
        for a in Assignment.all(person_id=p.id) {
            let s = Shift.get(a.shift_id)!
            let d = s.start_min // 1440
            if d >= ws and d < ws + 7 {
                count += 1
                minutes += s.end_min - s.start_min
            }
        }
        out.append(HoursOut(p.username, count, float(minutes) / 60.0))
    }
    return out
}

route POST "/shifts/{id}/offer" (me: Person = need_employee, id: int, req: Request) -> Response {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    let to_name = offer_target(req)
    let tid: int? = none
    if to_name != "" {
        let t = Person.find(username=to_name) ?? fail(400, "no such employee")
        if not t.active or t.role != "employee" or t.id == me.id { fail(400, "no such employee") }
        tid = t.id
    }
    if Assignment.find(shift_id=id, person_id=me.id) == none { fail(409, "you are not in this shift") }
    for o in Offer.all(shift_id=id) {
        if o.from_id == me.id and o.status == "open" { fail(409, "you already have an open offer for this shift") }
    }
    let o = Offer.add(shift_id=id, from_id=me.id, to_id=tid, status="open")
    return Response(offer_json(o), status=201, type="application/json")
}

route GET "/offers" (me: Person = need_employee) -> Response {
    let parts: [str] = []
    for o in Offer {
        if o.status == "open" and visible(o, me) {
            parts.append(offer_json(o))
        }
    }
    return Response("[" + ", ".join(parts) + "]", type="application/json")
}

route POST "/offers/{id}/accept" (me: Person = need_employee, id: int) -> Response {
    let o = Offer.get(id) ?? fail(404, "no such offer")
    if not visible(o, me) { fail(404, "no such offer") }
    if o.from_id == me.id { fail(409, "this is your own offer") }
    if o.status != "open" { fail(409, "this offer is not open") }
    let s = Shift.get(o.shift_id) ?? fail(404, "no such shift")
    if not has_skill(me, s.skill) { fail(403, "you lack the skill for this shift") }
    if Assignment.find(shift_id=s.id, person_id=me.id) != none { fail(409, "you already work in this shift") }
    let maker = Assignment.find(shift_id=s.id, person_id=o.from_id)
    let others = len(Assignment.all(shift_id=s.id))
    if maker != none { others -= 1 }
    if others >= s.places { fail(409, "no free place") }
    let why = clash(me.id, s.start_min, s.end_min)
    if why != "" { fail(409, why) }
    if maker != none { maker.delete() }
    o.status = "accepted"
    for x in Offer.all(shift_id=s.id) {
        if x.from_id == o.from_id and x.status == "open" { x.delete() }
    }
    Assignment.add(shift_id=s.id, person_id=me.id)
    return Response(offer_json(o), type="application/json")
}

route DELETE "/offers/{id}" (me: Person = need_employee, id: int) {
    let o = Offer.get(id) ?? fail(404, "no such offer")
    if not visible(o, me) { fail(404, "no such offer") }
    if o.from_id != me.id { fail(403, "only the maker can remove this offer") }
    if o.status != "open" { fail(409, "this offer is not open") }
    o.delete()
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```