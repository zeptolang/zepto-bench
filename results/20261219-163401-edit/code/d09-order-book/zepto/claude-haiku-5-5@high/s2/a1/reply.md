This change adds iceberg orders. Each order now has a `show` size (0 for ordinary orders) and a `visible` quantity that is only meaningful while the order rests in the book. Trades, book totals, reduce and rest all use the visible quantity, and a refreshed iceberg moves to the back of its price level. I traced the iceberg example by hand and it produces the expected output.

```zepto
struct Order {
    id: str
    buy: bool
    limit: bool
    price: int
    remaining: int
    filled: int
    state: str
    trigger: int
    show: int
    visible: int
}

struct Side { prices: [int] = [], levels: {int: [Order]} = {} }

struct Eng {
    buys: Side
    sells: Side
    notional: big
    orders: {str: Order} = {}
    pending: [Order] = []
    trades: int = 0
    volume: int = 0
    last: int = 0
}

fn side_of(e: Eng, buy: bool) -> Side {
    if buy { return e.buys }
    return e.sells
}

fn add_price(s: Side, p: int) {
    let lo = 0
    let hi = len(s.prices)
    while lo < hi {
        let mid = (lo + hi) // 2
        if s.prices[mid] < p {
            lo = mid + 1
        } else {
            hi = mid
        }
    }
    s.prices.insert(lo, p)
}

# Quantity an order shows in the book.
fn vis(o: Order) -> int {
    if o.show == 0 { return o.remaining }
    return o.visible
}

fn rest(e: Eng, o: Order) {
    let s = side_of(e, o.buy)
    if o.price not in s.levels {
        s.levels[o.price] = []
        add_price(s, o.price)
    }
    s.levels[o.price].append(o)
    o.state = "open"
    if o.show > 0 {
        o.visible = min(o.show, o.remaining)
    }
}

fn drop_level(s: Side, p: int) {
    if len(s.levels[p]) == 0 {
        s.levels.pop(p)
        s.prices.remove(p)
    }
}

fn unbook(e: Eng, o: Order) {
    let s = side_of(e, o.buy)
    s.levels[o.price].remove(o)
    drop_level(s, o.price)
}

fn acceptable(o: Order, p: int) -> bool {
    if not o.limit { return true }
    if o.buy { return p <= o.price }
    return p >= o.price
}

fn can_trade(e: Eng, o: Order) -> bool {
    let s = side_of(e, not o.buy)
    if len(s.prices) == 0 { return false }
    let p = if o.buy { s.prices[0] } else { s.prices[-1] }
    return acceptable(o, p)
}

fn avail(e: Eng, o: Order, need: int) -> int {
    let s = side_of(e, not o.buy)
    let total = 0
    let n = len(s.prices)
    let k = 0
    while k < n and total < need {
        let idx = k
        if not o.buy { idx = n - 1 - k }
        let p = s.prices[idx]
        if not acceptable(o, p) { break }
        for x in s.levels[p] {
            total += x.remaining
        }
        k += 1
    }
    return total
}

fn execute(e: Eng, o: Order) {
    let s = side_of(e, not o.buy)
    while o.remaining > 0 and len(s.prices) > 0 {
        let p = if o.buy { s.prices[0] } else { s.prices[-1] }
        if not acceptable(o, p) { break }
        let q = s.levels[p]
        let r = q[0]
        let qty = min(o.remaining, vis(r))
        let bid = o.id
        let sid = r.id
        if not o.buy {
            bid = r.id
            sid = o.id
        }
        print(f"trade {bid} {sid} {qty} {p}")
        o.remaining -= qty
        r.remaining -= qty
        if r.show > 0 {
            r.visible -= qty
        }
        o.filled += qty
        r.filled += qty
        e.trades += 1
        e.volume += qty
        e.notional = e.notional + big(qty) * big(p)
        e.last = p
        if r.remaining == 0 {
            r.state = "filled"
            q.pop(0)
            drop_level(s, p)
        } elif r.show > 0 and r.visible == 0 {
            q.pop(0)
            r.visible = min(r.show, r.remaining)
            q.append(r)
        }
    }
}

fn new_order(e: Eng, id: str, buy: bool, qty: int, limit: bool, price: int, flag: str, show: int) {
    if id in e.orders {
        print(f"reject {id} duplicate")
        return
    }
    let o = Order(id, buy, limit, price, qty, 0, "open", 0, show, 0)
    if flag == "post" and can_trade(e, o) {
        print(f"reject {id} would trade")
        return
    }
    e.orders[id] = o
    if flag == "fok" and avail(e, o, qty) < qty {
        o.state = "cancelled"
        print(f"killed {id}")
        return
    }
    execute(e, o)
    if o.remaining == 0 {
        o.state = "filled"
    } elif limit and (flag == "" or flag == "post") {
        rest(e, o)
        print(f"open {id} {o.remaining}")
    } else {
        o.state = "cancelled"
        print(f"expired {id} {o.remaining}")
    }
}

fn new_stop(e: Eng, id: str, buy: bool, qty: int, trig: int) {
    if id in e.orders {
        print(f"reject {id} duplicate")
        return
    }
    let o = Order(id, buy, false, 0, qty, 0, "pending", trig, 0, 0)
    e.orders[id] = o
    e.pending.append(o)
    print(f"pending {id}")
}

fn cancel_order(e: Eng, id: str) {
    if id not in e.orders {
        print(f"reject {id} not active")
        return
    }
    let o = e.orders[id]
    if o.state == "open" {
        unbook(e, o)
    } elif o.state == "pending" {
        e.pending.remove(o)
    } else {
        print(f"reject {id} not active")
        return
    }
    o.state = "cancelled"
    print(f"cancelled {id} {o.remaining}")
}

fn reduce_order(e: Eng, id: str, q: int) {
    if id not in e.orders {
        print(f"reject {id} not active")
        return
    }
    let o = e.orders[id]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {id} not active")
        return
    }
    if q >= o.remaining {
        cancel_order(e, id)
        return
    }
    o.remaining -= q
    # the hidden part goes first; the visible part shrinks only if needed
    if o.show > 0 and o.visible > o.remaining {
        o.visible = o.remaining
    }
    print(f"reduced {id} {o.remaining}")
}

fn reprice(e: Eng, id: str, price: int) {
    if id not in e.orders {
        print(f"reject {id} not active")
        return
    }
    let o = e.orders[id]
    if o.state == "pending" {
        print(f"reject {id} is a stop")
        return
    }
    if o.state != "open" {
        print(f"reject {id} not active")
        return
    }
    unbook(e, o)
    o.price = price
    execute(e, o)
    if o.remaining == 0 {
        o.state = "filled"
    } else {
        rest(e, o)
        print(f"open {id} {o.remaining}")
    }
}

fn show_order(e: Eng, id: str) {
    if id not in e.orders {
        print(f"reject {id} unknown")
        return
    }
    let o = e.orders[id]
    let r = 0
    if o.state == "open" or o.state == "pending" { r = o.remaining }
    print(f"order {id} {o.state} filled {o.filled} remaining {r}")
}

fn print_level(side: str, p: int, q: [Order]) {
    let total = 0
    for x in q {
        total += vis(x)
    }
    print(f"{side} {p} {total} {len(q)}")
}

fn print_book(e: Eng, n: int) {
    let sp = e.sells.prices
    let k = min(n, len(sp))
    if k == 0 { print("S -") }
    let i = k - 1
    while i >= 0 {
        let p = sp[i]
        print_level("S", p, e.sells.levels[p])
        i -= 1
    }
    let bp = e.buys.prices
    let m = min(n, len(bp))
    if m == 0 { print("B -") }
    let j = len(bp) - 1
    let cnt = 0
    while cnt < m {
        let p = bp[j]
        print_level("B", p, e.buys.levels[p])
        j -= 1
        cnt += 1
    }
}

fn print_stats(e: Eng) {
    if e.trades == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = e.notional * big(20000) + big(e.volume)
    let den = big(2 * e.volume)
    let r = num // den
    let ip = int(r // big(10000))
    let fp = int(r % big(10000))
    print(f"trades {e.trades} volume {e.volume} notional {e.notional} last {e.last} vwap {ip}.{fp:04d}")
}

fn triggerable(e: Eng, o: Order) -> bool {
    if e.trades == 0 { return false }
    if o.buy { return e.last >= o.trigger }
    return e.last <= o.trigger
}

fn run_stops(e: Eng) {
    let found = true
    while found {
        found = false
        let idx = 0
        for i in range(len(e.pending)) {
            if triggerable(e, e.pending[i]) {
                idx = i
                found = true
                break
            }
        }
        if found {
            let o = e.pending.pop(idx)
            print(f"triggered {o.id}")
            execute(e, o)
            if o.remaining == 0 {
                o.state = "filled"
            } else {
                o.state = "cancelled"
                print(f"expired {o.id} {o.remaining}")
            }
        }
    }
}

fn dispatch(e: Eng, p: [str]) {
    let cmd = p[0]
    if cmd == "buy" or cmd == "sell" {
        let buy = cmd == "buy"
        let qty = int(p[2])
        if p[3] == "market" {
            new_order(e, p[1], buy, qty, false, 0, "", 0)
        } else {
            let flag = ""
            let show = 0
            if len(p) > 4 {
                if p[4] == "show" {
                    show = int(p[5])
                } else {
                    flag = p[4]
                }
            }
            new_order(e, p[1], buy, qty, true, int(p[3]), flag, show)
        }
    } elif cmd == "stopbuy" or cmd == "stopsell" {
        new_stop(e, p[1], cmd == "stopbuy", int(p[2]), int(p[3]))
    } elif cmd == "cancel" {
        cancel_order(e, p[1])
    } elif cmd == "reduce" {
        reduce_order(e, p[1], int(p[2]))
    } elif cmd == "reprice" {
        reprice(e, p[1], int(p[2]))
    } elif cmd == "order" {
        show_order(e, p[1])
    } elif cmd == "book" {
        print_book(e, int(p[1]))
    } elif cmd == "stats" {
        print_stats(e)
    }
}

fn main() {
    let e = Eng(buys=Side(), sells=Side(), notional=big(0))
    for line in read_lines() {
        let s = line.strip()
        if s == "" { continue }
        dispatch(e, s.split(" "))
        run_stops(e)
    }
}
```