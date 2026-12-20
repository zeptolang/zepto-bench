```zepto
struct Order { id: str, side: int, price: int, market: bool, remaining: int, filled: int = 0, state: str = "open", seq: int = 0, trigger: int = 0, stop: bool = false }

let orders: {str: Order} = {}
let allo: [Order] = []
let bids: [(int, int, str)] = []
let asks: [(int, int, str)] = []
let pending: [Order] = []
let seqno = 0
let ntrades = 0
let volume = 0
let notional = 0
let last_price = 0
let has_last = false

fn heap_for(side: int) -> [(int, int, str)] {
    if side == 0 {
        return bids
    }
    return asks
}

fn entry_of(o: Order) -> (int, int, str) {
    let pk = if o.side == 0 { -o.price } else { o.price }
    return (pk, o.seq, o.id)
}

fn is_valid(e: (int, int, str)) -> bool {
    let pk, sq, oid = e
    let o = orders[oid]
    return o.state == "open" and o.seq == sq
}

fn pop_valid(h: [(int, int, str)]) -> (int, int, str)? {
    while len(h) > 0 {
        let e = heappop(h)
        if is_valid(e) {
            return e
        }
    }
    return none
}

fn peek_valid(h: [(int, int, str)]) -> (int, int, str)? {
    let t = pop_valid(h)
    if t == none {
        return none
    }
    heappush(h, t!)
    return t
}

fn acceptable(inc: Order, p: int) -> bool {
    if inc.market {
        return true
    }
    if inc.side == 0 {
        return p <= inc.price
    }
    return p >= inc.price
}

fn do_trade(inc: Order, bo: Order, qty: int) {
    let price = bo.price
    let buyer = inc
    let seller = bo
    if inc.side == 1 {
        buyer = bo
        seller = inc
    }
    print(f"trade {buyer.id} {seller.id} {qty} {price}")
    inc.remaining -= qty
    inc.filled += qty
    bo.remaining -= qty
    bo.filled += qty
    if bo.remaining == 0 {
        bo.state = "filled"
        bo.remaining = 0
    }
    ntrades += 1
    volume += qty
    notional += qty * price
    last_price = price
    has_last = true
}

fn match_incoming(inc: Order) {
    let h = heap_for(1 - inc.side)
    while inc.remaining > 0 {
        let t = pop_valid(h)
        if t == none {
            return
        }
        let e = t!
        let pk, sq, oid = e
        let bo = orders[oid]
        if not acceptable(inc, bo.price) {
            heappush(h, e)
            return
        }
        let q = min(inc.remaining, bo.remaining)
        do_trade(inc, bo, q)
        if bo.remaining > 0 {
            heappush(h, e)
        }
    }
}

fn available(inc: Order) -> int {
    let total = 0
    for e in heap_for(1 - inc.side) {
        if is_valid(e) {
            let pk, sq, oid = e
            let bo = orders[oid]
            if acceptable(inc, bo.price) {
                total += bo.remaining
            }
        }
    }
    return total
}

fn can_trade(o: Order) -> bool {
    let t = peek_valid(heap_for(1 - o.side))
    if t == none {
        return false
    }
    let pk, sq, oid = t!
    return acceptable(o, orders[oid].price)
}

fn run_incoming(o: Order, rest: bool) {
    match_incoming(o)
    if o.remaining == 0 {
        o.state = "filled"
        return
    }
    if rest {
        seqno += 1
        o.seq = seqno
        o.state = "open"
        heappush(heap_for(o.side), entry_of(o))
        print(f"open {o.id} {o.remaining}")
        return
    }
    print(f"expired {o.id} {o.remaining}")
    o.state = "cancelled"
    o.remaining = 0
}

fn is_active(o: Order) -> bool {
    return o.state == "open" or o.state == "pending"
}

fn cancel_order(o: Order) {
    print(f"cancelled {o.id} {o.remaining}")
    if o.state == "pending" {
        pending.remove(o)
    }
    o.state = "cancelled"
    o.remaining = 0
}

fn cmd_enter(p: [str]) {
    let id = p[1]
    if id in orders {
        print(f"reject {id} duplicate")
        return
    }
    let side = if p[0] == "buy" { 0 } else { 1 }
    let qty = int(p[2])
    if p[3] == "market" {
        let mo = Order(id, side, 0, true, qty)
        orders[id] = mo
        allo.append(mo)
        run_incoming(mo, false)
        return
    }
    let price = int(p[3])
    let flag = ""
    if len(p) > 4 {
        flag = p[4]
    }
    let lo = Order(id, side, price, false, qty)
    if flag == "post" and can_trade(lo) {
        print(f"reject {id} would trade")
        return
    }
    orders[id] = lo
    allo.append(lo)
    if flag == "fok" and available(lo) < qty {
        lo.state = "cancelled"
        lo.remaining = 0
        print(f"killed {id}")
        return
    }
    run_incoming(lo, flag != "ioc")
}

fn cmd_stop(p: [str]) {
    let id = p[1]
    if id in orders {
        print(f"reject {id} duplicate")
        return
    }
    let side = if p[0] == "stopbuy" { 0 } else { 1 }
    let so = Order(id, side, 0, true, int(p[2]))
    so.state = "pending"
    so.trigger = int(p[3])
    so.stop = true
    orders[id] = so
    allo.append(so)
    pending.append(so)
    print(f"pending {id}")
}

fn cmd_cancel(id: str) {
    if id not in orders {
        print(f"reject {id} not active")
        return
    }
    let o = orders[id]
    if not is_active(o) {
        print(f"reject {id} not active")
        return
    }
    cancel_order(o)
}

fn cmd_reduce(id: str, q: int) {
    if id not in orders {
        print(f"reject {id} not active")
        return
    }
    let o = orders[id]
    if not is_active(o) {
        print(f"reject {id} not active")
        return
    }
    if q >= o.remaining {
        cancel_order(o)
    } else {
        o.remaining -= q
        print(f"reduced {id} {o.remaining}")
    }
}

fn cmd_reprice(id: str, np: int) {
    if id not in orders {
        print(f"reject {id} not active")
        return
    }
    let o = orders[id]
    if not is_active(o) {
        print(f"reject {id} not active")
        return
    }
    if o.state == "pending" {
        print(f"reject {id} is a stop")
        return
    }
    o.state = "cancelled"
    o.price = np
    o.market = false
    run_incoming(o, true)
}

fn cmd_order(id: str) {
    if id not in orders {
        print(f"reject {id} unknown")
        return
    }
    let o = orders[id]
    print(f"order {id} {o.state} filled {o.filled} remaining {o.remaining}")
}

fn cmd_book(n: int) {
    let sell_q: {int: int} = {}
    let sell_c: {int: int} = {}
    let buy_q: {int: int} = {}
    let buy_c: {int: int} = {}
    for o in allo {
        if o.state == "open" {
            if o.side == 1 {
                sell_q[o.price] = sell_q.get(o.price, 0) + o.remaining
                sell_c[o.price] = sell_c.get(o.price, 0) + 1
            } else {
                buy_q[o.price] = buy_q.get(o.price, 0) + o.remaining
                buy_c[o.price] = buy_c.get(o.price, 0) + 1
            }
        }
    }
    let sp = sell_q.keys()
    sp.sort()
    let ks = min(n, len(sp))
    if ks == 0 {
        print("S -")
    }
    let i = ks - 1
    while i >= 0 {
        let pr = sp[i]
        let qv = sell_q[pr]
        let cv = sell_c[pr]
        print(f"S {pr} {qv} {cv}")
        i -= 1
    }
    let bp = buy_q.keys()
    bp.sort()
    let kb = min(n, len(bp))
    if kb == 0 {
        print("B -")
    }
    let j = 0
    while j < kb {
        let pr = bp[len(bp) - 1 - j]
        let qv = buy_q[pr]
        let cv = buy_c[pr]
        print(f"B {pr} {qv} {cv}")
        j += 1
    }
}

fn cmd_stats() {
    if ntrades == 0 {
        print(f"trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = big(notional) * 10000
    let vb = big(volume)
    let r = (2 * num + vb) // (2 * vb)
    let ip = int(r // 10000)
    let fp = int(r % 10000)
    print(f"trades {ntrades} volume {volume} notional {notional} last {last_price} vwap {ip}.{fp:04d}")
}

fn next_triggerable() -> int {
    if not has_last {
        return -1
    }
    let i = 0
    while i < len(pending) {
        let o = pending[i]
        if o.side == 0 and last_price >= o.trigger {
            return i
        }
        if o.side == 1 and last_price <= o.trigger {
            return i
        }
        i += 1
    }
    return -1
}

fn check_stops() {
    while true {
        let i = next_triggerable()
        if i < 0 {
            break
        }
        let o = pending.pop(i)
        print(f"triggered {o.id}")
        run_incoming(o, false)
    }
}

fn handle_line(line: str) {
    let p = line.split(" ")
    let cmd = p[0]
    if cmd == "buy" or cmd == "sell" {
        cmd_enter(p)
    } elif cmd == "stopbuy" or cmd == "stopsell" {
        cmd_stop(p)
    } elif cmd == "cancel" {
        cmd_cancel(p[1])
    } elif cmd == "reduce" {
        cmd_reduce(p[1], int(p[2]))
    } elif cmd == "reprice" {
        cmd_reprice(p[1], int(p[2]))
    } elif cmd == "order" {
        cmd_order(p[1])
    } elif cmd == "book" {
        cmd_book(int(p[1]))
    } elif cmd == "stats" {
        cmd_stats()
    }
}

fn main() {
    for line in read_lines() {
        let l = line.strip()
        if l == "" {
            continue
        }
        handle_line(l)
        check_stops()
    }
}
```