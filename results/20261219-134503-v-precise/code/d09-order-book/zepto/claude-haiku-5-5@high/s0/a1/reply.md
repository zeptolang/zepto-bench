```zepto
struct Order { oid: str, buy: bool, market: bool, price: int, qty: int, filled: int, state: str, is_stop: bool, trigger: int }
struct Level { price: int, q: [Order], qty: int, cnt: int, inheap: bool }

let orders: {str: Order} = {}
let pending: [Order] = []
let sellH: [int] = []
let buyH: [int] = []
let sellLv: {int: Level} = {}
let buyLv: {int: Level} = {}
let last_price = 0
let trades_n = 0
let volume = 0
let notional = big(0)
let stops_dirty = false

fn level_of(buy: bool, price: int) -> Level {
    if buy {
        if price in buyLv { return buyLv[price] }
        let nl = Level(price, [], 0, 0, false)
        buyLv[price] = nl
        return nl
    }
    if price in sellLv { return sellLv[price] }
    let nl = Level(price, [], 0, 0, false)
    sellLv[price] = nl
    return nl
}

# best price on the side opposite to an incoming order with side buy; 0 if none
fn best_opp(buy: bool) -> int {
    if buy {
        while len(sellH) > 0 {
            let p = sellH[0]
            let lv = sellLv[p]
            if lv.cnt > 0 { return p }
            heappop(sellH)
            lv.inheap = false
        }
        return 0
    }
    while len(buyH) > 0 {
        let p = -buyH[0]
        let lv = buyLv[p]
        if lv.cnt > 0 { return p }
        heappop(buyH)
        lv.inheap = false
    }
    return 0
}

fn acceptable(buy: bool, market: bool, limit: int, p: int) -> bool {
    if market { return true }
    if buy { return p <= limit }
    return p >= limit
}

fn available(buy: bool, market: bool, limit: int) -> int {
    let total = 0
    if buy {
        let h = sellH.copy()
        while len(h) > 0 {
            let p = h[0]
            if not market and p > limit { break }
            heappop(h)
            let lv = sellLv[p]
            if lv.cnt > 0 { total += lv.qty }
        }
    } else {
        let h = buyH.copy()
        while len(h) > 0 {
            let p = -h[0]
            if not market and p < limit { break }
            heappop(h)
            let lv = buyLv[p]
            if lv.cnt > 0 { total += lv.qty }
        }
    }
    return total
}

fn top_prices(sell: bool, n: int) -> [int] {
    let out: [int] = []
    if sell {
        let h = sellH.copy()
        while len(h) > 0 and len(out) < n {
            let p = heappop(h)
            let lv = sellLv[p]
            if lv.cnt > 0 { out.append(p) }
        }
    } else {
        let h = buyH.copy()
        while len(h) > 0 and len(out) < n {
            let p = -heappop(h)
            let lv = buyLv[p]
            if lv.cnt > 0 { out.append(p) }
        }
    }
    return out
}

fn clean(lv: Level) {
    while len(lv.q) > 0 and lv.q[0].state != "open" {
        lv.q.pop(0)
    }
}

fn rest(o: Order) {
    let lv = level_of(o.buy, o.price)
    lv.q.append(o)
    lv.qty += o.qty
    lv.cnt += 1
    o.state = "open"
    if not lv.inheap {
        lv.inheap = true
        if o.buy {
            heappush(buyH, -o.price)
        } else {
            heappush(sellH, o.price)
        }
    }
}

fn remove_from_book(o: Order) {
    let lv = level_of(o.buy, o.price)
    lv.qty -= o.qty
    lv.cnt -= 1
}

fn record_trade(b: str, s: str, q: int, p: int) {
    print(f"trade {b} {s} {q} {p}")
    trades_n += 1
    volume += q
    notional += big(q) * big(p)
    last_price = p
    stops_dirty = true
}

fn sweep(o: Order) {
    while o.qty > 0 {
        let bp = best_opp(o.buy)
        if bp == 0 { return }
        if not acceptable(o.buy, o.market, o.price, bp) { return }
        let lv = level_of(not o.buy, bp)
        clean(lv)
        let cur = lv.q[0]
        let q = min(o.qty, cur.qty)
        if o.buy {
            record_trade(o.oid, cur.oid, q, bp)
        } else {
            record_trade(cur.oid, o.oid, q, bp)
        }
        o.qty -= q
        o.filled += q
        cur.qty -= q
        cur.filled += q
        lv.qty -= q
        if cur.qty == 0 {
            cur.state = "filled"
            lv.q.pop(0)
            lv.cnt -= 1
        }
    }
}

fn cmd_enter(t: [str]) {
    let buy = t[0] == "buy"
    let oid = t[1]
    let qty = int(t[2])
    let market = t[3] == "market"
    let price = 0
    let flag = ""
    if not market {
        price = int(t[3])
        if len(t) > 4 { flag = t[4] }
    }
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    if flag == "post" {
        let bp = best_opp(buy)
        if bp != 0 and acceptable(buy, false, price, bp) {
            print(f"reject {oid} would trade")
            return
        }
    }
    let o = Order(oid, buy, market, price, qty, 0, "open", false, 0)
    orders[oid] = o
    if flag == "fok" {
        if available(buy, market, price) < qty {
            print(f"killed {oid}")
            o.state = "cancelled"
            o.qty = 0
            return
        }
    }
    sweep(o)
    if o.qty == 0 {
        o.state = "filled"
        return
    }
    if not market and (flag == "" or flag == "post") {
        rest(o)
        print(f"open {oid} {o.qty}")
    } else {
        print(f"expired {oid} {o.qty}")
        o.state = "cancelled"
        o.qty = 0
    }
}

fn cmd_stop(t: [str]) {
    let buy = t[0] == "stopbuy"
    let oid = t[1]
    let qty = int(t[2])
    let trig = int(t[3])
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid, buy, false, 0, qty, 0, "pending", true, trig)
    orders[oid] = o
    pending.append(o)
    print(f"pending {oid}")
    stops_dirty = true
}

fn do_cancel(o: Order) {
    if o.state == "open" {
        remove_from_book(o)
    } else {
        pending.remove(o)
    }
    print(f"cancelled {o.oid} {o.qty}")
    o.state = "cancelled"
    o.qty = 0
}

fn cmd_cancel(oid: str) {
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state == "open" or o.state == "pending" {
        do_cancel(o)
    } else {
        print(f"reject {oid} not active")
    }
}

fn cmd_reduce(oid: str, amt: int) {
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    if amt >= o.qty {
        do_cancel(o)
        return
    }
    o.qty -= amt
    if o.state == "open" {
        let lv = level_of(o.buy, o.price)
        lv.qty -= amt
    }
    print(f"reduced {oid} {o.qty}")
}

fn cmd_reprice(oid: str, price: int) {
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state == "pending" {
        print(f"reject {oid} is a stop")
        return
    }
    if o.state != "open" {
        print(f"reject {oid} not active")
        return
    }
    remove_from_book(o)
    o.state = "moved"
    let n = Order(oid, o.buy, false, price, o.qty, o.filled, "cancelled", false, 0)
    orders[oid] = n
    sweep(n)
    if n.qty == 0 {
        n.state = "filled"
    } else {
        rest(n)
        print(f"open {oid} {n.qty}")
    }
}

fn cmd_order(oid: str) {
    if oid not in orders {
        print(f"reject {oid} unknown")
        return
    }
    let o = orders[oid]
    let r = 0
    if o.state == "open" or o.state == "pending" { r = o.qty }
    print(f"order {oid} {o.state} filled {o.filled} remaining {r}")
}

fn cmd_book(n: int) {
    let sp = top_prices(true, n)
    if len(sp) == 0 { print("S -") }
    let i = len(sp) - 1
    while i >= 0 {
        let lv = sellLv[sp[i]]
        print(f"S {lv.price} {lv.qty} {lv.cnt}")
        i -= 1
    }
    let bp = top_prices(false, n)
    if len(bp) == 0 { print("B -") }
    for p in bp {
        let lv = buyLv[p]
        print(f"B {lv.price} {lv.qty} {lv.cnt}")
    }
}

fn cmd_stats() {
    if trades_n == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = notional * big(20000) + big(volume)
    let q = int(num // big(2 * volume))
    print(f"trades {trades_n} volume {volume} notional {notional} last {last_price} vwap {q // 10000}.{q % 10000:04d}")
}

fn triggerable(s: Order) -> bool {
    if last_price == 0 { return false }
    if s.buy { return last_price >= s.trigger }
    return last_price <= s.trigger
}

fn run_stops() {
    if not stops_dirty { return }
    while true {
        let found = -1
        let i = 0
        while i < len(pending) {
            if triggerable(pending[i]) {
                found = i
                break
            }
            i += 1
        }
        if found < 0 { break }
        let s = pending[found]
        pending.pop(found)
        print(f"triggered {s.oid}")
        s.market = true
        s.is_stop = false
        sweep(s)
        if s.qty == 0 {
            s.state = "filled"
        } else {
            print(f"expired {s.oid} {s.qty}")
            s.state = "cancelled"
            s.qty = 0
        }
    }
    stops_dirty = false
}

fn main() {
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        let c = t[0]
        if c == "buy" or c == "sell" {
            cmd_enter(t)
        } elif c == "stopbuy" or c == "stopsell" {
            cmd_stop(t)
        } elif c == "cancel" {
            cmd_cancel(t[1])
        } elif c == "reduce" {
            cmd_reduce(t[1], int(t[2]))
        } elif c == "reprice" {
            cmd_reprice(t[1], int(t[2]))
        } elif c == "order" {
            cmd_order(t[1])
        } elif c == "book" {
            cmd_book(int(t[1]))
        } elif c == "stats" {
            cmd_stats()
        }
        run_stops()
    }
}
```