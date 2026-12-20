```zepto
class Order:
    oid: str
    buy: bool
    kind: str
    price: int
    qty: int
    filled: int
    state: str
    trigger: int


class Level:
    price: int
    orders: list[Order]


def lower_bound(levels: list[Level], p: int) -> int:
    lo = 0
    hi = len(levels)
    while lo < hi:
        mid = (lo + hi) // 2
        if levels[mid].price < p:
            lo = mid + 1
        else:
            hi = mid
    return lo


def acceptable(inc: Order, price: int) -> bool:
    if inc.kind == "market":
        return True
    if inc.buy:
        return price <= inc.price
    return price >= inc.price


def rest(levels: list[Level], o: Order) -> None:
    i = lower_bound(levels, o.price)
    if i < len(levels) and levels[i].price == o.price:
        levels[i].orders.append(o)
    else:
        levels.insert(i, Level(o.price, [o]))


def unrest(levels: list[Level], o: Order) -> None:
    i = lower_bound(levels, o.price)
    lv = levels[i]
    j = 0
    while not (lv.orders[j] == o):
        j += 1
    lv.orders.pop(j)
    if len(lv.orders) == 0:
        levels.pop(i)


class Engine:
    orders: dict[str, Order] = {}
    sells: list[Level] = []
    buys: list[Level] = []
    pending: list[Order] = []
    ntrades: int = 0
    volume: int = 0
    notional: int = 0
    last: int = 0

    def run_match(self, inc: Order) -> None:
        opp = self.sells if inc.buy else self.buys
        while inc.qty > 0 and len(opp) > 0:
            idx = 0 if inc.buy else len(opp) - 1
            lv = opp[idx]
            if not acceptable(inc, lv.price):
                break
            res = lv.orders[0]
            q = inc.qty
            if res.qty < q:
                q = res.qty
            price = res.price
            bid = ""
            sid = ""
            if inc.buy:
                bid = inc.oid
                sid = res.oid
            else:
                bid = res.oid
                sid = inc.oid
            inc.qty -= q
            inc.filled += q
            res.qty -= q
            res.filled += q
            self.ntrades += 1
            self.volume += q
            self.notional += q * price
            self.last = price
            print(f"trade {bid} {sid} {q} {price}")
            if res.qty == 0:
                res.state = "filled"
                lv.orders.pop(0)
                if len(lv.orders) == 0:
                    opp.pop(idx)

    def has_best(self, inc: Order) -> bool:
        opp = self.sells if inc.buy else self.buys
        if len(opp) == 0:
            return False
        best = opp[0] if inc.buy else opp[len(opp) - 1]
        return acceptable(inc, best.price)

    def available(self, inc: Order) -> int:
        opp = self.sells if inc.buy else self.buys
        total = 0
        if inc.buy:
            i = 0
            while i < len(opp) and acceptable(inc, opp[i].price) and total < inc.qty:
                for o in opp[i].orders:
                    total += o.qty
                i += 1
        else:
            i = len(opp) - 1
            while i >= 0 and acceptable(inc, opp[i].price) and total < inc.qty:
                for o in opp[i].orders:
                    total += o.qty
                i -= 1
        return total

    def enter(self, buy: bool, t: list[str]) -> None:
        oid = t[1]
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        qty = int(t[2])
        kind = "limit"
        price = 0
        flag = ""
        if t[3] == "market":
            kind = "market"
        else:
            price = int(t[3])
            if len(t) > 4:
                flag = t[4]
        o = Order(oid, buy, kind, price, qty, 0, "open", 0)
        if flag == "post" and self.has_best(o):
            print(f"reject {oid} would trade")
            return
        self.orders[oid] = o
        if flag == "fok" and self.available(o) < qty:
            o.state = "cancelled"
            print(f"killed {oid}")
            return
        self.run_match(o)
        if o.qty == 0:
            o.state = "filled"
            return
        if kind == "limit" and (flag == "" or flag == "post"):
            o.state = "open"
            if buy:
                rest(self.buys, o)
            else:
                rest(self.sells, o)
            print(f"open {oid} {o.qty}")
        else:
            o.state = "cancelled"
            print(f"expired {oid} {o.qty}")

    def add_stop(self, buy: bool, t: list[str]) -> None:
        oid = t[1]
        if oid in self.orders:
            print(f"reject {oid} duplicate")
            return
        o = Order(oid, buy, "stop", 0, int(t[2]), 0, "pending", int(t[3]))
        self.orders[oid] = o
        self.pending.append(o)
        print(f"pending {oid}")

    def cancel_order(self, o: Order) -> None:
        if o.state == "open":
            if o.buy:
                unrest(self.buys, o)
            else:
                unrest(self.sells, o)
        else:
            i = 0
            while not (self.pending[i] == o):
                i += 1
            self.pending.pop(i)
        print(f"cancelled {o.oid} {o.qty}")
        o.state = "cancelled"
        o.qty = 0

    def cancel(self, oid: str) -> None:
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state != "open" and o.state != "pending":
            print(f"reject {oid} not active")
            return
        self.cancel_order(o)

    def reduce(self, oid: str, q: int) -> None:
        if oid not in self.orders:
            print(f"reject {oid} not active")
            return
        o = self.orders[oid]
        if o.state != "open" and o.state != "pending":
            print(f"reject {oid} not active")
            return
        if q >= o.qty:
            self.cancel_order(o)
        else:
            o.qty -= q
            print(f"reduced {oid} {o.qty}")

    def reprice(self, oid: str, p: int) -> None:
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
        if o.buy:
            unrest(self.buys, o)
        else:
            unrest(self.sells, o)
        o.price = p
        self.run_match(o)
        if o.qty == 0:
            o.state = "filled"
        else:
            o.state = "open"
            if o.buy:
                rest(self.buys, o)
            else:
                rest(self.sells, o)
            print(f"open {oid} {o.qty}")

    def query(self, oid: str) -> None:
        if oid not in self.orders:
            print(f"reject {oid} unknown")
            return
        o = self.orders[oid]
        r = 0
        if o.state == "open" or o.state == "pending":
            r = o.qty
        print(f"order {oid} {o.state} filled {o.filled} remaining {r}")

    def show_book(self, n: int) -> None:
        sells = self.sells
        m = len(sells)
        if m == 0:
            print("S -")
        else:
            k = n if n < m else m
            i = k - 1
            while i >= 0:
                lv = sells[i]
                total = 0
                for o in lv.orders:
                    total += o.qty
                print(f"S {lv.price} {total} {len(lv.orders)}")
                i -= 1
        buys = self.buys
        m = len(buys)
        if m == 0:
            print("B -")
        else:
            lo = m - n
            if lo < 0:
                lo = 0
            i = m - 1
            while i >= lo:
                lv = buys[i]
                total = 0
                for o in lv.orders:
                    total += o.qty
                print(f"B {lv.price} {total} {len(lv.orders)}")
                i -= 1

    def stats(self) -> None:
        if self.ntrades == 0:
            print("trades 0 volume 0 notional 0 last - vwap -")
            return
        a: big = self.notional
        v: big = self.volume
        num = a * 20000 + v
        den = v * 2
        r = int(num // den)
        ip = r // 10000
        fr = r % 10000
        print(f"trades {self.ntrades} volume {self.volume} notional {self.notional} last {self.last} vwap {ip}.{fr:04d}")

    def trigger_stops(self) -> None:
        while self.ntrades > 0:
            found = -1
            i = 0
            while i < len(self.pending):
                s = self.pending[i]
                hit = False
                if s.buy:
                    hit = self.last >= s.trigger
                else:
                    hit = self.last <= s.trigger
                if hit:
                    found = i
                    break
                i += 1
            if found < 0:
                return
            s = self.pending.pop(found)
            s.kind = "market"
            print(f"triggered {s.oid}")
            self.run_match(s)
            if s.qty == 0:
                s.state = "filled"
            else:
                s.state = "cancelled"
                print(f"expired {s.oid} {s.qty}")


def main():
    e = Engine()
    for line in read_lines():
        t = line.split(" ")
        cmd = t[0]
        if cmd == "buy":
            e.enter(True, t)
        elif cmd == "sell":
            e.enter(False, t)
        elif cmd == "stopbuy":
            e.add_stop(True, t)
        elif cmd == "stopsell":
            e.add_stop(False, t)
        elif cmd == "cancel":
            e.cancel(t[1])
        elif cmd == "reduce":
            e.reduce(t[1], int(t[2]))
        elif cmd == "reprice":
            e.reprice(t[1], int(t[2]))
        elif cmd == "order":
            e.query(t[1])
        elif cmd == "book":
            e.show_book(int(t[1]))
        elif cmd == "stats":
            e.stats()
        e.trigger_stops()
```