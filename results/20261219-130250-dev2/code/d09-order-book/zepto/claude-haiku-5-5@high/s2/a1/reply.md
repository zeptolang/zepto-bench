```zepto
struct Order { id: str, side: str, price: int, rem: int, filled: int, state: str }

struct Lvl { price: int, qty: int, cnt: int }

struct Eng { od: {str: Order}, sells: [Order], buys: [Order], pend: [Order], ntr: int, vol: int, notional: int, traded: bool, lastp: int }

fn own_list(e: Eng, side: str) -> [Order] {
    if side == "B" {
        return e.buys
    }
    return e.sells
}

fn opp_list(e: Eng, side: str) -> [Order] {
    if side == "B" {
        return e.sells
    }
    return e.buys
}

fn crosses(side: str, lim: int, p: int) -> bool {
    if side == "B" {
        return p <= lim
    }
    return p >= lim
}

fn avail(e: Eng, side: str, lim: int) -> int {
    let tot = 0
    for o in opp_list(e, side) {
        if crosses(side, lim, o.price) {
            tot = tot + o.rem
        } else {
            break
        }
    }
    return tot
}

fn remove_id(lst: [Order], id: str) {
    let i = 0
    let n = len(lst)
    while i < n {
        if lst[i].id == id {
            lst.pop(i)
            return
        }
        i = i + 1
    }
}

fn book_add(e: Eng, o: Order) {
    let lst = own_list(e, o.side)
    let i = 0
    let n = len(lst)
    while i < n {
        let q = lst[i].price
        if o.side == "S" {
            if q > o.price {
                break
            }
        } else {
            if q < o.price {
                break
            }
        }
        i = i + 1
    }
    lst.insert(i, o)
}

fn execute(e: Eng, inc: Order, lim: int) {
    let opp = opp_list(e, inc.side)
    while inc.rem > 0 and len(opp) > 0 {
        let b = opp[0]
        if not crosses(inc.side, lim, b.price) {
            break
        }
        let q = min(inc.rem, b.rem)
        let bp = b.price
        let bid = b.id
        let sid = inc.id
        if inc.side == "B" {
            bid = inc.id
            sid = b.id
        }
        print(f"trade {bid} {sid} {q} {bp}")
        inc.rem = inc.rem - q
        inc.filled = inc.filled + q
        b.rem = b.rem - q
        b.filled = b.filled + q
        e.ntr = e.ntr + 1
        e.vol = e.vol + q
        e.notional = e.notional + q * bp
        e.lastp = bp
        e.traded = true
        if b.rem == 0 {
            b.state = "filled"
            opp.pop(0)
        }
    }
}

fn trig_index(e: Eng) -> int {
    let i = 0
    let n = len(e.pend)
    while i < n {
        let o = e.pend[i]
        if e.traded {
            if o.side == "B" and e.lastp >= o.price {
                return i
            }
            if o.side == "S" and e.lastp <= o.price {
                return i
            }
        }
        i = i + 1
    }
    return -1
}

fn run_stops(e: Eng) {
    let k = trig_index(e)
    while k >= 0 {
        let o = e.pend[k]
        e.pend.pop(k)
        let oid = o.id
        print(f"triggered {oid}")
        let lim = 0
        if o.side == "B" {
            lim = 1000000000000000
        }
        execute(e, o, lim)
        if o.rem == 0 {
            o.state = "filled"
        } else {
            o.state = "cancelled"
            let r = o.rem
            print(f"expired {oid} {r}")
        }
        k = trig_index(e)
    }
}

fn new_order(e: Eng, side: str, t: [str]) {
    let id = t[1]
    let qty = int(t[2])
    let market = t[3] == "market"
    if id in e.od {
        print(f"reject {id} duplicate")
        return
    }
    let lim = 0
    let flag = ""
    if market {
        if side == "B" {
            lim = 1000000000000000
        }
    } else {
        lim = int(t[3])
        if len(t) > 4 {
            flag = t[4]
        }
    }
    if flag == "post" {
        let opp = opp_list(e, side)
        if len(opp) > 0 {
            if crosses(side, lim, opp[0].price) {
                print(f"reject {id} would trade")
                return
            }
        }
    }
    let o = Order(id=id, side=side, price=lim, rem=qty, filled=0, state="open")
    e.od[id] = o
    if flag == "fok" and avail(e, side, lim) < qty {
        o.state = "cancelled"
        print(f"killed {id}")
        return
    }
    execute(e, o, lim)
    if o.rem == 0 {
        o.state = "filled"
    } elif market or flag == "ioc" {
        o.state = "cancelled"
        let r = o.rem
        print(f"expired {id} {r}")
    } else {
        o.state = "open"
        book_add(e, o)
        let r2 = o.rem
        print(f"open {id} {r2}")
    }
}

fn new_stop(e: Eng, side: str, t: [str]) {
    let id = t[1]
    let qty = int(t[2])
    let trig = int(t[3])
    if id in e.od {
        print(f"reject {id} duplicate")
        return
    }
    let o = Order(id=id, side=side, price=trig, rem=qty, filled=0, state="pending")
    e.od[id] = o
    e.pend.append(o)
    print(f"pending {id}")
}

fn cancel_cmd(e: Eng, id: str) {
    if id not in e.od {
        print(f"reject {id} not active")
        return
    }
    let o = e.od[id]
    if o.state == "open" {
        remove_id(own_list(e, o.side), id)
    } elif o.state == "pending" {
        remove_id(e.pend, id)
    } else {
        print(f"reject {id} not active")
        return
    }
    o.state = "cancelled"
    let r = o.rem
    print(f"cancelled {id} {r}")
}

fn reduce_cmd(e: Eng, id: str, q: int) {
    if id not in e.od {
        print(f"reject {id} not active")
        return
    }
    let o = e.od[id]
    if o.state != "open" and o.state != "pending" {
        print(f"reject {id} not active")
        return
    }
    if q >= o.rem {
        cancel_cmd(e, id)
        return
    }
    o.rem = o.rem - q
    let r = o.rem
    print(f"reduced {id} {r}")
}

fn reprice_cmd(e: Eng, id: str, np: int) {
    if id not in e.od {
        print(f"reject {id} not active")
        return
    }
    let o = e.od[id]
    if o.state == "pending" {
        print(f"reject {id} is a stop")
        return
    }
    if o.state != "open" {
        print(f"reject {id} not active")
        return
    }
    remove_id(own_list(e, o.side), id)
    o.price = np
    execute(e, o, np)
    if o.rem == 0 {
        o.state = "filled"
    } else {
        o.state = "open"
        book_add(e, o)
        let r = o.rem
        print(f"open {id} {r}")
    }
}

fn order_cmd(e: Eng, id: str) {
    if id not in e.od {
        print(f"reject {id} unknown")
        return
    }
    let o = e.od[id]
    let r = 0
    if o.state == "open" or o.state == "pending" {
        r = o.rem
    }
    print(f"order {id} {o.state} filled {o.filled} remaining {r}")
}

fn levels(lst: [Order]) -> [Lvl] {
    let res: [Lvl] = []
    let n = len(lst)
    let i = 0
    while i < n {
        let p = lst[i].price
        let q = 0
        let c = 0
        while i < n and lst[i].price == p {
            q = q + lst[i].rem
            c = c + 1
            i = i + 1
        }
        res.append(Lvl(price=p, qty=q, cnt=c))
    }
    return res
}

fn book_cmd(e: Eng, n: int) {
    let ls = levels(e.sells)
    let na = len(ls)
    if na == 0 {
        print("S -")
    }
    let i = min(n, na) - 1
    while i >= 0 {
        let lv = ls[i]
        print(f"S {lv.price} {lv.qty} {lv.cnt}")
        i = i - 1
    }
    let lb = levels(e.buys)
    let nb = len(lb)
    if nb == 0 {
        print("B -")
    }
    let j = 0
    let kb = min(n, nb)
    while j < kb {
        let lv2 = lb[j]
        print(f"B {lv2.price} {lv2.qty} {lv2.cnt}")
        j = j + 1
    }
}

fn stats_cmd(e: Eng) {
    if e.ntr == 0 {
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    }
    let num = big(e.notional) * 20000 + big(e.vol)
    let den = big(e.vol) * 2
    let qv = num // den
    let ip = qv // 10000
    let ips = str(ip)
    let fp = int(qv % 10000)
    print(f"trades {e.ntr} volume {e.vol} notional {e.notional} last {e.lastp} vwap {ips}.{fp:04d}")
}

fn run_cmd(e: Eng, t: [str]) {
    let c = t[0]
    if c == "buy" or c == "sell" {
        let side = "S"
        if c == "buy" {
            side = "B"
        }
        new_order(e, side, t)
    } elif c == "stopbuy" or c == "stopsell" {
        let side2 = "S"
        if c == "stopbuy" {
            side2 = "B"
        }
        new_stop(e, side2, t)
    } elif c == "cancel" {
        cancel_cmd(e, t[1])
    } elif c == "reduce" {
        reduce_cmd(e, t[1], int(t[2]))
    } elif c == "reprice" {
        reprice_cmd(e, t[1], int(t[2]))
    } elif c == "order" {
        order_cmd(e, t[1])
    } elif c == "book" {
        book_cmd(e, int(t[1]))
    } elif c == "stats" {
        stats_cmd(e)
    }
}

fn main() {
    let od: {str: Order} = {}
    let s1: [Order] = []
    let b1: [Order] = []
    let p1: [Order] = []
    let e = Eng(od=od, sells=s1, buys=b1, pend=p1, ntr=0, vol=0, notional=0, traded=false, lastp=0)
    for line in read_lines() {
        let t = line.split()
        if len(t) > 0 {
            run_cmd(e, t)
            run_stops(e)
        }
    }
}
```