```zepto
# Expense reports: users keep their business expenses, with monthly budgets,
# filtered lists, monthly reports, and CSV import and export.

table User { username: str unique, password: str, budget: int? }
table Session { token: str unique, user_id: int }
table Expense { user_id: int, amount: int, category: str, date: str, comment: str }

struct Login { username: str, password: str }
struct Signup { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Registered { id: int, username: str }
struct TokenOut { token: str }
struct Health { status: str }
struct ExpenseIn { amount: int(1..100000000), category: str(1..50), date: str, comment: str(..500) = "" }
struct ExpenseOut { id: int, amount: int, category: str, date: str, comment: str }
struct ListOut { total: int, items: [ExpenseOut] }
struct MonthOut { month: str, count: int, total: int }
struct BudgetIn { monthly: int? }
struct BudgetOut { monthly: int? }
struct ImportOut { imported: int }
struct ImportError { error: str, line: int }
struct Entry { date: str, amount: int, category: str, comment: str }
struct Filter { category: str, d_from: str, d_to: str, lo: int, hi: int }

fn auth(req: Request) -> User {
    let t = req.bearer()
    if t == "" { fail(401, "log in first") }
    let s = Session.find(token=t) ?? fail(401, "log in first")
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn view(e: Expense) -> ExpenseOut {
    return ExpenseOut(id=e.id, amount=e.amount, category=e.category, date=e.date, comment=e.comment)
}

fn owned(me: User, id: int) -> Expense {
    let e = Expense.get(id) ?? fail(404, "no such expense")
    if e.user_id != me.id { fail(404, "no such expense") }
    return e
}

fn char_len(s: str) -> int {
    return len(list(s))
}

fn well_formed(s: str) -> bool {
    if len(s) != 10 { return false }
    if s[4] != "-" or s[7] != "-" { return false }
    return s[0:4].isdigit() and s[5:7].isdigit() and s[8:10].isdigit()
}

fn is_real_date(s: str) -> bool {
    return well_formed(s) and parse_date(s) != none
}

fn valid_date(s: str) -> bool {
    if not is_real_date(s) { return false }
    let y = int(s[0:4])
    return y >= 2000 and y <= 2099
}

fn check_date(d: str) {
    if not valid_date(d) { fail(400, "date must be an existing day from 2000 to 2099") }
}

fn check_optional_date(d: str) {
    if d != "" and not is_real_date(d) { fail(400, "bad date, use YYYY-MM-DD") }
}

# Parses euros like "12.50", "12" or "12.5" into cents. none if malformed.
fn parse_cents(text: str) -> int? {
    let parts = text.strip().split(".")
    if len(parts) > 2 { return none }
    let whole = parts[0]
    if whole == "" or len(whole) > 9 or not whole.isdigit() { return none }
    let cents = int(whole) * 100
    if len(parts) == 2 {
        let frac = parts[1]
        if len(frac) < 1 or len(frac) > 2 or not frac.isdigit() { return none }
        if len(frac) == 1 {
            cents += int(frac) * 10
        } else {
            cents += int(frac)
        }
    }
    return cents
}

fn cents_text(c: int) -> str {
    return f"{c // 100}.{c % 100:02d}"
}

fn safe_name(name: str) -> str {
    let kept = ""
    for c in name {
        if c.isalnum() or c == "_" or c == "-" { kept += c }
    }
    if kept == "" { return "expenses" }
    return kept
}

# Sum of a user's expenses in one month, leaving out the expense with id skip.
fn month_sum(uid: int, month: str, skip: int) -> int {
    let sum = 0
    for e in Expense.all(user_id=uid) {
        if e.id != skip and e.date[0:7] == month {
            sum += e.amount
        }
    }
    return sum
}

fn ensure_budget(me: User, month: str, extra: int, skip: int) {
    let limit = me.budget ?? -1
    if limit < 0 { return }
    if month_sum(me.id, month, skip) + extra > limit {
        fail(409, f"this expense would put {month} over the budget")
    }
}

fn wanted(e: Expense, f: Filter) -> bool {
    if f.category != "" and e.category != f.category { return false }
    if f.d_from != "" and e.date < f.d_from { return false }
    if f.d_to != "" and e.date > f.d_to { return false }
    return e.amount >= f.lo and e.amount <= f.hi
}

fn pick(uid: int, f: Filter) -> [Expense] {
    let found: [Expense] = []
    for e in Expense.all(user_id=uid) {
        if wanted(e, f) { found.append(e) }
    }
    return found
}

fn order_items(items: [Expense], by: str, desc: bool) {
    if by == "amount" {
        items.sort(key=e => (e.amount, e.id), reverse=desc)
    } elif by == "category" {
        items.sort(key=e => (e.category, e.id), reverse=desc)
    } else {
        items.sort(key=e => (e.date, e.id), reverse=desc)
    }
}

fn import_fail(line: int, msg: str) -> Response {
    return Response(to_json(ImportError(error=msg, line=line)), status=400, type="application/json")
}

route GET "/health" () -> Health {
    return Health(status="ok")
}

route POST "/register" (body: Signup) -> 201 Registered {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return Registered(id=u.id, username=u.username)
}

route POST "/login" (body: Login) -> TokenOut {
    let user = User.find(username=body.username) ?? fail(401, "wrong name or password")
    if not check_password(body.password, user.password) { fail(401, "wrong name or password") }
    let tok = random_token(length=32)
    Session.add(token=tok, user_id=user.id)
    return TokenOut(token=tok)
}

route POST "/expenses" (me: User = auth, body: ExpenseIn) -> 201 ExpenseOut {
    check_date(body.date)
    ensure_budget(me, body.date[0:7], body.amount, -1)
    let e = Expense.add(user_id=me.id, amount=body.amount, category=body.category, date=body.date, comment=body.comment)
    return view(e)
}

route GET "/expenses/export" (me: User = auth, category: str = "", from: str = "", to: str = "", min: int(0..) = 0, max: int(0..) = 1000000000000, name: str(..50) = "expenses") -> Response {
    check_optional_date(from)
    check_optional_date(to)
    let items = pick(me.id, Filter(category=category, d_from=from, d_to=to, lo=min, hi=max))
    items.sort(key=e => (e.date, e.id))
    let rows: [[str]] = [["date", "amount", "category", "comment"]]
    for e in items {
        rows.append([e.date, cents_text(e.amount), e.category, e.comment])
    }
    let file = safe_name(name) + ".csv"
    return Response(csv_text(rows), status=200, type="text/csv", headers={"Content-Disposition": "attachment; filename=\"" + file + "\""})
}

route POST "/expenses/import" (me: User = auth, req: Request) -> Response {
    let rows = csv_rows(req.text())
    if len(rows) == 0 { return import_fail(1, "the file is empty") }
    let head: [str] = []
    for c in rows[0] {
        head.append(c.strip())
    }
    if len(head) > 0 { head[0] = head[0].removeprefix("\u{feff}") }
    if head != ["date", "amount", "category", "comment"] {
        return import_fail(1, "the first line must be date,amount,category,comment")
    }
    let entries: [Entry] = []
    for i in range(1, len(rows)) {
        let row = rows[i]
        if len(row) == 1 and row[0].strip() == "" { continue }
        let line = i + 1
        if len(row) != 4 { return import_fail(line, "a line needs 4 fields: date,amount,category,comment") }
        let date = row[0].strip()
        if not valid_date(date) { return import_fail(line, "bad date, use an existing day from 2000 to 2099") }
        let cents = parse_cents(row[1]) ?? 0
        if cents < 1 or cents > 100000000 { return import_fail(line, "bad amount, use euros like 12.50") }
        let category = row[2].strip()
        if char_len(category) < 1 or char_len(category) > 50 {
            return import_fail(line, "category needs 1 to 50 characters")
        }
        let comment = row[3].strip()
        if char_len(comment) > 500 { return import_fail(line, "comment is longer than 500 characters") }
        entries.append(Entry(date=date, amount=cents, category=category, comment=comment))
    }
    if len(entries) > 1000 { fail(400, "at most 1000 expenses per file") }
    let extra: {str: int} = {}
    for en in entries {
        let m = en.date[0:7]
        extra[m] = extra.get(m, 0) + en.amount
    }
    for m in extra.keys() {
        ensure_budget(me, m, extra[m], -1)
    }
    for en in entries {
        Expense.add(user_id=me.id, amount=en.amount, category=en.category, date=en.date, comment=en.comment)
    }
    return Response(to_json(ImportOut(imported=len(entries))), status=201, type="application/json")
}

route GET "/expenses" (me: User = auth, category: str = "", from: str = "", to: str = "", min: int(0..) = 0, max: int(0..) = 1000000000000, sort: str("date" | "amount" | "category") = "date", order: str("asc" | "desc") = "desc", limit: int(1..200) = 50, offset: int(0..) = 0) -> ListOut {
    check_optional_date(from)
    check_optional_date(to)
    let items = pick(me.id, Filter(category=category, d_from=from, d_to=to, lo=min, hi=max))
    order_items(items, sort, order == "desc")
    let page = items[offset:offset + limit]
    return ListOut(total=len(items), items=[view(e) for e in page])
}

route GET "/expenses/{id}" (me: User = auth, id: int) -> ExpenseOut {
    return view(owned(me, id))
}

route PUT "/expenses/{id}" (me: User = auth, id: int, body: ExpenseIn) -> ExpenseOut {
    let e = owned(me, id)
    check_date(body.date)
    ensure_budget(me, body.date[0:7], body.amount, e.id)
    e.amount = body.amount
    e.category = body.category
    e.date = body.date
    e.comment = body.comment
    return view(e)
}

route DELETE "/expenses/{id}" (me: User = auth, id: int) {
    let e = owned(me, id)
    e.delete()
}

route GET "/reports/monthly" (me: User = auth, year: int(1..9999)) -> [MonthOut] {
    let prefix = f"{year:04d}"
    let counts: {str: int} = {}
    let totals: {str: int} = {}
    for e in Expense.all(user_id=me.id) {
        if e.date[0:4] == prefix {
            let m = e.date[0:7]
            counts[m] = counts.get(m, 0) + 1
            totals[m] = totals.get(m, 0) + e.amount
        }
    }
    let result: [MonthOut] = []
    for m in sorted(counts.keys()) {
        result.append(MonthOut(month=m, count=counts[m], total=totals[m]))
    }
    return result
}

route GET "/budget" (me: User = auth) -> BudgetOut {
    return BudgetOut(monthly=me.budget)
}

route PUT "/budget" (me: User = auth, body: BudgetIn) -> BudgetOut {
    if body.monthly != none {
        let v = body.monthly!
        if v < 1 or v > 1000000000 { fail(400, "monthly must be from 1 to 1000000000 cents") }
    }
    me.budget = body.monthly
    return BudgetOut(monthly=me.budget)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```