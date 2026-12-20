```zepto
# Small shop: customers, products, coupons and orders.

table Customer { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Product { name: str, description: str = "", price: int, stock: int }
table Coupon { code: str unique, percent: int, single_use: bool = false, used: bool = false }
table Order { customer_id: int, username: str, subtotal: int, discount: int, total: int, coupon: str?, note: str, status: str, created_at: int }
table OrderItem { order_id: int, product_id: int, name: str, quantity: int, price: int }

struct Registration { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct LoginIn { username: str, password: str }
struct UserOut { id: int, username: str }

struct ProductIn { name: str(1..100), description: str(..2000) = "", price: int(1..10000000), stock: int(0..1000000) }
struct ProductOut { id: int, name: str, description: str, price: int, stock: int }

struct CouponIn { code: str(3..30, "[A-Za-z0-9-]+"), percent: int(1..100), single_use: bool = false }
struct CouponOut { id: int, code: str, percent: int, single_use: bool }

struct OrderLine { product_id: int, quantity: int(1..1000) }
struct NewOrder { items: [OrderLine](1..50), coupon: str?, note: str(..500) = "" }
struct OrderItemOut { product_id: int, name: str, quantity: int, price: int }
struct OrderOut { id: int, items: [OrderItemOut], subtotal: int, discount: int, total: int, coupon: str?, note: str, status: str, created_at: int }

struct AdminMark { ok: bool = true }

fn money(cents: int) -> str {
    return f"{cents // 100}.{cents % 100:02d}"
}

fn auth(req: Request) -> Customer {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return Customer.get(s.user_id) ?? fail(401, "log in first")
}

fn check_admin(req: Request) -> AdminMark {
    let expected = env("ADMIN_KEY") ?? ""
    let given = req.header("X-Admin-Key") ?? ""
    if expected == "" or given != expected { fail(403, "admin key required") }
    return AdminMark()
}

fn product_out(p: Product) -> ProductOut {
    return ProductOut(p.id, p.name, p.description, p.price, p.stock)
}

fn order_out(o: Order) -> OrderOut {
    let items = [OrderItemOut(i.product_id, i.name, i.quantity, i.price) for i in OrderItem.all(order_id=o.id)]
    return OrderOut(o.id, items, o.subtotal, o.discount, o.total, o.coupon, o.note, o.status, o.created_at)
}

fn shop_row(p: Product) -> Html {
    let price = money(p.price)
    return html"<li><b>{p.name}</b> <span>{p.description}</span> <i>{price}</i></li>"
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/register" (body: Registration) -> 201 UserOut {
    if Customer.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = Customer.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: LoginIn) -> {str: str} {
    let u = Customer.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(48), user_id=u.id)
    return {"token": s.token}
}

route POST "/products" (adm: AdminMark = check_admin, body: ProductIn) -> 201 ProductOut {
    let p = Product.add(name=body.name, description=body.description, price=body.price, stock=body.stock)
    return product_out(p)
}

route PATCH "/products/{id}" (adm: AdminMark = check_admin, id: int, body: partial ProductIn) -> ProductOut {
    let p = Product.get(id) ?? fail(404, "no such product")
    body.apply(p)
    return product_out(p)
}

route GET "/products/{id}" (id: int) -> ProductOut {
    let p = Product.get(id) ?? fail(404, "no such product")
    return product_out(p)
}

route GET "/products" (q: str = "", sort: str = "") -> [ProductOut] {
    if sort not in ["", "name", "price", "-price"] { fail(400, "sort must be name, price or -price") }
    let found = [product_out(p) for p in Product if q.lower() in p.name.lower()]
    if sort == "name" { found.sort(key=p => p.name) }
    if sort == "price" { found.sort(key=p => p.price) }
    if sort == "-price" { found.sort(key=p => -p.price) }
    return found
}

route GET "/shop" (q: str = "") -> Html {
    let rows = [shop_row(p) for p in Product if q.lower() in p.name.lower()]
    return html"<!doctype html><meta charset='utf-8'><title>Shop</title><form method='get' action='/shop'><input name='q' value='{q}'><button>Search</button></form><ul>{rows}</ul>"
}

route POST "/coupons" (adm: AdminMark = check_admin, body: CouponIn) -> 201 CouponOut {
    if Coupon.find(code=body.code) != none { fail(409, "this code exists") }
    let c = Coupon.add(code=body.code, percent=body.percent, single_use=body.single_use)
    return CouponOut(c.id, c.code, c.percent, c.single_use)
}

route POST "/orders" (me: Customer = auth, body: NewOrder) -> 201 OrderOut {
    let discount_pct = 0
    let code: str? = none
    if body.coupon != none {
        let c = Coupon.find(code=body.coupon!) ?? fail(400, "unknown coupon")
        if c.used { fail(409, "this single-use coupon was already used") }
        if c.single_use { c.used = true }
        discount_pct = c.percent
        code = c.code
    }
    let subtotal = 0
    let prods: [Product] = []
    for line in body.items {
        let p = Product.get(line.product_id) ?? fail(400, "unknown product")
        if p.stock < line.quantity { fail(409, f"not enough stock for {p.name}") }
        p.stock -= line.quantity
        subtotal += p.price * line.quantity
        prods.append(p)
    }
    let discount = subtotal * discount_pct // 100
    let total = subtotal - discount
    let o = Order.add(customer_id=me.id, username=me.username, subtotal=subtotal, discount=discount, total=total, coupon=code, note=body.note, status="placed", created_at=now())
    for i, line in enumerate(body.items) {
        let p = prods[i]
        OrderItem.add(order_id=o.id, product_id=p.id, name=p.name, quantity=line.quantity, price=p.price)
    }
    return order_out(o)
}

route GET "/orders" (me: Customer = auth) -> [OrderOut] {
    return [order_out(o) for o in reversed(Order.all(customer_id=me.id))]
}

route GET "/orders/{id}" (me: Customer = auth, id: int) -> OrderOut {
    let o = Order.get(id) ?? fail(404, "no such order")
    if o.customer_id != me.id { fail(404, "no such order") }
    return order_out(o)
}

route POST "/orders/{id}/cancel" (me: Customer = auth, id: int) -> OrderOut {
    let o = Order.get(id) ?? fail(404, "no such order")
    if o.customer_id != me.id { fail(404, "no such order") }
    if o.status == "cancelled" { fail(409, "this order is already cancelled") }
    for i in OrderItem.all(order_id=o.id) {
        let p = Product.get(i.product_id) ?? fail(500, "product missing")
        p.stock += i.quantity
    }
    o.status = "cancelled"
    return order_out(o)
}

route GET "/admin/orders" (adm: AdminMark = check_admin) -> Html {
    let rows: [Html] = []
    for o in Order {
        let names = [f"{i.quantity} x {i.name}" for i in OrderItem.all(order_id=o.id)]
        let items_text = ", ".join(names)
        let coupon = o.coupon ?? "-"
        let total = money(o.total)
        rows.append(html"<tr><td>{o.id}</td><td>{o.username}</td><td>{items_text}</td><td>{o.quantity_placeholder_unused}</td><td>{total}</td><td>{coupon}</td><td>{o.note}</td><td>{o.status}</td></tr>")
    }
    return html"<!doctype html><title>Orders</title><h1>Orders</h1><table><tr><th>id</th><th>customer</th><th>items</th><th>total</th><th>coupon</th><th>note</th><th>status</th></tr>{rows}</table>"
}

fn main() {
    let a = args()
    serve(port=int(a[0]), data=a[1])
}
```