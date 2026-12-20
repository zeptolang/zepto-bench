```zepto
class Order:
    oid: str
    side: str
    rem: int
    price: int
    market: bool = False
    state: str = "open"
    filled: int = 0
    trigger: int = 0


def print_levels(lst: list[Order], n: int, tag: str, desc: bool) -> None:
    lq: dict[int, int] = {}
    lc: dict[int, int] = {}
    for o in lst:
        lq[o.price] = lq.get(o.price, 0) + o.rem
        lc[o.price] = lc.get(o.price, 0) + 1
    ps = sorted(lq.keys(), reverse=desc)
    if len(ps) == 0:
        print(f"{tag} -")
        return
    top = ps[:n]
    if not desc:
        top.reverse()
    for p in top:
        print(f"{tag} {p} {lq[p]} {lc[p]}")


class Engine:
    orders: dict[str, Order] = {}
    sells: list[Order] = []
    buys: list[Order] = []
    pending: list[Order] = []
    ntrades: int = 0
    volume: int = 0
    notional: big = big(0)
    last: int = 0

    def accepts(self, inc: Order, o: Order) -> bool:
        if inc.market:
            return True
        if inc.side == "buy":
            return o.price <= inc.price
        return o.price >= inc.price

    def opposite(self, inc: Order) -> list[Order]:
        if inc.side == "buy":
            return self.sells
        return self.buys

    def best_index(self, inc: Order) -> int:
        lst = self.opposite(inc)
        bi = -1
        for i in range(len(lst)):
            o = lst[i]
            if self.accepts(inc, o):
                if bi < 0:
                    bi = i
                elif inc.side == "buy":
                    if o.price < lst[bi].price:
                        bi = i
                elif o.price > lst[bi].price:
                    bi = i
        return bi

    def available(self, inc: Order) -> int:
        total = 0
        for o in self.opposite(inc):
            if self.accepts(inc, o):
                total += o.rem
        return total

    def unbook(self, o: Order) -> None:
        if o.side == "buy":
            self.buys.remove(o)
        else:
            self.sells.remove(o)

    def rest(self, o: Order) -> None:
        if o.side == "buy":
            self.buys.append(o)
        else:
            self.sells.append(o)

    def fill(self, inc: Order, res: Order) -> None:
        q = inc.rem
        if res.rem < q:
            q = res.rem
        price = res.price
        if inc.side == "buy":
            print(f"trade {inc.oid} {res.oid} {q} {price}")
        else:
            print(f"trade {res.oid} {inc.oid} {q} {price}")
        inc.rem -= q
        inc.filled += q
        res.rem -= q
        res.filled += q
        if res.rem == 0:
            res.state = "filled"
            self.unbook(res)
        self.ntrades += 1
        self.volume += q
        self.notional = self.notional + big(q) * big(price)
        self.last = price

    def run(self, inc: Order) -> None:
        while inc.rem > 0:
            bi = self.best_index(inc)
            if bi < 0:
                return
            self.fill(inc, self.opposite(inc)[bi])

    def submit(self, oid: str, side: str, qty: int, price: int, market: bool, flag: str) -> None:
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        inc = Order(oid=oid, side=side, rem=qty, price=price, market=market)
        if flag == "post" and self.best_index(inc) >= 0:
            print(f"reject {oid} would trade")
            return
        self.orders[oid] = inc
        if flag == "fok" and self.available(inc) < qty:
            inc.state = "cancelled"
            print(f"killed {oid}")
            return
        self.run(inc)
        if inc.rem == 0:
            inc.state = "filled"
            return
        if market or flag == "ioc":
            inc.state = "cancelled"
            print(f"expired {oid} {inc.rem}")
            return
        inc.state = "open"
        self.rest(inc)
        print(f"open {oid} {inc.rem}")

    def submit_stop(self, oid: str, side: str, qty: int, trigger: int) -> None:
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        o = Order(oid=oid, side=side, rem=qty, price=0, market=False, state="pending", trigger=trigger)
        self.orders[oid] = o
        self.pending.append(o)
        print(f"pending {oid}")

    def check_stops(self) -> None:
        while True:
            if self.ntrades == 0:
                return
            idx = -1
            for i in range(len(self.pending)):
                p = self.pending[i]
                ok = False
                if p.side == "buy":
                    ok = self.last >= p.trigger
                else:
                    ok = self.last <= p.trigger
                if ok:
                    idx = i
                    break
            if idx < 0:
                return
            s = self.pending.pop(idx)
            print(f"triggered {s.oid}")
            s.market = True
            s.state = "open"
            self.run(s)
            if s.rem == 0:
                s.state = "filled"
            else:
                s.state = "cancelled"
                print(f"expired {s.oid} {s.rem}")

    def cancel(self, oid: str) -> None:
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
        print(f"cancelled {oid} {o.rem}")

    def reduce(self, oid: str, qty: int) -> None:
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state != "open" and o.state != "pending":
            print(f"reject {oid} not active")
            return
        if qty >= o.rem:
            self.cancel(oid)
            return
        o.rem -= qty
        print(f"reduced {oid} {o.rem}")

    def reprice(self, oid: str, price: int) -> None:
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
        o.market = False
        o.state = "open"
        self.run(o)
        if o.rem == 0:
            o.state = "filled"
            return
        self.rest(o)
        print(f"open {oid} {o.rem}")

    def show(self, oid: str) -> None:
        if oid not in self.orders:
            print(f"reject {oid} unknown")
            return
        o = self.orders[oid]
        r = 0
        if o.state == "open" or o.state == "pending":
            r = o.rem
        print(f"order {oid} {o.state} filled {o.filled} remaining {r}")

    def book(self, n: int) -> None:
        print_levels(self.sells, n, "S", False)
        print_levels(self.buys, n, "B", True)

    def stats(self) -> None:
        if self.ntrades == 0:
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        num = self.notional * 10000
        den = big(2 * self.volume)
        q = (num * 2 + self.volume) // den
        ip = int(q // 10000)
        frac = int(q % 10000)
        print(f"trades {self.ntrades} volume {self.volume} notional {self.notional} last {self.last} vwap {ip}.{frac:04d}")


def main():
    eng = Engine()
    lines = read_lines()
    for line in lines:
        s = line.strip()
        if s == "":
            continue
        t = s.split(" ")
        cmd = t[0]
        if cmd == "buy" or cmd == "sell":
            oid = t[1]
            qty = int(t[2])
            if t[3] == "market":
                eng.submit(oid, cmd, qty, 0, True, "")
            else:
                price = int(t[3])
                flag = ""
                if len(t) > 4:
                    flag = t[4]
                eng.submit(oid, cmd, qty, price, False, flag)
        elif cmd == "stopbuy" or cmd == "stopsell":
            side = "buy" if cmd == "stopbuy" else "sell"
            eng.submit_stop(t[1], side, int(t[2]), int(t[3]))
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
        eng.check_stops()
```