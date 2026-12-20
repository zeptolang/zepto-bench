```zepto
class Order:
    oid: str
    side: str
    kind: str
    price: int
    rem: int
    filled: int
    state: str

class Engine:
    orders: dict[str, Order] = {}
    buyq: dict[int, list[str]] = {}
    sellq: dict[int, list[str]] = {}
    buyh: list[int] = []
    sellh: list[int] = []
    pending: list[str] = []
    trades: int = 0
    volume: int = 0
    notional: big = big(0)
    last: int = 0

    def best(self, side: str) -> int:
        if side == "sell":
            h = self.sellh
            while len(h) > 0 and (h[0] not in self.sellq):
                heappop(h)
            if len(h) == 0:
                return 0
            return h[0]
        h = self.buyh
        while len(h) > 0 and ((-h[0]) not in self.buyq):
            heappop(h)
        if len(h) == 0:
            return 0
        return -h[0]

    def rest(self, o: Order):
        if o.side == "buy":
            if o.price not in self.buyq:
                self.buyq[o.price] = []
                heappush(self.buyh, -o.price)
            self.buyq[o.price].append(o.oid)
        else:
            if o.price not in self.sellq:
                self.sellq[o.price] = []
                heappush(self.sellh, o.price)
            self.sellq[o.price].append(o.oid)

    def unrest(self, o: Order):
        if o.side == "buy":
            lst = self.buyq[o.price]
            lst.remove(o.oid)
            if len(lst) == 0:
                self.buyq.pop(o.price)
        else:
            lst = self.sellq[o.price]
            lst.remove(o.oid)
            if len(lst) == 0:
                self.sellq.pop(o.price)

    def crosses(self, o: Order, bp: int) -> bool:
        if o.kind != "limit":
            return True
        if o.side == "buy":
            return bp <= o.price
        return bp >= o.price

    def report(self, buyid: str, sellid: str, t: int, price: int):
        print(f"trade {buyid} {sellid} {t} {price}")
        self.trades = self.trades + 1
        self.volume = self.volume + t
        self.notional = self.notional + big(t) * big(price)
        self.last = price

    def execute(self, o: Order):
        while o.rem > 0:
            bp = 0
            if o.side == "buy":
                bp = self.best("sell")
            else:
                bp = self.best("buy")
            if bp == 0:
                return
            if not self.crosses(o, bp):
                return
            t = o.rem
            if o.side == "buy":
                q = self.sellq[bp]
            else:
                q = self.buyq[bp]
            h = self.orders[q[0]]
            if h.rem < t:
                t = h.rem
            o.rem = o.rem - t
            o.filled = o.filled + t
            h.rem = h.rem - t
            h.filled = h.filled + t
            if o.side == "buy":
                self.report(o.oid, h.oid, t, bp)
            else:
                self.report(h.oid, o.oid, t, bp)
            if h.rem == 0:
                h.state = "filled"
                q.pop(0)
                if len(q) == 0:
                    if o.side == "buy":
                        self.sellq.pop(bp)
                    else:
                        self.buyq.pop(bp)

    def avail(self, o: Order) -> int:
        total = 0
        if o.side == "buy":
            for p in self.sellq:
                if self.crosses(o, p):
                    for oid in self.sellq[p]:
                        total = total + self.orders[oid].rem
        else:
            for p in self.buyq:
                if self.crosses(o, p):
                    for oid in self.buyq[p]:
                        total = total + self.orders[oid].rem
        return total

    def finish_market(self, o: Order):
        if o.rem > 0:
            print(f"expired {o.oid} {o.rem}")
            o.state = "cancelled"
            o.rem = 0
        else:
            o.state = "filled"

    def run_stops(self):
        while self.trades > 0:
            found = ""
            for pid in self.pending:
                s = self.orders[pid]
                if s.side == "buy":
                    if self.last >= s.price:
                        found = pid
                        break
                else:
                    if self.last <= s.price:
                        found = pid
                        break
            if found == "":
                return
            self.pending.remove(found)
            st = self.orders[found]
            print(f"triggered {found}")
            st.kind = "market"
            self.execute(st)
            self.finish_market(st)

    def is_active(self, oid: str) -> bool:
        if oid not in self.orders:
            return False
        s = self.orders[oid].state
        return s == "open" or s == "pending"

    def cancel_order(self, o: Order):
        if o.state == "open":
            self.unrest(o)
        else:
            self.pending.remove(o.oid)
        print(f"cancelled {o.oid} {o.rem}")
        o.state = "cancelled"
        o.rem = 0

    def enter(self, toks: list[str], side: str):
        oid = toks[1]
        qty = int(toks[2])
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        if toks[3] == "market":
            m = Order(oid, side, "market", 0, qty, 0, "open")
            self.orders[oid] = m
            self.execute(m)
            self.finish_market(m)
            return
        price = int(toks[3])
        flag = ""
        if len(toks) > 4:
            flag = toks[4]
        o = Order(oid, side, "limit", price, qty, 0, "open")
        if flag == "post":
            opp = "sell"
            if side == "sell":
                opp = "buy"
            bp = self.best(opp)
            if bp != 0 and self.crosses(o, bp):
                print(f"reject {oid} would trade")
                return
        if flag == "fok":
            if self.avail(o) < qty:
                print(f"killed {oid}")
                o.state = "cancelled"
                o.rem = 0
                self.orders[oid] = o
                return
        self.orders[oid] = o
        self.execute(o)
        if o.rem == 0:
            o.state = "filled"
            return
        if flag == "ioc":
            print(f"expired {oid} {o.rem}")
            o.state = "cancelled"
            o.rem = 0
            return
        self.rest(o)
        print(f"open {oid} {o.rem}")

    def enter_stop(self, toks: list[str], side: str):
        oid = toks[1]
        qty = int(toks[2])
        trig = int(toks[3])
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        o = Order(oid, side, "stop", trig, qty, 0, "pending")
        self.orders[oid] = o
        self.pending.append(oid)
        print(f"pending {oid}")

    def reprice(self, oid: str, newp: int):
        if not self.is_active(oid):
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state == "pending":
            print(f"reject {oid} is a stop")
            return
        self.unrest(o)
        o.price = newp
        self.execute(o)
        if o.rem == 0:
            o.state = "filled"
        else:
            self.rest(o)
            print(f"open {oid} {o.rem}")

    def show(self, oid: str):
        if oid not in self.orders:
            print(f"reject {oid} unknown")
            return
        o = self.orders[oid]
        r = 0
        if o.state == "open" or o.state == "pending":
            r = o.rem
        print(f"order {oid} {o.state} filled {o.filled} remaining {r}")

    def level_line(self, side: str, q: dict[int, list[str]], p: int) -> str:
        total = 0
        lst = q[p]
        for oid in lst:
            total = total + self.orders[oid].rem
        return f"{side} {p} {total} {len(lst)}"

    def book(self, n: int):
        ps: list[int] = []
        for p in self.sellq:
            ps.append(p)
        ps = sorted(ps)
        if len(ps) == 0:
            print("S -")
        else:
            for p in sorted(ps[:n], reverse=True):
                print(self.level_line("S", self.sellq, p))
        bs: list[int] = []
        for p in self.buyq:
            bs.append(p)
        if len(bs) == 0:
            print("B -")
        else:
            bs = sorted(bs, reverse=True)
            for p in bs[:n]:
                print(self.level_line("B", self.buyq, p))

    def stats(self):
        if self.trades == 0:
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        v = big(self.volume)
        n = (self.notional * 20000 + v) // (v * 2)
        ip = int(n // 10000)
        fr = int(n % 10000)
        print(f"trades {self.trades} volume {self.volume} notional {self.notional} last {self.last} vwap {ip}.{fr:04d}")

    def process(self, line: str):
        toks = line.split(" ")
        cmd = toks[0]
        if cmd == "buy":
            self.enter(toks, "buy")
        elif cmd == "sell":
            self.enter(toks, "sell")
        elif cmd == "stopbuy":
            self.enter_stop(toks, "buy")
        elif cmd == "stopsell":
            self.enter_stop(toks, "sell")
        elif cmd == "cancel":
            oid = toks[1]
            if self.is_active(oid):
                self.cancel_order(self.orders[oid])
            else:
                print(f"reject {oid} not active")
        elif cmd == "reduce":
            oid = toks[1]
            qty = int(toks[2])
            if self.is_active(oid):
                o = self.orders[oid]
                if qty >= o.rem:
                    self.cancel_order(o)
                else:
                    o.rem = o.rem - qty
                    print(f"reduced {oid} {o.rem}")
            else:
                print(f"reject {oid} not active")
        elif cmd == "reprice":
            self.reprice(toks[1], int(toks[2]))
        elif cmd == "order":
            self.show(toks[1])
        elif cmd == "book":
            self.book(int(toks[1]))
        elif cmd == "stats":
            self.stats()

def main():
    e = Engine()
    for raw in read_lines():
        line = raw.strip()
        if line == "":
            continue
        e.process(line)
        e.run_stops()

main()
```