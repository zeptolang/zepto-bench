```zepto
struct Order { oid: str, side: str, price: int = 0, market: bool = false, remaining: int = 0, filled: int = 0, state: str = "new", epoch: int = 0, trigger: int = 0 }
struct Ent { o: Order, ep: int }
struct Level { price: int, orders: [Ent] = [], qty: int = 0, count: int = 0 }

let bids: {int: Level} = {}
let asks: {int: Level} = {}
let bidh: [int] = []
let askh: [int] = []
let orders: {str: Order} = {}
let pend: [Order] = []
let ntrades = 0
let volume = 0
let notional = 0
let last = 0
let dirty = false

fn book_of(side: str) -> {int: Level} {
    if side == "B" { return bids }
    return asks
}

fn opp(side: str) -> str {
    if side == "B" { return "S" }
    return "B"
}

fn level_of(m: {int: Level}, p: int) -> Level {
    if p in m { return m[p] }
    let lv = Level(p)
    m[p] = lv
    return lv
}

fn best(side: str) -> int? {
    if side == "S" {
        while len(askh) > 0 {
            let p = askh[0]
            if level_of(asks, p).qty > 0 { return p }
            heappop(askh)
        }
        return none
    }
    while len(bidh) > 0 {
        let p = -bidh[0]
        if level_of(bids, p).qty > 0 { return p }
        heappop(bidh)
    }
    return none
}

fn acceptable(o: Order, p: int) -> bool {
    if o.market { return true }
    if o.side == "B" { return p <= o.price }
    return p >= o.price
}

fn can_trade(o: Order) -> bool {
    let bp = best(opp(o.side))
    if bp == none { return false }
    return acceptable(o, bp!)
}

fn available(o: Order) -> int {
    let total = 0
    for p, lv in book_of(opp(o.side)).items() {
        if lv.qty > 0 and acceptable(o, p) { total += lv.qty }
    }
    return total
}

fn valid(e: Ent) -> bool {
    return e.o.state == "open" and e.ep == e.o.epoch
}

fn add_book(o: Order) {
    o.epoch += 1
    o.state = "open"
    if o.side == "B" {
        let lv = level_of(bids, o.price)
        if lv.qty == 0 { heappush(bidh, -o.price) }
        lv.orders.append(Ent(o, o.epoch))
        lv.qty += o.remaining
        lv.count += 1
    } else {
        let lv = level_of(asks, o.price)
        if lv.qty == 0 { heappush(askh, o.price) }
        lv.orders.append(Ent(o, o.epoch))
        lv.qty += o.remaining
        lv.count += 1
    }
}

fn remove_book(o: Order) {
    let lv = level_of(book_of(o.side), o.price)
    lv.qty -= o.remaining
    lv.count -= 1
}

fn execute(o: Order) {
    while o.remaining > 0 {
        let bp = best(opp(o.side))
        if bp == none { break }
        let p = bp!
        if not acceptable(o, p) { break }
        let lv = level_of(book_of(opp(o.side)), p)
        while len(lv.orders) > 0 and not valid(lv.orders[0]) {
            lv.orders.pop(0)
        }
        let r = lv.orders[0].o
        let q = min(o.remaining, r.remaining)
        r.remaining -= q
        r.filled += q
        o.remaining -= q
        o.filled += q
        lv.qty -= q
        if r.remaining == 0 {
            r.state = "filled"
            lv.count -= 1
            lv.orders.pop(0)
        }
        let buyer = o.oid
        let seller = r.oid
        if o.side == "S" {
            buyer = r.oid
            seller = o.oid
        }
        ntrades += 1
        volume += q
        notional += q * p
        last = p
        dirty = true
        print(f"trade {buyer} {seller} {q} {p}")
    }
}

fn submit(side: str, oid: str, qty: int, price: int, market: bool, flag: str) {
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid=oid, side=side, price=price, market=market, remaining=qty, state="new")
    if flag == "post" and can_trade(o) {
        print(f"reject {oid} would trade")
        return
    }
    orders[oid] = o
    if flag == "fok" and available(o) < o.remaining {
        o.state = "cancelled"
        print(f"killed {oid}")
        return
    }
    execute(o)
    if o.remaining == 0 {
        o.state = "filled"
        return
    }
    if market or flag == "ioc" {
        o.state = "cancelled"
        print(f"expired {oid} {o.remaining}")
    } else {
        add_book(o)
        print(f"open {oid} {o.remaining}")
    }
}

fn stop_submit(side: str, oid: str, qty: int, trig: int) {
    if oid in orders {
        print(f"reject {oid} duplicate")
        return
    }
    let o = Order(oid=oid, side=side, remaining=qty, state="pending", trigger=trig)
    orders[oid] = o
    pend.append(o)
    dirty = true
    print(f"pending {oid}")
}

fn cancel_cmd(oid: str) {
    if oid not in orders {
        print(f"reject {oid} not active")
        return
    }
    let o = orders[oid]
    if o.state == "open" {
        remove_book(o)
    } elif o.state != "pending" {
        print(f"reject {oid} not active")
        return
    }
    let rem = o.remaining
    o.state = "cancelled"
    print(f"cancelled {oid} {rem}")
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
    if q >= o.remaining {
        cancel_cmd(oid)
        return
    }
    o.remaining -= q
    if o.state == "open" {
        let lv = level_of(book_of(o.side), o.price)
        lv.qty -= q
    }
    print(f"reduced {oid} {o.remaining}")
}

fn reprice_cmd(oid: str, np: int) {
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
    remove_book(o)
    o.state = "moving"
    o.price = np
    o.market = false
    execute(o)
    if o.remaining == 0 {
        o.state = "filled"
    } else {
        add_book(o)
        print(f"open {oid} {o.remaining}")
    }
}

fn order_cmd(oid: str) {
    if oid not in orders {
        print(f"reject {oid} unknown")
        return
    }
    let o = orders[oid]
    let rem = 0
    if o.state == "open" or o.state == "pending" { rem = o.remaining }
    print(f"order {oid} {o.state} filled {o.filled} remaining {rem}")
}

fn book_cmd(n: int) {
    let ap: [int] = [p for p in asks.keys() if asks[p].qty > 0]
    ap.sort()
    let k = min(n, len(ap))
    let top = ap[:k]
    if k == 0 { print("S -") }
    for p in reversed(top) {
        let lv = asks[p]
        print(f"S {p} {lv.qty} {lv.count}")
    }
    let bq: [int] = [p for p in bids.keys() if bids[p].qty > 0]
    bq.sort()
    let k2 = min(n, len(bq))
    let top2 = bq[len(bq) - k2:]
    if k2 == 0 { print("B -") }
    for p in reversed(top2) {
        let lv = bids[p]
        print(f"B {p} {lv.qty} {lv.count}")
    }
}

fn stats_line() -> str {
    if ntrades == 0 {
        return "trades 0 volume 0 notional 0 last - vwap -"
    }
    let num = big(notional) * 20000 + big(volume)
    let r = num // (big(volume) * 2)
    let ip = int(r // 10000)
    let fp = int(r % 10000)
    return f"trades {ntrades} volume {volume} notional {notional} last {last} vwap {ip}.{fp:04d}"
}

fn triggerable(o: Order) -> bool {
    if o.state != "pending" { return false }
    if ntrades == 0 { return false }
    if o.side == "B" { return last >= o.trigger }
    return last <= o.trigger
}

fn next_trigger() -> Order? {
    for o in pend {
        if triggerable(o) { return o }
    }
    return none
}

fn run_stops() {
    if not dirty { return }
    while true {
        let t = next_trigger()
        if t == none { break }
        let o = t!
        o.state = "active"
        o.market = true
        print(f"triggered {o.oid}")
        execute(o)
        if o.remaining == 0 {
            o.state = "filled"
        } else {
            o.state = "cancelled"
            print(f"expired {o.oid} {o.remaining}")
        }
    }
    dirty = false
    pend = [p for p in pend if p.state == "pending"]
}

fn main() {
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        let cmd = t[0]
        if cmd == "buy" or cmd == "sell" {
            let side = "B"
            if cmd == "sell" { side = "S" }
            if t[3] == "market" {
                submit(side, t[1], int(t[2]), 0, true, "")
            } else {
                let flag = ""
                if len(t) > 4 { flag = t[4] }
                submit(side, t[1], int(t[2]), int(t[3]), false, flag)
            }
        } elif cmd == "stopbuy" or cmd == "stopsell" {
            let side = "B"
            if cmd == "stopsell" { side = "S" }
            stop_submit(side, t[1], int(t[2]), int(t[3]))
        } elif cmd == "cancel" {
            cancel_cmd(t[1])
        } elif cmd == "reduce" {
            reduce_cmd(t[1], int(t[2]))
        } elif cmd == "reprice" {
            reprice_cmd(t[1], int(t[2]))
        } elif cmd == "order" {
            order_cmd(t[1])
        } elif cmd == "book" {
            book_cmd(int(t[1]))
        } elif cmd == "stats" {
            print(stats_line())
        }
        run_stops()
    }
}
```