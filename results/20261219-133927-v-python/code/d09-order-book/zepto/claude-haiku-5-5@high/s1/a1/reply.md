```zepto
class Order:
    oid: str
    side: str
    price: int
    rem: int
    market: bool = False
    flag: str = ""
    trigger: int = 0
    filled: int = 0
    state: str = "open"


def acceptable(o: Order, price: int) -> bool:
    if o.market:
        return True
    if o.side == "B":
        return price <= o.price
    return price >= o.price


class Engine:
    orders: dict[str, Order] = {}
    sells: list[Order] = []
    buys: list[Order] = []
    pendings: list[Order] = []
    trades: int = 0
    volume: int = 0
    notional: int = 0
    last: int = 0

    def opposite(self, o: Order) -> list[Order]:
        if o.side == "B":
            return self.sells
        return self.buys

    def own(self, o: Order) -> list[Order]:
        if o.side == "B":
            return self.buys
        return self.sells

    def rest(self, o: Order):
        if o.side == "B":
            self.buys.append(o)
        else:
            self.sells.append(o)

    def best_index(self, o: Order) -> int:
        lst = self.opposite(o)
        bi = -1
        for i in range(len(lst)):
            b = lst[i]
            if acceptable(o, b.price):
                if bi < 0:
                    bi = i
                elif o.side == "B" and b.price < lst[bi].price:
                    bi = i
                elif o.side == "S" and b.price > lst[bi].price:
                    bi = i
        return bi

    def available(self, o: Order) -> int:
        total = 0
        for b in self.opposite(o):
            if acceptable(o, b.price):
                total += b.rem
        return total

    def execute(self, o: Order):
        while o.rem > 0:
            lst = self.opposite(o)
            bi = self.best_index(o)
            if bi < 0:
                return
            b = lst[bi]
            q = b.rem
            if o.rem < q:
                q = o.rem
            price = b.price
            if o.side == "B":
                print(f"trade {o.oid} {b.oid} {q} {price}")
            else:
                print(f"trade {b.oid} {o.oid} {q} {price}")
            o.rem -= q
            o.filled += q
            b.rem -= q
            b.filled += q
            self.trades += 1
            self.volume += q
            self.notional += q * price
            self.last = price
            if b.rem == 0:
                b.state = "filled"
                lst.pop(bi)

    def finish_taker(self, o: Order):
        if o.rem > 0:
            o.state = "cancelled"
            print(f"expired {o.oid} {o.rem}")
        else:
            o.state = "filled"

    def dup(self, oid: str) -> bool:
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return True
        return False

    def add_limit(self, oid: str, side: str, qty: int, price: int, flag: str):
        if self.dup(oid):
            return
        o = Order(oid, side, price, qty, flag=flag)
        if flag == "post" and self.best_index(o) >= 0:
            print(f"reject {oid} would trade")
            return
        self.orders[oid] = o
        if flag == "fok" and self.available(o) < qty:
            o.state = "cancelled"
            print(f"killed {oid}")
            return
        self.execute(o)
        if o.rem == 0:
            o.state = "filled"
            return
        if flag == "ioc":
            self.finish_taker(o)
            return
        o.state = "open"
        self.rest(o)
        print(f"open {oid} {o.rem}")

    def add_market(self, oid: str, side: str, qty: int):
        if self.dup(oid):
            return
        o = Order(oid, side, 0, qty, market=True)
        self.orders[oid] = o
        self.execute(o)
        self.finish_taker(o)

    def add_stop(self, oid: str, side: str, qty: int, trig: int):
        if self.dup(oid):
            return
        o = Order(oid, side, 0, qty, trigger=trig, state="pending")
        self.orders[oid] = o
        self.pendings.append(o)
        print(f"pending {oid}")

    def active(self, oid: str) -> bool:
        if oid not in self.orders:
            return False
        st = self.orders[oid].state
        return st == "open" or st == "pending"

    def remove_from(self, lst: list[Order], oid: str):
        for i in range(len(lst)):
            if lst[i].oid == oid:
                lst.pop(i)
                return

    def deactivate(self, o: Order):
        if o.state == "open":
            self.remove_from(self.own(o), o.oid)
        else:
            self.remove_from(self.pendings, o.oid)
        o.state = "cancelled"

    def cancel(self, oid: str):
        if not self.active(oid):
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        rem = o.rem
        self.deactivate(o)
        print(f"cancelled {oid} {rem}")

    def reduce(self, oid: str, qty: int):
        if not self.active(oid):
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if qty >= o.rem:
            self.cancel(oid)
            return
        o.rem -= qty
        print(f"reduced {oid} {o.rem}")

    def reprice(self, oid: str, price: int):
        if not self.active(oid):
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state == "pending":
            print(f"reject {oid} is a stop")
            return
        self.remove_from(self.own(o), oid)
        o.price = price
        o.state = "open"
        self.execute(o)
        if o.rem == 0:
            o.state = "filled"
            return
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

    def book(self, n: int):
        qd: dict[int, int] = {}
        cd: dict[int, int] = {}
        ks: list[int] = []
        for o in self.sells:
            if o.price not in qd:
                qd[o.price] = 0
                cd[o.price] = 0
                ks.append(o.price)
            qd[o.price] += o.rem
            cd[o.price] += 1
        ks.sort()
        m = len(ks)
        if m == 0:
            print("S -")
        else:
            lo = m
            if lo > n:
                lo = n
            i = lo - 1
            while i >= 0:
                p = ks[i]
                print(f"S {p} {qd[p]} {cd[p]}")
                i -= 1

        bqd: dict[int, int] = {}
        bcd: dict[int, int] = {}
        bks: list[int] = []
        for o in self.buys:
            if o.price not in bqd:
                bqd[o.price] = 0
                bcd[o.price] = 0
                bks.append(o.price)
            bqd[o.price] += o.rem
            bcd[o.price] += 1
        bks.sort()
        m2 = len(bks)
        if m2 == 0:
            print("B -")
        else:
            i = m2 - 1
            stop = m2 - n
            if stop < 0:
                stop = 0
            while i >= stop:
                p = bks[i]
                print(f"B {p} {bqd[p]} {bcd[p]}")
                i -= 1

    def stats(self):
        if self.trades == 0:
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        v = big(self.volume)
        r = (big(self.notional) * 20000 + v) // (v * 2)
        R = int(r)
        ip = R // 10000
        fp = R % 10000
        print(f"trades {self.trades} volume {self.volume} notional {self.notional} last {self.last} vwap {ip}.{fp:04d}")

    def triggerable(self, p: Order) -> bool:
        if self.trades == 0:
            return False
        if p.side == "B":
            return self.last >= p.trigger
        return self.last <= p.trigger

    def run_stops(self):
        while True:
            idx = -1
            for i in range(len(self.pendings)):
                if self.triggerable(self.pendings[i]):
                    idx = i
                    break
            if idx < 0:
                return
            p = self.pendings.pop(idx)
            print(f"triggered {p.oid}")
            p.market = True
            p.state = "open"
            self.execute(p)
            self.finish_taker(p)


def main():
    eng = Engine()
    for raw in read_lines():
        line = raw.strip()
        if line == "":
            continue
        t = line.split(" ")
        cmd = t[0]
        if cmd == "buy" or cmd == "sell":
            side = "B"
            if cmd == "sell":
                side = "S"
            qty = int(t[2])
            if t[3] == "market":
                eng.add_market(t[1], side, qty)
            else:
                flag = ""
                if len(t) > 4:
                    flag = t[4]
                eng.add_limit(t[1], side, qty, int(t[3]), flag)
        elif cmd == "stopbuy" or cmd == "stopsell":
            side = "B"
            if cmd == "stopsell":
                side = "S"
            eng.add_stop(t[1], side, int(t[2]), int(t[3]))
        elif cmd == "cancel":
            eng.cancel(t[1])
        elif cmd == "reduce":
            eng.reduce(t[1], int(t[2]))
        elif cmd == "reprice":
            eng.reprice(t[1], int(t[2]))
        elif cmd == "order":
            eng.show(t[1])
        elif cmd == "book":
            eng.book(int(t[1]))
        elif cmd == "stats":
            eng.stats()
        eng.run_stops()
```