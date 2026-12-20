```zepto
# Shift plan for a café: managers create shifts, employees take them or pass them on.

table Person {
    username: str unique
    password: str
    role: str
    skills: [str]
    active: bool = true
}

table Session {
    hash: str unique
    person_id: int
}

table Shift {
    start: str
    end: str
    smin: int
    emin: int
    skill: str
    places: int
    published: bool = false
    people: [str] = []
}

table Offer {
    shift_id: int
    from_user: str
    to_user: str?
    status: str
}

struct LoginIn { username: str, password: str }
struct LoginOut { token: str, role: str }
struct PersonIn { username: str(3..30, "[A-Za-z0-9]+"), password: str(8..100), role: str("manager" | "employee"), skills: [str("bar" | "kitchen" | "till")] = [] }
struct PersonOut { id: int, username: str, role: str, skills: [str], active: bool }
struct PatchPerson { active: bool }
struct ShiftIn { start: str, end: str, skill: str("bar" | "kitchen" | "till"), places: int(1..20) }
struct ShiftOut { id: int, start: str, end: str, skill: str, places: int, published: bool, people: [str] }
struct OfferIn { to: str? }
struct HoursOut { username: str, shifts: int, hours: float }

# ---------- dates: days are counted from 1970-01-01, minutes from the same origin ----------

fn is_leap(y: int) -> bool {
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
}

fn days_in_month(y: int, m: int) -> int {
    if m == 2 {
        if is_leap(y) { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn day_number(y0: int, m: int, d: int) -> int {
    let y = y0
    if m <= 2 { y = y - 1 }
    let era = y // 400
    let yoe = y - era * 400
    let mp = (m + 9) % 12
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
}

# First day (day number) of the Monday-to-Sunday week that contains the given day.
fn monday_of(day: int) -> int {
    return day - (day + 3) % 7
}

fn parse_day_num(s: str) -> int? {
    if len(s) != 10 or s[4] != "-" or s[7] != "-" { return none }
    if not s[0:4].isdigit() or not s[5:7].isdigit() or not s[8:10].isdigit() { return none }
    let y = int(s[0:4])
    let m = int(s[5:7])
    let d = int(s[8:10])
    if m < 1 or m > 12 { return none }
    if d < 1 or d > days_in_month(y, m) { return none }
    return day_number(y, m, d)
}

# "2031-05-20T09:30" -> minutes, only at full quarters of an hour.
fn parse_minutes(s: str) -> int? {
    if len(s) != 16 or s[10] != "T" or s[13] != ":" { return none }
    let day = parse_day_num(s[0:10])
    if day == none { return none }
    if not s[11:13].isdigit() or not s[14:16].isdigit() { return none }
    let hh = int(s[11:13])
    let mm = int(s[14:16])
    if hh > 23 or mm > 59 or mm % 15 != 0 { return none }
    return day! * 1440 + hh * 60 + mm
}

# ---------- query parameters (read from the raw url) ----------

fn query_map(req: Request) -> {str: str} {
    let out: {str: str} = {}
    let url = req.url
    let pos = url.find("?")
    if pos < 0 { return out }
    for part in url[pos + 1:len(url)].split("&") {
        let kv = part.split("=")
        if len(kv) == 2 { out[kv[0]] = kv[1] }
    }
    return out
}

fn opt_day(q: {str: str}, key: str, dflt: int) -> int {
    let v = q.get(key, "")
    if v == "" { return dflt }
    return parse_day_num(v) ?? fail(400, key + " must be a day like 2031-05-20")
}

fn flag(q: {str: str}, key: str) -> bool {
    let v = q.get(key, "false")
    if v != "true" and v != "false" { fail(400, key + " must be true or false") }
    return v == "true"
}

# ---------- people and sessions ----------

fn ensure_admin() {
    if Person.find(username="admin") == none {
        let pw = env("ADMIN_PASSWORD") ?? ""
        Person.add(username="admin", password=hash_password(pw), role="manager", skills=[], active=true)
    }
}

fn current(req: Request) -> Person {
    ensure_admin()
    let s = Session.find(hash=sha256(req.bearer())) ?? fail(401, "log in first")
    let p = Person.get(s.person_id) ?? fail(401, "log in first")
    if not p.active { fail(401, "log in first") }
    return p
}

fn as_any(req: Request) -> Person {
    return current(req)
}

fn as_manager(req: Request) -> Person {
    let p = current(req)
    if p.role != "manager" { fail(403, "managers only") }
    return p
}

fn as_employee(req: Request) -> Person {
    let p = current(req)
    if p.role != "employee" { fail(403, "employees only") }
    return p
}

fn clean_skills(xs: [str]) -> [str] {
    let out: [str] = []
    for sk in ["bar", "kitchen", "till"] {
        if sk in xs { out.append(sk) }
    }
    return out
}

fn person_out(p: Person) -> PersonOut {
    return PersonOut(p.id, p.username, p.role, p.skills, p.active)
}

fn count_active_managers() -> int {
    let n = 0
    for p in Person {
        if p.role == "manager" and p.active { n += 1 }
    }
    return n
}

fn deactivate(p: Person) {
    p.active = false
    for x in Session.all(person_id=p.id) { x.delete() }
    let affected = [s for s in Shift if p.username in s.people]
    for s in affected { s.people.remove(p.username) }
    let dead_offers = [o for o in Offer if o.status == "open" and (o.from_user == p.username or o.to_user == p.username)]
    for o in dead_offers { o.delete() }
}

# ---------- shifts ----------

fn shift_out(s: Shift) -> ShiftOut {
    return ShiftOut(s.id, s.start, s.end, s.skill, s.places, s.published, s.people)
}

# Checks whether the person may take a place in the shift (the place is free right now).
fn check_can_take(me: Person, s: Shift) {
    if s.skill not in me.skills { fail(403, "you do not have the skill " + s.skill) }
    if me.username in s.people { fail(409, "you already work in this shift") }
    if len(s.people) >= s.places { fail(409, "no place is free") }
    let ws = monday_of(s.smin // 1440)
    let minutes = s.emin - s.smin
    for other in Shift {
        if other.id == s.id or me.username not in other.people { continue }
        if not (s.smin >= other.emin + 480 or other.smin >= s.emin + 480) {
            fail(409, "less than 8 hours between two of your shifts")
        }
        let d = other.smin // 1440
        if d >= ws and d < ws + 7 { minutes += other.emin - other.smin }
    }
    if minutes > 2400 { fail(409, "more than 40 hours in one week") }
}

fn take_place(me: Person, s: Shift) {
    check_can_take(me, s)
    s.people.append(me.username)
    s.people.sort()
}

# ---------- offers ----------

fn offer_visible(me: Person, o: Offer) -> bool {
    if o.from_user == me.username { return true }
    if o.to_user == none { return true }
    return o.to_user == me.username
}

fn offer_json(o: Offer) -> str {
    let to_text = "null"
    if o.to_user != none { to_text = "\"" + (o.to_user ?? "") + "\"" }
    return "{\"id\": " + str(o.id) + ", \"shift_id\": " + str(o.shift_id) + ", \"from\": \"" + o.from_user + "\", \"to\": " + to_text + ", \"status\": \"" + o.status + "\"}"
}

# The optional "to" of an offer body; an empty body means everybody.
fn offer_target(req: Request) -> str? {
    let txt = req.text().strip()
    if txt == "" { return none }
    let target: str? = none
    try {
        let b: OfferIn = parse_json(txt)
        target = b.to
    } catch e {
        fail(400, "the body must be JSON like {\"to\": \"anna\"}")
    }
    return target
}

# ---------- routes ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/login" (body: LoginIn) -> LoginOut {
    ensure_admin()
    let p = Person.find(username=body.username) ?? fail(401, "wrong username or password")
    if not p.active or not check_password(body.password, p.password) {
        fail(401, "wrong username or password")
    }
    let token = random_token()
    Session.add(hash=sha256(token), person_id=p.id)
    return LoginOut(token, p.role)
}

route POST "/logout" (req: Request) {
    let s = Session.find(hash=sha256(req.bearer())) ?? fail(401, "log in first")
    s.delete()
}

route POST "/people" (me: Person = as_manager, body: PersonIn) -> 201 PersonOut {
    if Person.find(username=body.username) != none { fail(409, "this username is taken") }
    let p = Person.add(username=body.username, password=hash_password(body.password), role=body.role, skills=clean_skills(body.skills), active=true)
    return person_out(p)
}

route GET "/people" (me: Person = as_manager) -> [PersonOut] {
    let ps = [p for p in Person]
    ps.sort(key=p => p.username)
    return [person_out(p) for p in ps]
}

route PATCH "/people/{id}" (me: Person = as_manager, id: int, body: PatchPerson) -> PersonOut {
    let p = Person.get(id) ?? fail(404, "no such person")
    if body.active {
        p.active = true
    } elif p.active {
        if p.role == "manager" and count_active_managers() <= 1 {
            fail(409, "the last active manager cannot be deactivated")
        }
        deactivate(p)
    }
    return person_out(p)
}

route POST "/shifts" (me: Person = as_manager, body: ShiftIn) -> 201 ShiftOut {
    let a = parse_minutes(body.start) ?? fail(400, "start must look like 2031-05-20T09:30, at a full quarter hour")
    let b = parse_minutes(body.end) ?? fail(400, "end must look like 2031-05-20T09:30, at a full quarter hour")
    let dur = b - a
    if dur < 60 or dur > 720 { fail(400, "a shift lasts 1 to 12 hours") }
    let s = Shift.add(start=body.start, end=body.end, smin=a, emin=b, skill=body.skill, places=body.places, published=false, people=[])
    return shift_out(s)
}

route POST "/shifts/{id}/publish" (me: Person = as_manager, id: int) -> ShiftOut {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    s.published = true
    return shift_out(s)
}

route DELETE "/shifts/{id}" (me: Person = as_manager, id: int) {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    for o in Offer.all(shift_id=id) { o.delete() }
    s.delete()
}

route GET "/shifts/{id}" (me: Person = as_any, id: int) -> ShiftOut {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if me.role == "employee" and not s.published { fail(404, "no such shift") }
    return shift_out(s)
}

route GET "/shifts" (me: Person = as_any, req: Request) -> [ShiftOut] {
    let q = query_map(req)
    let from_day = opt_day(q, "from", -100000000)
    let to_day = opt_day(q, "to", 100000000)
    let skill = q.get("skill", "")
    if skill != "" and skill not in ["bar", "kitchen", "till"] {
        fail(400, "skill must be bar, kitchen or till")
    }
    let only_free = flag(q, "free")
    let only_mine = flag(q, "mine")
    let order = q.get("sort", "start")
    if order != "start" and order != "-start" { fail(400, "sort must be start or -start") }
    let found: [Shift] = []
    for s in Shift {
        if me.role == "employee" and not s.published { continue }
        let day = s.smin // 1440
        if day < from_day or day > to_day { continue }
        if skill != "" and s.skill != skill { continue }
        if only_free and len(s.people) >= s.places { continue }
        if only_mine and me.username not in s.people { continue }
        found.append(s)
    }
    found.sort(key=s => s.smin)
    if order == "-start" { found.reverse() }
    return [shift_out(s) for s in found]
}

route POST "/shifts/{id}/take" (me: Person = as_employee, id: int) -> ShiftOut {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    take_place(me, s)
    return shift_out(s)
}

route GET "/hours" (me: Person = as_manager, req: Request) -> [HoursOut] {
    let q = query_map(req)
    let wd = parse_day_num(q.get("week", "")) ?? fail(400, "week must be a day like 2031-05-20")
    let ws = monday_of(wd)
    let people = [p for p in Person if p.active and p.role == "employee"]
    people.sort(key=p => p.username)
    let out: [HoursOut] = []
    for p in people {
        let n = 0
        let mins = 0
        for s in Shift {
            let d = s.smin // 1440
            if p.username in s.people and d >= ws and d < ws + 7 {
                n += 1
                mins += s.emin - s.smin
            }
        }
        out.append(HoursOut(p.username, n, mins / 60))
    }
    return out
}

route POST "/shifts/{id}/offer" (me: Person = as_employee, id: int, req: Request) -> Response {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    let target = offer_target(req)
    if target != none {
        let t = Person.find(username=target ?? "") ?? fail(400, "no such employee")
        if t.role != "employee" or not t.active or t.username == me.username {
            fail(400, "the offer must go to another active employee")
        }
    }
    if me.username not in s.people { fail(409, "you do not work in this shift") }
    let mine_open = [o for o in Offer.all(shift_id=id) if o.from_user == me.username and o.status == "open"]
    if len(mine_open) > 0 { fail(409, "you already have an open offer for this shift") }
    let o = Offer.add(shift_id=id, from_user=me.username, to_user=target, status="open")
    return Response(offer_json(o), status=201, type="application/json")
}

route GET "/offers" (me: Person = as_employee) -> Response {
    let out: [str] = []
    for o in Offer {
        if o.status == "open" and offer_visible(me, o) { out.append(offer_json(o)) }
    }
    return Response("[" + ",".join(out) + "]", status=200, type="application/json")
}

route POST "/offers/{id}/accept" (me: Person = as_employee, id: int) -> Response {
    let o = Offer.get(id) ?? fail(404, "no such offer")
    if not offer_visible(me, o) { fail(404, "no such offer") }
    if o.from_user == me.username { fail(409, "you cannot accept your own offer") }
    if o.status != "open" { fail(409, "this offer is not open") }
    let s = Shift.get(o.shift_id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    if o.from_user not in s.people { fail(409, "the offer is no longer valid") }
    s.people.remove(o.from_user)
    take_place(me, s)
    o.status = "accepted"
    return Response(offer_json(o), status=200, type="application/json")
}

route DELETE "/offers/{id}" (me: Person = as_employee, id: int) {
    let o = Offer.get(id) ?? fail(404, "no such offer")
    if not offer_visible(me, o) { fail(404, "no such offer") }
    if o.from_user != me.username { fail(403, "only the maker can withdraw this offer") }
    if o.status != "open" { fail(409, "this offer is not open") }
    o.delete()
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```