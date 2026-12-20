```zepto
# Order book / matching engine for a single product.

struct Order {
    oid: str
    buy: bool
    market: bool
    ioc: bool
    price: int
    trigger: int
    qty: int
    rem: int
    filled: int
    state: str
}

struct Level {
    qty: int
    cnt: int
    ords: [Order]
}

struct Side {
    prices: [int]
    lv: {int: Level}
}

struct Stats {
    trades: int
    volume: int
    notional: big
    last: int
    seen: bool
}

let asks: Side = Side([], {})
let bids: Side = Side([], {})
let orders: {str: Order} = {}
let pending: [Order] = []
let st: Stats = Stats(0, 0, big(0), 0, false)

fn lower_bound(a: [int], x: int) -> int {
    let lo = 0
    let hi = len(a)
    while lo < hi {
        let mid = (lo + hi) // 2
        if a[mid] < x {
            lo = mid + 1
        } else {
            hi = mid
        }
    }
    return lo
}

fn side_of(o: Order) -> Side {
    if o.buy {
        return bids
    }
    return asks
}

fn opp_side(o: Order) -> Side {
    if o.buy {
        return asks
    }
    return bids
}

fn best_of(sd: Side, buy: bool) -> int {
    if buy {
        return sd.prices[0]
    }
    return sd.prices[len(sd.prices) - 1]
}

fn acceptable(o: Order, p: int) -> bool {
    if o.market {
        return true
    }
    if o.buy {
        return p <= o.price
    }
    return p >= o.price
}

fn add_to_book(sd: Side, o: Order) {
    if o.price not in sd.lv {
        let i = lower_bound(sd.prices, o.price)
        sd.prices.insert(i, o.price)
        sd.lv[o.price] = Level(0, 0, [])
    }
    let lev = sd.lv[o.price]
    lev.ords.append(o)
    lev.qty = lev.qty + o.rem
    lev.cnt = lev.cnt + 1
}

fn drop_level(sd: Side, price: int) {
    let i = lower_bound(sd.prices, price)
    sd.prices.pop(i)
    sd.lv.pop(price)
}

fn remove_from_book(sd: Side, o: Order) {
    let lev = sd.lv[o.price]
    lev.ords.remove(o)
    lev.qty = lev.qty - o.rem
    lev.cnt = lev.cnt - 1
    if lev.cnt == 0 {
        drop_level(sd, o.price)
    }
}

fn avail(o: Order) -> int {
    let opp = opp_side(o)
    let total = 0
    let n = len(opp.prices)
    let i = 0
    while i < n {
        let k = i
        if not o.buy {
            k = n - 1 - i
        }
        let p = opp.prices[k]
        if not acceptable(o, p) {
            break
        }
        total = total + opp.lv[p].qty
        if total >= o.qty {
            break
        }
        i += 1
    }
    return total
}

fn best_ok(o: Order) -> bool {
    let opp = opp_side(o)
    if len(opp.prices) == 0 {
        return false
    }
    return acceptable(o, best_of(opp, o.buy))
}

fn match_order(inc: Order) {
    while inc.rem > 0 {
        let opp = opp_side(inc)
        if len(opp.prices) == 0 {
            return
        }
        let bp = best_of(opp, inc.buy)
        if not acceptable(inc, bp) {
            return
        }
        let lev = opp.lv[bp]
        let mk = lev.ords[0]
        let q = inc.rem
        if mk.rem < q {
            q = mk.rem
        }
        let buyid = inc.oid
        let sellid = mk.oid
        if not inc.buy {
            buyid = mk.oid
            sellid = inc.oid
        }
        print(f"trade {buyid} {sellid} {q} {bp}")
        inc.rem = inc.rem - q
        inc.filled = inc.filled + q
        mk.rem = mk.rem - q
        mk.filled = mk.filled + q
        lev.qty = lev.qty - q
        st.trades = st.trades + 1
        st.volume = st.volume + q
        st.notional = st.notional + big(q) * big(bp)
        st.last = bp
        st.seen = true
        if mk.rem == 0 {
            mk.state = "filled"
            lev.ords.pop(0)
            lev.cnt = lev.cnt - 1
            if lev.cnt == 0 {
                drop_level(opp, bp)
            }
        }
    }
}

fn finish(o: Order) {
    if o.rem == 0 {
        o.state = "filled"
    } elif o.market or o.ioc {
        o.state = "cancelled"
        print(f"expired {o.oid} {o.rem}")
    } else {
        o.state = "open"
        add_to_book(side_of(o), o)
        print(f"open {o.oid} {o.rem}")
    }
}

fn triggerable(o: Order) -> bool {
    if not st.seen {
        return false
    }
    if o.buy {
        return st.last >= o.trigger
    }
    return st.last <= o.trigger
}

fn find_trig() -> int {
    let i = 0
    while i < len(pending) {
        if triggerable(pending[i]) {
            return i
        }
        i += 1
    }
    return -1
}

fn run_stops() {
    let idx = find_trig()
    while idx >= 0 {
        let o = pending.pop(idx)
        o.market = true
        print(f"triggered {o.oid}")
        match_order(o)
        finish(o)
        idx = find_trig()
    }
}

fn cmd_limit(t: [str]) {
    let buy = t[0] == "buy"
    let oid = t[1]
    let qty = int(t[2])
    let is_market = t[3] == "market"
    let price = 0
    let flag = ""
    if not is_market {
        price = int(t[3])
        if len(t) > 4 {
            flag = t[4]
        }
    }
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid, buy, is_market, flag == "ioc", price, 0, qty, qty, 0, "open")
    if flag == "post" and best_ok(o) {
        print(f"reject {oid} would trade")
        return
    }
    orders[oid] = o
    if flag == "fok" and avail(o) < qty {
        o.state = "cancelled"
        print(f"killed {oid}")
        return
    }
    match_order(o)
    finish(o)
}

fn cmd_stop(t: [str]) {
    let buy = t[0] == "stopbuy"
    let oid = t[1]
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let qty = int(t[2])
    let trig = int(t[3])
    let o = Order(oid, buy, true, false, 0, trig, qty, qty, 0, "pending")
    orders[oid] = o
    pending.append(o)
    print(f"pending {oid}")
}

fn active(oid: str) -> bool {
    if oid not in orders {
        return false
    }
    let o = orders[oid]
    return o.state == "open" or o.state == "pending"
}

fn cancel_order(o: Order) {
    if o.state == "open" {
        remove_from_book(side_of(o), o)
    } else {
        pending.remove(o)
    }
    o.state = "cancelled"
    print(f"cancelled {o.oid} {o.rem}")
}

fn cmd_cancel(oid: str) {
    if not active(oid) {
        print(f"reject {oid} not active")
        return
    }
    cancel_order(orders[oid])
}

fn cmd_reduce(oid: str, q: int) {
    if not active(oid) {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if q >= o.rem {
        cancel_order(o)
        return
    }
    o.rem = o.rem - q
    if o.state == "open" {
        let lev = side_of(o).lv[o.price]
        lev.qty = lev.qty - q
    }
    print(f"reduced {oid} {o.rem}")
}

fn cmd_reprice(oid: str, p: int) {
    if not active(oid) {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state == "pending" {
        print(f"reject {oid} is a stop")
        return
    }
    remove_from_book(side_of(o), o)
    o.price = p
    match_order(o)
    finish(o)
}

fn cmd_order(oid: str) {
    if oid not in orders {
        print(f"reject {oid} unknown")
        return
    }
    let o = orders[oid]
    let r = 0
    if o.state == "open" or o.state == "pending" {
        r = o.rem
    }
    print(f"order {oid} {o.state} filled {o.filled} remaining {r}")
}

fn book_out(n: int) {
    let na = len(asks.prices)
    if na == 0 {
        print("S -")
    } else {
        let k = n
        if k > na {
            k = na
        }
        let i = k - 1
        while i >= 0 {
            let p = asks.prices[i]
            let lev = asks.lv[p]
            print(f"S {p} {lev.qty} {lev.cnt}")
            i -= 1
        }
    }
    let nb = len(bids.prices)
    if nb == 0 {
        print("B -")
    } else {
        let lim = nb - n
        if lim < 0 {
            lim = 0
        }
        let j = nb - 1
        while j >= lim {
            let p = bids.prices[j]
            let lev = bids.lv[p]
            print(f"B {p} {lev.qty} {lev.cnt}")
            j -= 1
        }
    }
}

fn stats_line() -> str {
    if st.trades == 0 {
        return "trades 0 volume 0 notional 0 last - vwap -"
    }
    let num = st.notional * big(20000) + big(st.volume)
    let den = big(st.volume) * big(2)
    let r = int(num // den)
    let ip = r // 10000
    let fp = r % 10000
    let vw = f"{ip}.{fp:04d}"
    let ns = str(st.notional)
    return f"trades {st.trades} volume {st.volume} notional {ns} last {st.last} vwap {vw}"
}

fn dispatch(t: [str]) {
    let cmd = t[0]
    if cmd == "buy" or cmd == "sell" {
        cmd_limit(t)
    } elif cmd == "stopbuy" or cmd == "stopsell" {
        cmd_stop(t)
    } elif cmd == "cancel" {
        cmd_cancel(t[1])
    } elif cmd == "reduce" {
        cmd_reduce(t[1], int(t[2]))
    } elif cmd == "reprice" {
        cmd_reprice(t[1], int(t[2]))
    } elif cmd == "order" {
        cmd_order(t[1])
    } elif cmd == "book" {
        book_out(int(t[1]))
    } elif cmd == "stats" {
        print(stats_line())
    }
}

fn main() {
    for ln in read_lines() {
        let t = ln.split()
        if len(t) > 0 {
            dispatch(t)
            run_stops()
        }
    }
}
```