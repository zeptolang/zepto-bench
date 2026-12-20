```zepto
# Invoice service: small companies write invoices, customers see them as web pages.

table Company { name: str, api_key: str unique }

table Customer {
    company_id: int
    name: str
    email: str
}

table Invoice {
    company_id: int
    customer_id: int
    status: str
    lines: [Line]
    net: int
    tax: int
    total: int
    paid: int = 0
    number: str?
    date: str?
    due: str?
    token: str?
}

struct NewCompany { name: str(1..100) }
struct CompanyOut { id: int, name: str, api_key: str }

struct NewCustomer { name: str(1..100), email: str(3..100, ".*@.*") }
struct CustomerOut { id: int, name: str, email: str, open: int }

struct Line {
    text: str(1..200)
    quantity: int(1..10000)
    price: int(1..10000000)
    tax_rate: int(0..30)
}

struct NewInvoice { customer_id: int, lines: [Line](1..50) }
struct SendIn { date: str(date), days: int(0..90) = 14 }
struct PaymentIn { amount: int(1..) }

struct InvoiceOut {
    id: int
    customer_id: int
    status: str
    lines: [Line]
    net: int
    tax: int
    total: int
    paid: int
    number: str?
    date: str?
    due: str?
    page: str?
}

struct ReportLine { customer_id: int, name: str, total: int }
struct Report {
    invoices: int
    net: int
    tax: int
    total: int
    paid: int
    customers: [ReportLine]
}

# ---------- helpers ----------

fn auth(req: Request) -> Company {
    let key = req.header("X-Api-Key") ?? ""
    if key == "" { fail(401, "missing X-Api-Key header") }
    return Company.find(api_key=key) ?? fail(401, "unknown API key")
}

fn own_customer(me: Company, id: int) -> Customer {
    let c = Customer.get(id) ?? fail(404, "no such customer")
    if c.company_id != me.id { fail(404, "no such customer") }
    return c
}

fn customer_for_invoice(me: Company, id: int) -> Customer {
    let c = Customer.get(id) ?? fail(400, "unknown customer")
    if c.company_id != me.id { fail(400, "unknown customer") }
    return c
}

fn own_invoice(me: Company, id: int) -> Invoice {
    let inv = Invoice.get(id) ?? fail(404, "no such invoice")
    if inv.company_id != me.id { fail(404, "no such invoice") }
    return inv
}

fn money(c: int) -> str {
    let whole = c // 100
    let cents = c % 100
    return f"{whole}.{cents:02d}"
}

# returns (net, tax, total)
fn compute(lines: [Line]) -> (int, int, int) {
    let net = 0
    let by_rate: {int: int} = {}
    for l in lines {
        let amount = l.quantity * l.price
        net += amount
        by_rate[l.tax_rate] = by_rate.get(l.tax_rate, 0) + amount
    }
    let tax = 0
    for rate, base in by_rate.items() {
        tax += (base * rate + 50) // 100
    }
    return (net, tax, net + tax)
}

fn customer_open(c: Customer) -> int {
    let owed = 0
    for i in Invoice.all(customer_id=c.id) {
        if i.status == "sent" {
            owed += i.total - i.paid
        }
    }
    return owed
}

fn customer_out(c: Customer) -> CustomerOut {
    return CustomerOut(c.id, c.name, c.email, customer_open(c))
}

fn invoice_out(inv: Invoice) -> InvoiceOut {
    let page: str? = none
    if inv.token != none {
        page = "/view/" + (inv.token ?? "")
    }
    return InvoiceOut(inv.id, inv.customer_id, inv.status, inv.lines, inv.net, inv.tax, inv.total, inv.paid, inv.number, inv.date, inv.due, page)
}

fn is_date(s: str) -> bool {
    if len(s) != 10 { return false }
    if s[4] != "-" or s[7] != "-" { return false }
    let y = parse_int(s[0:4]) ?? 0
    let m = parse_int(s[5:7]) ?? 0
    let d = parse_int(s[8:10]) ?? 0
    if y < 1 or m < 1 or m > 12 or d < 1 { return false }
    let months = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    let days = months[m - 1]
    if m == 2 and y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) {
        days = 29
    }
    return d <= days
}

# ---------- companies ----------

route POST "/companies" (body: NewCompany) -> 201 CompanyOut {
    let c = Company.add(name=body.name, api_key=random_token(32))
    return CompanyOut(c.id, c.name, c.api_key)
}

# ---------- customers ----------

route POST "/customers" (me: Company = auth, body: NewCustomer) -> 201 CustomerOut {
    let c = Customer.add(company_id=me.id, name=body.name, email=body.email)
    return customer_out(c)
}

route GET "/customers/{id}" (me: Company = auth, id: int) -> CustomerOut {
    return customer_out(own_customer(me, id))
}

route GET "/customers" (me: Company = auth, q: str = "") -> [CustomerOut] {
    let needle = q.lower()
    let found = [x for x in Customer.all(company_id=me.id) if needle in x.name.lower() or needle in x.email.lower()]
    found.sort(key=x => x.name)
    return [customer_out(x) for x in found]
}

# ---------- invoices ----------

route POST "/invoices" (me: Company = auth, body: NewInvoice) -> 201 InvoiceOut {
    customer_for_invoice(me, body.customer_id)
    let net, tax, total = compute(body.lines)
    let inv = Invoice.add(company_id=me.id, customer_id=body.customer_id, status="draft", lines=body.lines, net=net, tax=tax, total=total)
    return invoice_out(inv)
}

route PUT "/invoices/{id}" (me: Company = auth, id: int, body: NewInvoice) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only drafts can be changed") }
    customer_for_invoice(me, body.customer_id)
    let net, tax, total = compute(body.lines)
    inv.customer_id = body.customer_id
    inv.lines = body.lines
    inv.net = net
    inv.tax = tax
    inv.total = total
    return invoice_out(inv)
}

route DELETE "/invoices/{id}" (me: Company = auth, id: int) {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only drafts can be deleted") }
    inv.delete()
}

route POST "/invoices/{id}/send" (me: Company = auth, id: int, body: SendIn) -> InvoiceOut {
    let inv = own_invoice(me, id)
    let year = int(body.date[:4])
    if year < 2000 or year > 2099 { fail(400, "date must be between 2000 and 2099") }
    if inv.status != "draft" { fail(409, "only drafts can be sent") }
    let prefix = f"{year}-"
    let n = 1 + len([x for x in Invoice.all(company_id=me.id) if (x.number ?? "").startswith(prefix)])
    inv.number = f"{year}-{n:04d}"
    inv.date = body.date
    inv.due = add_days(body.date, body.days)
    inv.token = random_token(32)
    inv.status = "sent"
    return invoice_out(inv)
}

route POST "/invoices/{id}/payments" (me: Company = auth, id: int, body: PaymentIn) -> 201 InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "sent" { fail(409, "only sent invoices take payments") }
    let owed = inv.total - inv.paid
    if body.amount > owed { fail(409, "amount is more than what is open") }
    inv.paid += body.amount
    if inv.paid == inv.total {
        inv.status = "paid"
    }
    return invoice_out(inv)
}

route POST "/invoices/{id}/cancel" (me: Company = auth, id: int) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "sent" or inv.paid != 0 {
        fail(409, "only sent invoices without payments can be cancelled")
    }
    inv.status = "cancelled"
    return invoice_out(inv)
}

route GET "/invoices/{id}" (me: Company = auth, id: int) -> InvoiceOut {
    return invoice_out(own_invoice(me, id))
}

route GET "/invoices" (me: Company = auth, status: str = "", customer_id: int = 0, overdue_on: str = "", sort: str("id" | "-id" | "-total") = "id") -> [InvoiceOut] {
    if status != "" and status not in ["draft", "sent", "paid", "cancelled"] {
        fail(400, "unknown status")
    }
    if overdue_on != "" and not is_date(overdue_on) {
        fail(400, "overdue_on must be a date like 2031-06-30")
    }
    let found: [Invoice] = []
    for inv in Invoice.all(company_id=me.id) {
        if status != "" and inv.status != status { continue }
        if customer_id != 0 and inv.customer_id != customer_id { continue }
        if overdue_on != "" and (inv.status != "sent" or (inv.due ?? "") >= overdue_on) { continue }
        found.append(inv)
    }
    if sort == "-id" {
        found.sort(key=i => -i.id)
    } elif sort == "-total" {
        found.sort(key=i => (-i.total, i.id))
    } else {
        found.sort(key=i => i.id)
    }
    return [invoice_out(i) for i in found]
}

# ---------- evaluation ----------

route GET "/report" (me: Company = auth, year: int(2000..2099)) -> Report {
    let prefix = f"{year}-"
    let n = 0
    let net = 0
    let tax = 0
    let total = 0
    let paid = 0
    let per: {int: int} = {}
    for i in Invoice.all(company_id=me.id) {
        if i.status != "sent" and i.status != "paid" { continue }
        if not ((i.date ?? "").startswith(prefix)) { continue }
        n += 1
        net += i.net
        tax += i.tax
        total += i.total
        paid += i.paid
        per[i.customer_id] = per.get(i.customer_id, 0) + i.total
    }
    let rows: [ReportLine] = []
    for cid, amount in per.items() {
        let c = Customer.get(cid)!
        rows.append(ReportLine(cid, c.name, amount))
    }
    rows.sort(key=r => (-r.total, r.name))
    return Report(n, net, tax, total, paid, rows)
}

route GET "/export" (me: Company = auth, year: int(2000..2099)) -> Response {
    let prefix = f"{year}-"
    let found: [Invoice] = [x for x in Invoice.all(company_id=me.id) if (x.date ?? "").startswith(prefix)]
    found.sort(key=x => x.number ?? "")
    let rows: [[str]] = [["number", "date", "customer", "net", "tax", "total", "paid", "status"]]
    for i in found {
        let c = Customer.get(i.customer_id)!
        rows.append([i.number ?? "", i.date ?? "", c.name, money(i.net), money(i.tax), money(i.total), money(i.paid), i.status])
    }
    return Response(csv_text(rows), type="text/csv")
}

# ---------- web page and health ----------

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route GET "/view/{token}" (token: str) -> Html {
    let inv = Invoice.find(token=token) ?? fail(404, "no such page")
    let company = Company.get(inv.company_id)!
    let customer = Customer.get(inv.customer_id)!
    let number = inv.number ?? ""
    let date = inv.date ?? ""
    let due = inv.due ?? ""
    let total = money(inv.total)
    let rows = [html"<tr><td>{l.text}</td><td>{l.quantity}</td></tr>" for l in inv.lines]
    return html"<!doctype html><html><head><meta charset='utf-8'><title>Invoice {number}</title></head><body><h1>Invoice {number}</h1><p>From: {company.name}</p><p>To: {customer.name}</p><p>Date: {date}</p><p>Due: {due}</p><table><tr><th>Text</th><th>Quantity</th></tr>{rows}</table><p>Total: {total}</p></body></html>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```