import heapq
import sys


class Order:
    __slots__ = ("id", "buy", "price", "left", "filled", "state", "seq", "show", "visible")

    def __init__(self, oid, buy, left, price, seq):
        self.id, self.buy, self.left, self.price, self.seq = oid, buy, left, price, seq
        self.filled = 0
        self.state = "cancelled"
        self.show = None  # iceberg orders: the largest visible quantity
        self.visible = 0

    def refresh(self):
        self.visible = self.left if self.show is None else min(self.show, self.left)


class Side:
    """Price levels (price -> {id: order} in time order) and a heap of prices, best first."""

    def __init__(self, sign):
        self.sign = sign  # +1: lowest price is best (sells), -1: highest (buys)
        self.levels = {}
        self.heap = []

    def add(self, o):
        if o.price not in self.levels:
            self.levels[o.price] = {}
            heapq.heappush(self.heap, self.sign * o.price)
        self.levels[o.price][o.id] = o

    def remove(self, o):
        lv = self.levels[o.price]
        del lv[o.id]
        if not lv:
            del self.levels[o.price]

    def best(self):
        while self.heap:
            p = self.sign * self.heap[0]
            if p in self.levels:
                return p
            heapq.heappop(self.heap)
        return None

    def ordered(self):
        return sorted(self.levels, key=lambda p: self.sign * p)

    def acceptable(self, price, limit):
        return limit is None or self.sign * price <= self.sign * limit


class Engine:
    def __init__(self):
        self.out = []
        self.orders = {}
        self.sells, self.buys = Side(1), Side(-1)
        self.stops = []
        self.last = None
        self.trades = self.volume = self.notional = 0

    def side(self, buy):
        return self.buys if buy else self.sells

    def execute(self, o, limit, rest):
        opp = self.side(not o.buy)
        while o.left:
            p = opp.best()
            if p is None or not opp.acceptable(p, limit):
                break
            m = next(iter(opp.levels[p].values()))
            q = min(o.left, m.visible)
            b, s = (o, m) if o.buy else (m, o)
            self.out.append(f"trade {b.id} {s.id} {q} {p}")
            self.trades += 1
            self.volume += q
            self.notional += q * p
            self.last = p
            for x in (o, m):
                x.left -= q
                x.filled += q
            m.visible -= q
            if not m.left:
                m.state = "filled"
                opp.remove(m)
            elif not m.visible:
                m.refresh()
                opp.levels[p][m.id] = opp.levels[p].pop(m.id)
        if not o.left:
            o.state = "filled"
        elif rest:
            o.state = "open"
            o.price = limit
            o.refresh()
            self.side(o.buy).add(o)
            self.out.append(f"open {o.id} {o.left}")
        else:
            o.state = "cancelled"
            self.out.append(f"expired {o.id} {o.left}")

    def enter(self, buy, oid, qty, price, flag, show=None):
        opp = self.side(not buy)
        if oid in self.orders:
            self.out.append(f"reject {oid} duplicate")
            return
        if flag == "post" and opp.best() is not None and opp.acceptable(opp.best(), price):
            self.out.append(f"reject {oid} would trade")
            return
        o = self.orders[oid] = Order(oid, buy, qty, price, 0)
        o.show = show
        if flag == "fok":
            avail = sum(x.left for p, lv in opp.levels.items() if opp.acceptable(p, price) for x in lv.values())
            if avail < qty:
                self.out.append(f"killed {oid}")
                return
        self.execute(o, price, price is not None and flag != "ioc")

    def run_stops(self):
        while self.last is not None:
            for i, o in enumerate(self.stops):
                if (self.last >= o.price) if o.buy else (self.last <= o.price):
                    del self.stops[i]
                    self.out.append(f"triggered {o.id}")
                    self.execute(o, None, False)
                    break
            else:
                return

    def cancel(self, o):
        self.out.append(f"cancelled {o.id} {o.left}")
        if o.state == "open":
            self.side(o.buy).remove(o)
        else:
            self.stops.remove(o)
        o.state = "cancelled"

    def command(self, t):
        op = t[0]
        out = self.out
        if op in ("buy", "sell"):
            self.enter(op == "buy", t[1], int(t[2]), None if t[3] == "market" else int(t[3]), t[4] if len(t) > 4 else "", int(t[5]) if len(t) > 5 else None)
        elif op in ("stopbuy", "stopsell"):
            if t[1] in self.orders:
                out.append(f"reject {t[1]} duplicate")
            else:
                o = self.orders[t[1]] = Order(t[1], op == "stopbuy", int(t[2]), int(t[3]), 0)
                o.state = "pending"
                self.stops.append(o)
                out.append(f"pending {t[1]}")
        elif op in ("cancel", "reduce", "reprice"):
            o = self.orders.get(t[1])
            if o is None or o.state not in ("open", "pending"):
                out.append(f"reject {t[1]} not active")
            elif op == "cancel" or op == "reduce" and int(t[2]) >= o.left:
                self.cancel(o)
            elif op == "reduce":
                o.left -= int(t[2])
                o.visible = min(o.visible, o.left)
                out.append(f"reduced {o.id} {o.left}")
            elif o.state == "pending":
                out.append(f"reject {o.id} is a stop")
            else:
                self.side(o.buy).remove(o)
                self.execute(o, int(t[2]), True)
        elif op == "order":
            o = self.orders.get(t[1])
            if o is None:
                out.append(f"reject {t[1]} unknown")
            else:
                out.append(f"order {o.id} {o.state} filled {o.filled} remaining {o.left if o.state in ('open', 'pending') else 0}")
        elif op == "book":
            n = int(t[1])
            for name, side in (("S", self.sells), ("B", self.buys)):
                ps = side.ordered()[:n]
                if name == "S":
                    ps.reverse()
                for p in ps:
                    lv = side.levels[p]
                    out.append(f"{name} {p} {sum(o.visible for o in lv.values())} {len(lv)}")
                if not ps:
                    out.append(f"{name} -")
        elif op == "stats":
            last = vwap = "-"
            if self.trades:
                last = self.last
                x = (self.notional * 20000 + self.volume) // (2 * self.volume)
                vwap = f"{x // 10000}.{x % 10000:04d}"
            out.append(f"trades {self.trades} volume {self.volume} notional {self.notional} last {last} vwap {vwap}")
        self.run_stops()


def solve(data: str) -> str:
    e = Engine()
    for line in data.split("\n"):
        t = line.split()
        if t:
            e.command(t)
    return "\n".join(e.out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
