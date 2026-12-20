```zepto
# Invoice service: companies keep customers and invoices.
# Customers see each sent invoice as a web page.

table Company { name: str, key_hash: str unique }

table Customer { company_id: int, name: str, email: str }

table Counter { company_id: int, year: int, last_no: int }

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
    page: str?
}

struct Line {
    text: str(1..200)
    quantity: int(1..10000)
    price: int(1..10000000)
    tax_rate: int(0..30)
}

struct NewCompany { name: str(1..100) }
struct CompanyOut { id: int, name: str, api_key: str }

struct NewCustomer { name: str(1..100), email: str(3..100) }
struct CustomerOut { id: int, name: str, email: str, open: int }

struct InvoiceIn { customer_id: int, lines: [Line](1..50) }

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

struct SendIn { date: str(date), days: int(0..90) = 14 }
struct PaymentIn { amount: int(1..) }

struct CustomerTotal { customer_id: int, name: str, total: int }
struct ReportOut {
    invoices: int
    net: int
    tax: int
    total: int
    paid: int
    customers: [CustomerTotal]
}

# ---------- helpers ----------

fn money(c: int) -> str {
    let whole = c // 100
    let cents = c % 100
    return f"{whole}.{cents:02d}"
}

fn is_date(s: str) -> bool {
    if len(s) != 10 or s[4] != "-" or s[7] != "-" { return false }
    let a = s[0:4]
    let b = s[5:7]
    let c = s[8:10]
    if not (a.isdigit() and b.isdigit() and c.isdigit()) { return false }
    let y = int(a)
    let m = int(b)
    let d = int(c)
    if m < 1 or m > 12 { return false }
    let dim = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    let last = dim[m - 1]
    if m == 2 and y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) { last = 29 }
    return d >= 1 and d <= last
}

fn in_year(inv: Invoice, year: int) -> bool {
    let d = inv.date ?? ""
    return d.startswith(str(year) + "-")
}

# Returns (net, tax, total) in cents. Tax is computed per rate, rounded half up.
fn totals(lines: [Line]) -> (int, int, int) {
    let net = 0
    let by_rate: {int: int} = {}
    for l in lines {
        let amount = l.quantity * l.price
        net += amount
        by_rate[l.tax_rate] = by_rate.get(l.tax_rate, 0) + amount
    }
    let tax = 0
    for rate, amount in by_rate.items() {
        tax += (amount * rate + 50) // 100
    }
    return (net, tax, net + tax)
}

fn open_amount(customer_id: int) -> int {
    let owed = 0
    for inv in Invoice.all(customer_id=customer_id) {
        if inv.status == "sent" {
            owed += inv.total - inv.paid
        }
    }
    return owed
}

fn customer_out(c: Customer) -> CustomerOut {
    return CustomerOut(id=c.id, name=c.name, email=c.email, open=open_amount(c.id))
}

fn invoice_out(inv: Invoice) -> InvoiceOut {
    return InvoiceOut(
        id=inv.id,
        customer_id=inv.customer_id,
        status=inv.status,
        lines=inv.lines,
        net=inv.net,
        tax=inv.tax,
        total=inv.total,
        paid=inv.paid,
        number=inv.number,
        date=inv.date,
        due=inv.due,
        page=inv.page,
    )
}

fn company_auth(req: Request) -> Company {
    let key = req.header("X-Api-Key") ?? ""
    let c = Company.find(key_hash=sha256(key))
    if c == none { fail(401, "a valid X-Api-Key header is needed") }
    return c
}

fn own_customer(me: Company, id: int) -> Customer {
    let c = Customer.get(id) ?? fail(404, "no such customer")
    if c.company_id != me.id { fail(404, "no such customer") }
    return c
}

fn own_invoice(me: Company, id: int) -> Invoice {
    let inv = Invoice.get(id) ?? fail(404, "no such invoice")
    if inv.company_id != me.id { fail(404, "no such invoice") }
    return inv
}

fn check_customer(me: Company, id: int) -> Customer {
    let c = Customer.get(id) ?? fail(400, "unknown customer")
    if c.company_id != me.id { fail(400, "unknown customer") }
    return c
}

# ---------- companies ----------

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/companies" (body: NewCompany) -> 201 CompanyOut {
    let key = random_token(40)
    let c = Company.add(name=body.name, key_hash=sha256(key))
    return CompanyOut(id=c.id, name=c.name, api_key=key)
}

# ---------- customers ----------

route POST "/customers" (me: Company = company_auth, body: NewCustomer) -> 201 CustomerOut {
    if "@" not in body.email { fail(400, "the e-mail needs an @") }
    let c = Customer.add(company_id=me.id, name=body.name, email=body.email)
    return customer_out(c)
}

route GET "/customers/{id}" (me: Company = company_auth, id: int) -> CustomerOut {
    return customer_out(own_customer(me, id))
}

route GET "/customers" (me: Company = company_auth, q: str = "") -> [CustomerOut] {
    let needle = q.lower()
    let found: [CustomerOut] = []
    for c in Customer.all(company_id=me.id) {
        if needle in c.name.lower() or needle in c.email.lower() {
            found.append(customer_out(c))
        }
    }
    found.sort(key=x => x.name)
    return found
}

# ---------- invoices ----------

route POST "/invoices" (me: Company = company_auth, body: InvoiceIn) -> 201 InvoiceOut {
    check_customer(me, body.customer_id)
    let net, tax, total = totals(body.lines)
    let inv = Invoice.add(
        company_id=me.id,
        customer_id=body.customer_id,
        status="draft",
        lines=body.lines,
        net=net,
        tax=tax,
        total=total,
    )
    return invoice_out(inv)
}

route PUT "/invoices/{id}" (me: Company = company_auth, id: int, body: InvoiceIn) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only a draft can be changed") }
    check_customer(me, body.customer_id)
    let net, tax, total = totals(body.lines)
    inv.customer_id = body.customer_id
    inv.lines = body.lines
    inv.net = net
    inv.tax = tax
    inv.total = total
    return invoice_out(inv)
}

route DELETE "/invoices/{id}" (me: Company = company_auth, id: int) {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only a draft can be deleted") }
    inv.delete()
}

route POST "/invoices/{id}/send" (me: Company = company_auth, id: int, body: SendIn) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only a draft can be sent") }
    let year = int(body.date[:4])
    if year < 2000 or year > 2099 { fail(400, "date must be from 2000 to 2099") }
    let counter = Counter.find(company_id=me.id, year=year) ?? Counter.add(company_id=me.id, year=year, last_no=0)
    counter.last_no = counter.last_no + 1
    inv.number = f"{year}-{counter.last_no:04d}"
    inv.date = body.date
    inv.due = add_days(body.date, body.days)
    inv.page = "/view/" + random_token(32)
    inv.status = "sent"
    return invoice_out(inv)
}

route POST "/invoices/{id}/payments" (me: Company = company_auth, id: int, body: PaymentIn) -> 201 InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "sent" { fail(409, "payments are only for sent invoices") }
    if body.amount > inv.total - inv.paid { fail(409, "the amount is more than what is open") }
    inv.paid = inv.paid + body.amount
    if inv.paid == inv.total { inv.status = "paid" }
    return invoice_out(inv)
}

route POST "/invoices/{id}/cancel" (me: Company = company_auth, id: int) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "sent" or inv.paid != 0 {
        fail(409, "only sent invoices without payments can be cancelled")
    }
    inv.status = "cancelled"
    return invoice_out(inv)
}

route GET "/invoices/{id}" (me: Company = company_auth, id: int) -> InvoiceOut {
    return invoice_out(own_invoice(me, id))
}

route GET "/invoices" (me: Company = company_auth, sort: str("id" | "-id" | "-total") = "id", status: str = "", customer_id: int? = none, overdue_on: str = "") -> [InvoiceOut] {
    let known = ["draft", "sent", "paid", "cancelled"]
    if status != "" and status not in known { fail(400, "unknown status") }
    if overdue_on != "" and not is_date(overdue_on) { fail(400, "overdue_on must be a date like 2031-06-30") }
    let found: [Invoice] = []
    for inv in Invoice.all(company_id=me.id) {
        if status != "" and inv.status != status { continue }
        if customer_id != none {
            if inv.customer_id != customer_id! { continue }
        }
        if overdue_on != "" {
            if inv.status != "sent" or (inv.due ?? "") >= overdue_on { continue }
        }
        found.append(inv)
    }
    if sort == "-total" {
        found.sort(key=i => (-i.total, i.id))
    } else {
        found.sort(key=i => i.id)
        if sort == "-id" { found.reverse() }
    }
    return [invoice_out(i) for i in found]
}

# ---------- evaluation ----------

route GET "/report" (me: Company = company_auth, year: int(2000..2099)) -> ReportOut {
    let n_inv = 0
    let net = 0
    let tax = 0
    let total = 0
    let paid = 0
    let per: {int: int} = {}
    for inv in Invoice.all(company_id=me.id) {
        if inv.status != "sent" and inv.status != "paid" { continue }
        if not in_year(inv, year) { continue }
        n_inv += 1
        net += inv.net
        tax += inv.tax
        total += inv.total
        paid += inv.paid
        per[inv.customer_id] = per.get(inv.customer_id, 0) + inv.total
    }
    let rows: [CustomerTotal] = []
    for cid, t in per.items() {
        let cust = Customer.get(cid)!
        rows.append(CustomerTotal(customer_id=cid, name=cust.name, total=t))
    }
    rows.sort(key=r => (-r.total, r.name, r.customer_id))
    return ReportOut(invoices=n_inv, net=net, tax=tax, total=total, paid=paid, customers=rows)
}

route GET "/export" (me: Company = company_auth, year: int(2000..2099)) -> Response {
    let found: [Invoice] = []
    for inv in Invoice.all(company_id=me.id) {
        if inv.status != "draft" and in_year(inv, year) {
            found.append(inv)
        }
    }
    found.sort(key=i => i.number ?? "")
    let rows: [[str]] = [["number", "date", "customer", "net", "tax", "total", "paid", "status"]]
    for inv in found {
        let cust = Customer.get(inv.customer_id)!
        rows.append([
            inv.number ?? "",
            inv.date ?? "",
            cust.name,
            money(inv.net),
            money(inv.tax),
            money(inv.total),
            money(inv.paid),
            inv.status,
        ])
    }
    return Response(csv_text(rows), type="text/csv")
}

# ---------- customer web page ----------

route GET "/view/{token}" (token: str) -> Html {
    # The stored address is the full path "/view/<token>".
    let inv = Invoice.find(page="/view/" + token) ?? fail(404, "no such page")
    let company = Company.get(inv.company_id)!
    let customer = Customer.get(inv.customer_id)!
    let number = inv.number ?? ""
    let date = inv.date ?? ""
    let due = inv.due ?? ""
    let rows = [html"<tr><td>{l.text}</td><td>{l.quantity}</td></tr>" for l in inv.lines]
    let total = money(inv.total)
    return html"<!doctype html><html><head><meta charset='utf-8'><title>Invoice {number}</title></head><body><h1>Invoice {number}</h1><p>From: {company.name}</p><p>To: {customer.name}</p><p>Date: {date}</p><p>Due: {due}</p><table><tr><th>Text</th><th>Quantity</th></tr>{rows}</table><p>Total: {total}</p></body></html>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```