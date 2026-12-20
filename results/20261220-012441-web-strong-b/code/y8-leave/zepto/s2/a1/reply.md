```zepto
# Leave requests: employees ask for days off, managers decide, HR keeps the overview.

table Employee {
    name: str
    email: str unique
    manager_id: int?
    days: int
    key_hash: str unique
}

table Holiday { day: str unique }

table Leave {
    emp_id: int
    kind: str
    first_day: str
    last_day: str
    days: int
    comment: str
    status: str
    decided_by: str?
}

struct EmployeeIn {
    name: str(1..80)
    email: str(3..100)
    manager_id: int?
    days: int(0..60)
}

struct EmployeePatch {
    manager_id: int?
    days: int(0..60)
}

struct EmpOut { id: int, name: str, email: str, manager_id: int?, days: int }

struct EmpKey { id: int, name: str, email: str, manager_id: int?, days: int, api_key: str }

struct KeyOut { api_key: str }

struct DateOut { date: str }

struct MeOut { id: int, name: str, email: str, manager_id: int?, days: int, taken: int, pending: int, remaining: int }

struct LeaveIn {
    type: str("vacation" | "unpaid" | "sick")
    from: str(date)
    to: str(date)
    comment: str(..500) = ""
}

struct Decision { approve: bool }

struct ReqOut {
    id: int
    employee: str
    type: str
    from: str
    to: str
    days: int
    comment: str?
    status: str
    decided_by: str?
}

fn to_id(s: str) -> int {
    return parse_int(s) ?? fail(400, "id must be a whole number")
}

fn is_hr(req: Request) -> bool {
    let want = env("ADMIN_KEY") ?? ""
    let got = req.header("X-Admin-Key") ?? ""
    return want != "" and got == want
}

fn need_hr(req: Request) -> bool {
    if not is_hr(req) { fail(403, "HR key required") }
    return true
}

fn auth(req: Request) -> Employee {
    let key = req.header("X-Api-Key") ?? ""
    if key == "" { fail(401, "API key required") }
    let e = Employee.find(key_hash=sha256(key))
    if e == none { fail(401, "unknown API key") }
    return e
}

fn caller(req: Request) -> Employee? {
    if is_hr(req) { return none }
    return auth(req)
}

fn emp_out(e: Employee) -> EmpOut {
    return EmpOut(id=e.id, name=e.name, email=e.email, manager_id=e.manager_id, days=e.days)
}

fn working_days(first: str, last: str) -> int {
    let n = 0
    for i in range(days_between(first, last) + 1) {
        let d = add_days(first, i)
        if weekday(d) < 5 and Holiday.find(day=d) == none {
            n += 1
        }
    }
    return n
}

fn vacation_days(emp_id: int, year: str, status: str) -> int {
    let total = 0
    for r in Leave.all(emp_id=emp_id, kind="vacation", status=status) {
        if r.first_day[:4] == year {
            total += r.days
        }
    }
    return total
}

fn overlaps(emp_id: int, first: str, last: str) -> bool {
    for r in Leave.all(emp_id=emp_id) {
        if r.status in ["pending", "approved"] and r.first_day <= last and r.last_day >= first {
            return true
        }
    }
    return false
}

fn keep(r: Leave, status_wanted: str, kind_wanted: str) -> bool {
    return (status_wanted == "" or r.status == status_wanted) and (kind_wanted == "" or r.kind == kind_wanted)
}

fn req_out(r: Leave, hide_comment: bool) -> ReqOut {
    let name = Employee.get(r.emp_id)!.name
    let note: str? = r.comment
    if hide_comment and r.kind == "sick" {
        note = none
    }
    return ReqOut(id=r.id, employee=name, type=r.kind, from=r.first_day, to=r.last_day, days=r.days, comment=note, status=r.status, decided_by=r.decided_by)
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/employees" (hr: bool = need_hr, body: EmployeeIn) -> 201 EmpKey {
    if "@" not in body.email { fail(400, "e-mail needs an @") }
    if Employee.find(email=body.email) != none { fail(409, "this e-mail is already used") }
    if body.manager_id != none {
        if Employee.get(body.manager_id!) == none { fail(400, "no such manager") }
    }
    let key = random_token(32)
    let e = Employee.add(name=body.name, email=body.email, manager_id=body.manager_id, days=body.days, key_hash=sha256(key))
    return EmpKey(id=e.id, name=e.name, email=e.email, manager_id=e.manager_id, days=e.days, api_key=key)
}

route GET "/employees" (hr: bool = need_hr, q: str = "") -> [EmpOut] {
    let found = [e for e in Employee if q.lower() in e.name.lower()]
    found.sort(key=e => e.name)
    return [emp_out(e) for e in found]
}

route PATCH "/employees/{id}" (hr: bool = need_hr, id: str, body: partial EmployeePatch) -> EmpOut {
    let e = Employee.get(to_id(id)) ?? fail(404, "no such employee")
    if body.has("manager_id") {
        let m = body.manager_id
        if m != none {
            if Employee.get(m!) == none { fail(400, "no such manager") }
            let up: int? = m
            while up != none {
                let u = up!
                if u == e.id { fail(409, "nobody may be their own manager") }
                up = Employee.get(u)!.manager_id
            }
        }
        e.manager_id = m
    }
    if body.has("days") {
        e.days = body.days
    }
    return emp_out(e)
}

route POST "/employees/{id}/key" (hr: bool = need_hr, id: str) -> KeyOut {
    let e = Employee.get(to_id(id)) ?? fail(404, "no such employee")
    let key = random_token(32)
    e.key_hash = sha256(key)
    return KeyOut(api_key=key)
}

route PUT "/holidays/{day}" (hr: bool = need_hr, day: str(date)) -> DateOut {
    if Holiday.find(day=day) == none {
        Holiday.add(day=day)
    }
    return DateOut(date=day)
}

route POST "/requests" (me: Employee = auth, body: LeaveIn) -> 201 ReqOut {
    if body.from > body.to { fail(400, "from is after to") }
    if body.from[:4] != body.to[:4] { fail(400, "from and to must be in the same year") }
    let days = working_days(body.from, body.to)
    if days < 1 { fail(400, "no working days in this range") }
    if overlaps(me.id, body.from, body.to) { fail(409, "this overlaps another request") }
    if body.type == "vacation" {
        let year = body.from[:4]
        let used = vacation_days(me.id, year, "pending") + vacation_days(me.id, year, "approved")
        if used + days > me.days { fail(409, "not enough vacation days left") }
    }
    let status = if body.type == "sick" { "approved" } else { "pending" }
    let r = Leave.add(emp_id=me.id, kind=body.type, first_day=body.from, last_day=body.to, days=days, comment=body.comment, status=status, decided_by=none)
    return req_out(r, false)
}

route GET "/requests" (me: Employee = auth, status: str("" | "pending" | "approved" | "rejected" | "cancelled") = "", type: str("" | "vacation" | "unpaid" | "sick") = "") -> [ReqOut] {
    let rows = [r for r in Leave.all(emp_id=me.id) if keep(r, status, type)]
    rows.sort(key=r => (r.first_day, r.id))
    return [req_out(r, false) for r in rows]
}

route GET "/team/requests" (me: Employee = auth, status: str("" | "pending" | "approved" | "rejected" | "cancelled") = "", type: str("" | "vacation" | "unpaid" | "sick") = "") -> [ReqOut] {
    let team = {e.id for e in Employee.all(manager_id=me.id)}
    let rows = [r for r in Leave if r.emp_id in team and keep(r, status, type)]
    rows.sort(key=r => (r.first_day, r.id))
    return [req_out(r, true) for r in rows]
}

route POST "/requests/{id}/decision" (who: Employee? = caller, id: str, body: Decision) -> ReqOut {
    let r = Leave.get(to_id(id)) ?? fail(404, "no such request")
    let decider = "HR"
    if who != none {
        let me = who!
        let mgr = Employee.get(r.emp_id)!.manager_id
        if mgr == none { fail(403, "only the manager of this employee may decide") }
        if mgr! != me.id { fail(403, "only the manager of this employee may decide") }
        decider = me.name
    }
    if r.status != "pending" { fail(409, "this request is not pending") }
    r.status = if body.approve { "approved" } else { "rejected" }
    r.decided_by = decider
    return req_out(r, true)
}

route POST "/requests/{id}/cancel" (me: Employee = auth, id: str) -> ReqOut {
    let r = Leave.get(to_id(id)) ?? fail(404, "no such request")
    if r.emp_id != me.id { fail(403, "this is not your request") }
    if r.status != "pending" and r.status != "approved" { fail(409, "this request can't be cancelled") }
    r.status = "cancelled"
    return req_out(r, false)
}

route GET "/me" (me: Employee = auth, year: int(1000..9999)) -> MeOut {
    let y = str(year)
    let taken = vacation_days(me.id, y, "approved")
    let pending = vacation_days(me.id, y, "pending")
    return MeOut(id=me.id, name=me.name, email=me.email, manager_id=me.manager_id, days=me.days, taken=taken, pending=pending, remaining=me.days - taken - pending)
}

route GET "/report.csv" (hr: bool = need_hr, year: int(1000..9999)) -> Response {
    let y = str(year)
    let rows: [[str]] = [["name", "email", "days", "taken", "pending", "remaining"]]
    let emps = [e for e in Employee]
    emps.sort(key=e => e.name)
    for e in emps {
        let taken = vacation_days(e.id, y, "approved")
        let pending = vacation_days(e.id, y, "pending")
        rows.append([e.name, e.email, str(e.days), str(taken), str(pending), str(e.days - taken - pending)])
    }
    return Response(csv_text(rows), status=200, type="text/csv")
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```