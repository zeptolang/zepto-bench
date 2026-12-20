```zepto
# Invoice service: companies issue invoices to customers and track payments.

table Company { name: str, api_key: str unique }

table Customer { company_id: int, name: str, email: str }

table Invoice {
    company_id: int
    customer_id: int
    status: str
    lines: [LineItem]
    net: int
    tax: int
    total: int
    paid: int = 0
    number: str?
    date: str?
    due: str?
    page: str?
    year: int = 0
}

struct LineItem {
    text: str(1..200),
    quantity: int(1..10000),
    price: int(1..10000000),
    tax_rate: int(0..30)
}

struct NewCompany { name: str(1..100) }
struct CompanyOut { id: int, name: str, api_key: str }

struct NewCustomer { name: str(1..100), email: str(3..100) }
struct CustomerOut { id: int, name: str, email: str, open: int }

struct InvoiceIn { customer_id: int, lines: [LineItem](1..50) }
struct SendIn { date: str(date), days: int(0..90) = 14 }
struct PaymentIn { amount: int(1..) }

struct InvoiceOut {
    id: int
    customer_id: int
    status: str
    lines: [LineItem]
    net: int
    tax: int
    total: int
    paid: int
    number: str?
    date: str?
    due: str?
    page: str?
}

struct CustomerTotal { customer_id: int, name: str, total: int }
struct Report { invoices: int, net: int, tax: int, total: int, paid: int, customers: [CustomerTotal] }

fn auth(req: Request) -> Company {
    let key = req.header("X-Api-Key") ?? ""
    let c = Company.find(api_key=key)
    if c == none { fail(401, "wrong or missing API key") }
    return c!
}

fn money(c: int) -> str {
    return f"{c // 100}.{c % 100:02d}"
}

fn net_of(lines: [LineItem]) -> int {
    return sum([l.quantity * l.price for l in lines])
}

fn tax_of(lines: [LineItem]) -> int {
    let base: {int: int} = {}
    for l in lines {
        base[l.tax_rate] = base.get(l.tax_rate, 0) + l.quantity * l.price
    }
    let tax = 0
    for rate, amount in base.items() {
        tax += (amount * rate + 50) // 100
    }
    return tax
}

fn customer_owed(customer_id: int) -> int {
    let owed = 0
    for i in Invoice.all(customer_id=customer_id) {
        if i.status == "sent" {
            owed += i.total - i.paid
        }
    }
    return owed
}

fn customer_out(c: Customer) -> CustomerOut {
    return CustomerOut(c.id, c.name, c.email, customer_owed(c.id))
}

fn own_customer(me: Company, id: int) -> Customer {
    let c = Customer.get(id) ?? fail(404, "no such customer")
    if c.company_id != me.id { fail(404, "no such customer") }
    return c
}

fn own_invoice(me: Company, id: int) -> Invoice {
    let i = Invoice.get(id) ?? fail(404, "no such invoice")
    if i.company_id != me.id { fail(404, "no such invoice") }
    return i
}

fn check_customer(me: Company, customer_id: int) {
    let c = Customer.get(customer_id) ?? fail(400, "unknown customer")
    if c.company_id != me.id { fail(400, "unknown customer") }
}

fn customer_name(id: int) -> str {
    let c = Customer.get(id)!
    return c.name
}

fn show(i: Invoice) -> InvoiceOut {
    return InvoiceOut(i.id, i.customer_id, i.status, i.lines, i.net, i.tax, i.total, i.paid, i.number, i.date, i.due, i.page)
}

fn sort_key(i: Invoice, order: str) -> (int, int) {
    if order == "-total" { return (-i.total, i.id) }
    if order == "-id" { return (-i.id, 0) }
    return (i.id, 0)
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/companies" (body: NewCompany) -> 201 CompanyOut {
    let c = Company.add(name=body.name, api_key=random_token(40))
    return CompanyOut(c.id, c.name, c.api_key)
}

route POST "/customers" (me: Company = auth, body: NewCustomer) -> 201 CustomerOut {
    if "@" not in body.email { fail(400, "the e-mail needs an @") }
    let c = Customer.add(company_id=me.id, name=body.name, email=body.email)
    return customer_out(c)
}

route GET "/customers/{id}" (me: Company = auth, id: int) -> CustomerOut {
    return customer_out(own_customer(me, id))
}

route GET "/customers" (me: Company = auth, q: str = "") -> [CustomerOut] {
    let needle = q.lower()
    let found: [Customer] = []
    for c in Customer.all(company_id=me.id) {
        if needle in c.name.lower() or needle in c.email.lower() {
            found.append(c)
        }
    }
    found.sort(key=c => c.name)
    return [customer_out(c) for c in found]
}

route POST "/invoices" (me: Company = auth, body: InvoiceIn) -> 201 InvoiceOut {
    check_customer(me, body.customer_id)
    let net = net_of(body.lines)
    let tax = tax_of(body.lines)
    let inv = Invoice.add(company_id=me.id, customer_id=body.customer_id, status="draft", lines=body.lines, net=net, tax=tax, total=net + tax)
    return show(inv)
}

route PUT "/invoices/{id}" (me: Company = auth, id: int, body: InvoiceIn) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only drafts can be changed") }
    check_customer(me, body.customer_id)
    inv.customer_id = body.customer_id
    inv.lines = body.lines
    inv.net = net_of(body.lines)
    inv.tax = tax_of(body.lines)
    inv.total = inv.net + inv.tax
    return show(inv)
}

route DELETE "/invoices/{id}" (me: Company = auth, id: int) {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only drafts can be deleted") }
    inv.delete()
}

route POST "/invoices/{id}/send" (me: Company = auth, id: int, body: SendIn) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "draft" { fail(409, "only drafts can be sent") }
    let y = int(body.date[:4])
    if y < 2000 or y > 2099 { fail(400, "the date must be from 2000 to 2099") }
    let used = len([o for o in Invoice.all(company_id=me.id) if o.year == y])
    inv.status = "sent"
    inv.number = f"{y}-{used + 1:04d}"
    inv.date = body.date
    inv.due = add_days(body.date, body.days)
    inv.year = y
    inv.page = "/view/" + random_token(32)
    return show(inv)
}

route POST "/invoices/{id}/payments" (me: Company = auth, id: int, body: PaymentIn) -> 201 InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "sent" { fail(409, "only sent invoices can be paid") }
    let due_amt = inv.total - inv.paid
    if body.amount > due_amt { fail(409, "the amount is more than what is open") }
    inv.paid += body.amount
    if inv.paid == inv.total {
        inv.status = "paid"
    }
    return show(inv)
}

route POST "/invoices/{id}/cancel" (me: Company = auth, id: int) -> InvoiceOut {
    let inv = own_invoice(me, id)
    if inv.status != "sent" or inv.paid != 0 {
        fail(409, "only sent invoices without payments can be cancelled")
    }
    inv.status = "cancelled"
    return show(inv)
}

route GET "/invoices/{id}" (me: Company = auth, id: int) -> InvoiceOut {
    return show(own_invoice(me, id))
}

route GET "/invoices" (me: Company = auth, status: str("draft" | "sent" | "paid" | "cancelled") = "", customer_id: int? = none, overdue_on: str(date) = "", sort: str("id" | "-id" | "-total") = "id") -> [InvoiceOut] {
    let found: [Invoice] = []
    for i in Invoice.all(company_id=me.id) {
        if status != "" and i.status != status { continue }
        if customer_id != none and i.customer_id != customer_id! { continue }
        if overdue_on != "" {
            if i.status != "sent" or i.due == none or i.due! >= overdue_on { continue }
        }
        found.append(i)
    }
    found.sort(key=i => sort_key(i, sort))
    return [show(i) for i in found]
}

route GET "/report" (me: Company = auth, year: int(2000..2099)) -> Report {
    let n = 0
    let net = 0
    let tax = 0
    let total = 0
    let paid = 0
    let per_customer: {int: int} = {}
    for i in Invoice.all(company_id=me.id) {
        if i.year == year and (i.status == "sent" or i.status == "paid") {
            n += 1
            net += i.net
            tax += i.tax
            total += i.total
            paid += i.paid
            per_customer[i.customer_id] = per_customer.get(i.customer_id, 0) + i.total
        }
    }
    let rows: [CustomerTotal] = []
    for cid, t in per_customer.items() {
        rows.append(CustomerTotal(cid, customer_name(cid), t))
    }
    rows.sort(key=r => (-r.total, r.name))
    return Report(n, net, tax, total, paid, rows)
}

route GET "/export" (me: Company = auth, year: int(2000..2099)) -> Response {
    let invs = [i for i in Invoice.all(company_id=me.id) if i.year == year]
    invs.sort(key=i => i.number ?? "")
    let rows: [[str]] = [["number", "date", "customer", "net", "tax", "total", "paid", "status"]]
    for i in invs {
        rows.append([i.number ?? "", i.date ?? "", customer_name(i.customer_id), money(i.net), money(i.tax), money(i.total), money(i.paid), i.status])
    }
    return Response(csv_text(rows), type="text/csv; charset=utf-8")
}

route GET "/view/{token}" (token: str) -> Html {
    let inv = Invoice.find(page="/view/" + token) ?? fail(404, "no such invoice")
    let co = Company.get(inv.company_id)!
    let cu = Customer.get(inv.customer_id)!
    let num = inv.number ?? ""
    let day = inv.date ?? ""
    let due = inv.due ?? ""
    let rows = [html"<tr><td>{l.text}</td><td>{l.quantity}</td></tr>" for l in inv.lines]
    let total = money(inv.total)
    return html"<!doctype html><html><head><meta charset=utf-8><title>Invoice {num}</title></head><body><h1>Invoice {num}</h1><p>From {co.name} to {cu.name}</p><p>Date {day}, due {due}</p><table>{rows}</table><p>Total {total}</p></body></html>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```