```python
import sys
import bisect
from collections import deque

INF = 1 << 62
SIZE = 1 << 15

orders = {}
books = {'B': {}, 'S': {}}
prices = {'B': [], 'S': []}
stop_list = []
stats = {'T': 0, 'V': 0, 'X': 0, 'last': None}

mt = [INF] * (2 * SIZE)   # min tree over stopbuy triggers
xt = [-1] * (2 * SIZE)    # max tree over stopsell triggers


class Order:
    def __init__(self, oid, side, price, rem):
        self.id = oid
        self.side = side
        self.price = price
        self.rem = rem
        self.filled = 0
        self.state = None
        self.is_stop = False
        self.sid = -1


class Level:
    def __init__(self):
        self.orders = deque()
        self.qty = 0


def add_level(side, price):
    lvl = Level()
    books[side][price] = lvl
    bisect.insort(prices[side], price)
    return lvl


def del_level(side, price):
    del books[side][price]
    pl = prices[side]
    i = bisect.bisect_left(pl, price)
    del pl[i]


def add_to_book(o):
    lvl = books[o.side].get(o.price)
    if lvl is None:
        lvl = add_level(o.side, o.price)
    lvl.orders.append(o)
    lvl.qty += o.rem
    o.state = 'open'


def remove_from_book(o):
    lvl = books[o.side][o.price]
    lvl.orders.remove(o)
    lvl.qty -= o.rem
    if not lvl.orders:
        del_level(o.side, o.price)


def match(inc, out):
    opp = 'S' if inc.side == 'B' else 'B'
    lv = books[opp]
    pl = prices[opp]
    while inc.rem > 0 and pl:
        best = pl[0] if opp == 'S' else pl[-1]
        if inc.price is not None:
            if inc.side == 'B':
                if best > inc.price:
                    break
            else:
                if best < inc.price:
                    break
        lvl = lv[best]
        r = lvl.orders[0]
        q = min(inc.rem, r.rem)
        inc.rem -= q
        r.rem -= q
        lvl.qty -= q
        inc.filled += q
        r.filled += q
        if inc.side == 'B':
            bid_id, ask_id = inc.id, r.id
        else:
            bid_id, ask_id = r.id, inc.id
        out.append(f"trade {bid_id} {ask_id} {q} {best}")
        stats['T'] += 1
        stats['V'] += q
        stats['X'] += q * best
        stats['last'] = best
        if r.rem == 0:
            r.state = 'filled'
            lvl.orders.popleft()
            if not lvl.orders:
                del_level(opp, best)


def set_min(i, v):
    p = i + SIZE
    mt[p] = v
    p >>= 1
    while p:
        mt[p] = min(mt[2 * p], mt[2 * p + 1])
        p >>= 1


def set_max(i, v):
    p = i + SIZE
    xt[p] = v
    p >>= 1
    while p:
        xt[p] = max(xt[2 * p], xt[2 * p + 1])
        p >>= 1


def first_le(L):
    if mt[1] > L:
        return -1
    p = 1
    while p < SIZE:
        p = 2 * p if mt[2 * p] <= L else 2 * p + 1
    return p - SIZE


def first_ge(L):
    if xt[1] < L:
        return -1
    p = 1
    while p < SIZE:
        p = 2 * p if xt[2 * p] >= L else 2 * p + 1
    return p - SIZE


def acceptable(side, price, best):
    if side == 'B':
        return best <= price
    return best >= price


def avail(side, price, qty):
    total = 0
    if side == 'B':
        for best in prices['S']:
            if best > price:
                break
            total += books['S'][best].qty
            if total >= qty:
                break
    else:
        for best in reversed(prices['B']):
            if best < price:
                break
            total += books['B'][best].qty
            if total >= qty:
                break
    return total


def cmd_limit(t, out):
    oid = t[1]
    if oid in orders:
        out.append(f"reject {oid} duplicate")
        return
    side = 'B' if t[0] == 'buy' else 'S'
    qty = int(t[2])
    if t[3] == 'market':
        price = None
        flag = None
    else:
        price = int(t[3])
        flag = t[4] if len(t) > 4 else None
    opp = 'S' if side == 'B' else 'B'
    if flag == 'post':
        pl = prices[opp]
        if pl:
            best = pl[0] if opp == 'S' else pl[-1]
            if acceptable(side, price, best):
                out.append(f"reject {oid} would trade")
                return
    if flag == 'fok':
        if avail(side, price, qty) < qty:
            o = Order(oid, side, price, qty)
            o.state = 'cancelled'
            o.rem = 0
            orders[oid] = o
            out.append(f"killed {oid}")
            return
    o = Order(oid, side, price, qty)
    orders[oid] = o
    match(o, out)
    if o.rem > 0:
        if price is not None and flag in (None, 'post'):
            add_to_book(o)
            out.append(f"open {oid} {o.rem}")
        else:
            o.state = 'cancelled'
            out.append(f"expired {oid} {o.rem}")
    else:
        o.state = 'filled'


def cmd_stop(t, out):
    oid = t[1]
    if oid in orders:
        out.append(f"reject {oid} duplicate")
        return
    side = 'B' if t[0] == 'stopbuy' else 'S'
    qty = int(t[2])
    trig = int(t[3])
    o = Order(oid, side, None, qty)
    o.is_stop = True
    o.state = 'pending'
    o.sid = len(stop_list)
    stop_list.append(o)
    orders[oid] = o
    if side == 'B':
        set_min(o.sid, trig)
    else:
        set_max(o.sid, trig)
    out.append(f"pending {oid}")


def remove_pending_tree(o):
    if o.side == 'B':
        set_min(o.sid, INF)
    else:
        set_max(o.sid, -1)


def do_cancel(o, out):
    rem = o.rem
    if o.state == 'open':
        remove_from_book(o)
    else:
        remove_pending_tree(o)
    o.state = 'cancelled'
    o.rem = 0
    out.append(f"cancelled {o.id} {rem}")


def cmd_cancel(t, out):
    oid = t[1]
    o = orders.get(oid)
    if o is None or o.state not in ('open', 'pending'):
        out.append(f"reject {oid} not active")
        return
    do_cancel(o, out)


def cmd_reduce(t, out):
    oid = t[1]
    q = int(t[2])
    o = orders.get(oid)
    if o is None or o.state not in ('open', 'pending'):
        out.append(f"reject {oid} not active")
        return
    if q >= o.rem:
        do_cancel(o, out)
        return
    o.rem -= q
    if o.state == 'open':
        books[o.side][o.price].qty -= q
    out.append(f"reduced {oid} {o.rem}")


def cmd_reprice(t, out):
    oid = t[1]
    newp = int(t[2])
    o = orders.get(oid)
    if o is None or o.state not in ('open', 'pending'):
        out.append(f"reject {oid} not active")
        return
    if o.state == 'pending':
        out.append(f"reject {oid} is a stop")
        return
    remove_from_book(o)
    o.price = newp
    match(o, out)
    if o.rem > 0:
        add_to_book(o)
        out.append(f"open {oid} {o.rem}")
    else:
        o.state = 'filled'


def cmd_order(t, out):
    oid = t[1]
    o = orders.get(oid)
    if o is None:
        out.append(f"reject {oid} unknown")
        return
    R = o.rem if o.state in ('open', 'pending') else 0
    out.append(f"order {oid} {o.state} filled {o.filled} remaining {R}")


def cmd_book(t, out):
    N = int(t[1])
    sells = prices['S'][:N]
    if sells:
        for p in reversed(sells):
            lvl = books['S'][p]
            out.append(f"S {p} {lvl.qty} {len(lvl.orders)}")
    else:
        out.append("S -")
    bl = prices['B']
    buys = bl[-N:] if bl else []
    if buys:
        for p in reversed(buys):
            lvl = books['B'][p]
            out.append(f"B {p} {lvl.qty} {len(lvl.orders)}")
    else:
        out.append("B -")


def cmd_stats(out):
    T = stats['T']
    V = stats['V']
    X = stats['X']
    if T == 0:
        out.append("trades 0 volume 0 notional 0 last - vwap -")
        return
    L = stats['last']
    num = X * 10000
    q = (2 * num + V) // (2 * V)
    vwap = f"{q // 10000}.{q % 10000:04d}"
    out.append(f"trades {T} volume {V} notional {X} last {L} vwap {vwap}")


def handle(t, out):
    c = t[0]
    if c in ('buy', 'sell'):
        cmd_limit(t, out)
    elif c in ('stopbuy', 'stopsell'):
        cmd_stop(t, out)
    elif c == 'cancel':
        cmd_cancel(t, out)
    elif c == 'reduce':
        cmd_reduce(t, out)
    elif c == 'reprice':
        cmd_reprice(t, out)
    elif c == 'order':
        cmd_order(t, out)
    elif c == 'book':
        cmd_book(t, out)
    elif c == 'stats':
        cmd_stats(out)


def process_triggers(out):
    while stats['last'] is not None:
        L = stats['last']
        a = first_le(L)
        b = first_ge(L)
        cands = [x for x in (a, b) if x >= 0]
        if not cands:
            break
        idx = min(cands)
        o = stop_list[idx]
        remove_pending_tree(o)
        out.append(f"triggered {o.id}")
        match(o, out)
        if o.rem > 0:
            o.state = 'cancelled'
            out.append(f"expired {o.id} {o.rem}")
            o.rem = 0
        else:
            o.state = 'filled'


def main():
    data = sys.stdin.read().split('\n')
    out = []
    for line in data:
        line = line.strip()
        if not line:
            continue
        t = line.split()
        handle(t, out)
        process_triggers(out)
    if out:
        sys.stdout.write('\n'.join(out) + '\n')


main()
```