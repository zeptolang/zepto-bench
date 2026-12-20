```zepto
class Order:
    oid: str
    side: str
    qty: int
    price: int
    market: bool
    state: str
    filled: int
    seq: int
    trigger: int
    is_stop: bool

class Level:
    total: int
    orders: list[Order]

class Engine:
    orders: dict[str, Order]
    asks: dict[int, Level]
    bids: dict[int, Level]
    pending: list[Order]
    nseq: int
    ntrades: int
    volume: int
    notional: big
    last: int

    def make(self, oid: str, side: str, qty: int, price: int, market: bool, is_stop: bool, trigger: int) -> Order:
        o = Order(oid=oid, side=side, qty=qty, price=price, market=market, state="open", filled=0, seq=self.nseq, trigger=trigger, is_stop=is_stop)
        self.nseq += 1
        return o

    def side_levels(self, buy: bool) -> dict[int, Level]:
        # levels that an incoming order with this direction trades against
        if buy:
            return self.asks
        return self.bids

    def own_levels(self, buy: bool) -> dict[int, Level]:
        if buy:
            return self.bids
        return self.asks

    def acceptable(self, buy: bool, limit: int, market: bool, p: int) -> bool:
        if market:
            return True
        if buy:
            return p <= limit
        return p >= limit

    def best(self, buy: bool, limit: int, market: bool) -> int:
        found = 0
        for p in self.side_levels(buy).keys():
            if self.acceptable(buy, limit, market, p):
                if found == 0:
                    found = p
                elif buy and p < found:
                    found = p
                elif (not buy) and p > found:
                    found = p
        return found

    def available(self, buy: bool, limit: int, market: bool) -> int:
        total = 0
        levels = self.side_levels(buy)
        for p in levels.keys():
            if self.acceptable(buy, limit, market, p):
                lv = levels[p]
                total += lv.total
        return total

    def rest(self, o: Order):
        levels = self.own_levels(o.side == "buy")
        if o.price not in levels:
            levels[o.price] = Level(total=0, orders=[])
        lv = levels[o.price]
        lv.orders.append(o)
        lv.total += o.qty

    def unbook(self, o: Order):
        levels = self.own_levels(o.side == "buy")
        lv = levels[o.price]
        lv.orders.remove(o)
        lv.total -= o.qty
        if len(lv.orders) == 0:
            levels.pop(o.price)

    def match(self, inc: Order):
        buy = inc.side == "buy"
        opp = self.side_levels(buy)
        while inc.qty > 0:
            p = self.best(buy, inc.price, inc.market)
            if p == 0:
                break
            level = opp[p]
            resting = level.orders[0]
            q = min(inc.qty, resting.qty)
            if buy:
                print(f"trade {inc.oid} {resting.oid} {q} {p}")
            else:
                print(f"trade {resting.oid} {inc.oid} {q} {p}")
            inc.qty -= q
            inc.filled += q
            resting.qty -= q
            resting.filled += q
            level.total -= q
            self.ntrades += 1
            self.volume += q
            self.notional = self.notional + big(q) * p
            self.last = p
            if resting.qty == 0:
                resting.state = "filled"
                level.orders.pop(0)
                if len(level.orders) == 0:
                    opp.pop(p)

    def settle(self, o: Order, flag: str):
        if o.qty == 0:
            o.state = "filled"
        elif (not o.market) and (flag == "" or flag == "post"):
            o.state = "open"
            self.rest(o)
            print(f"open {o.oid} {o.qty}")
        else:
            o.state = "cancelled"
            print(f"expired {o.oid} {o.qty}")

    def enter(self, oid: str, side: str, qty: int, price: int, market: bool, flag: str):
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        buy = side == "buy"
        if flag == "post" and self.best(buy, price, market) != 0:
            print(f"reject {oid} would trade")
            return
        o = self.make(oid, side, qty, price, market, False, 0)
        self.orders[oid] = o
        if flag == "fok" and self.available(buy, price, market) < qty:
            o.state = "cancelled"
            print(f"killed {oid}")
            return
        self.match(o)
        self.settle(o, flag)

    def stop_order(self, oid: str, side: str, qty: int, trigger: int):
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        o = self.make(oid, side, qty, 0, False, True, trigger)
        o.state = "pending"
        self.orders[oid] = o
        self.pending.append(o)
        print(f"pending {oid}")

    def triggerable(self, o: Order) -> bool:
        if self.ntrades == 0:
            return False
        if o.side == "buy":
            return self.last >= o.trigger
        return self.last <= o.trigger

    def run_stops(self):
        while True:
            idx = -1
            for i in range(len(self.pending)):
                if self.triggerable(self.pending[i]):
                    idx = i
                    break
            if idx < 0:
                break
            o = self.pending.pop(idx)
            print(f"triggered {o.oid}")
            o.market = True
            self.match(o)
            self.settle(o, "")

    def do_cancel(self, oid: str):
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state == "open":
            self.unbook(o)
        elif o.state == "pending":
            self.pending.remove(o)
        else:
            print(f"reject {oid} not active")
            return
        o.state = "cancelled"
        print(f"cancelled {oid} {o.qty}")

    def do_reduce(self, oid: str, q: int):
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state != "open" and o.state != "pending":
            print(f"reject {oid} not active")
            return
        if q >= o.qty:
            self.do_cancel(oid)
            return
        if o.state == "open":
            levels = self.own_levels(o.side == "buy")
            lv = levels[o.price]
            lv.total -= q
        o.qty -= q
        print(f"reduced {oid} {o.qty}")

    def do_reprice(self, oid: str, price: int):
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state == "pending":
            print(f"reject {oid} is a stop")
            return
        if o.state != "open":
            print(f"reject {oid} not active")
            return
        self.unbook(o)
        o.price = price
        self.match(o)
        self.settle(o, "")

    def show_order(self, oid: str):
        if oid not in self.orders:
            print(f"reject {oid} unknown")
            return
        o = self.orders[oid]
        r = 0
        if o.state == "open" or o.state == "pending":
            r = o.qty
        print(f"order {oid} {o.state} filled {o.filled} remaining {r}")

    def show_book(self, n: int):
        sk = sorted(self.asks.keys())
        if len(sk) == 0:
            print("S -")
        else:
            top = sk[:n]
            top.reverse()
            for p in top:
                lv = self.asks[p]
                print(f"S {p} {lv.total} {len(lv.orders)}")
        bk = sorted(self.bids.keys(), reverse=True)
        if len(bk) == 0:
            print("B -")
        else:
            for p in bk[:n]:
                lv = self.bids[p]
                print(f"B {p} {lv.total} {len(lv.orders)}")

    def show_stats(self):
        if self.ntrades == 0:
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        xb = self.notional
        vb = big(self.volume)
        scaled = (xb * 20000 + vb) // (vb * 2)
        ip = str(scaled // 10000)
        fp = int(scaled % 10000)
        print(f"trades {self.ntrades} volume {self.volume} notional {xb} last {self.last} vwap {ip}.{fp:04d}")

    def handle(self, line: str):
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "buy" or cmd == "sell":
            oid = parts[1]
            qty = int(parts[2])
            if parts[3] == "market":
                self.enter(oid, cmd, qty, 0, True, "")
            else:
                flag = ""
                if len(parts) > 4:
                    flag = parts[4]
                self.enter(oid, cmd, qty, int(parts[3]), False, flag)
        elif cmd == "stopbuy" or cmd == "stopsell":
            side = "buy"
            if cmd == "stopsell":
                side = "sell"
            self.stop_order(parts[1], side, int(parts[2]), int(parts[3]))
        elif cmd == "cancel":
            self.do_cancel(parts[1])
        elif cmd == "reduce":
            self.do_reduce(parts[1], int(parts[2]))
        elif cmd == "reprice":
            self.do_reprice(parts[1], int(parts[2]))
        elif cmd == "order":
            self.show_order(parts[1])
        elif cmd == "book":
            self.show_book(int(parts[1]))
        elif cmd == "stats":
            self.show_stats()

def main():
    eng = Engine(orders={}, asks={}, bids={}, pending=[], nseq=0, ntrades=0, volume=0, notional=big(0), last=0)
    for line in read_lines():
        s = line.strip()
        if s != "":
            eng.handle(s)
            eng.run_stops()
```