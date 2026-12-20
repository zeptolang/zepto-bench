```zepto
# Order book matching engine.

struct Level {
    price: int
    qty: int = 0
    ids: [str] = []
    active: bool = false
}

struct Order {
    id: str
    is_buy: bool
    is_market: bool
    price: int = 0
    qty: int = 0
    filled: int = 0
    state: str = "open"
    trigger: int = 0
}

struct Side {
    levels: {int: Level} = {}
    prices: [int] = []
}

fn get_level(side: Side, price: int) -> Level {
    let found = side.levels.get(price)
    if found != none {
        return found
    }
    let nl = Level(price)
    side.levels[price] = nl
    return nl
}

# keeps the price list sorted ascending
fn insert_price(prices: [int], p: int) {
    prices.append(p)
    let j = len(prices) - 1
    while j > 0 and prices[j - 1] > p {
        prices[j] = prices[j - 1]
        j -= 1
    }
    prices[j] = p
}

fn remove_price(prices: [int], p: int) {
    let i = 0
    while prices[i] != p {
        i += 1
    }
    prices.pop(i)
}

fn remove_id(ids: [str], id: str) {
    let i = 0
    while ids[i] != id {
        i += 1
    }
    ids.pop(i)
}

fn side_add(side: Side, price: int, id: str, qty: int) {
    let lv = get_level(side, price)
    if lv.active == false {
        lv.active = true
        insert_price(side.prices, price)
    }
    lv.ids.append(id)
    lv.qty += qty
}

fn side_remove(side: Side, price: int, id: str, qty: int) {
    let lv = side.levels[price]
    remove_id(lv.ids, id)
    lv.qty -= qty
    if len(lv.ids) == 0 {
        lv.active = false
        remove_price(side.prices, price)
    }
}

struct Engine {
    orders: {str: Order} = {}
    buys: Side = Side()
    sells: Side = Side()
    pend: [str] = []
    ntrades: int = 0
    volume: int = 0
    notional: int = 0
    last_price: int = 0
    traded: bool = false
    dirty: bool = false

    fn side_of(self, is_buy: bool) -> Side {
        if is_buy {
            return self.buys
        }
        return self.sells
    }

    fn would_trade(self, is_buy: bool, price: int) -> bool {
        if is_buy {
            if len(self.sells.prices) > 0 {
                return self.sells.prices[0] <= price
            }
            return false
        }
        let n = len(self.buys.prices)
        if n > 0 {
            return self.buys.prices[n - 1] >= price
        }
        return false
    }

    fn fok_avail(self, is_buy: bool, price: int) -> int {
        let total = 0
        if is_buy {
            for p in self.sells.prices {
                if p <= price {
                    total += self.sells.levels[p].qty
                }
            }
        } else {
            for p in self.buys.prices {
                if p >= price {
                    total += self.buys.levels[p].qty
                }
            }
        }
        return total
    }

    fn execute(self, inc: Order) {
        let opp = self.sells
        if inc.is_buy == false {
            opp = self.buys
        }
        while inc.qty > 0 and len(opp.prices) > 0 {
            let np = len(opp.prices)
            let bp = opp.prices[0]
            if inc.is_buy == false {
                bp = opp.prices[np - 1]
            }
            if inc.is_market == false {
                if inc.is_buy and bp > inc.price {
                    break
                }
                if inc.is_buy == false and bp < inc.price {
                    break
                }
            }
            let lv = opp.levels[bp]
            let o = self.orders[lv.ids[0]]
            let t = inc.qty
            if o.qty < t {
                t = o.qty
            }
            if inc.is_buy {
                print(f"trade {inc.id} {o.id} {t} {bp}")
            } else {
                print(f"trade {o.id} {inc.id} {t} {bp}")
            }
            inc.qty -= t
            inc.filled += t
            o.qty -= t
            o.filled += t
            lv.qty -= t
            self.ntrades += 1
            self.volume += t
            self.notional += t * bp
            self.last_price = bp
            self.traded = true
            self.dirty = true
            if o.qty == 0 {
                o.state = "filled"
                lv.ids.pop(0)
                if len(lv.ids) == 0 {
                    lv.active = false
                    remove_price(opp.prices, bp)
                }
            }
        }
    }

    fn rest_order(self, o: Order) {
        side_add(self.side_of(o.is_buy), o.price, o.id, o.qty)
    }

    fn remove_from_book(self, o: Order) {
        side_remove(self.side_of(o.is_buy), o.price, o.id, o.qty)
    }

    fn new_order(self, id: str, is_buy: bool, is_market: bool, price: int, qty: int, flag: str) {
        if self.orders.get(id) != none {
            print(f"reject {id} duplicate")
            return
        }
        if flag == "post" and self.would_trade(is_buy, price) {
            print(f"reject {id} would trade")
            return
        }
        let o = Order(id, is_buy, is_market, price, qty)
        self.orders[id] = o
        if flag == "fok" and self.fok_avail(is_buy, price) < qty {
            o.state = "cancelled"
            print(f"killed {id}")
            return
        }
        self.execute(o)
        if o.qty == 0 {
            o.state = "filled"
            return
        }
        if is_market or flag == "ioc" {
            o.state = "cancelled"
            print(f"expired {id} {o.qty}")
            return
        }
        o.state = "open"
        self.rest_order(o)
        print(f"open {id} {o.qty}")
    }

    fn new_stop(self, id: str, is_buy: bool, qty: int, trigger: int) {
        if self.orders.get(id) != none {
            print(f"reject {id} duplicate")
            return
        }
        let o = Order(id, is_buy, true, 0, qty)
        o.state = "pending"
        o.trigger = trigger
        self.orders[id] = o
        self.pend.append(id)
        self.dirty = true
        print(f"pending {id}")
    }

    fn find_triggerable(self) -> int {
        if self.traded == false {
            return -1
        }
        let i = 0
        while i < len(self.pend) {
            let o = self.orders[self.pend[i]]
            if o.is_buy and self.last_price >= o.trigger {
                return i
            }
            if o.is_buy == false and self.last_price <= o.trigger {
                return i
            }
            i += 1
        }
        return -1
    }

    fn process_stops(self) {
        if self.dirty == false {
            return
        }
        self.dirty = false
        let i = self.find_triggerable()
        while i >= 0 {
            let id = self.pend.pop(i)
            let o = self.orders[id]
            print(f"triggered {id}")
            self.execute(o)
            if o.qty == 0 {
                o.state = "filled"
            } else {
                o.state = "cancelled"
                print(f"expired {id} {o.qty}")
            }
            i = self.find_triggerable()
        }
    }

    fn pend_remove(self, id: str) {
        let i = 0
        while self.pend[i] != id {
            i += 1
        }
        self.pend.pop(i)
    }

    fn do_cancel(self, id: str) {
        let o = self.orders.get(id)
        if o == none {
            print(f"reject {id} not active")
            return
        }
        if o.state == "open" {
            self.remove_from_book(o)
        } else if o.state == "pending" {
            self.pend_remove(id)
        } else {
            print(f"reject {id} not active")
            return
        }
        print(f"cancelled {id} {o.qty}")
        o.state = "cancelled"
    }

    fn do_reduce(self, id: str, q: int) {
        let o = self.orders.get(id)
        if o == none {
            print(f"reject {id} not active")
            return
        }
        if o.state != "open" and o.state != "pending" {
            print(f"reject {id} not active")
            return
        }
        if q >= o.qty {
            self.do_cancel(id)
            return
        }
        if o.state == "open" {
            let lv = self.side_of(o.is_buy).levels[o.price]
            lv.qty -= q
        }
        o.qty -= q
        print(f"reduced {id} {o.qty}")
    }

    fn do_reprice(self, id: str, price: int) {
        let o = self.orders.get(id)
        if o == none {
            print(f"reject {id} not active")
            return
        }
        if o.state == "pending" {
            print(f"reject {id} is a stop")
            return
        }
        if o.state != "open" {
            print(f"reject {id} not active")
            return
        }
        self.remove_from_book(o)
        o.price = price
        self.execute(o)
        if o.qty == 0 {
            o.state = "filled"
            return
        }
        self.rest_order(o)
        print(f"open {id} {o.qty}")
    }

    fn do_query(self, id: str) {
        let o = self.orders.get(id)
        if o == none {
            print(f"reject {id} unknown")
            return
        }
        let r = 0
        if o.state == "open" or o.state == "pending" {
            r = o.qty
        }
        print(f"order {id} {o.state} filled {o.filled} remaining {r}")
    }

    fn do_book(self, n: int) {
        let sp = self.sells.prices
        let ns = len(sp)
        let k = n
        if ns < k {
            k = ns
        }
        if k == 0 {
            print("S -")
        }
        let si = k - 1
        while si >= 0 {
            let slv = self.sells.levels[sp[si]]
            print(f"S {slv.price} {slv.qty} {len(slv.ids)}")
            si -= 1
        }
        let bp = self.buys.prices
        let nb = len(bp)
        if nb == 0 {
            print("B -")
        }
        let bi = nb - 1
        let c = 0
        while bi >= 0 and c < n {
            let blv = self.buys.levels[bp[bi]]
            print(f"B {blv.price} {blv.qty} {len(blv.ids)}")
            bi -= 1
            c += 1
        }
    }

    fn do_stats(self) {
        if self.ntrades == 0 {
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        }
        let v = self.volume
        let ip = self.notional // v
        let r = self.notional % v
        let frac = (r * 20000 + v) // (2 * v)
        if frac >= 10000 {
            ip += 1
            frac -= 10000
        }
        print(f"trades {self.ntrades} volume {v} notional {self.notional} last {self.last_price} vwap {ip}.{frac:04d}")
    }
}

fn main() {
    let eng = Engine()
    for raw in read_lines() {
        let line = raw.strip()
        if line == "" {
            continue
        }
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "buy" or cmd == "sell" {
            let is_buy = (cmd == "buy")
            if p[3] == "market" {
                eng.new_order(p[1], is_buy, true, 0, int(p[2]), "")
            } else {
                let flag = ""
                if len(p) > 4 {
                    flag = p[4]
                }
                eng.new_order(p[1], is_buy, false, int(p[3]), int(p[2]), flag)
            }
        } else if cmd == "stopbuy" or cmd == "stopsell" {
            eng.new_stop(p[1], (cmd == "stopbuy"), int(p[2]), int(p[3]))
        } else if cmd == "cancel" {
            eng.do_cancel(p[1])
        } else if cmd == "reduce" {
            eng.do_reduce(p[1], int(p[2]))
        } else if cmd == "reprice" {
            eng.do_reprice(p[1], int(p[2]))
        } else if cmd == "order" {
            eng.do_query(p[1])
        } else if cmd == "book" {
            eng.do_book(int(p[1]))
        } else if cmd == "stats" {
            eng.do_stats()
        }
        eng.process_stops()
    }
}
```