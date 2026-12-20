```zepto
import sys
import heapq


class Order:
    oid: str
    side: str
    price: int
    qty: int
    filled: int
    state: str
    seq: int
    market: bool
    flag: str
    trigger: int


class Level:
    qty: int
    count: int


class Book:
    sign: int
    levels: dict[int, Level]
    queues: dict[int, list[int]]
    heap: list[int]


class Stats:
    seqc: int
    ntrades: int
    volume: int
    notional: int
    lastp: int


sells: Book = Book(1, {}, {}, [])
buys: Book = Book(-1, {}, {}, [])
st: Stats = Stats(0, 0, 0, 0, 0)
orders: dict[str, Order] = {}
bysq: dict[int, Order] = {}
pending: list[Order] = []


def book_of(o: Order) -> Book:
    if o.side == "buy":
        return buys
    return sells


def opp_of(o: Order) -> Book:
    if o.side == "buy":
        return sells
    return buys


def best_price(b: Book) -> int:
    while len(b.heap) > 0:
        p = b.sign * b.heap[0]
        if p in b.levels:
            return p
        heapq.heappop(b.heap)
    return 0


def acceptable_price(o: Order, p: int) -> bool:
    if o.market:
        return True
    if o.side == "buy":
        return p <= o.price
    return p >= o.price


def add_to_book(o: Order) -> None:
    b = book_of(o)
    st.seqc += 1
    o.seq = st.seqc
    bysq[o.seq] = o
    p = o.price
    if p not in b.levels:
        b.levels[p] = Level(0, 0)
        b.queues[p] = []
        heapq.heappush(b.heap, b.sign * p)
    lvl = b.levels[p]
    lvl.qty += o.qty
    lvl.count += 1
    b.queues[p].append(o.seq)
    o.state = "open"


def unlink(o: Order) -> None:
    b = book_of(o)
    p = o.price
    lvl = b.levels[p]
    lvl.qty -= o.qty
    lvl.count -= 1
    del bysq[o.seq]
    if lvl.count == 0:
        del b.levels[p]
        del b.queues[p]


def execute(inc: Order) -> None:
    opp = opp_of(inc)
    while inc.qty > 0:
        p = best_price(opp)
        if p == 0:
            return
        if not acceptable_price(inc, p):
            return
        q = opp.queues[p]
        while q[0] not in bysq:
            q.pop(0)
        maker = bysq[q[0]]
        t = min(inc.qty, maker.qty)
        inc.qty -= t
        inc.filled += t
        maker.qty -= t
        maker.filled += t
        lvl = opp.levels[p]
        lvl.qty -= t
        if inc.side == "buy":
            print(f"trade {inc.oid} {maker.oid} {t} {p}")
        else:
            print(f"trade {maker.oid} {inc.oid} {t} {p}")
        st.ntrades += 1
        st.volume += t
        st.notional += t * p
        st.lastp = p
        if maker.qty == 0:
            unlink(maker)
            maker.state = "filled"


def cmd_limit(side: str, oid: str, qty: int, price: int, flag: str) -> None:
    if oid in orders:
        print(f"reject {oid} duplicate")
        return
    o = Order(oid, side, price, qty, 0, "new", 0, False, flag, 0)
    if flag == "post":
        p = best_price(opp_of(o))
        if p != 0 and acceptable_price(o, p):
            print(f"reject {oid} would trade")
            return
    if flag == "fok":
        total = 0
        for lp, lvl in opp_of(o).levels.items():
            if acceptable_price(o, lp):
                total += lvl.qty
        if total < qty:
            orders[oid] = o
            o.state = "cancelled"
            print(f"killed {oid}")
            return
    orders[oid] = o
    execute(o)
    if o.qty == 0:
        o.state = "filled"
    elif flag == "ioc":
        o.state = "cancelled"
        print(f"expired {oid} {o.qty}")
    else:
        add_to_book(o)
        print(f"open {oid} {o.qty}")


def cmd_market(side: str, oid: str, qty: int) -> None:
    if oid in orders:
        print(f"reject {oid} duplicate")
        return
    o = Order(oid, side, 0, qty, 0, "new", 0, True, "", 0)
    orders[oid] = o
    execute(o)
    if o.qty == 0:
        o.state = "filled"
    else:
        o.state = "cancelled"
        print(f"expired {oid} {o.qty}")


def cmd_stop(side: str, oid: str, qty: int, trig: int) -> None:
    if oid in orders:
        print(f"reject {oid} duplicate")
        return
    o = Order(oid, side, 0, qty, 0, "pending", 0, False, "", trig)
    orders[oid] = o
    pending.append(o)
    print(f"pending {oid}")


def cmd_cancel(oid: str) -> None:
    if oid not in orders:
        print(f"reject {oid} not active")
        return
    o = orders[oid]
    if o.state == "open":
        unlink(o)
        o.state = "cancelled"
        print(f"cancelled {oid} {o.qty}")
    elif o.state == "pending":
        o.state = "cancelled"
        print(f"cancelled {oid} {o.qty}")
    else:
        print(f"reject {oid} not active")


def cmd_reduce(oid: str, q: int) -> None:
    if oid not in orders:
        print(f"reject {oid} not active")
        return
    o = orders[oid]
    if o.state != "open" and o.state != "pending":
        print(f"reject {oid} not active")
        return
    if q >= o.qty:
        cmd_cancel(oid)
        return
    o.qty -= q
    if o.state == "open":
        lvl = book_of(o).levels[o.price]
        lvl.qty -= q
    print(f"reduced {oid} {o.qty}")


def cmd_reprice(oid: str, price: int) -> None:
    if oid not in orders:
        print(f"reject {oid} not active")
        return
    o = orders[oid]
    if o.state != "open" and o.state != "pending":
        print(f"reject {oid} not active")
        return
    if o.state == "pending":
        print(f"reject {oid} is a stop")
        return
    unlink(o)
    o.price = price
    execute(o)
    if o.qty == 0:
        o.state = "filled"
    else:
        add_to_book(o)
        print(f"open {oid} {o.qty}")


def cmd_order(oid: str) -> None:
    if oid not in orders:
        print(f"reject {oid} unknown")
        return
    o = orders[oid]
    r = 0
    if o.state == "open" or o.state == "pending":
        r = o.qty
    print(f"order {oid} {o.state} filled {o.filled} remaining {r}")


def take_levels(b: Book, n: int) -> list[int]:
    res: list[int] = []
    while len(b.heap) > 0 and len(res) < n:
        k = heapq.heappop(b.heap)
        p = b.sign * k
        if p in b.levels:
            if len(res) == 0 or res[len(res) - 1] != p:
                res.append(p)
    for p in res:
        heapq.heappush(b.heap, b.sign * p)
    return res


def cmd_book(n: int) -> None:
    lows = take_levels(sells, n)
    if len(lows) == 0:
        print("S -")
    else:
        i = len(lows) - 1
        while i >= 0:
            p = lows[i]
            lvl = sells.levels[p]
            print(f"S {p} {lvl.qty} {lvl.count}")
            i -= 1
    highs = take_levels(buys, n)
    if len(highs) == 0:
        print("B -")
    else:
        for p in highs:
            lvl = buys.levels[p]
            print(f"B {p} {lvl.qty} {lvl.count}")


def cmd_stats() -> None:
    if st.ntrades == 0:
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    v = st.volume
    x = st.notional
    q = x // v
    r = x % v
    f = (2 * r * 10000 + v) // (2 * v)
    if f >= 10000:
        q += 1
        f = f - 10000
    print(f"trades {st.ntrades} volume {v} notional {x} last {st.lastp} vwap {q}.{f:04d}")


def triggerable(o: Order) -> bool:
    if st.ntrades == 0:
        return False
    if o.side == "buy":
        return st.lastp >= o.trigger
    return st.lastp <= o.trigger


def run_stops() -> None:
    while True:
        if st.ntrades == 0:
            return
        idx = -1
        for i in range(len(pending)):
            o = pending[i]
            if o.state == "pending" and triggerable(o):
                idx = i
                break
        if idx < 0:
            return
        o = pending.pop(idx)
        print(f"triggered {o.oid}")
        o.market = True
        execute(o)
        if o.qty == 0:
            o.state = "filled"
        else:
            o.state = "cancelled"
            print(f"expired {o.oid} {o.qty}")


def main() -> None:
    data = sys.stdin.read()
    for raw in data.splitlines():
        line = raw.strip()
        if line == "":
            continue
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "buy" or cmd == "sell":
            if parts[3] == "market":
                cmd_market(cmd, parts[1], int(parts[2]))
            else:
                flag = ""
                if len(parts) > 4:
                    flag = parts[4]
                cmd_limit(cmd, parts[1], int(parts[2]), int(parts[3]), flag)
        elif cmd == "stopbuy" or cmd == "stopsell":
            side = "buy" if cmd == "stopbuy" else "sell"
            cmd_stop(side, parts[1], int(parts[2]), int(parts[3]))
        elif cmd == "cancel":
            cmd_cancel(parts[1])
        elif cmd == "reduce":
            cmd_reduce(parts[1], int(parts[2]))
        elif cmd == "reprice":
            cmd_reprice(parts[1], int(parts[2]))
        elif cmd == "order":
            cmd_order(parts[1])
        elif cmd == "book":
            cmd_book(int(parts[1]))
        elif cmd == "stats":
            cmd_stats()
        run_stops()


main()
```