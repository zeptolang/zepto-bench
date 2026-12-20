The crash comes from `best_sell`. Its loop condition `len(hsell) > 0 and not (hsell[0] in levels_sell)` evaluated `hsell[0]` on an empty heap. So I'm treating `and` as non-short-circuiting and rewriting the lazy-deletion loops in `best_sell` and `best_buy` so the length check happens in its own statement before any indexing. The rest of the file is unchanged.

```zepto
type Levels = {int: [str]}

struct Order { oid: str, isbuy: bool, ismarket: bool, px: int, rem: int, filled: int, state: str, isstop: bool, trig: int }

let orders: {str: Order} = {}
let levels_buy: Levels = {}
let levels_sell: Levels = {}
let hbuy: [int] = []
let hsell: [int] = []
let pend: [str] = []
let n_trades = 0
let volume = 0
let notional = big(0)
let last_price = 0
let has_trade = false

fn levels_of(buy: bool) -> Levels {
    if buy { return levels_buy }
    return levels_sell
}

fn best_sell() -> int? {
    while true {
        if len(hsell) == 0 { break }
        if hsell[0] in levels_sell { break }
        heappop(hsell)
    }
    if len(hsell) == 0 { return none }
    return hsell[0]
}

fn best_buy() -> int? {
    while true {
        if len(hbuy) == 0 { break }
        let top = -hbuy[0]
        if top in levels_buy { break }
        heappop(hbuy)
    }
    if len(hbuy) == 0 { return none }
    return -hbuy[0]
}

fn best_of(buy: bool) -> int? {
    if buy { return best_buy() }
    return best_sell()
}

fn acceptable(o: Order, p: int) -> bool {
    if o.ismarket { return true }
    if o.isbuy { return p <= o.px }
    return p >= o.px
}

fn available(o: Order) -> int {
    let total = 0
    let lvs = levels_of(not o.isbuy)
    for p in lvs.keys() {
        if acceptable(o, p) {
            for oid in lvs[p] {
                total = total + orders[oid].rem
            }
        }
    }
    return total
}

fn rest(o: Order) {
    o.state = "open"
    let lvs = levels_of(o.isbuy)
    if not (o.px in lvs) {
        lvs[o.px] = []
        if o.isbuy {
            heappush(hbuy, -o.px)
        } else {
            heappush(hsell, o.px)
        }
    }
    lvs[o.px].append(o.oid)
}

fn unrest(o: Order) {
    let lvs = levels_of(o.isbuy)
    let lv = lvs[o.px]
    lv.remove(o.oid)
    if len(lv) == 0 {
        lvs.pop(o.px)
    }
}

fn do_trade(inc: Order, r: Order, q: int, p: int) {
    inc.rem = inc.rem - q
    inc.filled = inc.filled + q
    r.rem = r.rem - q
    r.filled = r.filled + q
    let buyid = inc.oid
    let sellid = r.oid
    if not inc.isbuy {
        buyid = r.oid
        sellid = inc.oid
    }
    print(f"trade {buyid} {sellid} {q} {p}")
    n_trades = n_trades + 1
    volume = volume + q
    notional = notional + big(q) * big(p)
    last_price = p
    has_trade = true
}

fn execute(inc: Order) {
    while inc.rem > 0 {
        let bp = best_of(not inc.isbuy)
        if bp == none { break }
        let p = bp!
        if not acceptable(inc, p) { break }
        let lvs = levels_of(not inc.isbuy)
        let lv = lvs[p]
        let r = orders[lv[0]]
        let q = min(inc.rem, r.rem)
        do_trade(inc, r, q, p)
        if r.rem == 0 {
            lv.pop(0)
            r.state = "filled"
            if len(lv) == 0 {
                lvs.pop(p)
            }
        }
    }
}

fn place(oid: str, buy: bool, qty: int, market: bool, price: int, flag: str) {
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid=oid, isbuy=buy, ismarket=market, px=price, rem=qty, filled=0, state="open", isstop=false, trig=0)
    if flag == "post" {
        let bp = best_of(not buy)
        if bp != none {
            if acceptable(o, bp!) {
                print(f"reject {oid} would trade")
                return
            }
        }
    }
    orders[oid] = o
    if flag == "fok" {
        if available(o) < qty {
            o.state = "cancelled"
            print(f"killed {oid}")
            return
        }
    }
    execute(o)
    if o.rem == 0 {
        o.state = "filled"
    } else if market or flag == "ioc" {
        o.state = "cancelled"
        print(f"expired {oid} {o.rem}")
    } else {
        rest(o)
        print(f"open {oid} {o.rem}")
    }
}

fn stop_order(oid: str, buy: bool, qty: int, trig: int) {
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid=oid, isbuy=buy, ismarket=false, px=0, rem=qty, filled=0, state="pending", isstop=true, trig=trig)
    orders[oid] = o
    pend.append(oid)
    print(f"pending {oid}")
}

fn do_cancel(oid: str) {
    if not (oid in orders) {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state == "open" {
        unrest(o)
    } else if o.state == "pending" {
        pend.remove(oid)
    } else {
        print(f"reject {oid} not active")
        return
    }
    o.state = "cancelled"
    print(f"cancelled {oid} {o.rem}")
}

fn do_reduce(oid: str, q: int) {
    if not (oid in orders) {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    if q >= o.rem {
        do_cancel(oid)
        return
    }
    o.rem = o.rem - q
    print(f"reduced {oid} {o.rem}")
}

fn do_reprice(oid: str, px: int) {
    if not (oid in orders) {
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
    unrest(o)
    o.px = px
    o.ismarket = false
    execute(o)
    if o.rem == 0 {
        o.state = "filled"
    } else {
        rest(o)
        print(f"open {oid} {o.rem}")
    }
}

fn do_query(oid: str) {
    if not (oid in orders) {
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

fn level_text(side: str, lvs: Levels, p: int) -> str {
    let ids = lvs[p]
    let total = 0
    for oid in ids {
        total = total + orders[oid].rem
    }
    return f"{side} {p} {total} {len(ids)}"
}

fn show_book(n: int) {
    let sp = sorted(levels_sell.keys())
    let k = min(n, len(sp))
    if k == 0 {
        print("S -")
    }
    let i = k - 1
    while i >= 0 {
        print(level_text("S", levels_sell, sp[i]))
        i = i - 1
    }
    let bp = sorted(levels_buy.keys(), reverse=true)
    let m = min(n, len(bp))
    if m == 0 {
        print("B -")
    }
    for j in range(m) {
        print(level_text("B", levels_buy, bp[j]))
    }
}

fn do_stats() {
    if not has_trade {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = notional * big(10000)
    let vb = big(volume)
    let q = (num * big(2) + vb) // (vb * big(2))
    let ip = q // big(10000)
    let fr = int(q % big(10000))
    let xs = str(notional)
    let ips = str(ip)
    let frs = f"{fr:04d}"
    print(f"trades {n_trades} volume {volume} notional {xs} last {last_price} vwap {ips}.{frs}")
}

fn find_trigger() -> str {
    if not has_trade { return "" }
    for sid in pend {
        let s = orders[sid]
        if s.isbuy and last_price >= s.trig { return sid }
        if not s.isbuy and last_price <= s.trig { return sid }
    }
    return ""
}

fn check_stops() {
    let sid = find_trigger()
    while sid != "" {
        pend.remove(sid)
        let s = orders[sid]
        s.ismarket = true
        print(f"triggered {sid}")
        execute(s)
        if s.rem == 0 {
            s.state = "filled"
        } else {
            s.state = "cancelled"
            print(f"expired {sid} {s.rem}")
        }
        sid = find_trigger()
    }
}

fn handle(t: [str]) {
    let cmd = t[0]
    if cmd == "buy" or cmd == "sell" {
        let buy = cmd == "buy"
        let qty = int(t[2])
        if t[3] == "market" {
            place(t[1], buy, qty, true, 0, "")
        } else {
            let flag = ""
            if len(t) > 4 {
                flag = t[4]
            }
            place(t[1], buy, qty, false, int(t[3]), flag)
        }
    } elif cmd == "stopbuy" or cmd == "stopsell" {
        stop_order(t[1], cmd == "stopbuy", int(t[2]), int(t[3]))
    } elif cmd == "cancel" {
        do_cancel(t[1])
    } elif cmd == "reduce" {
        do_reduce(t[1], int(t[2]))
    } elif cmd == "reprice" {
        do_reprice(t[1], int(t[2]))
    } elif cmd == "order" {
        do_query(t[1])
    } elif cmd == "book" {
        show_book(int(t[1]))
    } elif cmd == "stats" {
        do_stats()
    }
}

fn main() {
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        handle(t)
        check_stops()
    }
}
```