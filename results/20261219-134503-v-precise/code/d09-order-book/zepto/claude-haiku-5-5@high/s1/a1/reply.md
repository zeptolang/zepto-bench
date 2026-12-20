```zepto
struct Order {
    id: str
    buy: bool
    market: bool = false
    isstop: bool = false
    price: int = 0
    left: int = 0
    filled: int = 0
    state: int = 0
    trigger: int = 0
    seq: int = 0
}

struct Level {
    qty: int = 0
    cnt: int = 0
}

let orders: [Order] = []
let idx: {str: int} = {}
let pend: [int] = []
let sheap: [(int, int, int)] = []
let bheap: [(int, int, int)] = []
let slev: {int: Level} = {}
let blev: {int: Level} = {}
let seqCounter = 0
let tradeCount = 0
let volume = 0
let notional: big = big(0)
let last = 0
let dirty = false

fn heapOf(buy: bool) -> [(int, int, int)] {
    if buy { return bheap }
    return sheap
}

fn levelMapOf(buy: bool) -> {int: Level} {
    if buy { return blev }
    return slev
}

fn acceptable(buy: bool, limit: int, price: int) -> bool {
    if buy { return price <= limit }
    return price >= limit
}

fn bestValid(buy: bool) -> int {
    let h = heapOf(buy)
    while len(h) > 0 {
        let k, sq, ix = h[0]
        let o = orders[ix]
        if o.state == 0 and o.seq == sq { return ix }
        heappop(h)
    }
    return -1
}

fn canMatch(buy: bool, price: int) -> bool {
    let r = bestValid(not buy)
    if r < 0 { return false }
    return acceptable(buy, price, orders[r].price)
}

fn available(buy: bool, limit: int, market: bool) -> int {
    let m = levelMapOf(not buy)
    let total = 0
    for p in m.keys() {
        if market or acceptable(buy, limit, p) {
            total += m[p].qty
        }
    }
    return total
}

fn levelChange(buy: bool, price: int, dq: int, dc: int) {
    let m = levelMapOf(buy)
    let lv = m[price]
    lv.qty += dq
    lv.cnt += dc
    if lv.cnt == 0 {
        m.pop(price)
    }
}

fn addLevel(buy: bool, price: int, qty: int) {
    let m = levelMapOf(buy)
    if price not in m {
        m[price] = Level()
    }
    levelChange(buy, price, qty, 1)
}

fn rest(ix: int) {
    let o = orders[ix]
    seqCounter += 1
    o.seq = seqCounter
    o.state = 0
    let key = o.price
    if o.buy { key = -o.price }
    heappush(heapOf(o.buy), (key, o.seq, ix))
    addLevel(o.buy, o.price, o.left)
}

fn sweep(ix: int) {
    let o = orders[ix]
    while o.left > 0 {
        let r = bestValid(not o.buy)
        if r < 0 { break }
        let res = orders[r]
        if not o.market and not acceptable(o.buy, o.price, res.price) { break }
        let t = min(o.left, res.left)
        let bid = o.id
        let sid = res.id
        if not o.buy {
            bid = res.id
            sid = o.id
        }
        print(f"trade {bid} {sid} {t} {res.price}")
        o.left -= t
        o.filled += t
        res.left -= t
        res.filled += t
        last = res.price
        tradeCount += 1
        volume += t
        notional += big(t) * res.price
        if res.left == 0 {
            res.state = 2
            levelChange(res.buy, res.price, -t, -1)
        } else {
            levelChange(res.buy, res.price, -t, 0)
        }
        dirty = true
    }
}

fn submit(buy: bool, id: str, qty: int, ptok: str, flag: str) {
    if id in idx {
        print(f"reject {id} duplicate")
        return
    }
    let market = ptok == "market"
    let price = 0
    if not market { price = int(ptok) }
    if flag == "post" and canMatch(buy, price) {
        print(f"reject {id} would trade")
        return
    }
    let o = Order(id=id, buy=buy, market=market, price=price, left=qty)
    orders.append(o)
    let ix = len(orders) - 1
    idx[id] = ix
    if flag == "fok" and available(buy, price, market) < qty {
        o.state = 3
        print(f"killed {id}")
        return
    }
    sweep(ix)
    if o.left == 0 {
        o.state = 2
        return
    }
    if market or flag == "ioc" {
        o.state = 3
        print(f"expired {id} {o.left}")
        return
    }
    rest(ix)
    print(f"open {id} {o.left}")
}

fn submitStop(buy: bool, id: str, qty: int, trig: int) {
    if id in idx {
        print(f"reject {id} duplicate")
        return
    }
    let o = Order(id=id, buy=buy, market=true, isstop=true, left=qty, trigger=trig, state=1)
    orders.append(o)
    let ix = len(orders) - 1
    idx[id] = ix
    pend.append(ix)
    dirty = true
    print(f"pending {id}")
}

fn isActive(id: str) -> bool {
    if id not in idx { return false }
    let s = orders[idx[id]].state
    return s == 0 or s == 1
}

fn cancelOrder(id: str) {
    if not isActive(id) {
        print(f"reject {id} not active")
        return
    }
    let o = orders[idx[id]]
    if o.state == 0 {
        levelChange(o.buy, o.price, -o.left, -1)
    }
    o.state = 3
    print(f"cancelled {id} {o.left}")
}

fn reduceOrder(id: str, q: int) {
    if not isActive(id) {
        print(f"reject {id} not active")
        return
    }
    let o = orders[idx[id]]
    if q >= o.left {
        cancelOrder(id)
        return
    }
    if o.state == 0 {
        levelChange(o.buy, o.price, -q, 0)
    }
    o.left -= q
    print(f"reduced {id} {o.left}")
}

fn repriceOrder(id: str, newp: int) {
    if not isActive(id) {
        print(f"reject {id} not active")
        return
    }
    let ix = idx[id]
    let o = orders[ix]
    if o.state == 1 {
        print(f"reject {id} is a stop")
        return
    }
    levelChange(o.buy, o.price, -o.left, -1)
    o.price = newp
    o.state = 4
    sweep(ix)
    if o.left == 0 {
        o.state = 2
        return
    }
    rest(ix)
    print(f"open {id} {o.left}")
}

fn orderInfo(id: str) {
    if id not in idx {
        print(f"reject {id} unknown")
        return
    }
    let o = orders[idx[id]]
    let name = "cancelled"
    let r = 0
    if o.state == 0 {
        name = "open"
        r = o.left
    } else if o.state == 1 {
        name = "pending"
        r = o.left
    } else if o.state == 2 {
        name = "filled"
    }
    print(f"order {id} {name} filled {o.filled} remaining {r}")
}

fn bookCmd(n: int) {
    let sp = sorted(slev.keys())
    if len(sp) == 0 {
        print("S -")
    } else {
        let k = min(n, len(sp))
        for p in reversed(sp[0:k]) {
            let lv = slev[p]
            print(f"S {p} {lv.qty} {lv.cnt}")
        }
    }
    let bp = sorted(blev.keys(), reverse=true)
    if len(bp) == 0 {
        print("B -")
    } else {
        let k = min(n, len(bp))
        for p in bp[0:k] {
            let lv = blev[p]
            print(f"B {p} {lv.qty} {lv.cnt}")
        }
    }
}

fn statsCmd() {
    if tradeCount == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let x = int(notional)
    let num = big(x) * 20000 + volume
    let q = num // (2 * volume)
    let ip = int(q // 10000)
    let fp = int(q % 10000)
    print(f"trades {tradeCount} volume {volume} notional {x} last {last} vwap {ip}.{fp:04d}")
}

fn runStops() {
    while dirty {
        let found = -1
        let i = 0
        while i < len(pend) and found < 0 {
            let o = orders[pend[i]]
            if o.state == 1 and tradeCount > 0 {
                if o.buy and last >= o.trigger { found = i }
                if not o.buy and last <= o.trigger { found = i }
            }
            i += 1
        }
        if found < 0 {
            dirty = false
            return
        }
        let ix = pend.pop(found)
        let o = orders[ix]
        print(f"triggered {o.id}")
        sweep(ix)
        if o.left == 0 {
            o.state = 2
        } else {
            print(f"expired {o.id} {o.left}")
            o.state = 3
        }
    }
}

fn main() {
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        let cmd = t[0]
        if cmd == "buy" or cmd == "sell" {
            let flag = ""
            if len(t) > 4 { flag = t[4] }
            submit(cmd == "buy", t[1], int(t[2]), t[3], flag)
        } else if cmd == "stopbuy" or cmd == "stopsell" {
            submitStop(cmd == "stopbuy", t[1], int(t[2]), int(t[3]))
        } else if cmd == "cancel" {
            cancelOrder(t[1])
        } else if cmd == "reduce" {
            reduceOrder(t[1], int(t[2]))
        } else if cmd == "reprice" {
            repriceOrder(t[1], int(t[2]))
        } else if cmd == "order" {
            orderInfo(t[1])
        } else if cmd == "book" {
            bookCmd(int(t[1]))
        } else if cmd == "stats" {
            statsCmd()
        }
        runStops()
    }
}
```