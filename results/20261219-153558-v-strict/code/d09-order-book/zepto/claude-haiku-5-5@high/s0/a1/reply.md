```zepto
import sys
import heapq


class Order:
    id: str
    side: str
    price: int
    qty: int
    filled: int
    seq: int
    state: str
    stop: bool
    trigger: int
    market: bool


class Level:
    q: list[int]
    head: int
    qty: int
    count: int


orders: dict[str, Order] = {}
inbook: dict[int, Order] = {}
levels_s: dict[int, Level] = {}
levels_b: dict[int, Level] = {}
heap_s: list[int] = []
heap_b: list[int] = []
pending: list[Order] = []
seqc: int = 0
ntrades: int = 0
volume: int = 0
notional: int = 0
last: int = 0


def new_seq() -> int:
    global seqc
    seqc += 1
    return seqc


def level_of(o: Order) -> Level:
    if o.side == "buy":
        return levels_b[o.price]
    return levels_s[o.price]


def add_to_book(o: Order) -> None:
    o.seq = new_seq()
    o.state = "open"
    inbook[o.seq] = o
    if o.side == "buy":
        book_d = levels_b
        key = -o.price
        hp = heap_b
    else:
        book_d = levels_s
        key = o.price
        hp = heap_s
    if o.price not in book_d:
        ql: list[int] = []
        book_d[o.price] = Level(ql, 0, 0, 0)
        heapq.heappush(hp, key)
    L = book_d[o.price]
    L.q.append(o.seq)
    L.qty += o.qty
    L.count += 1


def remove_from_book(o: Order) -> None:
    del inbook[o.seq]
    L = level_of(o)
    L.qty -= o.qty
    L.count -= 1
    if L.count == 0:
        if o.side == "buy":
            del levels_b[o.price]
        else:
            del levels_s[o.price]


def best_opp(incoming_buy: bool) -> int:
    if incoming_buy:
        while len(heap_s) > 0 and (heap_s[0] not in levels_s):
            heapq.heappop(heap_s)
        if len(heap_s) > 0:
            return heap_s[0]
        return 0
    else:
        while len(heap_b) > 0 and ((-heap_b[0]) not in levels_b):
            heapq.heappop(heap_b)
        if len(heap_b) > 0:
            return -heap_b[0]
        return 0


def front(L: Level) -> Order:
    while not (L.q[L.head] in inbook):
        L.head += 1
    return inbook[L.q[L.head]]


def available(buy: bool, price: int) -> int:
    total = 0
    if buy:
        for p in levels_s:
            if p <= price:
                total += levels_s[p].qty
    else:
        for p in levels_b:
            if p >= price:
                total += levels_b[p].qty
    return total


def execute(o: Order) -> None:
    global ntrades
    global volume
    global notional
    global last
    buy = o.side == "buy"
    while o.qty > 0:
        p = best_opp(buy)
        if p == 0:
            break
        if not o.market:
            if buy and p > o.price:
                break
            if (not buy) and p < o.price:
                break
        if buy:
            book_d = levels_s
        else:
            book_d = levels_b
        lv = book_d[p]
        r = front(lv)
        q = min(o.qty, r.qty)
        if buy:
            print(f"trade {o.id} {r.id} {q} {p}")
        else:
            print(f"trade {r.id} {o.id} {q} {p}")
        o.qty -= q
        o.filled += q
        r.qty -= q
        r.filled += q
        lv.qty -= q
        ntrades += 1
        volume += q
        notional += q * p
        last = p
        if r.qty == 0:
            r.state = "filled"
            del inbook[r.seq]
            lv.count -= 1
            lv.head += 1
            if lv.count == 0:
                del book_d[p]


def triggerable(o: Order) -> bool:
    if last == 0:
        return False
    if o.side == "buy":
        return last >= o.trigger
    return last <= o.trigger


def run_stops() -> None:
    while True:
        idx = -1
        for i in range(len(pending)):
            if triggerable(pending[i]):
                idx = i
                break
        if idx < 0:
            break
        o = pending.pop(idx)
        print(f"triggered {o.id}")
        execute(o)
        if o.qty > 0:
            print(f"expired {o.id} {o.qty}")
            o.state = "cancelled"
        else:
            o.state = "filled"


def cmd_limit(side: str, oid: str, qty: int, price: int, flag: str) -> None:
    if oid in orders:
        print(f"reject {oid} duplicate")
        return
    buy = side == "buy"
    if flag == "post":
        p = best_opp(buy)
        if p != 0 and ((buy and p <= price) or ((not buy) and p >= price)):
            print(f"reject {oid} would trade")
            return
    o = Order(oid, side, price, qty, 0, 0, "open", False, 0, False)
    orders[oid] = o
    if flag == "fok":
        if available(buy, price) < qty:
            o.state = "cancelled"
            print(f"killed {oid}")
            return
    execute(o)
    if o.qty == 0:
        o.state = "filled"
        return
    if flag == "" or flag == "post":
        add_to_book(o)
        print(f"open {oid} {o.qty}")
    else:
        o.state = "cancelled"
        print(f"expired {oid} {o.qty}")


def cmd_market(side: str, oid: str, qty: int) -> None:
    if oid in orders:
        print(f"reject {oid} duplicate")
        return
    o = Order(oid, side, 0, qty, 0, 0, "open", False, 0, True)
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
    o = Order(oid, side, 0, qty, 0, 0, "pending", True, trig, True)
    orders[oid] = o
    pending.append(o)
    print(f"pending {oid}")


def is_active(oid: str) -> bool:
    if oid not in orders:
        return False
    st = orders[oid].state
    return st == "open" or st == "pending"


def remove_pending(o: Order) -> None:
    for i in range(len(pending)):
        if pending[i] is o:
            pending.pop(i)
            return


def cancel_order(o: Order) -> None:
    rem = o.qty
    if o.state == "open":
        remove_from_book(o)
    else:
        remove_pending(o)
    o.state = "cancelled"
    print(f"cancelled {o.id} {rem}")


def cmd_cancel(oid: str) -> None:
    if not is_active(oid):
        print(f"reject {oid} not active")
        return
    cancel_order(orders[oid])


def cmd_reduce(oid: str, q: int) -> None:
    if not is_active(oid):
        print(f"reject {oid} not active")
        return
    o = orders[oid]
    if q >= o.qty:
        cancel_order(o)
        return
    o.qty -= q
    if o.state == "open":
        L = level_of(o)
        L.qty -= q
    print(f"reduced {oid} {o.qty}")


def cmd_reprice(oid: str, newp: int) -> None:
    if not is_active(oid):
        print(f"reject {oid} not active")
        return
    o = orders[oid]
    if o.state == "pending":
        print(f"reject {oid} is a stop")
        return
    remove_from_book(o)
    o.price = newp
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


def cmd_book(n: int) -> None:
    ks: list[int] = []
    for p in levels_s:
        ks.append(p)
    asc = sorted(ks)
    lo = asc[:n]
    if len(lo) == 0:
        print("S -")
    else:
        for p in reversed(lo):
            L = levels_s[p]
            print(f"S {p} {L.qty} {L.count}")
    kb: list[int] = []
    for p in levels_b:
        kb.append(p)
    desc = sorted(kb, reverse=True)
    hi = desc[:n]
    if len(hi) == 0:
        print("B -")
    else:
        for p in hi:
            L = levels_b[p]
            print(f"B {p} {L.qty} {L.count}")


def cmd_stats() -> None:
    if ntrades == 0:
        print("trades 0 volume 0 notional 0 last - vwap -")
        return
    num = big(notional) * big(20000) + big(volume)
    den = big(2) * big(volume)
    q = int(num // den)
    ip = q // 10000
    fp = q % 10000
    print(f"trades {ntrades} volume {volume} notional {notional} last {last} vwap {ip}.{fp:04d}")


def main() -> None:
    for line in sys.stdin.read().splitlines():
        parts = line.split()
        if len(parts) == 0:
            continue
        cmd = parts[0]
        if cmd == "buy" or cmd == "sell":
            oid = parts[1]
            qty = int(parts[2])
            if parts[3] == "market":
                cmd_market(cmd, oid, qty)
            else:
                price = int(parts[3])
                flag = ""
                if len(parts) > 4:
                    flag = parts[4]
                cmd_limit(cmd, oid, qty, price, flag)
        elif cmd == "stopbuy" or cmd == "stopsell":
            side = "buy"
            if cmd == "stopsell":
                side = "sell"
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