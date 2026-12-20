The iceberg change touches the book bookkeeping. Each order now tracks its visible quantity (`vis`) and its show size (`shows`). Each price level keeps two totals: `qty` for visible quantity, used by `book`, and a new `tot` for whole remaining quantity, used by `fok`. A resting iceberg whose visible part runs out is refilled and moved to the back of its level's queue, using the same version mechanism as re-pricing. I traced the sample by hand and it produces the expected output.

```zepto
# Order book: matching engine for one product.

struct Level { price: int, qty: int = 0, tot: int = 0, cnt: int = 0, que: [(int, int)] = [] }

let buyLv: {int: Level} = {}
let sellLv: {int: Level} = {}
let buyHeap: [int] = []
let sellHeap: [int] = []
let ids: {str: int} = {}
let oid: [str] = []
let oside: [int] = []
let oprice: [int] = []
let ostate: [int] = []
let orem: [int] = []
let ofill: [int] = []
let over: [int] = []
let shows: [int] = []
let vis: [int] = []
let pending: [int] = []
let stateNames: [str] = ["open", "pending", "filled", "cancelled"]
let ntr = 0
let vol = 0
let notional: big = big(0)
let lastPx = 0
let haveTrade = false
let dirty = false
let BIG = 1000000000000000000

fn levels(s: int) -> {int: Level} {
    if s == 0 { return buyLv }
    return sellLv
}

fn heap_of(s: int) -> [int] {
    if s == 0 { return buyHeap }
    return sellHeap
}

fn key_price(s: int, k: int) -> int {
    if s == 0 { return -k }
    return k
}

fn price_key(s: int, p: int) -> int {
    if s == 0 { return -p }
    return p
}

# resting side s, price p acceptable against limit lim
fn acc(s: int, p: int, lim: int) -> bool {
    if s == 1 { return p <= lim }
    return p >= lim
}

# best valid price on side s, or -1
fn best_price(s: int) -> int {
    let h = heap_of(s)
    let M = levels(s)
    while len(h) > 0 {
        let p = key_price(s, h[0])
        if p in M { return p }
        heappop(h)
    }
    return -1
}

# front valid order index at level p of side s, or -1
fn front(s: int, p: int) -> int {
    let M = levels(s)
    let L = M[p]
    while len(L.que) > 0 {
        let e = L.que[0]
        let i = e[0]
        if ostate[i] == 0 and over[i] == e[1] { return i }
        L.que.pop(0)
    }
    return -1
}

# distinct acceptable levels on side s, best first; returns (prices, total qty)
fn top_levels(s: int, lim: int, maxn: int, need: int) -> ([int], int) {
    let h = heap_of(s)
    let M = levels(s)
    let got: [int] = []
    let popped: [int] = []
    let total = 0
    while len(h) > 0 and len(got) < maxn and total < need {
        let k = heappop(h)
        popped.append(k)
        let p = key_price(s, k)
        if not (p in M) { continue }
        if len(got) > 0 and got[len(got) - 1] == p { continue }
        if not acc(s, p, lim) { break }
        got.append(p)
        total += M[p].tot
    }
    for k in popped {
        if (key_price(s, k) in M) { heappush(h, k) }
    }
    return (got, total)
}

fn add_to_book(idx: int) {
    let s = oside[idx]
    let p = oprice[idx]
    let M = levels(s)
    if not (p in M) {
        M[p] = Level(p)
        heappush(heap_of(s), price_key(s, p))
    }
    let L = M[p]
    let v = orem[idx]
    if shows[idx] > 0 and shows[idx] < v { v = shows[idx] }
    vis[idx] = v
    L.qty += v
    L.tot += orem[idx]
    L.cnt += 1
    over[idx] += 1
    L.que.append((idx, over[idx]))
    ostate[idx] = 0
}

fn remove_from_book(idx: int) {
    let s = oside[idx]
    let p = oprice[idx]
    let M = levels(s)
    let L = M[p]
    L.qty -= vis[idx]
    L.tot -= orem[idx]
    L.cnt -= 1
    if L.cnt == 0 { M.pop(p) }
}

fn new_order(name: str, side: int, typ: int, price: int, qty: int, show: int) -> int {
    let idx = len(oid)
    ids[name] = idx
    oid.append(name)
    oside.append(side)
    oprice.append(price)
    ostate.append(3)
    orem.append(qty)
    ofill.append(0)
    over.append(0)
    shows.append(show)
    vis.append(0)
    return idx
}

# match incoming order idx against the book with limit lim
fn exec_order(idx: int, lim: int) {
    let s = oside[idx]
    let opp = 1 - s
    while orem[idx] > 0 {
        let bp = best_price(opp)
        if bp < 0 { return }
        if not acc(opp, bp, lim) { return }
        let i = front(opp, bp)
        if i < 0 { return }
        let amt = min(orem[idx], vis[i])
        let buyid = oid[idx]
        let sellid = oid[i]
        if s == 1 {
            buyid = oid[i]
            sellid = oid[idx]
        }
        print(f"trade {buyid} {sellid} {amt} {bp}")
        orem[idx] -= amt
        ofill[idx] += amt
        orem[i] -= amt
        vis[i] -= amt
        ofill[i] += amt
        let M = levels(opp)
        let L = M[bp]
        L.qty -= amt
        L.tot -= amt
        if orem[i] == 0 {
            ostate[i] = 2
            L.cnt -= 1
        } elif vis[i] == 0 {
            # refill the visible part; the order becomes the newest in the level
            let v = min(shows[i], orem[i])
            vis[i] = v
            L.qty += v
            over[i] += 1
            L.que.append((i, over[i]))
        }
        if L.cnt == 0 { M.pop(bp) }
        ntr += 1
        vol += amt
        notional += big(amt) * bp
        lastPx = bp
        haveTrade = true
        dirty = true
    }
}

fn cancel_order(idx: int) {
    let rem = orem[idx]
    if ostate[idx] == 0 { remove_from_book(idx) }
    ostate[idx] = 3
    print(f"cancelled {oid[idx]} {rem}")
}

fn triggerable(i: int) -> bool {
    if not haveTrade { return false }
    if oside[i] == 0 { return lastPx >= oprice[i] }
    return lastPx <= oprice[i]
}

fn trigger_stop(i: int) {
    print(f"triggered {oid[i]}")
    ostate[i] = 3
    let lim = 0
    if oside[i] == 0 { lim = BIG }
    exec_order(i, lim)
    if orem[i] == 0 {
        ostate[i] = 2
    } else {
        print(f"expired {oid[i]} {orem[i]}")
    }
}

fn check_stops() {
    dirty = false
    while true {
        let keep: [int] = []
        for i in pending {
            if ostate[i] == 1 { keep.append(i) }
        }
        pending = keep
        let found = -1
        for i in pending {
            if triggerable(i) {
                found = i
                break
            }
        }
        if found < 0 {
            dirty = false
            return
        }
        trigger_stop(found)
    }
}

fn do_order(t: [str]) {
    let name = t[1]
    if name in ids {
        print(f"reject {name} duplicate")
        return
    }
    let side = 0
    if t[0] == "sell" { side = 1 }
    let qty = int(t[2])
    let typ = 0
    let lim = 0
    let flag = ""
    let show = 0
    if t[3] == "market" {
        typ = 1
        if side == 0 { lim = BIG }
    } else {
        lim = int(t[3])
        if len(t) > 4 {
            if t[4] == "show" {
                show = int(t[5])
            } else {
                flag = t[4]
            }
        }
    }
    let opp = 1 - side
    if flag == "post" {
        let bp = best_price(opp)
        if bp >= 0 and acc(opp, bp, lim) {
            print(f"reject {name} would trade")
            return
        }
    }
    let idx = new_order(name, side, typ, lim, qty, show)
    let killed = false
    if flag == "fok" {
        let r = top_levels(opp, lim, BIG, qty)
        if r[1] < qty { killed = true }
    }
    if killed {
        print(f"killed {name}")
    } else {
        exec_order(idx, lim)
        if orem[idx] == 0 {
            ostate[idx] = 2
        } elif typ == 0 and (flag == "" or flag == "post") {
            add_to_book(idx)
            print(f"open {name} {orem[idx]}")
        } else {
            print(f"expired {name} {orem[idx]}")
        }
    }
}

fn do_stop(t: [str]) {
    let name = t[1]
    if name in ids {
        print(f"reject {name} duplicate")
        return
    }
    let side = 0
    if t[0] == "stopsell" { side = 1 }
    let idx = new_order(name, side, 2, int(t[3]), int(t[2]), 0)
    ostate[idx] = 1
    pending.append(idx)
    print(f"pending {name}")
    dirty = true
}

fn do_cancel(t: [str]) {
    let name = t[1]
    if not (name in ids) {
        print(f"reject {name} not active")
        return
    }
    let idx = ids[name]
    let st = ostate[idx]
    if st == 0 or st == 1 {
        cancel_order(idx)
    } else {
        print(f"reject {name} not active")
    }
}

fn do_reduce(t: [str]) {
    let name = t[1]
    if not (name in ids) {
        print(f"reject {name} not active")
        return
    }
    let idx = ids[name]
    let st = ostate[idx]
    if not (st == 0 or st == 1) {
        print(f"reject {name} not active")
        return
    }
    let q = int(t[2])
    if q >= orem[idx] {
        cancel_order(idx)
        return
    }
    let newrem = orem[idx] - q
    if st == 0 {
        # the hidden part goes first; the visible part shrinks only after it
        let M = levels(oside[idx])
        let L = M[oprice[idx]]
        let oldv = vis[idx]
        let nv = min(oldv, newrem)
        L.qty -= oldv - nv
        L.tot -= q
        vis[idx] = nv
    }
    orem[idx] = newrem
    print(f"reduced {name} {orem[idx]}")
}

fn do_reprice(t: [str]) {
    let name = t[1]
    if not (name in ids) {
        print(f"reject {name} not active")
        return
    }
    let idx = ids[name]
    let st = ostate[idx]
    if st == 1 {
        print(f"reject {name} is a stop")
        return
    }
    if st != 0 {
        print(f"reject {name} not active")
        return
    }
    let np = int(t[2])
    remove_from_book(idx)
    ostate[idx] = 3
    oprice[idx] = np
    exec_order(idx, np)
    if orem[idx] == 0 {
        ostate[idx] = 2
    } else {
        add_to_book(idx)
        print(f"open {name} {orem[idx]}")
    }
}

fn do_query(t: [str]) {
    let name = t[1]
    if not (name in ids) {
        print(f"reject {name} unknown")
        return
    }
    let idx = ids[name]
    let st = ostate[idx]
    let rem = 0
    if st == 0 or st == 1 { rem = orem[idx] }
    print(f"order {name} {stateNames[st]} filled {ofill[idx]} remaining {rem}")
}

fn do_book(t: [str]) {
    let n = int(t[1])
    let rs = top_levels(1, BIG, n, BIG)
    let sl = rs[0]
    let rb = top_levels(0, 0, n, BIG)
    let bl = rb[0]
    let SM = levels(1)
    let BM = levels(0)
    if len(sl) == 0 { print("S -") }
    let j = len(sl) - 1
    while j >= 0 {
        let p = sl[j]
        let L = SM[p]
        print(f"S {p} {L.qty} {L.cnt}")
        j -= 1
    }
    if len(bl) == 0 { print("B -") }
    for p in bl {
        let L = BM[p]
        print(f"B {p} {L.qty} {L.cnt}")
    }
}

fn do_stats() {
    if ntr == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let bv = big(vol)
    let q = (notional * 20000 + bv) // (bv * 2)
    let ip = int(q // 10000)
    let fr = int(q % 10000)
    print(f"trades {ntr} volume {vol} notional {notional} last {lastPx} vwap {ip}.{fr:04d}")
}

fn main() {
    for line in read_lines() {
        let t = line.strip().split(" ")
        let cmd = t[0]
        if cmd == "buy" or cmd == "sell" {
            do_order(t)
        } elif cmd == "stopbuy" or cmd == "stopsell" {
            do_stop(t)
        } elif cmd == "cancel" {
            do_cancel(t)
        } elif cmd == "reduce" {
            do_reduce(t)
        } elif cmd == "reprice" {
            do_reprice(t)
        } elif cmd == "order" {
            do_query(t)
        } elif cmd == "book" {
            do_book(t)
        } elif cmd == "stats" {
            do_stats()
        }
        if dirty { check_stops() }
    }
}
```