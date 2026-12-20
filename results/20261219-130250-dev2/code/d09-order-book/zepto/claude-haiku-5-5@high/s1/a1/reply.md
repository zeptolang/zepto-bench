```zepto
struct Order {
    id: str
    buy: bool
    market: bool
    price: int
    rem: int
    filled: int
    state: str
    trigger: int
}

let orders: {str: Order} = {}
let bids: {int: [str]} = {}
let asks: {int: [str]} = {}
let stops: [str] = []
let trade_count = 0
let volume = 0
let notional = big(0)
let last_price = 0

fn side_book(buy: bool) -> {int: [str]} {
    if buy {
        return bids
    }
    return asks
}

# best price on the book opposite to an incoming order of side buy; 0 if none
fn best_opp(buy: bool) -> int {
    let best = 0
    if buy {
        for p in asks.keys() {
            if best == 0 or p < best {
                best = p
            }
        }
    } else {
        for p in bids.keys() {
            if best == 0 or p > best {
                best = p
            }
        }
    }
    return best
}

fn accepts(o: Order, p: int) -> bool {
    if o.market {
        return true
    }
    if o.buy {
        return p <= o.price
    }
    return p >= o.price
}

fn available(o: Order) -> int {
    let total = 0
    let book = side_book(not o.buy)
    for p in book.keys() {
        if accepts(o, p) {
            for mid in book[p] {
                total += orders[mid].rem
            }
        }
    }
    return total
}

fn rest(o: Order) {
    let book = side_book(o.buy)
    if o.price in book {
        book[o.price].append(o.id)
    } else {
        book[o.price] = [o.id]
    }
}

fn unrest(o: Order) {
    let book = side_book(o.buy)
    let lvl = book[o.price]
    lvl.remove(o.id)
    if len(lvl) == 0 {
        book.pop(o.price)
    }
}

fn execute(o: Order) {
    while o.rem > 0 {
        let p = best_opp(o.buy)
        if p == 0 or not accepts(o, p) {
            return
        }
        let book = side_book(not o.buy)
        let lvl = book[p]
        let m = orders[lvl[0]]
        let q = o.rem
        if m.rem < q {
            q = m.rem
        }
        let bid_id = o.id
        let ask_id = m.id
        if not o.buy {
            bid_id = m.id
            ask_id = o.id
        }
        print(f"trade {bid_id} {ask_id} {q} {p}")
        trade_count += 1
        volume += q
        notional += big(q) * big(p)
        last_price = p
        o.rem -= q
        o.filled += q
        m.rem -= q
        m.filled += q
        if m.rem == 0 {
            m.state = "filled"
            lvl.pop(0)
            if len(lvl) == 0 {
                book.pop(p)
            }
        }
    }
}

fn submit(o: Order, flag: str) {
    if flag == "post" {
        let bp = best_opp(o.buy)
        if bp != 0 and accepts(o, bp) {
            print(f"reject {o.id} would trade")
            return
        }
    }
    if flag == "fok" and available(o) < o.rem {
        o.state = "cancelled"
        orders[o.id] = o
        print(f"killed {o.id}")
        return
    }
    orders[o.id] = o
    execute(o)
    if o.rem == 0 {
        o.state = "filled"
    } elif o.market or flag == "ioc" {
        o.state = "cancelled"
        print(f"expired {o.id} {o.rem}")
    } else {
        o.state = "open"
        rest(o)
        print(f"open {o.id} {o.rem}")
    }
}

fn find_trigger() -> int {
    if trade_count == 0 {
        return -1
    }
    let i = 0
    while i < len(stops) {
        let o = orders[stops[i]]
        if o.buy {
            if o.trigger <= last_price {
                return i
            }
        } else {
            if o.trigger >= last_price {
                return i
            }
        }
        i += 1
    }
    return -1
}

fn run_stops() {
    while true {
        let i = find_trigger()
        if i < 0 {
            return
        }
        let sid = stops.pop(i)
        let o = orders[sid]
        o.market = true
        print(f"triggered {sid}")
        execute(o)
        if o.rem == 0 {
            o.state = "filled"
        } else {
            o.state = "cancelled"
            print(f"expired {sid} {o.rem}")
        }
    }
}

fn cmd_cancel(id: str) {
    if id not in orders {
        print(f"reject {id} not active")
        return
    }
    let o = orders[id]
    if o.state == "open" {
        unrest(o)
    } elif o.state == "pending" {
        stops.remove(id)
    } else {
        print(f"reject {id} not active")
        return
    }
    print(f"cancelled {id} {o.rem}")
    o.state = "cancelled"
}

fn cmd_reduce(id: str, q: int) {
    if id not in orders {
        print(f"reject {id} not active")
        return
    }
    let o = orders[id]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {id} not active")
        return
    }
    if q >= o.rem {
        cmd_cancel(id)
    } else {
        o.rem -= q
        print(f"reduced {id} {o.rem}")
    }
}

fn cmd_reprice(id: str, price: int) {
    if id not in orders {
        print(f"reject {id} not active")
        return
    }
    let o = orders[id]
    if o.state == "pending" {
        print(f"reject {id} is a stop")
        return
    }
    if o.state != "open" {
        print(f"reject {id} not active")
        return
    }
    unrest(o)
    o.price = price
    o.state = "open"
    execute(o)
    if o.rem == 0 {
        o.state = "filled"
    } else {
        o.state = "open"
        rest(o)
        print(f"open {id} {o.rem}")
    }
}

fn cmd_order(id: str) {
    if id not in orders {
        print(f"reject {id} unknown")
        return
    }
    let o = orders[id]
    let r = 0
    if o.state == "open" or o.state == "pending" {
        r = o.rem
    }
    print(f"order {id} {o.state} filled {o.filled} remaining {r}")
}

fn print_level(side: str, p: int, lvl: [str]) {
    let q = 0
    for id in lvl {
        q += orders[id].rem
    }
    let c = len(lvl)
    print(f"{side} {p} {q} {c}")
}

fn cmd_book(n: int) {
    let ks = sorted(asks.keys())
    let cnt = len(ks)
    if cnt > n {
        cnt = n
    }
    if cnt == 0 {
        print("S -")
    }
    let i = cnt - 1
    while i >= 0 {
        let p = ks[i]
        print_level("S", p, asks[p])
        i -= 1
    }
    let bs = sorted(bids.keys(), reverse=true)
    cnt = len(bs)
    if cnt > n {
        cnt = n
    }
    if cnt == 0 {
        print("B -")
    }
    for j in range(cnt) {
        let p = bs[j]
        print_level("B", p, bids[p])
    }
}

fn cmd_stats() {
    if trade_count == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = notional * 20000 + big(volume)
    let qv = num // (big(volume) * 2)
    let ipn = int(qv // 10000)
    let fpn = int(qv % 10000)
    print(f"trades {trade_count} volume {volume} notional {notional} last {last_price} vwap {ipn}.{fpn:04d}")
}

fn main() {
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 {
            continue
        }
        let cmd = t[0]
        if cmd == "buy" or cmd == "sell" {
            let id = t[1]
            let buy = (cmd == "buy")
            if id in orders {
                print(f"reject {id} duplicate")
            } else {
                if t[3] == "market" {
                    let o = Order(id, buy, true, 0, int(t[2]), 0, "open", 0)
                    submit(o, "")
                } else {
                    let flag = ""
                    if len(t) > 4 {
                        flag = t[4]
                    }
                    let o = Order(id, buy, false, int(t[3]), int(t[2]), 0, "open", 0)
                    submit(o, flag)
                }
            }
        } elif cmd == "stopbuy" or cmd == "stopsell" {
            let id = t[1]
            if id in orders {
                print(f"reject {id} duplicate")
            } else {
                let o = Order(id, (cmd == "stopbuy"), false, 0, int(t[2]), 0, "pending", int(t[3]))
                orders[id] = o
                stops.append(id)
                print(f"pending {id}")
            }
        } elif cmd == "cancel" {
            cmd_cancel(t[1])
        } elif cmd == "reduce" {
            cmd_reduce(t[1], int(t[2]))
        } elif cmd == "reprice" {
            cmd_reprice(t[1], int(t[2]))
        } elif cmd == "order" {
            cmd_order(t[1])
        } elif cmd == "book" {
            cmd_book(int(t[1]))
        } elif cmd == "stats" {
            cmd_stats()
        }
        run_stops()
    }
}
```