```zepto
# Event sign-up: events with a shareable address. Guests sign up without an account.

table Event {
    slug: str unique,
    title: str,
    description: str,
    website: str?,
    starts_at: str,
    seats: int,
    listed: bool,
    host_key: str
}

table Guest {
    event_id: int,
    name: str,
    email: str,
    email_norm: str,
    seats: int,
    note: str,
    status: str,
    guest_key: str
}

struct NewEvent { title: str(1..100), description: str(..2000) = "", website: str?, starts_at: str, seats: int(1..1000), listed: bool = true }
struct NewGuest { name: str(1..60), email: str(..100), seats: int(1..5) = 1, note: str(..300) = "" }

struct EventOut { id: str, title: str, description: str, website: str?, starts_at: str, seats: int, listed: bool, seats_left: int, waiting: int }
struct EventCreated { id: str, title: str, description: str, website: str?, starts_at: str, seats: int, listed: bool, seats_left: int, waiting: int, host_key: str }
struct GuestOut { id: int, name: str, email: str, seats: int, note: str, status: str }
struct GuestCreated { id: int, name: str, email: str, seats: int, note: str, status: str, guest_key: str }

fn nchars(s: str) -> int {
    return len(list(s))
}

fn valid_email(s: str) -> bool {
    let parts = s.split("@")
    return len(parts) == 2 and parts[0].strip() != "" and parts[1].strip() != ""
}

fn valid_start(s: str) -> bool {
    if len(s) != 16 { return false }
    let shape = "dddd-dd-ddTdd:dd"
    for i in range(16) {
        let want = shape[i]
        let c = s[i]
        if want == "d" {
            if not ("0" <= c <= "9") { return false }
        } elif c != want {
            return false
        }
    }
    if parse_date(s[0:10]) == none { return false }
    return int(s[11:13]) < 24 and int(s[14:16]) < 60
}

fn check_site(s: str) {
    let ok = s.startswith("http://") or s.startswith("https://")
    if not ok or nchars(s) > 300 {
        fail(400, "website must be an http or https address of at most 300 characters")
    }
}

fn find_event(id: str) -> Event {
    return Event.find(slug=id) ?? fail(404, "no such event")
}

fn find_guest(e: Event, gid: int) -> Guest {
    let g = Guest.get(gid) ?? fail(404, "no such guest")
    if g.event_id != e.id { fail(404, "no such guest") }
    return g
}

fn require_host(e: Event, req: Request) {
    if req.bearer() != e.host_key { fail(403, "the host key is needed") }
}

fn require_guest(e: Event, g: Guest, req: Request) {
    let k = req.bearer()
    if k != g.guest_key and k != e.host_key { fail(403, "the guest key or the host key is needed") }
}

fn guests_of(e: Event) -> [Guest] {
    let rows = Guest.all(event_id=e.id)
    rows.sort(key=g => g.id)
    return rows
}

fn confirmed_seats(e: Event) -> int {
    let total = 0
    for g in Guest.all(event_id=e.id) {
        if g.status == "confirmed" { total += g.seats }
    }
    return total
}

fn seats_left(e: Event) -> int {
    return e.seats - confirmed_seats(e)
}

fn waiting_count(e: Event) -> int {
    let n = 0
    for g in Guest.all(event_id=e.id) {
        if g.status == "waiting" { n += 1 }
    }
    return n
}

# Confirms waiting guests in order of sign-up, as far as the free seats allow.
fn promote(e: Event) {
    let left = seats_left(e)
    for g in guests_of(e) {
        if g.status == "waiting" and g.seats <= left {
            g.status = "confirmed"
            left -= g.seats
        }
    }
}

fn event_out(e: Event) -> EventOut {
    return EventOut(e.slug, e.title, e.description, e.website, e.starts_at, e.seats, e.listed, seats_left(e), waiting_count(e))
}

fn guest_out(g: Guest) -> GuestOut {
    return GuestOut(g.id, g.name, g.email, g.seats, g.note, g.status)
}

# JSON helpers for partial updates, where null is an error except for website.

fn parse_body(text: str) -> Json? {
    let result: Json? = none
    try {
        let v: Json = parse_json(text)
        result = v
    } catch e {
        result = none
    }
    return result
}

fn json_object(text: str) -> {str: Json} {
    let parsed = parse_body(text)
    if parsed == none { fail(400, "the body must be JSON") }
    let items: {str: Json} = {}
    match parsed! {
        JMap(m) => { items = m }
        _ => { fail(400, "the body must be a JSON object") }
    }
    return items
}

fn text_value(v: Json, key: str, lo: int, hi: int) -> str {
    let out = ""
    match v {
        JStr(s) => { out = s }
        _ => { fail(400, f"{key} must be text") }
    }
    let n = nchars(out)
    if n < lo or n > hi { fail(400, f"{key} must be between {lo} and {hi} characters") }
    return out
}

fn int_value(v: Json, key: str, lo: int, hi: int) -> int {
    let out = 0
    match v {
        JInt(n) => { out = n }
        _ => { fail(400, f"{key} must be a whole number") }
    }
    if out < lo or out > hi { fail(400, f"{key} must be between {lo} and {hi}") }
    return out
}

fn bool_value(v: Json, key: str) -> bool {
    let out = false
    match v {
        JBool(b) => { out = b }
        _ => { fail(400, f"{key} must be true or false") }
    }
    return out
}

fn website_value(v: Json) -> str? {
    let out: str? = none
    match v {
        JStr(s) => { out = s }
        JNull => { out = none }
        _ => { fail(400, "website must be text or null") }
    }
    if out != none { check_site(out!) }
    return out
}

# Routes

route GET "/health" () -> str {
    return "ok"
}

route POST "/events" (body: NewEvent) -> 201 EventCreated {
    if not valid_start(body.starts_at) { fail(400, "starts_at must look like 2031-05-20T19:30") }
    if body.website != none { check_site(body.website!) }
    let e = Event.add(slug=random_token(length=12), title=body.title, description=body.description, website=body.website, starts_at=body.starts_at, seats=body.seats, listed=body.listed, host_key=random_token(length=40))
    return EventCreated(e.slug, e.title, e.description, e.website, e.starts_at, e.seats, e.listed, e.seats, 0, e.host_key)
}

route GET "/events" (q: str = "", sort: str("starts_at" | "title") = "starts_at") -> [EventOut] {
    let needle = q.lower()
    let found = [e for e in Event if e.listed and needle in e.title.lower()]
    if sort == "title" {
        found.sort(key=e => e.title)
    } else {
        found.sort(key=e => e.starts_at)
    }
    return [event_out(e) for e in found]
}

route GET "/events/{id}" (id: str) -> EventOut {
    return event_out(find_event(id))
}

route PATCH "/events/{id}" (id: str, req: Request) -> EventOut {
    let e = find_event(id)
    require_host(e, req)
    let items = json_object(req.text())
    if items.get("title") != none {
        e.title = text_value(items.get("title")!, "title", 1, 100)
    }
    if items.get("description") != none {
        e.description = text_value(items.get("description")!, "description", 0, 2000)
    }
    if items.get("website") != none {
        e.website = website_value(items.get("website")!)
    }
    if items.get("starts_at") != none {
        let s = text_value(items.get("starts_at")!, "starts_at", 16, 16)
        if not valid_start(s) { fail(400, "starts_at must look like 2031-05-20T19:30") }
        e.starts_at = s
    }
    if items.get("listed") != none {
        e.listed = bool_value(items.get("listed")!, "listed")
    }
    if items.get("seats") != none {
        let n = int_value(items.get("seats")!, "seats", 1, 1000)
        if n < confirmed_seats(e) { fail(409, "more guests are confirmed than the new number of seats") }
        e.seats = n
    }
    promote(e)
    return event_out(e)
}

route DELETE "/events/{id}" (id: str, req: Request) {
    let e = find_event(id)
    require_host(e, req)
    for g in Guest.all(event_id=e.id) {
        g.delete()
    }
    e.delete()
}

route POST "/events/{id}/guests" (id: str, body: NewGuest) -> 201 GuestCreated {
    let e = find_event(id)
    if not valid_email(body.email) { fail(400, "email must look like name@example.com") }
    let norm = body.email.lower()
    if Guest.find(event_id=e.id, email_norm=norm) != none { fail(409, "this email has already signed up") }
    let status = "confirmed"
    if body.seats > seats_left(e) { status = "waiting" }
    let g = Guest.add(event_id=e.id, name=body.name, email=body.email, email_norm=norm, seats=body.seats, note=body.note, status=status, guest_key=random_token(length=40))
    return GuestCreated(g.id, g.name, g.email, g.seats, g.note, g.status, g.guest_key)
}

route GET "/events/{id}/guests" (id: str, req: Request) -> [GuestOut] {
    let e = find_event(id)
    require_host(e, req)
    return [guest_out(g) for g in guests_of(e)]
}

route GET "/events/{id}/guests.csv" (id: str, req: Request) -> Response {
    let e = find_event(id)
    require_host(e, req)
    let rows: [[str]] = [["name", "email", "seats", "note", "status"]]
    for g in guests_of(e) {
        rows.append([g.name, g.email, str(g.seats), g.note, g.status])
    }
    return Response(csv_text(rows), status=200, type="text/csv; charset=utf-8")
}

route GET "/events/{id}/guests/{guest_id}" (id: str, guest_id: int, req: Request) -> GuestOut {
    let e = find_event(id)
    let g = find_guest(e, guest_id)
    require_guest(e, g, req)
    return guest_out(g)
}

route PATCH "/events/{id}/guests/{guest_id}" (id: str, guest_id: int, req: Request) -> GuestOut {
    let e = find_event(id)
    let g = find_guest(e, guest_id)
    require_guest(e, g, req)
    let items = json_object(req.text())
    if items.get("name") != none {
        g.name = text_value(items.get("name")!, "name", 1, 60)
    }
    if items.get("note") != none {
        g.note = text_value(items.get("note")!, "note", 0, 300)
    }
    if items.get("seats") != none {
        let want = int_value(items.get("seats")!, "seats", 1, 5)
        if g.status == "confirmed" and want > g.seats {
            if want - g.seats > seats_left(e) { fail(409, "not enough seats left for this change") }
        }
        g.seats = want
    }
    promote(e)
    return guest_out(g)
}

route DELETE "/events/{id}/guests/{guest_id}" (id: str, guest_id: int, req: Request) {
    let e = find_event(id)
    let g = find_guest(e, guest_id)
    require_guest(e, g, req)
    g.delete()
    promote(e)
}

route GET "/e/{id}" (id: str) -> Html {
    let e = find_event(id)
    let names = [html"<li>{g.name}</li>" for g in guests_of(e) if g.status == "confirmed"]
    let link = html""
    if e.website != none {
        let w = e.website!
        link = html"<p>Website: <a href='{w}'>{w}</a></p>"
    }
    let left = seats_left(e)
    return html"<!doctype html><html><head><meta charset='utf-8'><title>{e.title}</title></head><body><h1>{e.title}</h1><p style='white-space: pre-line'>{e.description}</p>{link}<p>Start: {e.starts_at}</p><p>Seats left: {left}</p><h2>Guests</h2><ul>{names}</ul></body></html>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```