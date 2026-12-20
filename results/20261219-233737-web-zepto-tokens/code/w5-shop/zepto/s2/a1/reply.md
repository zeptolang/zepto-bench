```zepto
# Small shop: customers order products, the manager maintains products and coupons.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Product { name: str, description: str = "", price: int, stock: int }
table Coupon { code: str unique, percent: int, single_use: bool = false, used: bool = false }
table Order { user_id: int, items: [OrderLine], subtotal: int, discount: int, total: int, coupon: str?, note: str = "", status: str, created_at: int }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Credentials { username: str, password: str }
struct TokenOut { token: str }
struct UserOut { id: int, username: str }

struct NewProduct { name: str(1..100), description: str(..2000) = "", price: int(1..10000000), stock: int(0..1000000) }
struct ProductOut { id: int, name: str, description: str, price: int, stock: int }

struct NewCoupon { code: str(3..30, "[A-Za-z0-9-]+"), percent: int(1..100), single_use: bool = false }
struct CouponOut { id: int, code: str, percent: int, single_use: bool }

struct LineIn { product_id: int, quantity: int(1..1000) }
struct NewOrder { items: [LineIn](1..50), coupon: str? = none, note: str(..500) = "" }
struct OrderLine { product_id: int, name: str, quantity: int, price: int }
struct OrderOut { id: int, items: [OrderLine], subtotal: int, discount: int, total: int, coupon: str?, note: str, status: str, created_at: int }

# Checks the X-Admin-Key header against the ADMIN_KEY environment variable.
fn admin(req: Request) -> bool {
    let key = env("ADMIN_KEY") ?? ""
    let given = req.header("X-Admin-Key") ?? ""
    if key == "" or given != key { fail(403, "admin key required") }
    return true
}

# Finds the logged-in customer from the bearer token.
fn customer(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id) ?? fail(401, "log in first")
}

# Prices are kept in cents: 1250 becomes "12.50".
fn money(cents: int) -> str {
    return f"{cents // 100}.{cents % 100:02d}"
}

fn product_out(p: Product) -> ProductOut {
    return ProductOut(id=p.id, name=p.name, description=p.description, price=p.price, stock=p.stock)
}

fn order_out(o: Order) -> OrderOut {
    return OrderOut(id=o.id, items=o.items, subtotal=o.subtotal, discount=o.discount, total=o.total, coupon=o.coupon, note=o.note, status=o.status, created_at=o.created_at)
}

route GET "/health" () -> str { return "ok" }

# ---- Customers ----

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(id=u.id, username=u.username)
}

route POST "/login" (body: Credentials) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none { fail(401, "wrong username or password") }
    let user = u!
    if not check_password(body.password, user.password) { fail(401, "wrong username or password") }
    let s = Session.add(token=random_token(), user_id=user.id)
    return TokenOut(token=s.token)
}

# ---- Products ----

route POST "/products" (adm: bool = admin, body: NewProduct) -> 201 ProductOut {
    let p = Product.add(name=body.name, description=body.description, price=body.price, stock=body.stock)
    return product_out(p)
}

route PATCH "/products/{id}" (adm: bool = admin, id: int, body: partial NewProduct) -> ProductOut {
    let p = Product.get(id) ?? fail(404, "no such product")
    body.apply(p)
    return product_out(p)
}

route GET "/products/{id}" (id: int) -> ProductOut {
    let p = Product.get(id) ?? fail(404, "no such product")
    return product_out(p)
}

route GET "/products" (q: str = "", sort: str = "") -> [ProductOut] {
    if sort != "" and sort != "name" and sort != "price" and sort != "-price" {
        fail(400, "sort must be name, price or -price")
    }
    let found = [p for p in Product if q.lower() in p.name.lower()]
    if sort == "name" { found.sort(key=p => p.name) }
    if sort == "price" { found.sort(key=p => p.price) }
    if sort == "-price" { found.sort(key=p => -p.price) }
    return [product_out(p) for p in found]
}

route GET "/shop" (q: str = "") -> Html {
    let found = [p for p in Product if q.lower() in p.name.lower()]
    let rows: [Html] = []
    for p in found {
        let price = money(p.price)
        rows.append(html"<tr><td>{p.name}</td><td>{p.description}</td><td>{price}</td></tr>")
    }
    return html"<!doctype html><meta charset=\"utf-8\"><title>Shop</title><form method=\"get\" action=\"/shop\"><input name=\"q\" value=\"{q}\"><button>Search</button></form><table>{rows}</table>"
}

# ---- Coupons ----

route POST "/coupons" (adm: bool = admin, body: NewCoupon) -> 201 CouponOut {
    if Coupon.find(code=body.code) != none { fail(409, "this code exists") }
    let c = Coupon.add(code=body.code, percent=body.percent, single_use=body.single_use)
    return CouponOut(id=c.id, code=c.code, percent=c.percent, single_use=c.single_use)
}

# ---- Orders ----

route POST "/orders" (me: User = customer, body: NewOrder) -> 201 OrderOut {
    # Check products and add up the quantity needed per product (a product may appear in several items).
    let need: {int: int} = {}
    for it in body.items {
        if Product.get(it.product_id) == none { fail(400, "unknown product") }
        need[it.product_id] = need.get(it.product_id, 0) + it.quantity
    }

    # Check the coupon.
    let code = body.coupon ?? ""
    let cp: Coupon? = none
    if code != "" {
        cp = Coupon.find(code=code)
        if cp == none { fail(400, "unknown coupon") }
    }
    let percent = 0
    let coupon_code: str? = none
    if cp != none {
        let c = cp!
        if c.single_use and c.used { fail(409, "this coupon was already used") }
        percent = c.percent
        coupon_code = c.code
    }

    # Check the stock.
    for pid in need.keys() {
        let p = Product.get(pid)!
        if p.stock < need[pid] { fail(409, f"not enough stock for {p.name}") }
    }

    # Build the order lines with the current prices.
    let lines: [OrderLine] = []
    let subtotal = 0
    for it in body.items {
        let p = Product.get(it.product_id)!
        lines.append(OrderLine(product_id=it.product_id, name=p.name, quantity=it.quantity, price=p.price))
        subtotal += it.quantity * p.price
    }
    let discount = (subtotal * percent) // 100
    let total = subtotal - discount

    # Everything is checked; now change the stock and the coupon.
    for pid in need.keys() {
        let p = Product.get(pid)!
        p.stock -= need[pid]
    }
    if cp != none {
        let c = cp!
        if c.single_use { c.used = true }
    }

    let o = Order.add(user_id=me.id, items=lines, subtotal=subtotal, discount=discount, total=total, coupon=coupon_code, note=body.note, status="placed", created_at=now_ms())
    return order_out(o)
}

route GET "/orders" (me: User = customer) -> [OrderOut] {
    let mine = Order.all(user_id=me.id)
    mine.reverse()
    return [order_out(o) for o in mine]
}

route GET "/orders/{id}" (me: User = customer, id: int) -> OrderOut {
    let o = Order.get(id) ?? fail(404, "no such order")
    if o.user_id != me.id { fail(404, "no such order") }
    return order_out(o)
}

route POST "/orders/{id}/cancel" (me: User = customer, id: int) -> OrderOut {
    let o = Order.get(id) ?? fail(404, "no such order")
    if o.user_id != me.id { fail(404, "no such order") }
    if o.status == "cancelled" { fail(409, "this order was already cancelled") }
    for line in o.items {
        let p = Product.get(line.product_id)
        if p != none {
            let pr = p!
            pr.stock += line.quantity
        }
    }
    o.status = "cancelled"
    return order_out(o)
}

route GET "/admin/orders" (adm: bool = admin) -> Html {
    let rows: [Html] = []
    for o in Order {
        let u = User.get(o.user_id)
        let who = "?"
        if u != none { who = u!.username }
        let names = ", ".join([f"{l.name} x{l.quantity}" for l in o.items])
        let coupon = o.coupon ?? "-"
        let total = money(o.total)
        rows.append(html"<tr><td>{o.id}</td><td>{who}</td><td>{names}</td><td>{total}</td><td>{coupon}</td><td>{o.note}</td><td>{o.status}</td></tr>")
    }
    return html"<!doctype html><meta charset=\"utf-8\"><title>Orders</title><table><tr><th>ID</th><th>Customer</th><th>Products</th><th>Total</th><th>Coupon</th><th>Note</th><th>Status</th></tr>{rows}</table>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```