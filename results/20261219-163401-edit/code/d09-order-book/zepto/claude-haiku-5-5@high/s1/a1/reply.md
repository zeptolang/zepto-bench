## Approach

Each order gets two new fields. `peak` is the `show N` value, or 0 for an ordinary order. `vis` is the visible quantity while the order rests in the book.

- **Resting:** `rest` sets `vis` to `min(peak, qty)` for an iceberg, or to `qty` otherwise. Ordinary orders therefore keep `vis == qty` at all times.
- **Trading:** `match_in` trades at most `vis` of the head order. It lowers both `vis` and `qty`. When `vis` reaches 0 with quantity left, the order's visible part is refreshed and the order moves to the back of its price queue.
- **Book and fok:** `show_book` sums `vis`. The fok check still sums whole `qty`, as the spec requires.
- **Reduce:** if `QTY` is no more than the hidden part (`qty - vis`), only `qty` drops. Otherwise all hidden quantity is gone and `vis` becomes the new `qty`. For an ordinary order this reduces to `vis = qty`, and for a pending order `vis` stays 0.
- **Parsing:** `buy|sell ID QTY PRICE show N` passes `N` as `peak`. Any other fourth token is still a flag.

I traced the change request's example by hand and it gives the expected output.

## Changed program

```zepto
struct Order {
    id: str
    buy: bool
    qty: int
    filled: int
    price: int
    market: bool
    trigger: int
    state: str
    peak: int
    vis: int
}

struct Eng {
    orders: [Order]
    ids: {str: int}
    bids: {int: [int]}
    asks: {int: [int]}
    bheap: [int]
    aheap: [int]
    pending: [int]
    trades: int
    volume: int
    notional: int
    last: int
    dirty: bool
}

fn make_eng() -> Eng {
    let orders: [Order] = []
    let ids: {str: int} = {}
    let bids: {int: [int]} = {}
    let asks: {int: [int]} = {}
    let bheap: [int] = []
    let aheap: [int] = []
    let pending: [int] = []
    return Eng(orders, ids, bids, asks, bheap, aheap, pending, 0, 0, 0, 0, false)
}

fn ok_price(buy: bool, limit: int, market: bool, p: int) -> bool {
    if market { return true }
    if buy { return p <= limit }
    return p >= limit
}

fn best_ask(g: Eng) -> int {
    while len(g.aheap) > 0 {
        let p = g.aheap[0]
        if p in g.asks { return p }
        heappop(g.aheap)
    }
    return 0
}

fn best_bid(g: Eng) -> int {
    while len(g.bheap) > 0 {
        let p = -g.bheap[0]
        if p in g.bids { return p }
        heappop(g.bheap)
    }
    return 0
}

fn best_opp(g: Eng, buy: bool) -> int {
    if buy { return best_ask(g) }
    return best_bid(g)
}

fn available(g: Eng, buy: bool, limit: int, market: bool) -> int {
    let book = if buy { g.asks } else { g.bids }
    let total = 0
    for p, q in book.items() {
        if ok_price(buy, limit, market, p) {
            for j in q {
                total += g.orders[j].qty
            }
        }
    }
    return total
}

fn rest(g: Eng, i: int) {
    let o = g.orders[i]
    o.state = "open"
    if o.peak > 0 {
        o.vis = min(o.peak, o.qty)
    } else {
        o.vis = o.qty
    }
    if o.buy {
        if o.price in g.bids {
            let q = g.bids[o.price]
            q.append(i)
        } else {
            g.bids[o.price] = [i]
            heappush(g.bheap, -o.price)
        }
    } else {
        if o.price in g.asks {
            let q = g.asks[o.price]
            q.append(i)
        } else {
            g.asks[o.price] = [i]
            heappush(g.aheap, o.price)
        }
    }
}

fn unbook(g: Eng, i: int) {
    let o = g.orders[i]
    let book = if o.buy { g.bids } else { g.asks }
    let q = book[o.price]
    q.remove(i)
    if len(q) == 0 { book.pop(o.price) }
}

fn match_in(g: Eng, i: int) {
    let o = g.orders[i]
    while o.qty > 0 {
        let p = best_opp(g, o.buy)
        if p == 0 { break }
        if not ok_price(o.buy, o.price, o.market, p) { break }
        let book = if o.buy { g.asks } else { g.bids }
        let q = book[p]
        let ri = q[0]
        let r = g.orders[ri]
        let t = min(o.qty, r.vis)
        if o.buy {
            print(f"trade {o.id} {r.id} {t} {p}")
        } else {
            print(f"trade {r.id} {o.id} {t} {p}")
        }
        o.qty -= t
        o.filled += t
        r.qty -= t
        r.vis -= t
        r.filled += t
        g.trades += 1
        g.volume += t
        g.notional += t * p
        g.last = p
        g.dirty = true
        if r.qty == 0 {
            q.pop(0)
            r.state = "filled"
            r.vis = 0
            if len(q) == 0 { book.pop(p) }
        } elif r.vis == 0 {
            q.pop(0)
            r.vis = min(r.peak, r.qty)
            q.append(ri)
        }
    }
}

fn submit(g: Eng, id: str, buy: bool, qty: int, price: int, market: bool, flag: str, peak: int) {
    if id in g.ids {
        print(f"reject {id} duplicate")
        return
    }
    if flag == "post" {
        let p = best_opp(g, buy)
        if p != 0 and ok_price(buy, price, false, p) {
            print(f"reject {id} would trade")
            return
        }
    }
    let i = len(g.orders)
    let o = Order(id, buy, qty, 0, price, market, 0, "open", peak, qty)
    g.orders.append(o)
    g.ids[id] = i
    if flag == "fok" and available(g, buy, price, market) < qty {
        print(f"killed {id}")
        o.state = "cancelled"
        o.qty = 0
        return
    }
    match_in(g, i)
    if o.qty > 0 {
        if market or flag == "ioc" {
            print(f"expired {id} {o.qty}")
            o.state = "cancelled"
            o.qty = 0
        } else {
            rest(g, i)
            print(f"open {id} {o.qty}")
        }
    } else {
        o.state = "filled"
    }
}

fn add_stop(g: Eng, id: str, buy: bool, qty: int, trigger: int) {
    if id in g.ids {
        print(f"reject {id} duplicate")
        return
    }
    let i = len(g.orders)
    g.orders.append(Order(id, buy, qty, 0, 0, false, trigger, "pending", 0, 0))
    g.ids[id] = i
    g.pending.append(i)
    g.dirty = true
    print(f"pending {id}")
}

fn cancel_order(g: Eng, id: str) {
    if id not in g.ids {
        print(f"reject {id} not active")
        return
    }
    let i = g.ids[id]
    let o = g.orders[i]
    if o.state == "open" {
        unbook(g, i)
    } elif o.state == "pending" {
        g.pending.remove(i)
    } else {
        print(f"reject {id} not active")
        return
    }
    print(f"cancelled {id} {o.qty}")
    o.state = "cancelled"
    o.qty = 0
    o.vis = 0
}

fn reduce_order(g: Eng, id: str, q: int) {
    if id not in g.ids {
        print(f"reject {id} not active")
        return
    }
    let o = g.orders[g.ids[id]]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {id} not active")
        return
    }
    if q >= o.qty {
        cancel_order(g, id)
        return
    }
    let hidden = o.qty - o.vis
    o.qty -= q
    if q > hidden {
        o.vis = o.qty
    }
    print(f"reduced {id} {o.qty}")
}

fn reprice_order(g: Eng, id: str, price: int) {
    if id not in g.ids {
        print(f"reject {id} not active")
        return
    }
    let i = g.ids[id]
    let o = g.orders[i]
    if o.state == "pending" {
        print(f"reject {id} is a stop")
        return
    }
    if o.state != "open" {
        print(f"reject {id} not active")
        return
    }
    unbook(g, i)
    o.price = price
    match_in(g, i)
    if o.qty > 0 {
        rest(g, i)
        print(f"open {id} {o.qty}")
    } else {
        o.state = "filled"
    }
}

fn show(g: Eng, id: str) {
    if id not in g.ids {
        print(f"reject {id} unknown")
        return
    }
    let o = g.orders[g.ids[id]]
    let r = 0
    if o.state == "open" or o.state == "pending" { r = o.qty }
    print(f"order {id} {o.state} filled {o.filled} remaining {r}")
}

fn show_book(g: Eng, n: int) {
    let ks = sorted(g.asks.keys())
    let m = min(n, len(ks))
    if m == 0 { print("S -") }
    for t in range(m) {
        let p = ks[m - 1 - t]
        let q = g.asks[p]
        let total = 0
        for j in q {
            total += g.orders[j].vis
        }
        let cnt = len(q)
        print(f"S {p} {total} {cnt}")
    }
    let bs = sorted(g.bids.keys(), reverse=true)
    let mb = min(n, len(bs))
    if mb == 0 { print("B -") }
    for t in range(mb) {
        let p = bs[t]
        let q = g.bids[p]
        let total = 0
        for j in q {
            total += g.orders[j].vis
        }
        let cnt = len(q)
        print(f"B {p} {total} {cnt}")
    }
}

fn stats(g: Eng) {
    if g.trades == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
    } else {
        let num = big(g.notional) * 20000 + big(g.volume)
        let den = big(g.volume) * 2
        let q = int(num // den)
        let ip = q // 10000
        let fr = q % 10000
        print(f"trades {g.trades} volume {g.volume} notional {g.notional} last {g.last} vwap {ip}.{fr:04d}")
    }
}

fn find_trig(g: Eng) -> int {
    if g.last == 0 { return -1 }
    for k in range(len(g.pending)) {
        let o = g.orders[g.pending[k]]
        if o.buy {
            if g.last >= o.trigger { return k }
        } else {
            if g.last <= o.trigger { return k }
        }
    }
    return -1
}

fn run_stops(g: Eng) {
    if not g.dirty { return }
    let k = find_trig(g)
    while k >= 0 {
        let i = g.pending[k]
        g.pending.pop(k)
        let o = g.orders[i]
        print(f"triggered {o.id}")
        o.market = true
        match_in(g, i)
        if o.qty > 0 {
            print(f"expired {o.id} {o.qty}")
            o.state = "cancelled"
            o.qty = 0
        } else {
            o.state = "filled"
        }
        k = find_trig(g)
    }
    g.dirty = false
}

fn main() {
    let g = make_eng()
    for line in read_lines() {
        let s = line.strip()
        if s == "" { continue }
        let parts = s.split(" ")
        let cmd = parts[0]
        if cmd == "buy" or cmd == "sell" {
            let buy = cmd == "buy"
            let id = parts[1]
            let qty = int(parts[2])
            if parts[3] == "market" {
                submit(g, id, buy, qty, 0, true, "", 0)
            } else {
                let price = int(parts[3])
                let flag = ""
                let peak = 0
                if len(parts) > 4 {
                    if parts[4] == "show" {
                        peak = int(parts[5])
                    } else {
                        flag = parts[4]
                    }
                }
                submit(g, id, buy, qty, price, false, flag, peak)
            }
        } elif cmd == "stopbuy" or cmd == "stopsell" {
            let sbuy = cmd == "stopbuy"
            add_stop(g, parts[1], sbuy, int(parts[2]), int(parts[3]))
        } elif cmd == "cancel" {
            cancel_order(g, parts[1])
        } elif cmd == "reduce" {
            reduce_order(g, parts[1], int(parts[2]))
        } elif cmd == "reprice" {
            reprice_order(g, parts[1], int(parts[2]))
        } elif cmd == "order" {
            show(g, parts[1])
        } elif cmd == "book" {
            show_book(g, int(parts[1]))
        } elif cmd == "stats" {
            stats(g)
        }
        run_stops(g)
    }
}
```