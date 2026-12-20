```zepto
# Order book / matching engine

struct Order {
    oid: str,
    buy: bool,
    mkt: bool = false,
    price: int = 0,
    trig: int = 0,
    rem: int = 0,
    filled: int = 0,
    state: str = "new",
    seq: int = 0
}

struct Level {
    qty: int = 0,
    cnt: int = 0
}

let orders: {str: Order} = {}
let pend: [str] = []
let buyh: [(int, int, str)] = []
let sellh: [(int, int, str)] = []
let lv_buy: {int: Level} = {}
let lv_sell: {int: Level} = {}
let clock: int = 0
let ntrades: int = 0
let volume: int = 0
let notional: big = big(0)
let last_px: int = 0

fn levels_of(buy: bool) -> {int: Level} {
    if buy {
        return lv_buy
    }
    return lv_sell
}

fn heap_of(buy: bool) -> [(int, int, str)] {
    if buy {
        return buyh
    }
    return sellh
}

fn lvl_add(m: {int: Level}, p: int, q: int) {
    if p in m {
        let l = m[p]
        l.qty += q
        l.cnt += 1
    } else {
        m[p] = Level(qty=q, cnt=1)
    }
}

fn lvl_sub(m: {int: Level}, p: int, q: int, gone: bool) {
    let l = m[p]
    l.qty -= q
    if gone {
        l.cnt -= 1
    }
    if l.cnt == 0 {
        m.pop(p)
    }
}

fn acceptable(o: Order, p: int) -> bool {
    if o.mkt {
        return true
    }
    if o.buy {
        return p <= o.price
    }
    return p >= o.price
}

# id of best valid open order on the given side ("" if none)
fn best_id(buy: bool) -> str {
    let h = heap_of(buy)
    while len(h) > 0 {
        let e = h[0]
        let o = orders[e.2]
        if o.state == "open" and o.seq == e.1 {
            return e.2
        }
        heappop(h)
    }
    return ""
}

fn rest(o: Order) {
    clock += 1
    o.seq = clock
    o.state = "open"
    if o.buy {
        heappush(buyh, (-o.price, clock, o.oid))
    } else {
        heappush(sellh, (o.price, clock, o.oid))
    }
    lvl_add(levels_of(o.buy), o.price, o.rem)
}

fn match_order(o: Order) {
    while o.rem > 0 {
        let rid = best_id(not o.buy)
        if rid == "" {
            return
        }
        let r = orders[rid]
        if not acceptable(o, r.price) {
            return
        }
        let q = min(o.rem, r.rem)
        o.rem -= q
        o.filled += q
        r.rem -= q
        r.filled += q
        let gone = r.rem == 0
        lvl_sub(levels_of(r.buy), r.price, q, gone)
        if gone {
            r.state = "filled"
            heappop(heap_of(r.buy))
        }
        if o.buy {
            print(f"trade {o.oid} {r.oid} {q} {r.price}")
        } else {
            print(f"trade {r.oid} {o.oid} {q} {r.price}")
        }
        ntrades += 1
        volume += q
        notional += big(q) * big(r.price)
        last_px = r.price
    }
}

fn avail_for(o: Order) -> int {
    let total = 0
    for p, l in levels_of(not o.buy).items() {
        if acceptable(o, p) {
            total += l.qty
        }
    }
    return total
}

fn limit_cmd(parts: [str]) {
    let buy = parts[0] == "buy"
    let oid = parts[1]
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let qty = int(parts[2])
    let mkt = len(parts) > 3 and parts[3] == "market"
    let price = 0
    let flag = ""
    if not mkt {
        price = int(parts[3])
        if len(parts) > 4 {
            flag = parts[4]
        }
    }
    let o = Order(oid=oid, buy=buy, mkt=mkt, price=price, rem=qty)
    if flag == "post" {
        let rid = best_id(not buy)
        if rid != "" and acceptable(o, orders[rid].price) {
            print(f"reject {oid} would trade")
            return
        }
    }
    orders[oid] = o
    if flag == "fok" and avail_for(o) < qty {
        o.state = "cancelled"
        print(f"killed {oid}")
        return
    }
    match_order(o)
    if o.rem == 0 {
        o.state = "filled"
    } elif (not mkt) and flag != "ioc" {
        rest(o)
        print(f"open {oid} {o.rem}")
    } else {
        o.state = "cancelled"
        print(f"expired {oid} {o.rem}")
    }
}

fn stop_cmd(parts: [str]) {
    let buy = parts[0] == "stopbuy"
    let oid = parts[1]
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid=oid, buy=buy, rem=int(parts[2]), trig=int(parts[3]), state="pending")
    orders[oid] = o
    pend.append(oid)
    print(f"pending {oid}")
}

fn cancel_cmd(oid: str) {
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state == "open" {
        lvl_sub(levels_of(o.buy), o.price, o.rem, true)
    } elif o.state == "pending" {
        for i in range(len(pend)) {
            if pend[i] == oid {
                pend.pop(i)
                break
            }
        }
    } else {
        print(f"reject {oid} not active")
        return
    }
    o.state = "cancelled"
    print(f"cancelled {oid} {o.rem}")
}

fn reduce_cmd(oid: str, q: int) {
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    if q >= o.rem {
        cancel_cmd(oid)
        return
    }
    if o.state == "open" {
        lvl_sub(levels_of(o.buy), o.price, q, false)
    }
    o.rem -= q
    print(f"reduced {oid} {o.rem}")
}

fn reprice_cmd(oid: str, np: int) {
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
    lvl_sub(levels_of(o.buy), o.price, o.rem, true)
    o.price = np
    o.state = "new"
    match_order(o)
    if o.rem == 0 {
        o.state = "filled"
    } else {
        rest(o)
        print(f"open {oid} {o.rem}")
    }
}

fn order_cmd(oid: str) {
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

fn book_cmd(n: int) {
    let ps = sorted(lv_sell.keys())
    if len(ps) == 0 {
        print("S -")
    } else {
        let take = min(n, len(ps))
        let i = take - 1
        while i >= 0 {
            let p = ps[i]
            let l = lv_sell[p]
            print(f"S {p} {l.qty} {l.cnt}")
            i -= 1
        }
    }
    let pb = sorted(lv_buy.keys(), reverse=true)
    if len(pb) == 0 {
        print("B -")
    } else {
        for i in range(min(n, len(pb))) {
            let p = pb[i]
            let l = lv_buy[p]
            print(f"B {p} {l.qty} {l.cnt}")
        }
    }
}

fn stats_cmd() {
    if ntrades == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let q = (notional * big(20000) + big(volume)) // big(2 * volume)
    let qi = int(q)
    let ip = qi // 10000
    let fp = qi % 10000
    let ns = str(notional)
    print(f"trades {ntrades} volume {volume} notional {ns} last {last_px} vwap {ip}.{fp:04d}")
}

fn find_trigger() -> int {
    if ntrades == 0 {
        return -1
    }
    for i in range(len(pend)) {
        let o = orders[pend[i]]
        if o.buy and o.trig <= last_px {
            return i
        }
        if (not o.buy) and o.trig >= last_px {
            return i
        }
    }
    return -1
}

fn run_triggers() {
    while true {
        let i = find_trigger()
        if i < 0 {
            return
        }
        let oid = pend.pop(i)
        let o = orders[oid]
        print(f"triggered {oid}")
        o.mkt = true
        o.state = "new"
        match_order(o)
        if o.rem == 0 {
            o.state = "filled"
        } else {
            o.state = "cancelled"
            print(f"expired {oid} {o.rem}")
        }
    }
}

fn main() {
    for line in read_lines() {
        let parts = line.split()
        if len(parts) == 0 {
            continue
        }
        let cmd = parts[0]
        if cmd == "buy" or cmd == "sell" {
            limit_cmd(parts)
        } elif cmd == "stopbuy" or cmd == "stopsell" {
            stop_cmd(parts)
        } elif cmd == "cancel" {
            cancel_cmd(parts[1])
        } elif cmd == "reduce" {
            reduce_cmd(parts[1], int(parts[2]))
        } elif cmd == "reprice" {
            reprice_cmd(parts[1], int(parts[2]))
        } elif cmd == "order" {
            order_cmd(parts[1])
        } elif cmd == "book" {
            book_cmd(int(parts[1]))
        } elif cmd == "stats" {
            stats_cmd()
        }
        run_triggers()
    }
}
```