```zepto
class Order:
    oid: str
    buy: bool
    market: bool
    stop: bool
    price: int
    trig: int
    qty: int
    filled: int
    state: str
    seq: int


class Level:
    seqs: list[int] = []
    qty: int = 0
    cnt: int = 0


class Engine:
    orders: dict[str, Order] = {}
    byseq: dict[int, Order] = {}
    lb: dict[int, Level] = {}
    ls: dict[int, Level] = {}
    hb: list[int] = []
    hs: list[int] = []
    stops: list[Order] = []
    seqc: int = 0
    ntr: int = 0
    vol: int = 0
    notional: int = 0
    last: int = 0
    dirty: bool = False

    def levels_of(self, buy: bool) -> dict[int, Level]:
        if buy:
            return self.lb
        return self.ls

    def heap_of(self, buy: bool) -> list[int]:
        if buy:
            return self.hb
        return self.hs

    def best_price(self, buy: bool) -> int:
        d = self.levels_of(buy)
        h = self.heap_of(buy)
        while len(h) > 0:
            k = h[0]
            p = k
            if buy:
                p = -k
            if p in d:
                return p
            heappop(h)
        return 0

    def level_for(self, buy: bool, p: int) -> Level:
        d = self.levels_of(buy)
        if p in d:
            return d[p]
        lv = Level()
        d[p] = lv
        h = self.heap_of(buy)
        if buy:
            heappush(h, -p)
        else:
            heappush(h, p)
        return lv

    def add_book(self, o: Order):
        self.seqc += 1
        o.seq = self.seqc
        self.byseq[o.seq] = o
        lv = self.level_for(o.buy, o.price)
        lv.seqs.append(o.seq)
        lv.qty += o.qty
        lv.cnt += 1
        o.state = "open"

    def remove_book(self, o: Order):
        del self.byseq[o.seq]
        d = self.levels_of(o.buy)
        lv = d[o.price]
        lv.qty -= o.qty
        lv.cnt -= 1
        if lv.cnt == 0:
            del d[o.price]

    def crosses(self, o: Order) -> bool:
        p = self.best_price(not o.buy)
        if p == 0:
            return False
        if o.market:
            return True
        if o.buy:
            return p <= o.price
        return p >= o.price

    def available(self, o: Order) -> int:
        d = self.levels_of(not o.buy)
        total = 0
        for p, lv in d.items():
            if o.market:
                total += lv.qty
            elif o.buy and p <= o.price:
                total += lv.qty
            elif (not o.buy) and p >= o.price:
                total += lv.qty
        return total

    def execute(self, o: Order):
        while o.qty > 0:
            p = self.best_price(not o.buy)
            if p == 0:
                return
            if not o.market:
                if o.buy and p > o.price:
                    return
                if (not o.buy) and p < o.price:
                    return
            d = self.levels_of(not o.buy)
            lv = d[p]
            seqs = lv.seqs
            while not (seqs[0] in self.byseq):
                seqs.pop(0)
            other = self.byseq[seqs[0]]
            q = o.qty
            if other.qty < q:
                q = other.qty
            if o.buy:
                print(f"trade {o.oid} {other.oid} {q} {p}")
            else:
                print(f"trade {other.oid} {o.oid} {q} {p}")
            o.qty -= q
            o.filled += q
            other.qty -= q
            other.filled += q
            lv.qty -= q
            self.ntr += 1
            self.vol += q
            self.notional += q * p
            self.last = p
            self.dirty = True
            if other.qty == 0:
                other.state = "filled"
                del self.byseq[other.seq]
                seqs.pop(0)
                lv.cnt -= 1
                if lv.cnt == 0:
                    del d[p]

    def triggerable(self, s: Order) -> bool:
        if self.ntr == 0:
            return False
        if s.buy:
            return self.last >= s.trig
        return self.last <= s.trig

    def trigger(self, s: Order):
        print(f"triggered {s.oid}")
        s.market = True
        self.execute(s)
        if s.qty == 0:
            s.state = "filled"
        else:
            s.state = "cancelled"
            print(f"expired {s.oid} {s.qty}")

    def run(self):
        while self.dirty:
            self.dirty = False
            idx = -1
            i = 0
            while i < len(self.stops):
                if self.triggerable(self.stops[i]):
                    idx = i
                    break
                i += 1
            if idx >= 0:
                s = self.stops.pop(idx)
                self.trigger(s)
                self.dirty = True

    def add_stop(self, o: Order):
        self.orders[o.oid] = o
        print(f"pending {o.oid}")
        self.stops.append(o)
        if self.triggerable(o):
            self.stops.pop(len(self.stops) - 1)
            self.trigger(o)
            self.dirty = True

    def remove_stop(self, o: Order):
        i = 0
        while i < len(self.stops):
            if self.stops[i].oid == o.oid:
                self.stops.pop(i)
                return
            i += 1

    def enter(self, buy: bool, parts: list[str]):
        oid = parts[1]
        qty = int(parts[2])
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        market = parts[3] == "market"
        price = 0
        flag = ""
        if not market:
            price = int(parts[3])
            if len(parts) > 4:
                flag = parts[4]
        o = Order(oid, buy, market, False, price, 0, qty, 0, "open", 0)
        if flag == "post" and self.crosses(o):
            print(f"reject {oid} would trade")
            return
        self.orders[oid] = o
        if flag == "fok" and self.available(o) < qty:
            print(f"killed {oid}")
            o.state = "cancelled"
            return
        self.execute(o)
        if o.qty == 0:
            o.state = "filled"
        elif market or flag == "ioc":
            o.state = "cancelled"
            print(f"expired {oid} {o.qty}")
        else:
            self.add_book(o)
            print(f"open {oid} {o.qty}")

    def enter_stop(self, buy: bool, parts: list[str]):
        oid = parts[1]
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        qty = int(parts[2])
        trig = int(parts[3])
        o = Order(oid, buy, False, True, 0, trig, qty, 0, "pending", 0)
        self.add_stop(o)

    def cancel(self, oid: str):
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state != "open" and o.state != "pending":
            print(f"reject {oid} not active")
            return
        if o.state == "open":
            self.remove_book(o)
        else:
            self.remove_stop(o)
        print(f"cancelled {oid} {o.qty}")
        o.state = "cancelled"

    def reduce_order(self, oid: str, q: int):
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state != "open" and o.state != "pending":
            print(f"reject {oid} not active")
            return
        if q >= o.qty:
            self.cancel(oid)
            return
        if o.state == "open":
            d = self.levels_of(o.buy)
            lv = d[o.price]
            lv.qty -= q
        o.qty -= q
        print(f"reduced {oid} {o.qty}")

    def reprice(self, oid: str, newp: int):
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
        self.remove_book(o)
        o.price = newp
        self.execute(o)
        if o.qty == 0:
            o.state = "filled"
        else:
            self.add_book(o)
            print(f"open {oid} {o.qty}")

    def show(self, oid: str):
        if oid not in self.orders:
            print(f"reject {oid} unknown")
            return
        o = self.orders[oid]
        rem = 0
        if o.state == "open" or o.state == "pending":
            rem = o.qty
        print(f"order {oid} {o.state} filled {o.filled} remaining {rem}")

    def lowest(self, buy: bool, n: int) -> list[int]:
        d = self.levels_of(buy)
        h = self.heap_of(buy)
        got: list[int] = []
        popped: list[int] = []
        while len(h) > 0 and len(got) < n:
            k = heappop(h)
            p = k
            if buy:
                p = -k
            if p in d:
                popped.append(k)
                if len(got) == 0 or got[len(got) - 1] != p:
                    got.append(p)
        for k in popped:
            heappush(h, k)
        return got

    def show_book(self, n: int):
        sells = self.lowest(False, n)
        buys = self.lowest(True, n)
        if len(sells) == 0:
            print("S -")
        i = len(sells) - 1
        while i >= 0:
            p = sells[i]
            lv = self.ls[p]
            print(f"S {p} {lv.qty} {lv.cnt}")
            i -= 1
        if len(buys) == 0:
            print("B -")
        for p in buys:
            lv = self.lb[p]
            print(f"B {p} {lv.qty} {lv.cnt}")

    def show_stats(self):
        if self.ntr == 0:
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        ip = self.notional // self.vol
        r = self.notional % self.vol
        f = (r * 20000 + self.vol) // (2 * self.vol)
        if f >= 10000:
            ip += 1
            f -= 10000
        print(f"trades {self.ntr} volume {self.vol} notional {self.notional} last {self.last} vwap {ip}.{f:04d}")

    def handle(self, line: str):
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "buy":
            self.enter(True, parts)
        elif cmd == "sell":
            self.enter(False, parts)
        elif cmd == "stopbuy":
            self.enter_stop(True, parts)
        elif cmd == "stopsell":
            self.enter_stop(False, parts)
        elif cmd == "cancel":
            self.cancel(parts[1])
        elif cmd == "reduce":
            self.reduce_order(parts[1], int(parts[2]))
        elif cmd == "reprice":
            self.reprice(parts[1], int(parts[2]))
        elif cmd == "order":
            self.show(parts[1])
        elif cmd == "book":
            self.show_book(int(parts[1]))
        elif cmd == "stats":
            self.show_stats()


def main():
    e = Engine()
    for raw in read_lines():
        line = raw.strip()
        if line == "":
            continue
        e.handle(line)
        e.run()
```