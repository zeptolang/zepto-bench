```zepto
# Shift plan: managers make shifts, employees take them or pass them on.

table Person {
    username: str unique
    password: str
    role: str
    skills: [str]
    active: bool
}

table Token {
    token_hash: str unique
    person_id: int
}

table Shift {
    begin: int
    finish: int
    skill: str
    places: int
    published: bool
    people: [str]
}

table Offer {
    shift_id: int
    maker: str
    target: str
    status: str
}

struct LoginIn { username: str, password: str }
struct NewPerson { username: str(3..30, "[A-Za-z0-9]+"), password: str(8..100), role: str("manager" | "employee"), skills: [str("bar" | "kitchen" | "till")] = [] }
struct PersonPatch { active: bool }
struct NewShift { start: str, end: str, skill: str("bar" | "kitchen" | "till"), places: int(1..20) }
struct OfferIn { to: str? }

# ---------- time: minutes since 1970-01-01, no time zones ----------

fn days_from_civil(y0: int, m: int, d: int) -> int {
    let y = if m <= 2 { y0 - 1 } else { y0 }
    let era = y // 400
    let yoe = y - era * 400
    let mp = if m > 2 { m - 3 } else { m + 9 }
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
}

fn civil_from_days(days: int) -> (int, int, int) {
    let z = days + 719468
    let era = z // 146097
    let doe = z - era * 146097
    let yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    let doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    let mp = (5 * doy + 2) // 153
    let d = doy - (153 * mp + 2) // 5 + 1
    let m = if mp < 10 { mp + 3 } else { mp - 9 }
    let y = yoe + era * 400
    let year = if m <= 2 { y + 1 } else { y }
    return (year, m, d)
}

fn is_leap(y: int) -> bool {
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
}

fn days_in_month(y: int, m: int) -> int {
    if m == 2 {
        if is_leap(y) { return 29 }
        return 28
    }
    if m == 4 or m == 6 or m == 9 or m == 11 { return 30 }
    return 31
}

fn parse_date(s: str) -> int? {
    if len(s) != 10 or s[4] != "-" or s[7] != "-" { return none }
    if not (s[0:4].isdigit() and s[5:7].isdigit() and s[8:10].isdigit()) { return none }
    let y = int(s[0:4])
    let m = int(s[5:7])
    let d = int(s[8:10])
    if m < 1 or m > 12 or d < 1 or d > days_in_month(y, m) { return none }
    return days_from_civil(y, m, d)
}

fn parse_time(s: str) -> int? {
    if len(s) != 16 or s[10] != "T" or s[13] != ":" { return none }
    let day = parse_date(s[0:10])
    if day == none { return none }
    if not (s[11:13].isdigit() and s[14:16].isdigit()) { return none }
    let h = int(s[11:13])
    let mi = int(s[14:16])
    if h > 23 or mi > 59 { return none }
    return day! * 1440 + h * 60 + mi
}

fn fmt_time(t: int) -> str {
    let y, mo, d = civil_from_days(t // 1440)
    let rem = t % 1440
    return f"{y:04d}-{mo:02d}-{d:02d}T{rem // 60:02d}:{rem % 60:02d}"
}

fn monday_of(day: int) -> int {
    return day - (day + 3) % 7
}

fn in_week(x: Shift, wk: int) -> bool {
    let d = x.begin // 1440
    return d >= wk and d < wk + 7
}

fn hours_json(mins: int) -> str {
    let w = mins // 60
    let r = mins % 60
    if r == 0 { return str(w) + ".0" }
    if r == 30 { return str(w) + ".5" }
    if r == 15 { return str(w) + ".25" }
    return str(w) + ".75"
}

# ---------- JSON output helpers ----------

fn jstr(s: str) -> str {
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
}

fn jbool(b: bool) -> str {
    if b { return "true" }
    return "false"
}

fn jobj(items: [str]) -> str {
    return "{" + ", ".join(items) + "}"
}

fn jarr(items: [str]) -> str {
    return "[" + ", ".join(items) + "]"
}

fn jkv(k: str, v: str) -> str {
    return jstr(k) + ": " + v
}

fn reply(body: str, status: int) -> Response {
    return Response(body, status=status, type="application/json")
}

fn person_json(p: Person) -> str {
    return jobj([jkv("id", str(p.id)), jkv("username", jstr(p.username)), jkv("role", jstr(p.role)), jkv("skills", jarr([jstr(x) for x in p.skills])), jkv("active", jbool(p.active))])
}

fn shift_json(s: Shift) -> str {
    return jobj([jkv("id", str(s.id)), jkv("start", jstr(fmt_time(s.begin))), jkv("end", jstr(fmt_time(s.finish))), jkv("skill", jstr(s.skill)), jkv("places", str(s.places)), jkv("published", jbool(s.published)), jkv("people", jarr([jstr(x) for x in s.people]))])
}

fn offer_json(o: Offer) -> str {
    let tgt = if o.target == "" { "null" } else { jstr(o.target) }
    return jobj([jkv("id", str(o.id)), jkv("shift_id", str(o.shift_id)), jkv("from", jstr(o.maker)), jkv("to", tgt), jkv("status", jstr(o.status))])
}

# ---------- query string (from req.url) ----------

fn query_of(req: Request) -> {str: str} {
    let out: {str: str} = {}
    let i = req.url.find("?")
    if i < 0 { return out }
    for part in req.url[i + 1:].split("&") {
        if part == "" { continue }
        let j = part.find("=")
        if j < 0 {
            out[part] = ""
        } else {
            out[part[:j]] = part[j + 1:]
        }
    }
    return out
}

fn day_query(qs: {str: str}, key: str, fallback: int) -> int {
    let v = qs.get(key)
    if v == none { return fallback }
    return parse_date(v!) ?? fail(400, key + " must be a day like 2031-05-20")
}

fn flag_query(qs: {str: str}, key: str) -> bool {
    let v = qs.get(key) ?? "false"
    if v != "true" and v != "false" { fail(400, key + " must be true or false") }
    return v == "true"
}

# ---------- people and login ----------

fn ensure_admin() {
    if Person.find(username="admin") == none {
        let pw = env("ADMIN_PASSWORD") ?? ""
        Person.add(username="admin", password=hash_password(pw), role="manager", skills=[], active=true)
    }
}

fn auth(req: Request) -> Person {
    let tok = req.bearer()
    if tok == "" { fail(401, "log in first") }
    let t = Token.find(token_hash=sha256(tok)) ?? fail(401, "log in first")
    let p = Person.get(t.person_id) ?? fail(401, "log in first")
    if not p.active { fail(401, "log in first") }
    return p
}

fn manager(req: Request) -> Person {
    let p = auth(req)
    if p.role != "manager" { fail(403, "only managers can do this") }
    return p
}

fn employee(req: Request) -> Person {
    let p = auth(req)
    if p.role != "employee" { fail(403, "only employees can do this") }
    return p
}

# ---------- shifts and offers rules ----------

fn visible_shift(me: Person, s: Shift) -> bool {
    return me.role == "manager" or s.published
}

fn offer_visible(o: Offer, me: Person) -> bool {
    return o.target == "" or o.target == me.username or o.maker == me.username
}

# Puts p into shift s if all rules allow it. Fails with 403 or 409 otherwise.
fn join_shift(p: Person, s: Shift) {
    if s.skill not in p.skills { fail(403, "you lack the skill for this shift") }
    if p.username in s.people { fail(409, "you already work in this shift") }
    if len(s.people) >= s.places { fail(409, "no place is free in this shift") }
    let mine = [x for x in Shift if p.username in x.people]
    for x in mine {
        if s.begin - x.finish < 480 and x.begin - s.finish < 480 {
            fail(409, "there must be 8 hours between two shifts")
        }
    }
    let wk = monday_of(s.begin // 1440)
    let mins = s.finish - s.begin
    for x in mine {
        if in_week(x, wk) { mins += x.finish - x.begin }
    }
    if mins > 2400 { fail(409, "more than 40 hours in a week") }
    s.people.append(p.username)
    s.people.sort()
}

# ---------- routes ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/login" (body: LoginIn) -> Response {
    ensure_admin()
    let p = Person.find(username=body.username) ?? fail(401, "wrong name or password")
    if not p.active or not check_password(body.password, p.password) {
        fail(401, "wrong name or password")
    }
    let token = random_token(length=32)
    Token.add(token_hash=sha256(token), person_id=p.id)
    return reply(jobj([jkv("token", jstr(token)), jkv("role", jstr(p.role))]), 200)
}

route POST "/logout" (me: Person = auth, req: Request) {
    for t in Token.all(token_hash=sha256(req.bearer())) {
        t.delete()
    }
}

route POST "/people" (me: Person = manager, body: NewPerson) -> Response {
    if Person.find(username=body.username) != none { fail(409, "this name is taken") }
    let p = Person.add(username=body.username, password=hash_password(body.password), role=body.role, skills=sorted(set(body.skills)), active=true)
    return reply(person_json(p), 201)
}

route GET "/people" (me: Person = manager) -> Response {
    let ps = [p for p in Person]
    ps.sort(key=p => p.username)
    return reply(jarr([person_json(p) for p in ps]), 200)
}

route PATCH "/people/{id}" (me: Person = manager, id: int, body: PersonPatch) -> Response {
    let p = Person.get(id) ?? fail(404, "no such person")
    if not body.active and p.active {
        if p.role == "manager" {
            let others = [m for m in Person if m.role == "manager" and m.active and m.id != p.id]
            if len(others) == 0 { fail(409, "the last active manager cannot be deactivated") }
        }
        for t in [x for x in Token if x.person_id == p.id] {
            t.delete()
        }
        for s in [x for x in Shift if p.username in x.people] {
            s.people.remove(p.username)
        }
        for o in [x for x in Offer if x.maker == p.username or x.target == p.username] {
            o.delete()
        }
    }
    p.active = body.active
    return reply(person_json(p), 200)
}

route POST "/shifts" (me: Person = manager, body: NewShift) -> Response {
    let a = parse_time(body.start) ?? fail(400, "start must look like 2031-05-20T09:30")
    let b = parse_time(body.end) ?? fail(400, "end must look like 2031-05-20T09:30")
    if a % 15 != 0 or b % 15 != 0 { fail(400, "times must be full quarters of an hour") }
    if b - a < 60 or b - a > 720 { fail(400, "a shift lasts 1 to 12 hours") }
    let s = Shift.add(begin=a, finish=b, skill=body.skill, places=body.places, published=false, people=[])
    return reply(shift_json(s), 201)
}

route POST "/shifts/{id}/publish" (me: Person = manager, id: int) -> Response {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    s.published = true
    return reply(shift_json(s), 200)
}

route DELETE "/shifts/{id}" (me: Person = manager, id: int) {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    for o in [x for x in Offer if x.shift_id == id] {
        o.delete()
    }
    s.delete()
}

route GET "/shifts/{id}" (me: Person = auth, id: int) -> Response {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not visible_shift(me, s) { fail(404, "no such shift") }
    return reply(shift_json(s), 200)
}

route GET "/shifts" (me: Person = auth, req: Request) -> Response {
    let qs = query_of(req)
    let first = day_query(qs, "from", -100000000)
    let last = day_query(qs, "to", 100000000)
    let skill = qs.get("skill") ?? ""
    if skill != "" and skill not in ["bar", "kitchen", "till"] { fail(400, "unknown skill") }
    let order = qs.get("sort") ?? "start"
    if order != "start" and order != "-start" { fail(400, "sort must be start or -start") }
    let desc = order == "-start"
    let only_free = flag_query(qs, "free")
    let only_mine = flag_query(qs, "mine")
    let rows = [s for s in Shift if visible_shift(me, s) and s.begin // 1440 >= first and s.begin // 1440 <= last and (skill == "" or s.skill == skill) and (not only_free or len(s.people) < s.places) and (not only_mine or me.username in s.people)]
    rows.sort(key=s => (s.begin, s.id), reverse=desc)
    return reply(jarr([shift_json(s) for s in rows]), 200)
}

route POST "/shifts/{id}/take" (me: Person = employee, id: int) -> Response {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    join_shift(me, s)
    return reply(shift_json(s), 200)
}

route GET "/hours" (me: Person = manager, req: Request) -> Response {
    let qs = query_of(req)
    let w = qs.get("week") ?? fail(400, "week is required")
    let mon = monday_of(parse_date(w) ?? fail(400, "week must be a day like 2031-05-20"))
    let emps = [p for p in Person if p.role == "employee" and p.active]
    emps.sort(key=p => p.username)
    let rows: [str] = []
    for p in emps {
        let mine = [s for s in Shift if p.username in s.people and in_week(s, mon)]
        let mins = 0
        for s in mine {
            mins += s.finish - s.begin
        }
        rows.append(jobj([jkv("username", jstr(p.username)), jkv("shifts", str(len(mine))), jkv("hours", hours_json(mins))]))
    }
    return reply(jarr(rows), 200)
}

route POST "/shifts/{id}/offer" (me: Person = employee, id: int, body: OfferIn) -> Response {
    let s = Shift.get(id) ?? fail(404, "no such shift")
    if not s.published { fail(404, "no such shift") }
    if me.username not in s.people { fail(409, "you are not in this shift") }
    let mine_open = [o for o in Offer.all(shift_id=id) if o.maker == me.username and o.status == "open"]
    if len(mine_open) > 0 { fail(409, "you already offer this shift") }
    let named = body.to != none
    let target = body.to ?? ""
    if named {
        let t = Person.find(username=target) ?? fail(400, "no such employee")
        if not t.active or t.role != "employee" or t.username == me.username {
            fail(400, "no such employee")
        }
    }
    let o = Offer.add(shift_id=id, maker=me.username, target=target, status="open")
    return reply(offer_json(o), 201)
}

route GET "/offers" (me: Person = employee) -> Response {
    let rows = [o for o in Offer if o.status == "open" and offer_visible(o, me)]
    return reply(jarr([offer_json(o) for o in rows]), 200)
}

route POST "/offers/{id}/accept" (me: Person = employee, id: int) -> Response {
    let o = Offer.get(id) ?? fail(404, "no such offer")
    if not offer_visible(o, me) { fail(404, "no such offer") }
    if o.maker == me.username { fail(409, "you cannot accept your own offer") }
    if o.status != "open" { fail(409, "this offer is not open") }
    let s = Shift.get(o.shift_id) ?? fail(409, "this offer is no longer valid")
    if o.maker not in s.people { fail(409, "this offer is no longer valid") }
    s.people.remove(o.maker)
    join_shift(me, s)
    o.status = "accepted"
    return reply(offer_json(o), 200)
}

route DELETE "/offers/{id}" (me: Person = employee, id: int) {
    let o = Offer.get(id) ?? fail(404, "no such offer")
    if not offer_visible(o, me) { fail(404, "no such offer") }
    if o.maker != me.username { fail(403, "only the maker can remove this offer") }
    if o.status != "open" { fail(409, "this offer is not open") }
    o.delete()
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```