```zepto
struct Order { id: str, buy: bool, price: int, market: bool, trigger: int, qty: int, filled: int, state: str, place: int }
struct Entry { o: Order, place: int }
struct Side { buy: bool, levels: {int: [Entry]}, heap: [int] }
struct Engine { byid: {str: Order}, asks: Side, bids: Side, pending: [Order], seq: int, ntrades: int, volume: int, notional: int, last: int, haslast: bool }

fn new_side(buy: bool) -> Side {
    let lv: {int: [Entry]} = {}
    let hp: [int] = []
    return Side(buy, lv, hp)
}

fn new_engine() -> Engine {
    let bd: {str: Order} = {}
    let pend: [Order] = []
    return Engine(bd, new_side(false), new_side(true), pend, 0, 0, 0, 0, 0, false)
}

fn valid(en: Entry) -> bool {
    return en.o.state == "open" and en.o.place == en.place
}

fn live(o: Order) -> bool {
    return o.state == "open" or o.state == "pending"
}

fn kp(s: Side, x: int) -> int {
    if s.buy {
        return -x
    }
    return x
}

fn level_ok(s: Side, p: int) -> bool {
    let q = s.levels.get(p)
    if q == none {
        return false
    }
    let lst = q!
    while len(lst) > 0 and not valid(lst[0]) {
        lst.pop(0)
    }
    return len(lst) > 0
}

fn level_qty(s: Side, p: int) -> int {
    let q = 0
    let lst = s.levels.get(p)!
    for en in lst {
        if valid(en) {
            q += en.o.qty
        }
    }
    return q
}

fn level_cnt(s: Side, p: int) -> int {
    let c = 0
    let lst = s.levels.get(p)!
    for en in lst {
        if valid(en) {
            c += 1
        }
    }
    return c
}

fn side_best(s: Side) -> int? {
    while len(s.heap) > 0 {
        let p = kp(s, s.heap[0])
        if level_ok(s, p) {
            return p
        }
        heappop(s.heap)
    }
    return none
}

fn side_add(s: Side, o: Order) {
    if s.levels.get(o.price) == none {
        let nl: [Entry] = []
        s.levels[o.price] = nl
    }
    let lst = s.levels.get(o.price)!
    lst.append(Entry(o, o.place))
    heappush(s.heap, kp(s, o.price))
}

fn side_avail(s: Side, klim: int) -> int {
    let total = 0
    let got: [int] = []
    while len(s.heap) > 0 {
        let k = s.heap[0]
        if k > klim {
            break
        }
        heappop(s.heap)
        let dup = false
        if len(got) > 0 {
            if got[len(got) - 1] == k {
                dup = true
            }
        }
        if not dup {
            let p = kp(s, k)
            if level_ok(s, p) {
                got.append(k)
                total += level_qty(s, p)
            }
        }
    }
    for k in got {
        heappush(s.heap, k)
    }
    return total
}

fn side_lowest(s: Side, n: int) -> [int] {
    let keys: [int] = []
    while len(s.heap) > 0 and len(keys) < n {
        let k = s.heap[0]
        heappop(s.heap)
        let dup = false
        if len(keys) > 0 {
            if keys[len(keys) - 1] == k {
                dup = true
            }
        }
        if not dup {
            if level_ok(s, kp(s, k)) {
                keys.append(k)
            }
        }
    }
    for k in keys {
        heappush(s.heap, k)
    }
    let res: [int] = []
    for k in keys {
        res.append(kp(s, k))
    }
    return res
}

fn exists(e: Engine, id: str) -> bool {
    return e.byid.get(id) != none
}

fn engine_rest(e: Engine, o: Order) {
    e.seq += 1
    o.place = e.seq
    o.state = "open"
    if o.buy {
        side_add(e.bids, o)
    } else {
        side_add(e.asks, o)
    }
}

fn fill(e: Engine, inc: Order, r: Order, q: int) {
    let p = r.price
    inc.qty -= q
    r.qty -= q
    inc.filled += q
    r.filled += q
    if r.qty == 0 {
        r.state = "filled"
    }
    e.ntrades += 1
    e.volume += q
    e.notional += q * p
    e.last = p
    e.haslast = true
    if inc.buy {
        print(f"trade {inc.id} {r.id} {q} {p}")
    } else {
        print(f"trade {r.id} {inc.id} {q} {p}")
    }
}

fn execute(e: Engine, o: Order) {
    while o.qty > 0 {
        let opp = e.asks if o.buy else e.bids
        let bp = side_best(opp)
        if bp == none {
            return
        }
        let p = bp!
        if not o.market {
            if o.buy and p > o.price {
                return
            }
            if (not o.buy) and p < o.price {
                return
            }
        }
        let lst = opp.levels.get(p)!
        let r = lst[0].o
        let q = o.qty
        if r.qty < q {
            q = r.qty
        }
        fill(e, o, r, q)
    }
}

fn finish(o: Order) {
    if o.qty == 0 {
        o.state = "filled"
    } else {
        o.state = "cancelled"
        print(f"expired {o.id} {o.qty}")
    }
}

fn cmd_limit(e: Engine, id: str, buy: bool, qty: int, price: int, flag: str) {
    if exists(e, id) {
        print(f"reject {id} duplicate")
        return
    }
    let opp = e.asks if buy else e.bids
    if flag == "post" {
        let bp = side_best(opp)
        if bp != none {
            let p = bp!
            if (buy and p <= price) or ((not buy) and p >= price) {
                print(f"reject {id} would trade")
                return
            }
        }
    }
    let o = Order(id, buy, price, false, 0, qty, 0, "open", 0)
    e.byid[id] = o
    if flag == "fok" {
        let av = side_avail(opp, kp(opp, price))
        if av < qty {
            o.state = "cancelled"
            print(f"killed {id}")
            return
        }
    }
    execute(e, o)
    if o.qty == 0 {
        o.state = "filled"
        return
    }
    if flag == "ioc" {
        finish(o)
        return
    }
    engine_rest(e, o)
    print(f"open {id} {o.qty}")
}

fn cmd_market(e: Engine, id: str, buy: bool, qty: int) {
    if exists(e, id) {
        print(f"reject {id} duplicate")
        return
    }
    let o = Order(id, buy, 0, true, 0, qty, 0, "open", 0)
    e.byid[id] = o
    execute(e, o)
    finish(o)
}

fn cmd_stop(e: Engine, id: str, buy: bool, qty: int, trig: int) {
    if exists(e, id) {
        print(f"reject {id} duplicate")
        return
    }
    let o = Order(id, buy, 0, false, trig, qty, 0, "pending", 0)
    e.byid[id] = o
    e.pending.append(o)
    print(f"pending {id}")
}

fn cmd_cancel(e: Engine, id: str) {
    let o = e.byid.get(id)
    if o == none {
        print(f"reject {id} not active")
        return
    }
    let x = o!
    if not live(x) {
        print(f"reject {id} not active")
        return
    }
    print(f"cancelled {id} {x.qty}")
    x.state = "cancelled"
}

fn cmd_reduce(e: Engine, id: str, q: int) {
    let o = e.byid.get(id)
    if o == none {
        print(f"reject {id} not active")
        return
    }
    let x = o!
    if not live(x) {
        print(f"reject {id} not active")
        return
    }
    if q >= x.qty {
        print(f"cancelled {id} {x.qty}")
        x.state = "cancelled"
    } else {
        x.qty -= q
        print(f"reduced {id} {x.qty}")
    }
}

fn cmd_reprice(e: Engine, id: str, price: int) {
    let o = e.byid.get(id)
    if o == none {
        print(f"reject {id} not active")
        return
    }
    let x = o!
    if x.state == "pending" {
        print(f"reject {id} is a stop")
        return
    }
    if x.state != "open" {
        print(f"reject {id} not active")
        return
    }
    x.state = "run"
    x.price = price
    execute(e, x)
    if x.qty == 0 {
        x.state = "filled"
        return
    }
    engine_rest(e, x)
    print(f"open {id} {x.qty}")
}

fn cmd_order(e: Engine, id: str) {
    let o = e.byid.get(id)
    if o == none {
        print(f"reject {id} unknown")
        return
    }
    let x = o!
    let r = 0
    if live(x) {
        r = x.qty
    }
    print(f"order {id} {x.state} filled {x.filled} remaining {r}")
}

fn cmd_book(e: Engine, n: int) {
    let sp = side_lowest(e.asks, n)
    if len(sp) == 0 {
        print("S -")
    }
    let i = len(sp) - 1
    while i >= 0 {
        let p = sp[i]
        let q = level_qty(e.asks, p)
        let c = level_cnt(e.asks, p)
        print(f"S {p} {q} {c}")
        i -= 1
    }
    let bp = side_lowest(e.bids, n)
    if len(bp) == 0 {
        print("B -")
    }
    for p in bp {
        let q = level_qty(e.bids, p)
        let c = level_cnt(e.bids, p)
        print(f"B {p} {q} {c}")
    }
}

fn cmd_stats(e: Engine) {
    if e.ntrades == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let ip = e.notional // e.volume
    let r = e.notional % e.volume
    let t2 = (2 * r * 10000 + e.volume) // (2 * e.volume)
    let frac = t2 % 10000
    let whole = ip + t2 // 10000
    print(f"trades {e.ntrades} volume {e.volume} notional {e.notional} last {e.last} vwap {whole}.{frac:04d}")
}

fn next_trigger(e: Engine) -> Order? {
    if not e.haslast {
        return none
    }
    for o in e.pending {
        if o.state == "pending" {
            if o.buy and e.last >= o.trigger {
                return o
            }
            if (not o.buy) and e.last <= o.trigger {
                return o
            }
        }
    }
    return none
}

fn check_stops(e: Engine) {
    let t = next_trigger(e)
    while t != none {
        let s = t!
        s.state = "run"
        s.market = true
        print(f"triggered {s.id}")
        execute(e, s)
        finish(s)
        t = next_trigger(e)
    }
}

fn handle(e: Engine, parts: [str]) {
    let cmd = parts[0]
    if cmd == "buy" or cmd == "sell" {
        let buy = cmd == "buy"
        let id = parts[1]
        let qty = int(parts[2])
        if parts[3] == "market" {
            cmd_market(e, id, buy, qty)
        } else {
            let flag = ""
            if len(parts) > 4 {
                flag = parts[4]
            }
            cmd_limit(e, id, buy, qty, int(parts[3]), flag)
        }
        return
    }
    if cmd == "stopbuy" or cmd == "stopsell" {
        cmd_stop(e, parts[1], cmd == "stopbuy", int(parts[2]), int(parts[3]))
        return
    }
    if cmd == "cancel" {
        cmd_cancel(e, parts[1])
        return
    }
    if cmd == "reduce" {
        cmd_reduce(e, parts[1], int(parts[2]))
        return
    }
    if cmd == "reprice" {
        cmd_reprice(e, parts[1], int(parts[2]))
        return
    }
    if cmd == "order" {
        cmd_order(e, parts[1])
        return
    }
    if cmd == "book" {
        cmd_book(e, int(parts[1]))
        return
    }
    if cmd == "stats" {
        cmd_stats(e)
        return
    }
}

fn main() {
    let e = new_engine()
    for line in read_lines() {
        let s = line.strip()
        if s != "" {
            let parts = s.split(" ")
            handle(e, parts)
            check_stops(e)
        }
    }
}
```