```zepto
# Expense reports: users, expenses, monthly budgets, CSV import and export.

table User { username: str unique, password: str, budget: int? }
table Session { token: str unique, user_id: int }
table Expense { user_id: int, amount: int, category: str, date: str, comment: str }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Login { username: str, password: str }
struct ExpenseIn { amount: int(1..100000000), category: str(1..50), date: str, comment: str(..500) = "" }
struct BudgetIn { monthly: int? }

struct Registered { id: int, username: str }
struct ExpenseOut { id: int, amount: int, category: str, date: str, comment: str }
struct ExpenseList { total: int, items: [ExpenseOut] }
struct BudgetOut { monthly: int? }
struct MonthRow { month: str, count: int, total: int }
struct ImportOut { imported: int }
struct RowError { error: str, line: int }
struct Filter { category: str, frm: str, until: str, lo: int, hi: int }

# ---- login and ownership

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn own_expense(me: User, id: int) -> Expense {
    let e = Expense.get(id) ?? fail(404, "no such expense")
    if e.user_id != me.id { fail(404, "no such expense") }
    return e
}

fn to_out(e: Expense) -> ExpenseOut {
    return ExpenseOut(e.id, e.amount, e.category, e.date, e.comment)
}

# ---- dates and amounts

fn valid_day(s: str) -> bool {
    if len(s) != 10 { return false }
    let d = parse_date(s)
    if d == none { return false }
    return d.year >= 2000 and d.year <= 2099
}

fn check_day(s: str) {
    if not valid_day(s) { fail(400, "date must be an existing day from 2000 to 2099, like 2026-03-31") }
}

# "12.50" or "12" -> cents, or none
fn parse_euros(s: str) -> int? {
    let t = s.strip()
    let parts = t.split(".")
    if len(parts) > 2 { return none }
    let whole = parts[0]
    let frac = ""
    if len(parts) == 2 { frac = parts[1] }
    if whole == "" or len(whole) > 9 or not whole.isdigit() { return none }
    if len(parts) == 2 and (len(frac) < 1 or len(frac) > 2 or not frac.isdigit()) { return none }
    let cents = int(whole) * 100
    if len(frac) == 1 { cents += int(frac) * 10 }
    if len(frac) == 2 { cents += int(frac) }
    return cents
}

fn money(c: int) -> str {
    let whole = c // 100
    let frac = c % 100
    return str(whole) + "." + f"{frac:02d}"
}

# ---- budget

fn month_total(uid: int, month: str, skip: int) -> int {
    let total = 0
    for e in Expense.all(user_id=uid) {
        if e.id != skip and e.date[0:7] == month {
            total += e.amount
        }
    }
    return total
}

fn check_budget(me: User, month: str, extra: int, skip: int) {
    let limit = me.budget
    if limit == none { return }
    if month_total(me.id, month, skip) + extra > limit {
        fail(409, f"this would put {month} over your budget")
    }
}

# ---- query strings

fn hexv(b: int) -> int {
    if b >= 48 and b <= 57 { return b - 48 }
    if b >= 97 and b <= 102 { return b - 87 }
    if b >= 65 and b <= 70 { return b - 55 }
    return -1
}

fn utf8_decode(bs: [int]) -> str {
    let out = ""
    let i = 0
    while i < len(bs) {
        let b = bs[i]
        let extra = 0
        let cp = b
        if b >= 240 {
            extra = 3
            cp = b - 240
        } elif b >= 224 {
            extra = 2
            cp = b - 224
        } elif b >= 192 {
            extra = 1
            cp = b - 192
        }
        if i + extra >= len(bs) and extra > 0 {
            out += "?"
            break
        }
        for k in range(1, extra + 1) {
            cp = cp * 64 + (bs[i + k] & 63)
        }
        if cp > 1114111 or (cp >= 55296 and cp <= 57343) {
            cp = 65533
        }
        out += chr(cp)
        i += extra + 1
    }
    return out
}

fn unquote(s: str) -> str {
    let bs = s.bytes()
    let out: [int] = []
    let i = 0
    while i < len(bs) {
        let pct = false
        if bs[i] == 37 and i + 2 < len(bs) {
            pct = hexv(bs[i + 1]) >= 0 and hexv(bs[i + 2]) >= 0
        }
        if bs[i] == 43 {
            out.append(32)
            i += 1
        } elif pct {
            out.append(hexv(bs[i + 1]) * 16 + hexv(bs[i + 2]))
            i += 3
        } else {
            out.append(bs[i])
            i += 1
        }
    }
    return utf8_decode(out)
}

fn query_map(req: Request) -> {str: str} {
    let result: {str: str} = {}
    let url = req.url
    let k = url.find("?")
    if k < 0 { return result }
    for part in url[k + 1:].split("&") {
        if part == "" { continue }
        let pieces = part.split("=")
        let key = unquote(pieces[0])
        let value = unquote("=".join(pieces[1:]))
        result[key] = value
    }
    return result
}

fn qint(q: {str: str}, key: str, default: int) -> int {
    let s = q.get(key, "")
    if s == "" { return default }
    let v = parse_int(s)
    if v == none { fail(400, f"{key} must be a whole number") }
    return v
}

fn choice(q: {str: str}, key: str, default: str, allowed: [str]) -> str {
    let v = q.get(key, default)
    if v not in allowed {
        let names = ", ".join(allowed)
        fail(400, f"{key} must be one of: {names}")
    }
    return v
}

fn read_filter(q: {str: str}) -> Filter {
    let frm = q.get("from", "")
    let until = q.get("to", "")
    if frm != "" and not valid_day(frm) { fail(400, "from must be a day like 2026-03-01") }
    if until != "" and not valid_day(until) { fail(400, "to must be a day like 2026-03-31") }
    let lo = qint(q, "min", 0)
    let hi = qint(q, "max", 1000000000000000)
    return Filter(q.get("category", ""), frm, until, lo, hi)
}

fn matches(e: Expense, f: Filter) -> bool {
    if f.category != "" and e.category != f.category { return false }
    if f.frm != "" and e.date < f.frm { return false }
    if f.until != "" and e.date > f.until { return false }
    return e.amount >= f.lo and e.amount <= f.hi
}

fn safe_name(raw: str) -> str {
    if len(list(raw)) > 50 { fail(400, "name can be at most 50 characters") }
    let out = ""
    for c in raw {
        if c.isalnum() or c == "-" or c == "_" { out += c }
    }
    if out == "" { return "expenses" }
    return out
}

# ---- CSV import helpers

fn bad_row(line: int, msg: str) -> Response {
    let body = RowError(msg, line)
    return Response(to_json(body), status=400, type="application/json")
}

# Appends the parsed expense to out. Returns "" on success, else the error text.
fn parse_row(row: [str], out: [ExpenseIn]) -> str {
    if len(row) < 3 or len(row) > 4 {
        return "each line needs 3 or 4 fields: date,amount,category,comment"
    }
    let date = row[0].strip()
    let amount = parse_euros(row[1]) ?? 0
    let category = row[2].strip()
    let comment = ""
    if len(row) == 4 { comment = row[3].strip() }
    if not valid_day(date) { return "date must be an existing day like 2026-03-31" }
    if amount < 1 or amount > 100000000 { return "amount must be like 12.50, from 0.01 to 1000000" }
    if len(list(category)) < 1 or len(list(category)) > 50 { return "category must be 1 to 50 characters" }
    if len(list(comment)) > 500 { return "comment can be at most 500 characters" }
    out.append(ExpenseIn(amount, category, date, comment))
    return ""
}

# ---- routes

route GET "/health" () -> str { return "ok" }

route POST "/register" (body: Register) -> 201 Registered {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return Registered(u.id, u.username)
}

route POST "/login" (body: Login) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(48), user_id=u.id)
    return {"token": s.token}
}

route PUT "/budget" (me: User = auth, body: BudgetIn) -> BudgetOut {
    let v = body.monthly ?? 0
    if body.monthly != none and (v < 1 or v > 1000000000) {
        fail(400, "monthly must be from 1 to 1000000000 cents, or null")
    }
    me.budget = body.monthly
    return BudgetOut(body.monthly)
}

route GET "/budget" (me: User = auth) -> BudgetOut {
    return BudgetOut(me.budget)
}

route POST "/expenses" (me: User = auth, body: ExpenseIn) -> 201 ExpenseOut {
    check_day(body.date)
    check_budget(me, body.date[0:7], body.amount, -1)
    let e = Expense.add(user_id=me.id, amount=body.amount, category=body.category, date=body.date, comment=body.comment)
    return to_out(e)
}

route GET "/expenses/{id}" (me: User = auth, id: int) -> ExpenseOut {
    return to_out(own_expense(me, id))
}

route PUT "/expenses/{id}" (me: User = auth, id: int, body: ExpenseIn) -> ExpenseOut {
    let e = own_expense(me, id)
    check_day(body.date)
    check_budget(me, body.date[0:7], body.amount, id)
    e.amount = body.amount
    e.category = body.category
    e.date = body.date
    e.comment = body.comment
    return to_out(e)
}

route DELETE "/expenses/{id}" (me: User = auth, id: int) {
    let e = own_expense(me, id)
    e.delete()
}

route GET "/expenses" (me: User = auth, req: Request) -> ExpenseList {
    let q = query_map(req)
    let f = read_filter(q)
    let by = choice(q, "sort", "date", ["date", "amount", "category"])
    let order = choice(q, "order", "desc", ["asc", "desc"])
    let limit = qint(q, "limit", 50)
    let offset = qint(q, "offset", 0)
    if limit < 1 or limit > 200 { fail(400, "limit must be from 1 to 200") }
    if offset < 0 { fail(400, "offset must not be negative") }
    let found = [e for e in Expense.all(user_id=me.id) if matches(e, f)]
    let rev = order == "desc"
    if by == "amount" {
        found.sort(key=e => (e.amount, e.id), reverse=rev)
    } elif by == "category" {
        found.sort(key=e => (e.category, e.id), reverse=rev)
    } else {
        found.sort(key=e => (e.date, e.id), reverse=rev)
    }
    let page = found[offset:offset + limit]
    return ExpenseList(len(found), [to_out(e) for e in page])
}

route GET "/reports/monthly" (me: User = auth, req: Request) -> [MonthRow] {
    let q = query_map(req)
    let ys = q.get("year", "")
    let y = parse_int(ys) ?? 0
    if ys == "" or y < 1 or y > 9999 { fail(400, "year is required, like year=2026") }
    let prefix = f"{y:04d}"
    let counts: {str: int} = {}
    let totals: {str: int} = {}
    for e in Expense.all(user_id=me.id) {
        if e.date[0:4] == prefix {
            let m = e.date[0:7]
            counts[m] = counts.get(m, 0) + 1
            totals[m] = totals.get(m, 0) + e.amount
        }
    }
    let months = sorted(counts.keys())
    return [MonthRow(m, counts[m], totals[m]) for m in months]
}

route POST "/expenses/import" (me: User = auth, req: Request) -> Response {
    let rows = csv_rows(req.text())
    if len(rows) == 0 { return bad_row(1, "the first line must be: date,amount,category,comment") }
    let items: [ExpenseIn] = []
    let lineno = 0
    for row in rows {
        lineno += 1
        if lineno == 1 {
            if len(row) == 0 or row[0].strip().lower() != "date" {
                return bad_row(1, "the first line must be: date,amount,category,comment")
            }
            continue
        }
        if len(row) == 0 or (len(row) == 1 and row[0].strip() == "") { continue }
        let msg = parse_row(row, items)
        if msg != "" { return bad_row(lineno, msg) }
    }
    if len(items) > 1000 { fail(400, "at most 1000 expenses per file") }
    let sums: {str: int} = {}
    for item in items {
        let m = item.date[0:7]
        sums[m] = sums.get(m, 0) + item.amount
    }
    for m in sums.keys() {
        check_budget(me, m, sums[m], -1)
    }
    for item in items {
        Expense.add(user_id=me.id, amount=item.amount, category=item.category, date=item.date, comment=item.comment)
    }
    return Response(to_json(ImportOut(len(items))), status=201, type="application/json")
}

route GET "/expenses/export" (me: User = auth, req: Request) -> Response {
    let q = query_map(req)
    let f = read_filter(q)
    let name = safe_name(q.get("name", "expenses"))
    let found = [e for e in Expense.all(user_id=me.id) if matches(e, f)]
    found.sort(key=e => (e.date, e.id))
    let rows: [[str]] = [["date", "amount", "category", "comment"]]
    for e in found {
        rows.append([e.date, money(e.amount), e.category, e.comment])
    }
    let disposition = "attachment; filename=\"" + name + ".csv\""
    return Response(csv_text(rows), status=200, type="text/csv", headers={"Content-Disposition": disposition})
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```