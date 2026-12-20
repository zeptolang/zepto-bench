```zepto
struct Order {
    oid: str
    buy: bool
    is_market: bool = false
    is_stop: bool = false
    price: int = 0
    trigger: int = 0
    qty: int = 0
    filled: int = 0
    state: str = "open"
}

fn accepts(buy: bool, is_market: bool, limit: int, p: int) -> bool {
    if is_market {
        return true
    }
    if buy {
        return p <= limit
    }
    return p >= limit
}

struct Engine {
    orders: {str: Order} = {}
    book: [Order] = []
    pending: [Order] = []
    ntrades: int = 0
    volume: int = 0
    notional: int = 0
    last: int = 0

    fn best_match(self, inc: Order) -> Order? {
        let found: Order? = none
        for o in self.book {
            if o.buy == inc.buy {
                continue
            }
            if not accepts(inc.buy, inc.is_market, inc.price, o.price) {
                continue
            }
            if found == none {
                found = o
            } else {
                let f = found!
                if inc.buy and o.price < f.price {
                    found = o
                }
                if (not inc.buy) and o.price > f.price {
                    found = o
                }
            }
        }
        return found
    }

    fn execute(self, inc: Order) {
        while inc.qty > 0 {
            let m = self.best_match(inc)
            if m == none {
                return
            }
            let b = m!
            let q = inc.qty
            if b.qty < q {
                q = b.qty
            }
            let price = b.price
            let bid = inc.oid
            let sid = b.oid
            if not inc.buy {
                bid = b.oid
                sid = inc.oid
            }
            print(f"trade {bid} {sid} {q} {price}")
            inc.qty = inc.qty - q
            inc.filled = inc.filled + q
            b.qty = b.qty - q
            b.filled = b.filled + q
            self.ntrades = self.ntrades + 1
            self.volume = self.volume + q
            self.notional = self.notional + q * price
            self.last = price
            if b.qty == 0 {
                b.state = "filled"
                self.book = [x for x in self.book if x.oid != b.oid]
            }
        }
    }

    fn triggerable(self, o: Order) -> bool {
        if self.ntrades == 0 {
            return false
        }
        if o.buy {
            return self.last >= o.trigger
        }
        return self.last <= o.trigger
    }

    fn check_stops(self) {
        while true {
            let found: Order? = none
            for o in self.pending {
                if self.triggerable(o) {
                    found = o
                    break
                }
            }
            if found == none {
                return
            }
            let st = found!
            self.pending = [x for x in self.pending if x.oid != st.oid]
            st.is_market = true
            print(f"triggered {st.oid}")
            self.execute(st)
            if st.qty == 0 {
                st.state = "filled"
            } else {
                print(f"expired {st.oid} {st.qty}")
                st.state = "cancelled"
            }
        }
    }

    fn can_trade(self, buy: bool, limit: int) -> bool {
        for o in self.book {
            if (o.buy != buy) and accepts(buy, false, limit, o.price) {
                return true
            }
        }
        return false
    }

    fn available(self, buy: bool, limit: int) -> int {
        let total = 0
        for o in self.book {
            if (o.buy != buy) and accepts(buy, false, limit, o.price) {
                total = total + o.qty
            }
        }
        return total
    }

    fn submit(self, oid: str, buy: bool, qty: int, price: int, is_market: bool, flag: str) {
        if oid in self.orders {
            print(f"reject {oid} duplicate")
            return
        }
        if flag == "post" and self.can_trade(buy, price) {
            print(f"reject {oid} would trade")
            return
        }
        let o = Order(oid=oid, buy=buy, is_market=is_market, price=price, qty=qty, state="open")
        self.orders[oid] = o
        if flag == "fok" and self.available(buy, price) < qty {
            o.state = "cancelled"
            print(f"killed {oid}")
            return
        }
        self.execute(o)
        if o.qty == 0 {
            o.state = "filled"
            return
        }
        if is_market or flag == "ioc" {
            o.state = "cancelled"
            print(f"expired {oid} {o.qty}")
            return
        }
        o.state = "open"
        self.book.append(o)
        print(f"open {oid} {o.qty}")
    }

    fn stop_enter(self, oid: str, buy: bool, qty: int, trig: int) {
        if oid in self.orders {
            print(f"reject {oid} duplicate")
            return
        }
        let o = Order(oid=oid, buy=buy, is_stop=true, trigger=trig, qty=qty, state="pending")
        self.orders[oid] = o
        self.pending.append(o)
        print(f"pending {oid}")
    }

    fn is_active(self, oid: str) -> bool {
        if not (oid in self.orders) {
            return false
        }
        let o = self.orders[oid]
        return o.state == "open" or o.state == "pending"
    }

    fn remove_active(self, o: Order) {
        if o.state == "open" {
            self.book = [x for x in self.book if x.oid != o.oid]
        } else {
            self.pending = [x for x in self.pending if x.oid != o.oid]
        }
    }

    fn cancel(self, oid: str) {
        if not self.is_active(oid) {
            print(f"reject {oid} not active")
            return
        }
        let o = self.orders[oid]
        self.remove_active(o)
        o.state = "cancelled"
        print(f"cancelled {oid} {o.qty}")
    }

    fn reduce(self, oid: str, q: int) {
        if not self.is_active(oid) {
            print(f"reject {oid} not active")
            return
        }
        let o = self.orders[oid]
        if q >= o.qty {
            self.cancel(oid)
            return
        }
        o.qty = o.qty - q
        print(f"reduced {oid} {o.qty}")
    }

    fn reprice(self, oid: str, price: int) {
        if not self.is_active(oid) {
            print(f"reject {oid} not active")
            return
        }
        let o = self.orders[oid]
        if o.state == "pending" {
            print(f"reject {oid} is a stop")
            return
        }
        self.book = [x for x in self.book if x.oid != o.oid]
        o.price = price
        self.execute(o)
        if o.qty == 0 {
            o.state = "filled"
            return
        }
        o.state = "open"
        self.book.append(o)
        print(f"open {oid} {o.qty}")
    }

    fn show_order(self, oid: str) {
        if not (oid in self.orders) {
            print(f"reject {oid} unknown")
            return
        }
        let o = self.orders[oid]
        let r = 0
        if o.state == "open" or o.state == "pending" {
            r = o.qty
        }
        print(f"order {oid} {o.state} filled {o.filled} remaining {r}")
    }

    fn show_book(self, n: int) {
        let ps: [int] = []
        for o in self.book {
            if (not o.buy) and (not (o.price in ps)) {
                ps.append(o.price)
            }
        }
        ps.sort()
        let cnt = len(ps)
        if cnt == 0 {
            print("S -")
        }
        let k = n
        if cnt < k {
            k = cnt
        }
        let i = k - 1
        while i >= 0 {
            let p = ps[i]
            let q = 0
            let c = 0
            for o in self.book {
                if (not o.buy) and o.price == p {
                    q = q + o.qty
                    c = c + 1
                }
            }
            print(f"S {p} {q} {c}")
            i = i - 1
        }

        let bs: [int] = []
        for o in self.book {
            if o.buy and (not (o.price in bs)) {
                bs.append(o.price)
            }
        }
        bs.sort()
        let cb = len(bs)
        if cb == 0 {
            print("B -")
        }
        let k2 = n
        if cb < k2 {
            k2 = cb
        }
        let j = 0
        while j < k2 {
            let p = bs[cb - 1 - j]
            let q = 0
            let c = 0
            for o in self.book {
                if o.buy and o.price == p {
                    q = q + o.qty
                    c = c + 1
                }
            }
            print(f"B {p} {q} {c}")
            j = j + 1
        }
    }

    fn show_stats(self) {
        if self.ntrades == 0 {
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        }
        let v = self.volume
        let x = self.notional
        let a = x // v
        let r = x % v
        let frac = (2 * r * 10000 + v) // (2 * v)
        let q = a * 10000 + frac
        let ip = q // 10000
        let fp = q % 10000
        print(f"trades {self.ntrades} volume {v} notional {x} last {self.last} vwap {ip}.{fp:04d}")
    }
}

fn main() {
    let eng = Engine()
    for line in read_lines() {
        let s = line.strip()
        if s == "" {
            continue
        }
        let p = s.split(" ")
        let cmd = p[0]
        if cmd == "buy" or cmd == "sell" {
            let is_buy = (cmd == "buy")
            let qty = int(p[2])
            if p[3] == "market" {
                eng.submit(p[1], is_buy, qty, 0, true, "")
            } else {
                let flag = ""
                if len(p) > 4 {
                    flag = p[4]
                }
                eng.submit(p[1], is_buy, qty, int(p[3]), false, flag)
            }
        } else if cmd == "stopbuy" or cmd == "stopsell" {
            eng.stop_enter(p[1], (cmd == "stopbuy"), int(p[2]), int(p[3]))
        } else if cmd == "cancel" {
            eng.cancel(p[1])
        } else if cmd == "reduce" {
            eng.reduce(p[1], int(p[2]))
        } else if cmd == "reprice" {
            eng.reprice(p[1], int(p[2]))
        } else if cmd == "order" {
            eng.show_order(p[1])
        } else if cmd == "book" {
            eng.show_book(int(p[1]))
        } else if cmd == "stats" {
            eng.show_stats()
        }
        eng.check_stops()
    }
}
```