```zepto
# Expense reports: users, expenses with budgets, monthly reports, CSV import and export.

table User { username: str unique, password: str, monthly: int? }
table Session { token: str unique, user_id: int }
table Expense { user_id: int, amount: int, category: str, date: str, comment: str }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Creds { username: str, password: str }
struct ExpenseIn { amount: int(1..100000000), category: str(1..50), date: str(10..10), comment: str(..500) = "" }
struct ExpenseOut { id: int, amount: int, category: str, date: str, comment: str }
struct ExpenseList { total: int, items: [ExpenseOut] }
struct MonthOut { month: str, count: int, total: int }
struct UserOut { id: int, username: str }
struct TokenOut { token: str }
struct BudgetOut { monthly: int? }
struct Health { status: str }
struct ImportOut { imported: int }
struct ImportErr { error: str, line: int }
struct Row { date: str, amount: int, category: str, comment: str }

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

fn own(me: User, id: int) -> Expense {
    let e = Expense.get(id) ?? fail(404, "no such expense")
    if e.user_id != me.id { fail(404, "no such expense") }
    return e
}

fn expense_out(e: Expense) -> ExpenseOut {
    return ExpenseOut(e.id, e.amount, e.category, e.date, e.comment)
}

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
    if y < 2000 or y > 2099 { return false }
    if m < 1 or m > 12 { return false }
    let dim = 31
    if m == 4 or m == 6 or m == 9 or m == 11 {
        dim = 30
    } elif m == 2 {
        dim = 28
        if y % 4 == 0 { dim = 29 }
    }
    return d >= 1 and d <= dim
}

fn check_filter_date(d: str) {
    if d != "" and not valid_date(d) { fail(400, "dates look like 2026-03-31") }
}

fn check_expense(b: ExpenseIn) {
    if not valid_date(b.date) { fail(400, "date must be an existing day like 2026-03-31, from 2000 to 2099") }
}

fn month_total(uid: int, month: str, skip: int) -> int {
    let total = 0
    for e in Expense.all(user_id=uid) {
        if e.id != skip and e.date[0:7] == month {
            total += e.amount
        }
    }
    return total
}

fn check_limit(me: User, month: str, extra: int, skip: int) {
    if me.monthly == none { return }
    let lim = me.monthly!
    if month_total(me.id, month, skip) + extra > lim {
        fail(409, "this would go over the budget for the month")
    }
}

fn filtered(uid: int, cat: str?, d_from: str, d_to: str, low: int?, high: int?) -> [Expense] {
    let lo = low ?? 0
    let hi = high ?? 1000000000000
    let found: [Expense] = []
    for e in Expense.all(user_id=uid) {
        if cat != none and e.category != cat! { continue }
        if d_from != "" and e.date < d_from { continue }
        if d_to != "" and e.date > d_to { continue }
        if e.amount < lo or e.amount > hi { continue }
        found.append(e)
    }
    return found
}

fn money(c: int) -> str {
    return f"{c // 100}.{c % 100:02d}"
}

fn nchars(s: str) -> int {
    return len(list(s))
}

fn parse_amount(s: str) -> int? {
    let parts = s.split(".")
    if len(parts) > 2 { return none }
    let whole = parts[0]
    if len(whole) == 0 or len(whole) > 9 or not whole.isdigit() { return none }
    let cents = int(whole) * 100
    if len(parts) == 2 {
        let frac = parts[1]
        if len(frac) == 0 or len(frac) > 2 or not frac.isdigit() { return none }
        if len(frac) == 1 {
            cents += int(frac) * 10
        } else {
            cents += int(frac)
        }
    }
    return cents
}

fn bad_line(line: int, msg: str) -> Response {
    return Response(to_json(ImportErr(msg, line)), status=400, type="application/json")
}

fn safe_name(name: str) -> str {
    let res = ""
    for c in name {
        if c.isalnum() or c == "_" or c == "-" {
            res += c
        } else {
            res += "_"
        }
    }
    if res == "" { return "expenses" }
    return res
}

fn read_budget(text: str) -> int? {
    let j: Json = JNull
    try {
        j = parse_json(text)
    } catch e {
        fail(400, "the body must be JSON")
    }
    let items: {str: Json} = {}
    match j {
        JMap(m) => items = m
        _ => fail(400, "the body must be a JSON object")
    }
    if not ("monthly" in items) { fail(400, "monthly is missing") }
    let isnull = false
    let v = 0
    match items["monthly"] {
        JNull => isnull = true
        JInt(n) => v = n
        _ => fail(400, "monthly must be a whole number or null")
    }
    if isnull { return none }
    if v < 1 or v > 1000000000 { fail(400, "monthly must be from 1 to 1000000000") }
    return v
}

route GET "/health" () -> Health {
    return Health("ok")
}

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password), monthly=none)
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Creds) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(), user_id=u.id)
    return TokenOut(s.token)
}

route GET "/budget" (me: User = auth) -> BudgetOut {
    return BudgetOut(me.monthly)
}

route PUT "/budget" (me: User = auth, req: Request) -> BudgetOut {
    me.monthly = read_budget(req.text())
    return BudgetOut(me.monthly)
}

route POST "/expenses/import" (me: User = auth, req: Request) -> Response {
    let text = req.text().removeprefix("\u{feff}").replace("\r\n", "\n")
    while text.endswith("\n") {
        text = text[:-1]
    }
    if text == "" { return bad_line(1, "the first line must be date,amount,category,comment") }
    let rows = csv_rows(text)
    let head = [c.strip().lower() for c in rows[0]]
    if head != ["date", "amount", "category", "comment"] {
        return bad_line(1, "the first line must be date,amount,category,comment")
    }
    if len(rows) - 1 > 1000 { fail(400, "at most 1000 expenses per file") }
    let parsed: [Row] = []
    for i in range(1, len(rows)) {
        let line = i + 1
        let cells = rows[i]
        if len(cells) != 4 and len(cells) != 3 {
            return bad_line(line, "a line needs the fields date,amount,category,comment")
        }
        let date = cells[0].strip()
        if not valid_date(date) {
            return bad_line(line, "date must be an existing day like 2026-03-31")
        }
        let cents = parse_amount(cells[1].strip())
        if cents == none or cents! < 1 or cents! > 100000000 {
            return bad_line(line, "amount must be euros like 12.50, at least 0.01")
        }
        let category = cells[2].strip()
        if nchars(category) < 1 or nchars(category) > 50 {
            return bad_line(line, "category must be 1 to 50 characters")
        }
        let comment = ""
        if len(cells) == 4 { comment = cells[3] }
        if nchars(comment) > 500 {
            return bad_line(line, "comment must be at most 500 characters")
        }
        parsed.append(Row(date, cents!, category, comment))
    }
    let sums: {str: int} = {}
    for r in parsed {
        let m = r.date[0:7]
        sums[m] = sums.get(m, 0) + r.amount
    }
    if me.monthly != none {
        let lim = me.monthly!
        for m in sums.keys() {
            if month_total(me.id, m, 0) + sums[m] > lim {
                fail(409, f"this import would go over the budget in {m}")
            }
        }
    }
    for r in parsed {
        Expense.add(user_id=me.id, amount=r.amount, category=r.category, date=r.date, comment=r.comment)
    }
    return Response(to_json(ImportOut(len(parsed))), status=201, type="application/json")
}

route GET "/expenses/export" (
    me: User = auth,
    category: str? = none,
    from: str = "",
    to: str = "",
    min: int? = none,
    max: int? = none,
    name: str(..50) = "expenses"
) -> Response {
    check_filter_date(from)
    check_filter_date(to)
    let found = filtered(me.id, category, from, to, min, max)
    found.sort(key=e => (e.date, e.id))
    let rows: [[str]] = [["date", "amount", "category", "comment"]]
    for e in found {
        rows.append([e.date, money(e.amount), e.category, e.comment])
    }
    let disp = "attachment; filename=\"" + safe_name(name) + ".csv\""
    return Response(csv_text(rows), status=200, type="text/csv", headers={"Content-Disposition": disp})
}

route GET "/expenses" (
    me: User = auth,
    category: str? = none,
    from: str = "",
    to: str = "",
    min: int? = none,
    max: int? = none,
    sort: str("date" | "amount" | "category") = "date",
    order: str("asc" | "desc") = "desc",
    limit: int(1..200) = 50,
    offset: int(0..) = 0
) -> ExpenseList {
    check_filter_date(from)
    check_filter_date(to)
    let found = filtered(me.id, category, from, to, min, max)
    let desc = order == "desc"
    if sort == "amount" {
        found.sort(key=e => (e.amount, e.id), reverse=desc)
    } elif sort == "category" {
        found.sort(key=e => (e.category, e.id), reverse=desc)
    } else {
        found.sort(key=e => (e.date, e.id), reverse=desc)
    }
    let items: [ExpenseOut] = []
    for e in found[offset:offset + limit] {
        items.append(expense_out(e))
    }
    return ExpenseList(len(found), items)
}

route POST "/expenses" (me: User = auth, body: ExpenseIn) -> 201 ExpenseOut {
    check_expense(body)
    check_limit(me, body.date[0:7], body.amount, 0)
    let e = Expense.add(user_id=me.id, amount=body.amount, category=body.category, date=body.date, comment=body.comment)
    return expense_out(e)
}

route GET "/expenses/{id}" (me: User = auth, id: int) -> ExpenseOut {
    return expense_out(own(me, id))
}

route PUT "/expenses/{id}" (me: User = auth, id: int, body: ExpenseIn) -> ExpenseOut {
    let e = own(me, id)
    check_expense(body)
    check_limit(me, body.date[0:7], body.amount, e.id)
    e.amount = body.amount
    e.category = body.category
    e.date = body.date
    e.comment = body.comment
    return expense_out(e)
}

route DELETE "/expenses/{id}" (me: User = auth, id: int) {
    let e = own(me, id)
    e.delete()
}

route GET "/reports/monthly" (me: User = auth, year: int) -> [MonthOut] {
    let counts: {str: int} = {}
    let totals: {str: int} = {}
    let prefix = str(year)
    for e in Expense.all(user_id=me.id) {
        if e.date[0:4] == prefix {
            let m = e.date[0:7]
            counts[m] = counts.get(m, 0) + 1
            totals[m] = totals.get(m, 0) + e.amount
        }
    }
    let result: [MonthOut] = []
    for m in sorted(counts.keys()) {
        result.append(MonthOut(m, counts[m], totals[m]))
    }
    return result
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```