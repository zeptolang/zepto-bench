```zepto
import sys
import bisect


class Order:
    oid: str
    buy: bool
    limit: bool
    price: int
    qty: int
    filled: int
    state: str
    seq: int
    stop: bool
    trigger: int


class Level:
    price: int = 0
    qty: int = 0
    orders: list[Order] = []


class Side:
    levels: dict[int, Level] = {}
    prices: list[int] = []


class Eng:
    seq: int = 0
    trades: int = 0
    volume: int = 0
    notional: int = 0
    last: int = 0


bids: Side = Side()
asks: Side = Side()
orders: dict[str, Order] = {}
pending: list[Order] = []
eng: Eng = Eng()


def own_side(buy: bool) -> Side:
    if buy:
        return bids
    return asks


def opp_side(buy: bool) -> Side:
    if buy:
        return asks
    return bids


def best_price(buy: bool) -> int:
    # incoming buy: best opposite is the lowest ask; incoming sell: highest bid
    if buy:
        return asks.prices[0]
    return bids.prices[len(bids.prices) - 1]


def acceptable(o: Order, price: int) -> bool:
    if not o.limit:
        return True
    if o.buy:
        return price <= o.price
    return price >= o.price


def active(o: Order) -> bool:
    return o.state == "open" or o.state == "pending"


def add_to_book(o: Order) -> None:
    s = own_side(o.buy)
    if o.price in s.levels:
        lv = s.levels[o.price]
    else:
        lv = Level()
        lv.price = o.price
        s.levels[o.price] = lv
        bisect.insort(s.prices, o.price)
    lv.orders.append(o)
    lv.qty += o.qty
    eng.seq += 1
    o.seq = eng.seq
    o.state = "open"


def drop_level(s: Side, p: int) -> None:
    s.levels.pop(p)
    idx = bisect.bisect_left(s.prices, p)
    s.prices.pop(idx)


def remove_from_book(o: Order) -> None:
    s = own_side(o.buy)
    lv = s.levels[o.price]
    for i in range(len(lv.orders)):
        if lv.orders[i] is o:
            lv.orders.pop(i)
            break
    lv.qty -= o.qty
    if len(lv.orders) == 0:
        drop_level(s, o.price)


def available(o: Order) -> int:
    total = 0
    if o.buy:
        for i in range(len(asks.prices)):
            p = asks.prices[i]
            if not acceptable(o, p):
                break
            total += asks.levels[p].qty
    else:
        for i in range(len(bids.prices) - 1, -1, -1):
            p = bids.prices[i]
            if not acceptable(o, p):
                break
            total += bids.levels[p].qty
    return total


def would_trade(o: Order) -> bool:
    opp = opp_side(o.buy)
    if len(opp.prices) == 0:
        return False
    return acceptable(o, best_price(o.buy))


def execute(inc: Order) -> None:
    opp = opp_side(inc.buy)
    while inc.qty > 0 and len(opp.prices) > 0:
        p = best_price(inc.buy)
        if not acceptable(inc, p):
            break
        lv = opp.levels[p]
        r = lv.orders[0]
        q = min(inc.qty, r.qty)
        inc.qty -= q
        inc.filled += q
        r.qty -= q
        r.filled += q
        lv.qty -= q
        eng.trades += 1
        eng.volume += q
        eng.notional += q * p
        eng.last = p
        if inc.buy:
            print(f"trade {inc.oid} {r.oid} {q} {p}")
        else:
            print(f"trade {r.oid} {inc.oid} {q} {p}")
        if r.qty == 0:
            r.state = "filled"
            lv.orders.pop(0)
            if len(lv.orders) == 0:
                drop_level(opp, p)


def submit(o: Order, flag: str) -> None:
    if o.oid in orders:
        print(f"reject {o.oid} duplicate")
        return
    if flag == "post" and would_trade(o):
        print(f"reject {o.oid} would trade")
        return
    orders[o.oid] = o
    if flag == "fok" and available(o) < o.qty:
        o.state = "cancelled"
        print(f"killed {o.oid}")
        return
    execute(o)
    if o.qty == 0:
        o.state = "filled"
        return
    if o.limit and (flag == "" or flag == "post"):
        add_to_book(o)
        print(f"open {o.oid} {o.qty}")
    else:
        o.state = "cancelled"
        print(f"expired {o.oid} {o.qty}")


def submit_stop(oid: str, buy: bool, qty: int, trig: int) -> None:
    if oid in orders:
        print(f"reject {oid} duplicate")
        return
    eng.seq += 1
    o = Order(oid, buy, False, 0, qty, 0, "pending", eng.seq, True, trig)
    orders[oid] = o
    pending.append(o)
    print(f"pending {oid}")


def remove_pending(o: Order) -> None:
    for i in range(len(pending)):
        if pending[i] is o:
            pending.pop(i)
            return


def cancel_order(o: Order) -> None:
    if o.state == "pending":
        remove_pending(o)
    else:
        remove_from_book(o)
    rem = o.qty
    o.state = "cancelled"
    print(f"cancelled {o.oid} {rem}")


def run_triggers() -> None:
    while True:
        idx = -1
        if eng.trades > 0:
            for i in range(len(pending)):
                o = pending[i]
                if o.buy:
                    if eng.last >= o.trigger:
                        idx = i
                        break
                else:
                    if eng.last <= o.trigger:
                        idx = i
                        break
        if idx < 0:
            return
        o = pending.pop(idx)
        print(f"triggered {o.oid}")
        execute(o)
        if o.qty == 0:
            o.state = "filled"
        else:
            o.state = "cancelled"
            print(f"expired {o.oid} {o.qty}")


def print_book(n: int) -> None:
    s = asks
    L = len(s.prices)
    if L == 0:
        print("S -")
    else:
        k = min(n, L)
        for i in range(k - 1, -1, -1):
            p = s.prices[i]
            lv = s.levels[p]
            print(f"S {p} {lv.qty} {len(lv.orders)}")
    b = bids
    M = len(b.prices)
    if M == 0:
        print("B -")
    else:
        lo = max(0, M - n)
        for i in range(M - 1, lo - 1, -1):
            p = b.prices[i]
            lv = b.levels[p]
            print(f"B {p} {lv.qty} {len(lv.orders)}")


def print_stats() -> None:
    if eng.trades == 0:
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    v = eng.volume
    x = eng.notional
    ip = x // v
    r = x % v
    f = (r * 20000 + v) // (2 * v)
    if f == 10000:
        ip += 1
        f = 0
    print(f"trades {eng.trades} volume {v} notional {x} last {eng.last} vwap {ip}.{f:04d}")


def handle(line: str) -> None:
    parts = line.split()
    if len(parts) == 0:
        return
    cmd = parts[0]
    if cmd == "buy" or cmd == "sell":
        buy = cmd == "buy"
        qty = int(parts[2])
        if parts[3] == "market":
            mo = Order(parts[1], buy, False, 0, qty, 0, "open", 0, False, 0)
            submit(mo, "")
        else:
            flag = ""
            if len(parts) > 4:
                flag = parts[4]
            lo = Order(parts[1], buy, True, int(parts[3]), qty, 0, "open", 0, False, 0)
            submit(lo, flag)
    elif cmd == "stopbuy" or cmd == "stopsell":
        submit_stop(parts[1], cmd == "stopbuy", int(parts[2]), int(parts[3]))
    elif cmd == "cancel":
        oid = parts[1]
        if oid in orders and active(orders[oid]):
            cancel_order(orders[oid])
        else:
            print(f"reject {oid} not active")
    elif cmd == "reduce":
        oid = parts[1]
        d = int(parts[2])
        if oid not in orders or not active(orders[oid]):
            print(f"reject {oid} not active")
        else:
            o = orders[oid]
            if d >= o.qty:
                cancel_order(o)
            else:
                if o.state == "open":
                    lv = own_side(o.buy).levels[o.price]
                    lv.qty -= d
                o.qty -= d
                print(f"reduced {oid} {o.qty}")
    elif cmd == "reprice":
        oid = parts[1]
        newp = int(parts[2])
        if oid not in orders or not active(orders[oid]):
            print(f"reject {oid} not active")
        elif orders[oid].state == "pending":
            print(f"reject {oid} is a stop")
        else:
            o = orders[oid]
            remove_from_book(o)
            o.price = newp
            o.limit = True
            execute(o)
            if o.qty == 0:
                o.state = "filled"
            else:
                add_to_book(o)
                print(f"open {oid} {o.qty}")
    elif cmd == "order":
        oid = parts[1]
        if oid not in orders:
            print(f"reject {oid} unknown")
        else:
            o = orders[oid]
            r = 0
            if active(o):
                r = o.qty
            print(f"order {oid} {o.state} filled {o.filled} remaining {r}")
    elif cmd == "book":
        print_book(int(parts[1]))
    elif cmd == "stats":
        print_stats()


def main() -> None:
    lines = sys.stdin.read().splitlines()
    for line in lines:
        handle(line)
        run_triggers()


main()
```