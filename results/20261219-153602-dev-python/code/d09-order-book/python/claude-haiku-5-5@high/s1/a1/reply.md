```python
import sys
from bisect import bisect_left, bisect_right, insort

INF = 1 << 62


class BIT:
    __slots__ = ('n', 't')

    def __init__(self, n):
        self.n = n
        self.t = [0] * (n + 1)

    def add(self, i, d):
        i += 1
        t = self.t
        n = self.n
        while i <= n:
            t[i] += d
            i += i & -i

    def prefix(self, i):
        if i < 0:
            return 0
        i += 1
        t = self.t
        s = 0
        while i > 0:
            s += t[i]
            i -= i & -i
        return s


class MinTree:
    def __init__(self, n):
        size = 1
        while size < max(n, 1):
            size *= 2
        self.size = size
        self.t = [INF] * (2 * size)

    def set(self, i, v):
        t = self.t
        i += self.size
        t[i] = v
        i >>= 1
        while i:
            a = t[2 * i]
            b = t[2 * i + 1]
            t[i] = a if a < b else b
            i >>= 1

    def prefix_min(self, r):
        if r <= 0:
            return INF
        t = self.t
        l = self.size
        rr = r + self.size
        res = INF
        while l < rr:
            if l & 1:
                if t[l] < res:
                    res = t[l]
                l += 1
            if rr & 1:
                rr -= 1
                if t[rr] < res:
                    res = t[rr]
            l >>= 1
            rr >>= 1
        return res


class Order:
    __slots__ = ('id', 'side', 'pidx', 'qty', 'filled', 'state', 'seq', 'pos')

    def __init__(self, oid, side, qty, seq):
        self.id = oid
        self.side = side
        self.qty = qty
        self.filled = 0
        self.state = 'open'
        self.seq = seq
        self.pos = -1
        self.pidx = -1


class Engine:
    def __init__(self, P, pos_map, buy_keys, sell_keys):
        self.P = P
        m = len(P)
        self.pidx = {p: i for i, p in enumerate(P)}
        self.lvl = {'B': [{} for _ in range(m)], 'S': [{} for _ in range(m)]}
        self.lq = {'B': [0] * m, 'S': [0] * m}
        self.bit = {'B': BIT(m), 'S': BIT(m)}
        self.act = {'B': [], 'S': []}
        self.tot = {'B': 0, 'S': 0}
        self.orders = {}
        self.pending = {}
        self.pos_map = pos_map
        self.buy_keys = buy_keys
        self.sell_keys = sell_keys
        self.tb = MinTree(len(buy_keys))
        self.ts = MinTree(len(sell_keys))
        self.last = None
        self.T = 0
        self.V = 0
        self.X = 0
        self.out = []

    def add_resting(self, o):
        s = o.side
        i = o.pidx
        d = self.lvl[s][i]
        if not d:
            insort(self.act[s], i)
        d[o.id] = o
        self.lq[s][i] += o.qty
        self.bit[s].add(i, o.qty)
        self.tot[s] += o.qty
        o.state = 'open'

    def remove_resting(self, o):
        s = o.side
        i = o.pidx
        d = self.lvl[s][i]
        del d[o.id]
        self.lq[s][i] -= o.qty
        self.bit[s].add(i, -o.qty)
        self.tot[s] -= o.qty
        if not d:
            a = self.act[s]
            del a[bisect_left(a, i)]

    def sweep(self, o, lim):
        s = o.side
        opp = 'S' if s == 'B' else 'B'
        act = self.act[opp]
        levels = self.lvl[opp]
        lq = self.lq[opp]
        bit = self.bit[opp]
        P = self.P
        out = self.out
        while o.qty > 0 and act:
            if s == 'B':
                i = act[0]
                if lim is not None and P[i] > lim:
                    break
            else:
                i = act[-1]
                if lim is not None and P[i] < lim:
                    break
            d = levels[i]
            r = next(iter(d.values()))
            t = o.qty if o.qty < r.qty else r.qty
            price = P[i]
            o.qty -= t
            o.filled += t
            r.qty -= t
            r.filled += t
            lq[i] -= t
            bit.add(i, -t)
            self.tot[opp] -= t
            if s == 'B':
                bid, sid = o.id, r.id
            else:
                bid, sid = r.id, o.id
            out.append(f"trade {bid} {sid} {t} {price}")
            self.T += 1
            self.V += t
            self.X += t * price
            self.last = price
            if r.qty == 0:
                del d[r.id]
                r.state = 'filled'
                if not d:
                    if s == 'B':
                        act.pop(0)
                    else:
                        act.pop()

    def new_order(self, k, parts):
        c = parts[0]
        side = 'B' if c == 'buy' else 'S'
        oid = parts[1]
        qty = int(parts[2])
        if oid in self.orders:
            self.out.append(f"reject {oid} duplicate")
            return
        o = Order(oid, side, qty, k)
        if parts[3] == 'market':
            self.orders[oid] = o
            self.sweep(o, None)
            if o.qty > 0:
                o.state = 'cancelled'
                self.out.append(f"expired {oid} {o.qty}")
            else:
                o.state = 'filled'
            return
        price = int(parts[3])
        flag = parts[4] if len(parts) > 4 else None
        if flag == 'post':
            if side == 'B':
                a = self.act['S']
                could = bool(a) and self.P[a[0]] <= price
            else:
                a = self.act['B']
                could = bool(a) and self.P[a[-1]] >= price
            if could:
                self.out.append(f"reject {oid} would trade")
                return
        o.pidx = self.pidx[price]
        self.orders[oid] = o
        if flag == 'fok':
            i = o.pidx
            if side == 'B':
                avail = self.bit['S'].prefix(i)
            else:
                avail = self.tot['B'] - self.bit['B'].prefix(i - 1)
            if avail < qty:
                o.state = 'cancelled'
                self.out.append(f"killed {oid}")
                return
        self.sweep(o, price)
        if o.qty > 0:
            if flag is None or flag == 'post':
                self.add_resting(o)
                self.out.append(f"open {oid} {o.qty}")
            else:
                o.state = 'cancelled'
                self.out.append(f"expired {oid} {o.qty}")
        else:
            o.state = 'filled'

    def new_stop(self, k, parts):
        side = 'B' if parts[0] == 'stopbuy' else 'S'
        oid = parts[1]
        qty = int(parts[2])
        if oid in self.orders:
            self.out.append(f"reject {oid} duplicate")
            return
        o = Order(oid, side, qty, k)
        o.state = 'pending'
        o.pos = self.pos_map[k]
        self.orders[oid] = o
        self.pending[k] = o
        if side == 'B':
            self.tb.set(o.pos, k)
        else:
            self.ts.set(o.pos, k)
        self.out.append(f"pending {oid}")

    def deactivate(self, o):
        if o.state == 'open':
            self.remove_resting(o)
        else:
            self.pending.pop(o.seq, None)
            if o.side == 'B':
                self.tb.set(o.pos, INF)
            else:
                self.ts.set(o.pos, INF)

    def cancel(self, oid):
        o = self.orders.get(oid)
        if o is None or o.state not in ('open', 'pending'):
            self.out.append(f"reject {oid} not active")
            return
        rem = o.qty
        self.deactivate(o)
        o.state = 'cancelled'
        self.out.append(f"cancelled {oid} {rem}")

    def reduce(self, oid, q):
        o = self.orders.get(oid)
        if o is None or o.state not in ('open', 'pending'):
            self.out.append(f"reject {oid} not active")
            return
        if q >= o.qty:
            self.cancel(oid)
            return
        if o.state == 'open':
            s = o.side
            i = o.pidx
            self.lq[s][i] -= q
            self.bit[s].add(i, -q)
            self.tot[s] -= q
        o.qty -= q
        self.out.append(f"reduced {oid} {o.qty}")

    def reprice(self, oid, newp):
        o = self.orders.get(oid)
        if o is None or o.state not in ('open', 'pending'):
            self.out.append(f"reject {oid} not active")
            return
        if o.state == 'pending':
            self.out.append(f"reject {oid} is a stop")
            return
        self.remove_resting(o)
        o.pidx = self.pidx[newp]
        o.state = 'open'
        self.sweep(o, newp)
        if o.qty > 0:
            self.add_resting(o)
            self.out.append(f"open {oid} {o.qty}")
        else:
            o.state = 'filled'

    def order(self, oid):
        o = self.orders.get(oid)
        if o is None:
            self.out.append(f"reject {oid} unknown")
            return
        R = o.qty if o.state in ('open', 'pending') else 0
        self.out.append(f"order {oid} {o.state} filled {o.filled} remaining {R}")

    def book(self, n):
        P = self.P
        a = self.act['S']
        if a:
            for i in reversed(a[:n]):
                self.out.append(f"S {P[i]} {self.lq['S'][i]} {len(self.lvl['S'][i])}")
        else:
            self.out.append("S -")
        b = self.act['B']
        if b:
            for i in reversed(b[-n:]):
                self.out.append(f"B {P[i]} {self.lq['B'][i]} {len(self.lvl['B'][i])}")
        else:
            self.out.append("B -")

    def stats(self):
        if self.T == 0:
            self.out.append("trades 0 volume 0 notional 0 last - vwap -")
            return
        num = self.X * 10000
        q = (2 * num + self.V) // (2 * self.V)
        vwap = f"{q // 10000}.{q % 10000:04d}"
        self.out.append(f"trades {self.T} volume {self.V} notional {self.X} last {self.last} vwap {vwap}")

    def process_stops(self):
        while True:
            if self.last is None:
                return
            cb = bisect_right(self.buy_keys, self.last)
            m1 = self.tb.prefix_min(cb)
            cs = bisect_right(self.sell_keys, -self.last)
            m2 = self.ts.prefix_min(cs)
            best = m1 if m1 < m2 else m2
            if best >= INF:
                return
            o = self.pending.pop(best)
            if o.side == 'B':
                self.tb.set(o.pos, INF)
            else:
                self.ts.set(o.pos, INF)
            self.out.append(f"triggered {o.id}")
            o.state = 'open'
            self.sweep(o, None)
            if o.qty > 0:
                o.state = 'cancelled'
                self.out.append(f"expired {o.id} {o.qty}")
            else:
                o.state = 'filled'


def main():
    raw = sys.stdin.read().splitlines()
    cmds = [l.split() for l in raw]
    cmds = [c for c in cmds if c]

    prices = []
    buy_list = []
    sell_list = []
    for k, p in enumerate(cmds):
        c = p[0]
        if c in ('buy', 'sell'):
            if p[3] != 'market':
                prices.append(int(p[3]))
        elif c == 'reprice':
            prices.append(int(p[2]))
        elif c == 'stopbuy':
            buy_list.append((int(p[3]), k))
        elif c == 'stopsell':
            sell_list.append((-int(p[3]), k))

    P = sorted(set(prices))
    buy_list.sort()
    sell_list.sort()
    pos_map = {}
    buy_keys = []
    for idx, (t, k) in enumerate(buy_list):
        pos_map[k] = idx
        buy_keys.append(t)
    sell_keys = []
    for idx, (t, k) in enumerate(sell_list):
        pos_map[k] = idx
        sell_keys.append(t)

    eng = Engine(P, pos_map, buy_keys, sell_keys)
    for k, parts in enumerate(cmds):
        c = parts[0]
        if c == 'buy' or c == 'sell':
            eng.new_order(k, parts)
        elif c == 'stopbuy' or c == 'stopsell':
            eng.new_stop(k, parts)
        elif c == 'cancel':
            eng.cancel(parts[1])
        elif c == 'reduce':
            eng.reduce(parts[1], int(parts[2]))
        elif c == 'reprice':
            eng.reprice(parts[1], int(parts[2]))
        elif c == 'order':
            eng.order(parts[1])
        elif c == 'book':
            eng.book(int(parts[1]))
        elif c == 'stats':
            eng.stats()
        eng.process_stops()

    if eng.out:
        sys.stdout.write("\n".join(eng.out) + "\n")


main()
```