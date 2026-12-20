```zepto
# Order book: matching engine for one product.

struct Order {
    id: str
    buy: bool
    qty: int
    price: int
    market: bool        # true for market orders and for stop orders (they execute as market orders)
    trigger: int
    state: int          # 0 open, 1 pending, 2 filled, 3 cancelled
    filled: int
    seq: int
}

struct Level {
    price: int
    qty: int
    count: int
}

# Aggregates sorted (price, qty) pairs into price levels.
fn levels(pairs: [(int, int)]) -> [Level] {
    let out: [Level] = []
    for p, q in pairs {
        let n = len(out)
        if n > 0 and out[n - 1].price == p {
            let top = out[n - 1]
            top.qty += q
            top.count += 1
        } else {
            out.append(Level(p, q, 1))
        }
    }
    return out
}

struct Engine {
    orders: {str: Order} = {}
    book: [Order] = []
    pending: [Order] = []
    seq: int = 0
    ntrades: int = 0
    volume: int = 0
    notional: big = 0
    last: int = 0

    # Does resting order r lie on the opposite side and at an acceptable price for the incoming order?
    fn accepts(self, incoming_buy: bool, limit: int, market: bool, r: Order) -> bool {
        if r.buy == incoming_buy {
            return false
        }
        if market {
            return true
        }
        if incoming_buy {
            return r.price <= limit
        }
        return r.price >= limit
    }

    # Index in the book of the order the incoming order trades with first, or -1.
    fn best(self, incoming_buy: bool, limit: int, market: bool) -> int {
        let bi = -1
        for i in range(len(self.book)) {
            let r = self.book[i]
            if self.accepts(incoming_buy, limit, market, r) {
                if bi < 0 {
                    bi = i
                } else {
                    let b = self.book[bi]
                    let better = false
                    if incoming_buy {
                        better = r.price < b.price
                    } else {
                        better = r.price > b.price
                    }
                    if r.price == b.price and r.seq < b.seq {
                        better = true
                    }
                    if better {
                        bi = i
                    }
                }
            }
        }
        return bi
    }

    fn available(self, incoming_buy: bool, limit: int, market: bool) -> int {
        let total = 0
        for r in self.book {
            if self.accepts(incoming_buy, limit, market, r) {
                total += r.qty
            }
        }
        return total
    }

    # Trades the incoming order o (not in the book) against the book.
    fn match_order(self, o: Order) {
        while o.qty > 0 {
            let i = self.best(o.buy, o.price, o.market)
            if i < 0 {
                return
            }
            let r = self.book[i]
            let q = o.qty
            if r.qty < q {
                q = r.qty
            }
            let price = r.price
            let bid = o.id
            let sid = r.id
            if not o.buy {
                bid = r.id
                sid = o.id
            }
            print(f"trade {bid} {sid} {q} {price}")
            self.ntrades += 1
            self.volume += q
            let bq: big = q
            self.notional = self.notional + bq * price
            self.last = price
            o.qty -= q
            o.filled += q
            r.qty -= q
            r.filled += q
            if r.qty == 0 {
                r.state = 2
                self.book = [x for x in self.book if x != r]
            }
        }
    }

    fn submit(self, buy: bool, id: str, qty: int, price: int, market: bool, flag: str) {
        if id in self.orders {
            print(f"reject {id} duplicate")
            return
        }
        if flag == "post" and self.best(buy, price, false) >= 0 {
            print(f"reject {id} would trade")
            return
        }
        let o = Order(id, buy, qty, price, market, 0, 0, 0, 0)
        self.orders[id] = o
        if flag == "fok" and self.available(buy, price, false) < qty {
            o.state = 3
            print(f"killed {id}")
            return
        }
        self.match_order(o)
        if o.qty == 0 {
            o.state = 2
            return
        }
        if not market and (flag == "" or flag == "post") {
            self.seq += 1
            o.seq = self.seq
            o.state = 0
            self.book.append(o)
            print(f"open {id} {o.qty}")
            return
        }
        o.state = 3
        print(f"expired {id} {o.qty}")
    }

    fn submit_stop(self, buy: bool, id: str, qty: int, trigger: int) {
        if id in self.orders {
            print(f"reject {id} duplicate")
            return
        }
        self.seq += 1
        let o = Order(id, buy, qty, 0, true, trigger, 1, 0, self.seq)
        self.orders[id] = o
        self.pending.append(o)
        print(f"pending {id}")
    }

    fn active(self, id: str) -> bool {
        if id not in self.orders {
            return false
        }
        let st = self.orders[id].state
        return st == 0 or st == 1
    }

    fn do_cancel(self, id: str) {
        if not self.active(id) {
            print(f"reject {id} not active")
            return
        }
        let o = self.orders[id]
        if o.state == 0 {
            self.book = [x for x in self.book if x != o]
        } else {
            self.pending = [x for x in self.pending if x != o]
        }
        o.state = 3
        print(f"cancelled {id} {o.qty}")
    }

    fn do_reduce(self, id: str, q: int) {
        if not self.active(id) {
            print(f"reject {id} not active")
            return
        }
        let o = self.orders[id]
        if q >= o.qty {
            self.do_cancel(id)
            return
        }
        o.qty -= q
        print(f"reduced {id} {o.qty}")
    }

    fn do_reprice(self, id: str, price: int) {
        if not self.active(id) {
            print(f"reject {id} not active")
            return
        }
        let o = self.orders[id]
        if o.state == 1 {
            print(f"reject {id} is a stop")
            return
        }
        self.book = [x for x in self.book if x != o]
        o.price = price
        self.match_order(o)
        if o.qty == 0 {
            o.state = 2
            return
        }
        self.seq += 1
        o.seq = self.seq
        o.state = 0
        self.book.append(o)
        print(f"open {id} {o.qty}")
    }

    fn show(self, id: str) {
        if id not in self.orders {
            print(f"reject {id} unknown")
            return
        }
        let o = self.orders[id]
        let names = ["open", "pending", "filled", "cancelled"]
        let r = 0
        if o.state == 0 or o.state == 1 {
            r = o.qty
        }
        print(f"order {id} {names[o.state]} filled {o.filled} remaining {r}")
    }

    fn show_book(self, n: int) {
        let sells: [(int, int)] = []
        let buys: [(int, int)] = []
        for o in self.book {
            if o.buy {
                buys.append((o.price, o.qty))
            } else {
                sells.append((o.price, o.qty))
            }
        }
        let sl = levels(sorted(sells))
        let bl = levels(sorted(buys))
        if len(sl) == 0 {
            print("S -")
        }
        let k = len(sl)
        if k > n {
            k = n
        }
        let i = k - 1
        while i >= 0 {
            let lv = sl[i]
            print(f"S {lv.price} {lv.qty} {lv.count}")
            i -= 1
        }
        if len(bl) == 0 {
            print("B -")
        }
        let j = len(bl) - 1
        let cnt = 0
        while j >= 0 and cnt < n {
            let lv = bl[j]
            print(f"B {lv.price} {lv.qty} {lv.count}")
            j -= 1
            cnt += 1
        }
    }

    fn stats(self) {
        if self.ntrades == 0 {
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        }
        let bx: big = self.notional
        let bv: big = self.volume
        let num = bx * 20000 + bv
        let den = bv * 2
        let qq = num // den
        let ip = int(qq // 10000)
        let fp = int(qq % 10000)
        print(f"trades {self.ntrades} volume {self.volume} notional {self.notional} last {self.last} vwap {ip}.{fp:04d}")
    }

    fn triggerable(self, s: Order) -> bool {
        if s.buy {
            return self.last >= s.trigger
        }
        return self.last <= s.trigger
    }

    fn run_market(self, o: Order) {
        self.match_order(o)
        if o.qty == 0 {
            o.state = 2
        } else {
            o.state = 3
            print(f"expired {o.id} {o.qty}")
        }
    }

    # Triggers pending stops (earliest entered first) while any is triggerable.
    fn run_stops(self) {
        while self.last > 0 {
            let idx = -1
            for i in range(len(self.pending)) {
                let cand = self.pending[i]
                if idx < 0 and self.triggerable(cand) {
                    idx = i
                }
            }
            if idx < 0 {
                return
            }
            let st = self.pending[idx]
            self.pending = [x for x in self.pending if x != st]
            print(f"triggered {st.id}")
            self.run_market(st)
        }
    }

    fn command(self, p: [str]) {
        let cmd = p[0]
        if cmd == "buy" or cmd == "sell" {
            let buy = (cmd == "buy")
            let id = p[1]
            let qty = int(p[2])
            if p[3] == "market" {
                self.submit(buy, id, qty, 0, true, "")
                return
            }
            let flag = ""
            if len(p) > 4 {
                flag = p[4]
            }
            self.submit(buy, id, qty, int(p[3]), false, flag)
            return
        }
        if cmd == "stopbuy" or cmd == "stopsell" {
            self.submit_stop(cmd == "stopbuy", p[1], int(p[2]), int(p[3]))
            return
        }
        if cmd == "cancel" {
            self.do_cancel(p[1])
            return
        }
        if cmd == "reduce" {
            self.do_reduce(p[1], int(p[2]))
            return
        }
        if cmd == "reprice" {
            self.do_reprice(p[1], int(p[2]))
            return
        }
        if cmd == "order" {
            self.show(p[1])
            return
        }
        if cmd == "book" {
            self.show_book(int(p[1]))
            return
        }
        if cmd == "stats" {
            self.stats()
            return
        }
    }
}

fn main() {
    let e = Engine()
    for line in read_lines() {
        let p = line.strip().split(" ")
        e.command(p)
        e.run_stops()
    }
}
```