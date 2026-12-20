The failing case is `2031-02-30`: the regex only checks that the day is between 01 and 31, so February 30 gets through. I added a real calendar check (days per month, with leap years) that runs after the format check, both on create and on PATCH when `starts_at` is sent.

```zepto
# Event sign-up: events with guest lists, a waiting list and a public page.

table Event {
    pid: str unique,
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
    email_lc: str,
    seats: int,
    note: str,
    status: str,
    guest_key: str
}

struct EventIn {
    title: str(1..100),
    description: str(..2000) = "",
    website: str(..300)? = none,
    starts_at: str(16..16, "[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]"),
    seats: int(1..1000),
    listed: bool = true
}

struct EventChanges {
    title: str(1..100),
    description: str(..2000),
    website: str(..300)?,
    starts_at: str(16..16, "[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]"),
    seats: int(1..1000),
    listed: bool
}

struct EventOut {
    id: str,
    title: str,
    description: str,
    website: str?,
    starts_at: str,
    seats: int,
    listed: bool,
    seats_left: int,
    waiting: int
}

struct EventCreated {
    id: str,
    title: str,
    description: str,
    website: str?,
    starts_at: str,
    seats: int,
    listed: bool,
    seats_left: int,
    waiting: int,
    host_key: str
}

struct GuestIn {
    name: str(1..60),
    email: str(..100, ".+@.+"),
    seats: int(1..5) = 1,
    note: str(..300) = ""
}

struct GuestChanges {
    name: str(1..60),
    seats: int(1..5),
    note: str(..300)
}

struct GuestOut {
    id: int,
    name: str,
    email: str,
    seats: int,
    note: str,
    status: str
}

struct GuestCreated {
    id: int,
    name: str,
    email: str,
    seats: int,
    note: str,
    status: str,
    guest_key: str
}

fn find_event(id: str) -> Event {
    return Event.find(pid=id) ?? fail(404, "no such event")
}

fn find_guest(e: Event, guest_id: int) -> Guest {
    let g = Guest.get(guest_id) ?? fail(404, "no such guest")
    if g.event_id != e.id { fail(404, "no such guest") }
    return g
}

fn host_access(req: Request, e: Event) {
    if req.bearer() != e.host_key { fail(403, "the host key is needed") }
}

fn guest_access(req: Request, e: Event, g: Guest) {
    let key = req.bearer()
    if key != g.guest_key and key != e.host_key { fail(403, "the guest or host key is needed") }
}

# The regex has already checked the shape YYYY-MM-DDTHH:MM; this checks the calendar.
fn check_start(s: str) {
    let year = int(s[0:4])
    let month = int(s[5:7])
    let day = int(s[8:10])
    let leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    let days = 31
    if month == 2 {
        days = 28
        if leap { days = 29 }
    } elif month == 4 or month == 6 or month == 9 or month == 11 {
        days = 30
    }
    if day > days { fail(400, "no such date") }
}

fn taken_seats(e: Event) -> int {
    let total = 0
    for g in Guest.all(event_id=e.id, status="confirmed") {
        total += g.seats
    }
    return total
}

fn free_seats(e: Event) -> int {
    return e.seats - taken_seats(e)
}

fn waiting_count(e: Event) -> int {
    return len(Guest.all(event_id=e.id, status="waiting"))
}

# Confirms waiting guests in order of sign-up, whoever fits into the free seats.
fn promote(e: Event) {
    let left = free_seats(e)
    for g in Guest.all(event_id=e.id, status="waiting") {
        if g.seats <= left {
            g.status = "confirmed"
            left -= g.seats
        }
    }
}

fn event_out(e: Event) -> EventOut {
    return EventOut(id=e.pid, title=e.title, description=e.description, website=e.website, starts_at=e.starts_at, seats=e.seats, listed=e.listed, seats_left=free_seats(e), waiting=waiting_count(e))
}

fn guest_out(g: Guest) -> GuestOut {
    return GuestOut(id=g.id, name=g.name, email=g.email, seats=g.seats, note=g.note, status=g.status)
}

fn check_site(site: str?) {
    if site == none { return }
    let w = site!
    if not (w.startswith("http://") or w.startswith("https://")) {
        fail(400, "website must be an http:// or https:// address")
    }
}

route GET "/health" () -> str { return "ok" }

route POST "/events" (body: EventIn) -> 201 EventCreated {
    check_site(body.website)
    check_start(body.starts_at)
    let key = random_token(length=32)
    let e = Event.add(pid=random_token(length=12), title=body.title, description=body.description, website=body.website, starts_at=body.starts_at, seats=body.seats, listed=body.listed, host_key=key)
    let o = event_out(e)
    return EventCreated(id=o.id, title=o.title, description=o.description, website=o.website, starts_at=o.starts_at, seats=o.seats, listed=o.listed, seats_left=o.seats_left, waiting=o.waiting, host_key=key)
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

route PATCH "/events/{id}" (req: Request, id: str, body: partial EventChanges) -> EventOut {
    let e = find_event(id)
    host_access(req, e)
    if body.has("website") { check_site(body.website) }
    if body.has("starts_at") { check_start(body.starts_at) }
    let new_seats = e.seats
    if body.has("seats") { new_seats = body.seats }
    if new_seats < taken_seats(e) { fail(409, "fewer seats than confirmed guests") }
    body.apply(e)
    promote(e)
    return event_out(e)
}

route DELETE "/events/{id}" (req: Request, id: str) {
    let e = find_event(id)
    host_access(req, e)
    for g in Guest.all(event_id=e.id) {
        g.delete()
    }
    e.delete()
}

route POST "/events/{id}/guests" (id: str, body: GuestIn) -> 201 GuestCreated {
    let e = find_event(id)
    let lc = body.email.lower()
    if Guest.find(event_id=e.id, email_lc=lc) != none { fail(409, "this email has already signed up") }
    let status = "waiting"
    if free_seats(e) >= body.seats { status = "confirmed" }
    let key = random_token(length=32)
    let g = Guest.add(event_id=e.id, name=body.name, email=body.email, email_lc=lc, seats=body.seats, note=body.note, status=status, guest_key=key)
    return GuestCreated(id=g.id, name=g.name, email=g.email, seats=g.seats, note=g.note, status=g.status, guest_key=key)
}

route GET "/events/{id}/guests" (req: Request, id: str) -> [GuestOut] {
    let e = find_event(id)
    host_access(req, e)
    return [guest_out(g) for g in Guest.all(event_id=e.id)]
}

route GET "/events/{id}/guests.csv" (req: Request, id: str) -> Response {
    let e = find_event(id)
    host_access(req, e)
    let rows = [["name", "email", "seats", "note", "status"]]
    for g in Guest.all(event_id=e.id) {
        rows.append([g.name, g.email, str(g.seats), g.note, g.status])
    }
    return Response(csv_text(rows), type="text/csv; charset=utf-8")
}

route GET "/events/{id}/guests/{guest_id}" (req: Request, id: str, guest_id: int) -> GuestOut {
    let e = find_event(id)
    let g = find_guest(e, guest_id)
    guest_access(req, e, g)
    return guest_out(g)
}

route PATCH "/events/{id}/guests/{guest_id}" (req: Request, id: str, guest_id: int, body: partial GuestChanges) -> GuestOut {
    let e = find_event(id)
    let g = find_guest(e, guest_id)
    guest_access(req, e, g)
    if body.has("seats") and g.status == "confirmed" {
        if body.seats - g.seats > free_seats(e) { fail(409, "not enough seats left") }
    }
    body.apply(g)
    promote(e)
    return guest_out(Guest.get(guest_id)!)
}

route DELETE "/events/{id}/guests/{guest_id}" (req: Request, id: str, guest_id: int) {
    let e = find_event(id)
    let g = find_guest(e, guest_id)
    guest_access(req, e, g)
    g.delete()
    promote(e)
}

route GET "/e/{id}" (id: str) -> Html {
    let e = find_event(id)
    let names = [html"<li>{g.name}</li>" for g in Guest.all(event_id=e.id, status="confirmed")]
    let site = html""
    if e.website != none {
        let w = e.website!
        site = html"<p><a href='{w}'>{w}</a></p>"
    }
    let start = e.starts_at.replace("T", " ")
    let left = free_seats(e)
    return html"<!doctype html><html><head><meta charset=utf-8><title>{e.title}</title></head><body><h1>{e.title}</h1><p>{start}</p><div style='white-space: pre-line'>{e.description}</div>{site}<p>Seats left: {left}</p><h2>Guests</h2><ul>{names}</ul></body></html>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```