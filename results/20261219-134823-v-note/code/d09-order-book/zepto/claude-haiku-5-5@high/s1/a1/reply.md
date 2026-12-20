```zepto
struct Order { oid: str, buy: bool, qty: int, filled: int, price: int, market: bool, is_stop: bool, state: str }
struct Level { price: int, orders: [Order], total: int }
struct Side { ps: [int], lvs: [Level] }

let buys: Side = Side([], [])
let sells: Side = Side([], [])
let orders: {str: Order} = {}
let pend: [Order] = []
let ntrades = 0
let volume = 0
let notional = 0
let last_px = 0
let has_last = false
let dirty = false

fn own(o: Order) -> Side {
    if o.buy {
        return buys
    }
    return sells
}

fn opp(o: Order) -> Side {
    if o.buy {
        return sells
    }
    return buys
}

fn lower_bound(ps: [int], p: int) -> int {
    let lo = 0
    let hi = len(ps)
    while lo < hi {
        let mid = (lo + hi) // 2
        if ps[mid] < p {
            lo = mid + 1
        } else {
            hi = mid
        }
    }
    return lo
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

fn can_trade(o: Order) -> bool {
    let s = opp(o)
    if len(s.ps) == 0 {
        return false
    }
    if o.buy {
        return acceptable(o, s.ps[0])
    }
    return acceptable(o, s.ps[len(s.ps) - 1])
}

fn available(o: Order) -> int {
    let s = opp(o)
    let total = 0
    if o.buy {
        let i = 0
        while i < len(s.ps) and acceptable(o, s.ps[i]) {
            total += s.lvs[i].total
            i += 1
        }
    } else {
        let i = len(s.ps) - 1
        while i >= 0 and acceptable(o, s.ps[i]) {
            total += s.lvs[i].total
            i -= 1
        }
    }
    return total
}

fn rest_order(s: Side, o: Order) {
    let i = lower_bound(s.ps, o.price)
    if i < len(s.ps) and s.ps[i] == o.price {
        s.lvs[i].orders.append(o)
        s.lvs[i].total += o.qty
    } else {
        s.ps.insert(i, o.price)
        s.lvs.insert(i, Level(o.price, [o], o.qty))
    }
}

fn unrest(o: Order) {
    let s = own(o)
    let i = lower_bound(s.ps, o.price)
    let lv = s.lvs[i]
    let j = 0
    while lv.orders[j] != o {
        j += 1
    }
    lv.orders.pop(j)
    lv.total -= o.qty
    if len(lv.orders) == 0 {
        s.ps.pop(i)
        s.lvs.pop(i)
    }
}

fn run_match(o: Order) {
    let s = opp(o)
    while o.qty > 0 and len(s.ps) > 0 {
        let i = 0
        if not o.buy {
            i = len(s.ps) - 1
        }
        let p = s.ps[i]
        if not acceptable(o, p) {
            break
        }
        let lv = s.lvs[i]
        let h = lv.orders[0]
        let q = o.qty
        if h.qty < q {
            q = h.qty
        }
        if o.buy {
            print(f"trade {o.oid} {h.oid} {q} {p}")
        } else {
            print(f"trade {h.oid} {o.oid} {q} {p}")
        }
        o.qty -= q
        o.filled += q
        h.qty -= q
        h.filled += q
        lv.total -= q
        ntrades += 1
        volume += q
        notional += q * p
        last_px = p
        has_last = true
        dirty = true
        if h.qty == 0 {
            h.state = "filled"
            lv.orders.pop(0)
            if len(lv.orders) == 0 {
                s.ps.pop(i)
                s.lvs.pop(i)
            }
        }
    }
}

fn remove_pend(o: Order) {
    let j = 0
    while pend[j] != o {
        j += 1
    }
    pend.pop(j)
}

fn cancel_order(o: Order) {
    if o.state == "open" {
        unrest(o)
    } else {
        remove_pend(o)
    }
    print(f"cancelled {o.oid} {o.qty}")
    o.qty = 0
    o.state = "cancelled"
}

fn new_order(buy: bool, parts: [str]) {
    let oid = parts[1]
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let qty = int(parts[2])
    let market = parts[3] == "market"
    let price = 0
    let flag = ""
    if not market {
        price = int(parts[3])
        if len(parts) > 4 {
            flag = parts[4]
        }
    }
    let o = Order(oid, buy, qty, 0, price, market, false, "open")
    if flag == "post" and can_trade(o) {
        print(f"reject {oid} would trade")
        return
    }
    orders[oid] = o
    if flag == "fok" and available(o) < qty {
        print(f"killed {oid}")
        o.qty = 0
        o.state = "cancelled"
        return
    }
    run_match(o)
    if o.qty == 0 {
        o.state = "filled"
    } elif market or flag == "ioc" {
        print(f"expired {oid} {o.qty}")
        o.qty = 0
        o.state = "cancelled"
    } else {
        o.state = "open"
        rest_order(own(o), o)
        print(f"open {oid} {o.qty}")
    }
}

fn new_stop(buy: bool, parts: [str]) {
    let oid = parts[1]
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let qty = int(parts[2])
    let trig = int(parts[3])
    let o = Order(oid, buy, qty, 0, trig, false, true, "pending")
    orders[oid] = o
    pend.append(o)
    print(f"pending {oid}")
    dirty = true
}

fn do_cancel(parts: [str]) {
    let oid = parts[1]
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    cancel_order(o)
}

fn do_reduce(parts: [str]) {
    let oid = parts[1]
    let q = int(parts[2])
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    if q >= o.qty {
        cancel_order(o)
        return
    }
    o.qty -= q
    if o.state == "open" {
        let s = own(o)
        let i = lower_bound(s.ps, o.price)
        s.lvs[i].total -= q
    }
    print(f"reduced {oid} {o.qty}")
}

fn do_reprice(parts: [str]) {
    let oid = parts[1]
    let p = int(parts[2])
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    if o.state == "pending" {
        print(f"reject {oid} is a stop")
        return
    }
    unrest(o)
    o.price = p
    run_match(o)
    if o.qty == 0 {
        o.state = "filled"
    } else {
        o.state = "open"
        rest_order(own(o), o)
        print(f"open {oid} {o.qty}")
    }
}

fn do_order(parts: [str]) {
    let oid = parts[1]
    if oid not in orders {
        print(f"reject {oid} unknown")
        return
    }
    let o = orders[oid]
    print(f"order {oid} {o.state} filled {o.filled} remaining {o.qty}")
}

fn print_book(n: int) {
    let s = sells
    let m = len(s.ps)
    if m == 0 {
        print("S -")
    }
    let k = n
    if k > m {
        k = m
    }
    let i = k - 1
    while i >= 0 {
        let lv = s.lvs[i]
        let pr = lv.price
        let tt = lv.total
        let cnt = len(lv.orders)
        print(f"S {pr} {tt} {cnt}")
        i -= 1
    }
    let b = buys
    let mb = len(b.ps)
    if mb == 0 {
        print("B -")
    }
    k = n
    if k > mb {
        k = mb
    }
    i = mb - 1
    while i >= mb - k {
        let lv = b.lvs[i]
        let pr = lv.price
        let tt = lv.total
        let cnt = len(lv.orders)
        print(f"B {pr} {tt} {cnt}")
        i -= 1
    }
}

fn print_stats() {
    if ntrades == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = big(notional) * big(20000) + big(volume)
    let den = big(volume) * big(2)
    let q = int(num // den)
    let ip = q // 10000
    let fp = q % 10000
    print(f"trades {ntrades} volume {volume} notional {notional} last {last_px} vwap {ip}.{fp:04d}")
}

fn find_trig() -> int {
    let j = 0
    while j < len(pend) {
        let o = pend[j]
        if has_last {
            if o.buy and last_px >= o.price {
                return j
            }
            if not o.buy and last_px <= o.price {
                return j
            }
        }
        j += 1
    }
    return -1
}

fn process_stops() {
    let idx = find_trig()
    while idx >= 0 {
        let o = pend[idx]
        pend.pop(idx)
        print(f"triggered {o.oid}")
        o.is_stop = false
        o.market = true
        run_match(o)
        if o.qty == 0 {
            o.state = "filled"
        } else {
            print(f"expired {o.oid} {o.qty}")
            o.qty = 0
            o.state = "cancelled"
        }
        idx = find_trig()
    }
}

fn main() {
    for line in read_lines() {
        let t = line.strip()
        if t == "" {
            continue
        }
        let parts = t.split(" ")
        let cmd = parts[0]
        if cmd == "buy" {
            new_order(true, parts)
        } elif cmd == "sell" {
            new_order(false, parts)
        } elif cmd == "stopbuy" {
            new_stop(true, parts)
        } elif cmd == "stopsell" {
            new_stop(false, parts)
        } elif cmd == "cancel" {
            do_cancel(parts)
        } elif cmd == "reduce" {
            do_reduce(parts)
        } elif cmd == "reprice" {
            do_reprice(parts)
        } elif cmd == "order" {
            do_order(parts)
        } elif cmd == "book" {
            print_book(int(parts[1]))
        } elif cmd == "stats" {
            print_stats()
        }
        if dirty {
            process_stops()
            dirty = false
        }
    }
}
```