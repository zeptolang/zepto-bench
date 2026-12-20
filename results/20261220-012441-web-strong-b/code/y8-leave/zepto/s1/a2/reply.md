The test expects an unknown `status` filter to be rejected with 400. The two list routes (`GET /requests` and `GET /team/requests`) now check `status` and `type` against the allowed values and fail with 400 otherwise. The rest of the file is unchanged.

```zepto
# Leave requests service: employees ask for days off, managers decide, HR keeps the overview.

table Employee {
    name: str
    email: str unique
    manager_id: int?
    days: int
    key_hash: str unique
}

table Holiday {
    day: str unique
}

table LeaveRequest {
    employee_id: int
    kind: str
    day_from: str
    day_to: str
    year: int
    days: int
    comment: str
    status: str
    decided_by: str?
}

struct NewEmployee {
    name: str(1..80)
    email: str(3..100, ".+@.+")
    manager_id: int?
    days: int(0..60)
}

struct HrGate { ok: bool }

# ---------- access ----------

fn is_hr(req: Request) -> bool {
    let want = env("ADMIN_KEY") ?? ""
    let got = req.header("X-Admin-Key") ?? ""
    return want != "" and got == want
}

fn check_hr(req: Request) -> HrGate {
    if not is_hr(req) { fail(403, "HR only") }
    return HrGate(true)
}

fn key_holder(req: Request) -> Employee? {
    let key = req.header("X-Api-Key") ?? ""
    if key == "" { return none }
    return Employee.find(key_hash=sha256(key))
}

fn auth(req: Request) -> Employee {
    let me = key_holder(req)
    if me == none { fail(401, "a valid X-Api-Key is needed") }
    return me!
}

# ---------- JSON helpers ----------

fn json_resp(v: Json, status: int) -> Response {
    return Response(to_json(v), status=status, type="application/json")
}

fn json_object(req: Request) -> {str: Json} {
    let j: Json = JNull
    try {
        j = parse_json(req.text())
    } catch e {
        fail(400, "the body must be valid JSON")
    }
    let obj: {str: Json} = {}
    match j {
        JMap(items) => { obj = items }
        _ => { fail(400, "the body must be a JSON object") }
    }
    return obj
}

fn need_str(obj: {str: Json}, key: str) -> str {
    let v = obj.get(key) ?? JNull
    return match v {
        JStr(s) => s
        _ => fail(400, f"{key} must be text")
    }
}

fn need_int(obj: {str: Json}, key: str, lo: int, hi: int) -> int {
    let v = obj.get(key) ?? JNull
    let n = match v {
        JInt(x) => x
        _ => fail(400, f"{key} must be a whole number")
    }
    if n < lo or n > hi { fail(400, f"{key} must be between {lo} and {hi}") }
    return n
}

fn need_bool(obj: {str: Json}, key: str) -> bool {
    let v = obj.get(key) ?? JNull
    return match v {
        JBool(b) => b
        _ => fail(400, f"{key} must be true or false")
    }
}

fn opt_comment(obj: {str: Json}) -> str {
    let v = obj.get("comment") ?? JNull
    let text = ""
    match v {
        JNull => { text = "" }
        JStr(s) => { text = s }
        _ => { fail(400, "comment must be text") }
    }
    if len(list(text)) > 500 { fail(400, "comment is longer than 500 characters") }
    return text
}

fn opt_int(v: int?) -> Json {
    if v == none { return JNull }
    return JInt(v)
}

fn emp_map(e: Employee) -> {str: Json} {
    return {"id": JInt(e.id), "name": JStr(e.name), "email": JStr(e.email), "manager_id": opt_int(e.manager_id), "days": JInt(e.days)}
}

fn req_json(r: LeaveRequest, viewer: int) -> Json {
    let name = Employee.get(r.employee_id)!.name
    # sick reasons are private: only the employee themselves sees them
    let comment: Json = JNull
    if r.kind != "sick" or r.employee_id == viewer {
        comment = JStr(r.comment)
    }
    let decided: Json = JNull
    if r.decided_by != none {
        decided = JStr(r.decided_by!)
    }
    return JMap({"id": JInt(r.id), "employee": JStr(name), "type": JStr(r.kind), "from": JStr(r.day_from), "to": JStr(r.day_to), "days": JInt(r.days), "comment": comment, "status": JStr(r.status), "decided_by": decided})
}

# ---------- dates and days ----------

fn valid_date(s: str) -> bool {
    if len(s) != 10 { return false }
    if s[4] != "-" or s[7] != "-" { return false }
    let ys = s[0:4]
    let ms = s[5:7]
    let ds = s[8:10]
    if not (ys.isdigit() and ms.isdigit() and ds.isdigit()) { return false }
    let y = int(ys)
    let m = int(ms)
    let d = int(ds)
    if m < 1 or m > 12 or d < 1 { return false }
    let dim = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    if m == 2 and y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) { dim = 29 }
    return d <= dim
}

fn count_days(first: str, last: str) -> int {
    let n = 0
    let d = first
    while d <= last {
        if weekday(d) < 5 and Holiday.find(day=d) == none {
            n += 1
        }
        d = add_days(d, 1)
    }
    return n
}

fn used_days(emp_id: int, y: int, status: str) -> int {
    let rows = [r for r in LeaveRequest.all(employee_id=emp_id) if r.kind == "vacation" and r.status == status and r.year == y]
    return sum([r.days for r in rows])
}

fn chain_reaches(start: int, target: int) -> bool {
    # true if walking up the manager chain from start reaches target
    let cur: int? = start
    while cur != none {
        if cur! == target { return true }
        let up = Employee.get(cur!)
        if up == none { return false }
        cur = up!.manager_id
    }
    return false
}

fn query_value(req: Request, name: str) -> str {
    let parts = req.url.split("?")
    if len(parts) < 2 { return "" }
    for pair in parts[1].split("&") {
        let kv = pair.split("=")
        if len(kv) == 2 and kv[0] == name { return kv[1] }
    }
    return ""
}

fn wanted(r: LeaveRequest, status: str, kind: str) -> bool {
    if status != "" and r.status != status { return false }
    if kind != "" and r.kind != kind { return false }
    return true
}

# Validates the optional list filters; unknown values are a 400.
fn check_filters(status: str, kind: str) {
    if status != "" and status != "pending" and status != "approved" and status != "rejected" and status != "cancelled" {
        fail(400, "status must be pending, approved, rejected or cancelled")
    }
    if kind != "" and kind != "vacation" and kind != "unpaid" and kind != "sick" {
        fail(400, "type must be vacation, unpaid or sick")
    }
}

# ---------- health ----------

route GET "/health" () -> str {
    return "ok"
}

# ---------- employees ----------

route POST "/employees" (hr: HrGate = check_hr, body: NewEmployee) -> Response {
    if Employee.find(email=body.email) != none { fail(409, "this e-mail is already used") }
    if body.manager_id != none {
        if Employee.get(body.manager_id!) == none { fail(400, "no such manager") }
    }
    let key = random_token(length=40)
    let e = Employee.add(name=body.name, email=body.email, manager_id=body.manager_id, days=body.days, key_hash=sha256(key))
    let out = emp_map(e)
    out["api_key"] = JStr(key)
    return json_resp(JMap(out), 201)
}

route GET "/employees" (hr: HrGate = check_hr, q: str = "") -> Response {
    let found = [e for e in Employee if q.lower() in e.name.lower()]
    found.sort(key=e => e.name)
    return json_resp(JList([JMap(emp_map(e)) for e in found]), 200)
}

route PATCH "/employees/{id}" (hr: HrGate = check_hr, id: int, req: Request) -> Response {
    let e = Employee.get(id) ?? fail(404, "no such employee")
    let obj = json_object(req)
    let new_days = e.days
    if "days" in obj {
        new_days = need_int(obj, "days", 0, 60)
    }
    let new_mgr = e.manager_id
    if "manager_id" in obj {
        let v = obj["manager_id"]
        match v {
            JNull => { new_mgr = none }
            JInt(m) => { new_mgr = m }
            _ => { fail(400, "manager_id must be a number or null") }
        }
        if new_mgr != none {
            let mid = new_mgr!
            if Employee.get(mid) == none { fail(400, "no such manager") }
            if chain_reaches(mid, id) { fail(409, "nobody may be their own manager") }
        }
    }
    e.days = new_days
    e.manager_id = new_mgr
    return json_resp(JMap(emp_map(e)), 200)
}

route POST "/employees/{id}/key" (hr: HrGate = check_hr, id: int) -> Response {
    let e = Employee.get(id) ?? fail(404, "no such employee")
    let key = random_token(length=40)
    e.key_hash = sha256(key)
    return json_resp(JMap({"api_key": JStr(key)}), 200)
}

route PUT "/holidays/{day}" (hr: HrGate = check_hr, day: str) -> Response {
    if not valid_date(day) { fail(400, "not a date like 2031-05-20") }
    if Holiday.find(day=day) == none {
        Holiday.add(day=day)
    }
    return json_resp(JMap({"date": JStr(day)}), 200)
}

# ---------- requests ----------

route POST "/requests" (me: Employee = auth, req: Request) -> Response {
    let obj = json_object(req)
    let kind = need_str(obj, "type")
    if kind != "vacation" and kind != "unpaid" and kind != "sick" {
        fail(400, "type must be vacation, unpaid or sick")
    }
    let start_d = need_str(obj, "from")
    let end_d = need_str(obj, "to")
    let comment = opt_comment(obj)
    if not valid_date(start_d) or not valid_date(end_d) {
        fail(400, "from and to must be dates like 2031-05-20")
    }
    if start_d[:4] != end_d[:4] { fail(400, "from and to must be in the same year") }
    if start_d > end_d { fail(400, "from must not be after to") }
    let n = count_days(start_d, end_d)
    if n < 1 { fail(400, "the request must contain at least one working day") }
    for r in LeaveRequest.all(employee_id=me.id) {
        if (r.status == "pending" or r.status == "approved") and r.day_from <= end_d and r.day_to >= start_d {
            fail(409, "this overlaps another request")
        }
    }
    let y = int(start_d[:4])
    if kind == "vacation" {
        let used = used_days(me.id, y, "pending") + used_days(me.id, y, "approved")
        if used + n > me.days { fail(409, "not enough vacation days left") }
    }
    let status = "pending"
    if kind == "sick" { status = "approved" }
    let r = LeaveRequest.add(employee_id=me.id, kind=kind, day_from=start_d, day_to=end_d, year=y, days=n, comment=comment, status=status, decided_by=none)
    return json_resp(req_json(r, me.id), 201)
}

route GET "/requests" (me: Employee = auth, status: str = "", req: Request) -> Response {
    let kind = query_value(req, "type")
    check_filters(status, kind)
    let found = [r for r in LeaveRequest.all(employee_id=me.id) if wanted(r, status, kind)]
    found.sort(key=r => (r.day_from, r.id))
    return json_resp(JList([req_json(r, me.id) for r in found]), 200)
}

route GET "/team/requests" (me: Employee = auth, status: str = "", req: Request) -> Response {
    let kind = query_value(req, "type")
    check_filters(status, kind)
    let found: [LeaveRequest] = []
    for e in Employee.all(manager_id=me.id) {
        for r in LeaveRequest.all(employee_id=e.id) {
            if wanted(r, status, kind) { found.append(r) }
        }
    }
    found.sort(key=r => (r.day_from, r.id))
    return json_resp(JList([req_json(r, me.id) for r in found]), 200)
}

route POST "/requests/{id}/decision" (id: int, req: Request) -> Response {
    let hr = is_hr(req)
    let me = key_holder(req)
    if not hr and me == none { fail(401, "a valid X-Api-Key or X-Admin-Key is needed") }
    let obj = json_object(req)
    let approve = need_bool(obj, "approve")
    let r = LeaveRequest.get(id) ?? fail(404, "no such request")
    let who = "HR"
    let viewer = -1
    if not hr {
        let caller = me ?? fail(401, "a valid X-Api-Key is needed")
        let owner = Employee.get(r.employee_id)!
        if (owner.manager_id ?? -1) != caller.id {
            fail(403, "only the manager of this employee can decide")
        }
        who = caller.name
        viewer = caller.id
    }
    if r.status != "pending" { fail(409, "this request is not pending") }
    if approve {
        r.status = "approved"
    } else {
        r.status = "rejected"
    }
    r.decided_by = who
    return json_resp(req_json(r, viewer), 200)
}

route POST "/requests/{id}/cancel" (me: Employee = auth, id: int) -> Response {
    let r = LeaveRequest.get(id) ?? fail(404, "no such request")
    if r.employee_id != me.id { fail(403, "this is not your request") }
    if r.status != "pending" and r.status != "approved" {
        fail(409, "only pending or approved requests can be cancelled")
    }
    r.status = "cancelled"
    return json_resp(req_json(r, me.id), 200)
}

# ---------- overview ----------

route GET "/me" (me: Employee = auth, year: int(1000..9999)) -> Response {
    let m = emp_map(me)
    let taken = used_days(me.id, year, "approved")
    let pending = used_days(me.id, year, "pending")
    m["taken"] = JInt(taken)
    m["pending"] = JInt(pending)
    m["remaining"] = JInt(me.days - taken - pending)
    return json_resp(JMap(m), 200)
}

route GET "/report.csv" (hr: HrGate = check_hr, year: int(1000..9999)) -> Response {
    let emps = [e for e in Employee]
    emps.sort(key=e => e.name)
    let rows: [[str]] = [["name", "email", "days", "taken", "pending", "remaining"]]
    for e in emps {
        let taken = used_days(e.id, year, "approved")
        let pending = used_days(e.id, year, "pending")
        rows.append([e.name, e.email, str(e.days), str(taken), str(pending), str(e.days - taken - pending)])
    }
    return Response(csv_text(rows), type="text/csv")
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```