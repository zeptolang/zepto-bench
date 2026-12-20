```zepto
struct Order {
    id: str
    buy: bool
    qty: int
    price: int
    market: bool
    trigger: int
    state: int
    filled: int
}

struct Side {
    heap: [int]
    lev: {int: [int]}
}

struct Eng {
    orders: [Order]
    ids: {str: int}
    buys: Side
    sells: Side
    pend: [int]
    trades: int
    volume: int
    notional: int
    last: int
    has_last: bool
    dirty: bool
}

fn side_of(e: Eng, buy: bool) -> Side {
    if buy { return e.buys }
    return e.sells
}

fn okey(o: Order) -> int {
    if o.buy { return -o.price }
    return o.price
}

fn acceptable(o: Order, p: int) -> bool {
    if o.market { return true }
    if o.buy { return p <= o.price }
    return p >= o.price
}

fn best(sd: Side) -> int {
    while len(sd.heap) > 0 {
        let k = sd.heap[0]
        if k in sd.lev {
            if len(sd.lev[k]) > 0 {
                return sd.lev[k][0]
            }
        }
        heappop(sd.heap)
    }
    return -1
}

fn rest(e: Eng, oi: int) {
    let o = e.orders[oi]
    let sd = side_of(e, o.buy)
    let k = okey(o)
    if k in sd.lev {
        if len(sd.lev[k]) > 0 {
            sd.lev[k].append(oi)
            return
        }
    }
    heappush(sd.heap, k)
    sd.lev[k] = [oi]
}

fn unlink(e: Eng, oi: int) {
    let o = e.orders[oi]
    let sd = side_of(e, o.buy)
    let k = okey(o)
    let nl: [int] = []
    for x in sd.lev[k] {
        if x != oi { nl.append(x) }
    }
    sd.lev[k] = nl
}

fn remove_pend(e: Eng, oi: int) {
    let nl: [int] = []
    for x in e.pend {
        if x != oi { nl.append(x) }
    }
    e.pend = nl
}

fn execute(e: Eng, ii: int) {
    let inc = e.orders[ii]
    while inc.qty > 0 {
        let sd = side_of(e, not inc.buy)
        let bi = best(sd)
        if bi < 0 { return }
        let bo = e.orders[bi]
        if not acceptable(inc, bo.price) { return }
        let q = inc.qty
        if bo.qty < q { q = bo.qty }
        let price = bo.price
        if inc.buy {
            print(f"trade {inc.id} {bo.id} {q} {price}")
        } else {
            print(f"trade {bo.id} {inc.id} {q} {price}")
        }
        inc.qty -= q
        bo.qty -= q
        inc.filled += q
        bo.filled += q
        e.trades += 1
        e.volume += q
        e.notional += q * price
        e.last = price
        e.has_last = true
        e.dirty = true
        if bo.qty == 0 {
            bo.state = 2
            sd.lev[okey(bo)].pop(0)
        }
    }
}

fn finish(e: Eng, oi: int, can_rest: bool) {
    let o = e.orders[oi]
    if o.qty == 0 {
        o.state = 2
        return
    }
    if can_rest {
        o.state = 0
        rest(e, oi)
        print(f"open {o.id} {o.qty}")
    } else {
        o.state = 3
        print(f"expired {o.id} {o.qty}")
    }
}

fn find(e: Eng, id: str) -> int {
    if id in e.ids {
        return e.ids[id]
    }
    return -1
}

fn active(e: Eng, idx: int) -> bool {
    if idx < 0 { return false }
    let s = e.orders[idx].state
    return s == 0 or s == 1
}

fn submit(e: Eng, id: str, buy: bool, qty: int, price: int, market: bool, flag: str) {
    if id in e.ids {
        print(f"reject {id} duplicate")
        return
    }
    let tmp = Order(id, buy, qty, price, market, 0, 0, 0)
    if flag == "post" {
        let bi = best(side_of(e, not buy))
        if bi >= 0 {
            if acceptable(tmp, e.orders[bi].price) {
                print(f"reject {id} would trade")
                return
            }
        }
    }
    let idx = len(e.orders)
    e.orders.append(tmp)
    e.ids[id] = idx
    if flag == "fok" {
        let total = 0
        let sd = side_of(e, not buy)
        for _, lst in sd.lev.items() {
            for x in lst {
                let o = e.orders[x]
                if acceptable(tmp, o.price) { total += o.qty }
            }
        }
        if total < qty {
            tmp.state = 3
            print(f"killed {id}")
            return
        }
    }
    execute(e, idx)
    let rest_ok = (not market) and (flag == "" or flag == "post")
    finish(e, idx, rest_ok)
}

fn submit_stop(e: Eng, id: str, buy: bool, qty: int, trig: int) {
    if id in e.ids {
        print(f"reject {id} duplicate")
        return
    }
    let idx = len(e.orders)
    e.orders.append(Order(id, buy, qty, 0, true, trig, 1, 0))
    e.ids[id] = idx
    e.pend.append(idx)
    e.dirty = true
    print(f"pending {id}")
}

fn triggerable(e: Eng, o: Order) -> bool {
    if not e.has_last { return false }
    if o.buy { return e.last >= o.trigger }
    return e.last <= o.trigger
}

fn run_stops(e: Eng) {
    while true {
        let found = -1
        for p in e.pend {
            if found < 0 {
                if triggerable(e, e.orders[p]) { found = p }
            }
        }
        if found < 0 { return }
        remove_pend(e, found)
        let o = e.orders[found]
        print(f"triggered {o.id}")
        execute(e, found)
        finish(e, found, false)
    }
}

fn cancel_active(e: Eng, idx: int) {
    let o = e.orders[idx]
    if o.state == 0 {
        unlink(e, idx)
    } else {
        remove_pend(e, idx)
    }
    o.state = 3
}

fn book_lines(e: Eng, sd: Side, n: int, buy: bool) -> [str] {
    let ks: [int] = []
    for k, lst in sd.lev.items() {
        if len(lst) > 0 { ks.append(k) }
    }
    let s2 = sorted(ks)
    let first: [str] = []
    let i = 0
    while i < len(s2) and i < n {
        let k = s2[i]
        let total = 0
        for x in sd.lev[k] {
            total += e.orders[x].qty
        }
        let price = k
        if buy { price = -k }
        let cnt = len(sd.lev[k])
        let tag = "S"
        if buy { tag = "B" }
        first.append(f"{tag} {price} {total} {cnt}")
        i += 1
    }
    let out: [str] = []
    if buy {
        for s in first { out.append(s) }
    } else {
        let j = len(first) - 1
        while j >= 0 {
            out.append(first[j])
            j -= 1
        }
    }
    if len(out) == 0 {
        if buy {
            out.append("B -")
        } else {
            out.append("S -")
        }
    }
    return out
}

fn stats(e: Eng) {
    if e.trades == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let v = e.volume
    let x = e.notional
    let q0 = x // v
    let r0 = x % v
    let f = (r0 * 20000 + v) // (2 * v)
    if f >= 10000 {
        q0 += 1
        f -= 10000
    }
    let fs = str(f)
    while len(fs) < 4 {
        fs = "0" + fs
    }
    print(f"trades {e.trades} volume {v} notional {x} last {e.last} vwap {q0}.{fs}")
}

fn handle(e: Eng, parts: [str]) {
    let cmd = parts[0]
    if cmd == "buy" or cmd == "sell" {
        let buy = cmd == "buy"
        let id = parts[1]
        let qty = int(parts[2])
        if parts[3] == "market" {
            submit(e, id, buy, qty, 0, true, "")
        } else {
            let price = int(parts[3])
            let flag = ""
            if len(parts) > 4 { flag = parts[4] }
            submit(e, id, buy, qty, price, false, flag)
        }
    } else if cmd == "stopbuy" or cmd == "stopsell" {
        submit_stop(e, parts[1], cmd == "stopbuy", int(parts[2]), int(parts[3]))
    } else if cmd == "cancel" {
        let idx = find(e, parts[1])
        if active(e, idx) {
            let o = e.orders[idx]
            let rem = o.qty
            cancel_active(e, idx)
            print(f"cancelled {o.id} {rem}")
        } else {
            print(f"reject {parts[1]} not active")
        }
    } else if cmd == "reduce" {
        let idx = find(e, parts[1])
        let q = int(parts[2])
        if not active(e, idx) {
            print(f"reject {parts[1]} not active")
        } else {
            let o = e.orders[idx]
            if q >= o.qty {
                let rem = o.qty
                cancel_active(e, idx)
                print(f"cancelled {o.id} {rem}")
            } else {
                o.qty -= q
                print(f"reduced {o.id} {o.qty}")
            }
        }
    } else if cmd == "reprice" {
        let idx = find(e, parts[1])
        if idx < 0 {
            print(f"reject {parts[1]} not active")
        } else {
            let o = e.orders[idx]
            if o.state == 1 {
                print(f"reject {parts[1]} is a stop")
            } else if o.state == 0 {
                unlink(e, idx)
                o.price = int(parts[2])
                execute(e, idx)
                finish(e, idx, true)
            } else {
                print(f"reject {parts[1]} not active")
            }
        }
    } else if cmd == "order" {
        let idx = find(e, parts[1])
        if idx < 0 {
            print(f"reject {parts[1]} unknown")
        } else {
            let o = e.orders[idx]
            let word = "cancelled"
            if o.state == 0 {
                word = "open"
            } else if o.state == 1 {
                word = "pending"
            } else if o.state == 2 {
                word = "filled"
            }
            let r = 0
            if o.state == 0 or o.state == 1 {
                r = o.qty
            }
            print(f"order {parts[1]} {word} filled {o.filled} remaining {r}")
        }
    } else if cmd == "book" {
        let n = int(parts[1])
        for s in book_lines(e, e.sells, n, false) { print(s) }
        for s in book_lines(e, e.buys, n, true) { print(s) }
    } else if cmd == "stats" {
        stats(e)
    }
}

fn main() {
    let e = Eng([], {}, Side([], {}), Side([], {}), [], 0, 0, 0, 0, false, false)
    for line in read_lines() {
        let s = line.strip()
        if len(s) > 0 {
            let parts = s.split(" ")
            handle(e, parts)
            if e.dirty {
                e.dirty = false
                run_stops(e)
            }
        }
    }
}
```