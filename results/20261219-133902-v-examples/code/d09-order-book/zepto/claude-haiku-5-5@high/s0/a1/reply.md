```zepto
# Order book: matching engine for one product.

let BUY = 0
let SELL = 1
let LIMIT = 0
let MARKET = 1
let STOP = 2
let OPEN = 0
let PENDING = 1
let FILLED = 2
let CANCELLED = 3

struct Order {
    oid: str
    side: int
    kind: int
    price: int
    qty: int
    filled: int
    state: int
    bookseq: int
}

struct Level {
    price: int
    qty: int = 0
    cnt: int = 0
    q: [int] = []
    in_heap: bool = false
}

struct Engine {
    orders: [Order] = []
    idx: {str: int} = {}
    asks: {int: Level} = {}
    bids: {int: Level} = {}
    ask_heap: [int] = []
    bid_heap: [int] = []
    seqs: [int] = []
    pending: [int] = []
    trades: int = 0
    volume: int = 0
    notional: int = 0
    last_px: int = 0
    dirty: bool = false

    fn level(self, side: int, price: int) -> Level {
        if side == SELL {
            if price not in self.asks {
                self.asks[price] = Level(price)
            }
            return self.asks[price]
        }
        if price not in self.bids {
            self.bids[price] = Level(price)
        }
        return self.bids[price]
    }

    # best price on a side: lowest ask (SELL) or highest bid (BUY); -1 if none
    fn best(self, side: int) -> int {
        if side == SELL {
            while len(self.ask_heap) > 0 {
                let p = self.ask_heap[0]
                let lv = self.asks[p]
                if lv.cnt > 0 { return p }
                heappop(self.ask_heap)
                lv.in_heap = false
            }
            return -1
        }
        while len(self.bid_heap) > 0 {
            let p = -self.bid_heap[0]
            let lv = self.bids[p]
            if lv.cnt > 0 { return p }
            heappop(self.bid_heap)
            lv.in_heap = false
        }
        return -1
    }

    # first live order of a level (time priority); -1 if none
    fn front(self, lv: Level) -> int {
        while len(lv.q) > 0 {
            let s = lv.q[0]
            let o = self.seqs[s]
            if self.orders[o].bookseq == s { return o }
            lv.q.pop(0)
        }
        return -1
    }

    fn add_book(self, o: int) {
        let od = self.orders[o]
        let lv = self.level(od.side, od.price)
        let s = len(self.seqs)
        self.seqs.append(o)
        od.bookseq = s
        od.state = OPEN
        lv.q.append(s)
        lv.qty += od.qty
        lv.cnt += 1
        if not lv.in_heap {
            lv.in_heap = true
            if od.side == SELL {
                heappush(self.ask_heap, od.price)
            } else {
                heappush(self.bid_heap, -od.price)
            }
        }
    }

    fn unbook(self, o: int) {
        let od = self.orders[o]
        let lv = self.level(od.side, od.price)
        lv.qty -= od.qty
        lv.cnt -= 1
        od.bookseq = -1
    }

    # match an incoming order against the opposite side; leftover is not booked here
    fn execute(self, o: int) {
        let od = self.orders[o]
        let opp = 1 - od.side
        while od.qty > 0 {
            let p = self.best(opp)
            if p < 0 { return }
            if od.kind == LIMIT {
                if od.side == BUY and p > od.price { return }
                if od.side == SELL and p < od.price { return }
            }
            let lv = self.level(opp, p)
            let r = self.front(lv)
            let rest = self.orders[r]
            let q = od.qty
            if rest.qty < q { q = rest.qty }
            od.qty -= q
            od.filled += q
            rest.qty -= q
            rest.filled += q
            lv.qty -= q
            if od.side == BUY {
                print(f"trade {od.oid} {rest.oid} {q} {p}")
            } else {
                print(f"trade {rest.oid} {od.oid} {q} {p}")
            }
            self.trades += 1
            self.volume += q
            self.notional += q * p
            self.last_px = p
            self.dirty = true
            if rest.qty == 0 {
                rest.state = FILLED
                rest.bookseq = -1
                lv.cnt -= 1
                lv.q.pop(0)
            }
        }
    }

    fn new_order(self, oid: str, side: int, kind: int, price: int, qty: int) -> int {
        let o = len(self.orders)
        self.orders.append(Order(oid, side, kind, price, qty, 0, OPEN, -1))
        self.idx[oid] = o
        return o
    }

    fn find(self, oid: str) -> int {
        if oid in self.idx { return self.idx[oid] }
        return -1
    }

    # total quantity available to an incoming order of `side` with limit `price`
    fn available(self, side: int, price: int) -> int {
        let total = 0
        if side == BUY {
            for pr, lv in self.asks.items() {
                if pr <= price and lv.cnt > 0 { total += lv.qty }
            }
        } else {
            for pr, lv in self.bids.items() {
                if pr >= price and lv.cnt > 0 { total += lv.qty }
            }
        }
        return total
    }

    fn finish_market(self, o: int) {
        let od = self.orders[o]
        if od.qty == 0 {
            od.state = FILLED
        } else {
            od.state = CANCELLED
            print(f"expired {od.oid} {od.qty}")
        }
    }

    fn limit_order(self, oid: str, side: int, qty: int, price: int, flag: str) {
        if self.find(oid) >= 0 {
            print(f"reject {oid} duplicate")
            return
        }
        if flag == "post" {
            let p = self.best(1 - side)
            let would = false
            if p >= 0 {
                if side == BUY and p <= price { would = true }
                if side == SELL and p >= price { would = true }
            }
            if would {
                print(f"reject {oid} would trade")
                return
            }
        }
        if flag == "fok" {
            if self.available(side, price) < qty {
                let k = self.new_order(oid, side, LIMIT, price, qty)
                let kd = self.orders[k]
                kd.state = CANCELLED
                print(f"killed {oid}")
                return
            }
        }
        let o = self.new_order(oid, side, LIMIT, price, qty)
        self.execute(o)
        let od = self.orders[o]
        if od.qty == 0 {
            od.state = FILLED
            return
        }
        if flag == "ioc" {
            od.state = CANCELLED
            print(f"expired {oid} {od.qty}")
            return
        }
        self.add_book(o)
        print(f"open {oid} {od.qty}")
    }

    fn market_order(self, oid: str, side: int, qty: int) {
        if self.find(oid) >= 0 {
            print(f"reject {oid} duplicate")
            return
        }
        let o = self.new_order(oid, side, MARKET, 0, qty)
        self.execute(o)
        self.finish_market(o)
    }

    fn stop_order(self, oid: str, side: int, qty: int, trig: int) {
        if self.find(oid) >= 0 {
            print(f"reject {oid} duplicate")
            return
        }
        let o = self.new_order(oid, side, STOP, trig, qty)
        let od = self.orders[o]
        od.state = PENDING
        self.pending.append(o)
        self.dirty = true
        print(f"pending {oid}")
    }

    fn cancel(self, oid: str) {
        let o = self.find(oid)
        if o < 0 {
            print(f"reject {oid} not active")
            return
        }
        let od = self.orders[o]
        if od.state != OPEN and od.state != PENDING {
            print(f"reject {oid} not active")
            return
        }
        if od.state == OPEN {
            self.unbook(o)
        }
        od.state = CANCELLED
        print(f"cancelled {oid} {od.qty}")
    }

    fn reduce(self, oid: str, q: int) {
        let o = self.find(oid)
        if o < 0 {
            print(f"reject {oid} not active")
            return
        }
        let od = self.orders[o]
        if od.state != OPEN and od.state != PENDING {
            print(f"reject {oid} not active")
            return
        }
        if q >= od.qty {
            self.cancel(oid)
            return
        }
        od.qty -= q
        if od.state == OPEN {
            let lv = self.level(od.side, od.price)
            lv.qty -= q
        }
        print(f"reduced {oid} {od.qty}")
    }

    fn reprice(self, oid: str, price: int) {
        let o = self.find(oid)
        if o < 0 {
            print(f"reject {oid} not active")
            return
        }
        let od = self.orders[o]
        if od.state == PENDING {
            print(f"reject {oid} is a stop")
            return
        }
        if od.state != OPEN {
            print(f"reject {oid} not active")
            return
        }
        self.unbook(o)
        od.price = price
        self.execute(o)
        if od.qty == 0 {
            od.state = FILLED
            return
        }
        self.add_book(o)
        print(f"open {oid} {od.qty}")
    }

    fn order_info(self, oid: str) {
        let o = self.find(oid)
        if o < 0 {
            print(f"reject {oid} unknown")
            return
        }
        let od = self.orders[o]
        let names = ["open", "pending", "filled", "cancelled"]
        let sname = names[od.state]
        let r = 0
        if od.state == OPEN or od.state == PENDING { r = od.qty }
        print(f"order {oid} {sname} filled {od.filled} remaining {r}")
    }

    fn book(self, n: int) {
        let ap: [int] = []
        for pr, lv in self.asks.items() {
            if lv.cnt > 0 { ap.append(pr) }
        }
        let bp: [int] = []
        for pr, lv in self.bids.items() {
            if lv.cnt > 0 { bp.append(pr) }
        }
        let sa = sorted(ap)
        let na = len(sa)
        let ka = na
        if ka > n { ka = n }
        if ka == 0 { print("S -") }
        let i = ka - 1
        while i >= 0 {
            let pr = sa[i]
            let lv = self.asks[pr]
            print(f"S {pr} {lv.qty} {lv.cnt}")
            i -= 1
        }
        let sb = sorted(bp)
        let nb = len(sb)
        let kb = nb
        if kb > n { kb = n }
        if kb == 0 { print("B -") }
        let j = nb - 1
        while j >= nb - kb {
            let pr = sb[j]
            let lv = self.bids[pr]
            print(f"B {pr} {lv.qty} {lv.cnt}")
            j -= 1
        }
    }

    fn stats(self) {
        if self.trades == 0 {
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        }
        let d = 2 * self.volume
        let a = self.notional // d
        let b = self.notional % d
        let q = a * 20000 + (b * 20000 + self.volume) // d
        let ip = q // 10000
        let frac = q % 10000
        print(f"trades {self.trades} volume {self.volume} notional {self.notional} last {self.last_px} vwap {ip}.{frac:04d}")
    }

    fn next_trigger(self) -> int {
        if self.trades == 0 { return -1 }
        let keep: [int] = []
        let found = -1
        for o in self.pending {
            let od = self.orders[o]
            if od.state != PENDING { continue }
            keep.append(o)
            if found < 0 {
                if od.side == BUY and self.last_px >= od.price { found = o }
                if od.side == SELL and self.last_px <= od.price { found = o }
            }
        }
        self.pending = keep
        return found
    }

    fn run_triggers(self) {
        if not self.dirty { return }
        self.dirty = false
        while true {
            let o = self.next_trigger()
            if o < 0 { return }
            let od = self.orders[o]
            print(f"triggered {od.oid}")
            od.kind = MARKET
            od.state = CANCELLED
            self.execute(o)
            self.finish_market(o)
        }
    }
}

fn main() {
    let eng = Engine()
    for line in read_lines() {
        let t = line.split()
        if len(t) == 0 { continue }
        let cmd = t[0]
        if cmd == "buy" or cmd == "sell" {
            let side = BUY
            if cmd == "sell" { side = SELL }
            let qty = int(t[2])
            if t[3] == "market" {
                eng.market_order(t[1], side, qty)
            } else {
                let flag = ""
                if len(t) > 4 { flag = t[4] }
                eng.limit_order(t[1], side, qty, int(t[3]), flag)
            }
        } else if cmd == "stopbuy" or cmd == "stopsell" {
            let side = BUY
            if cmd == "stopsell" { side = SELL }
            eng.stop_order(t[1], side, int(t[2]), int(t[3]))
        } else if cmd == "cancel" {
            eng.cancel(t[1])
        } else if cmd == "reduce" {
            eng.reduce(t[1], int(t[2]))
        } else if cmd == "reprice" {
            eng.reprice(t[1], int(t[2]))
        } else if cmd == "order" {
            eng.order_info(t[1])
        } else if cmd == "book" {
            eng.book(int(t[1]))
        } else if cmd == "stats" {
            eng.stats()
        }
        eng.run_triggers()
    }
}
```