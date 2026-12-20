```python
import sys
import bisect
import heapq
from collections import OrderedDict

INF = 1 << 62


class Order:
    __slots__ = ('id', 'is_buy', 'price', 'rem', 'filled', 'state', 'seq', 'is_stop', 'tidx')


class Level:
    __slots__ = ('qty', 'orders')

    def __init__(self):
        self.qty = 0
        self.orders = OrderedDict()


class Side:
    def __init__(self, is_buy, M, idx):
        self.is_buy = is_buy
        self.M = M
        self.idx = idx
        self.levels = {}
        self.prices = []
        self.fen = [0] * (M + 1)
        self.total = 0

    def fadd(self, i, d):
        i += 1
        f = self.fen
        M = self.M
        while i <= M:
            f[i] += d
            i += i & -i

    def pref(self, k):
        s = 0
        f = self.fen
        while k > 0:
            s += f[k]
            k &= k - 1
        return s

    def best(self):
        if not self.prices:
            return None
        return self.prices[-1] if self.is_buy else self.prices[0]

    def add(self, o):
        p = o.price
        lvl = self.levels.get(p)
        if lvl is None:
            lvl = Level()
            self.levels[p] = lvl
            bisect.insort(self.prices, p)
        lvl.orders[o.id] = o
        lvl.qty += o.rem
        self.fadd(self.idx[p], o.rem)
        self.total += o.rem

    def remove(self, o):
        p = o.price
        lvl = self.levels[p]
        del lvl.orders[o.id]
        lvl.qty -= o.rem
        self.fadd(self.idx[p], -o.rem)
        self.total -= o.rem
        if not lvl.orders:
            del self.levels[p]
            j = bisect.bisect_left(self.prices, p)
            del self.prices[j]


class Seg:
    def __init__(self, n):
        size = 1
        while size < n:
            size *= 2
        self.n = size
        self.t = [INF] * (2 * size)

    def set(self, i, v):
        t = self.t
        i += self.n
        t[i] = v
        i >>= 1
        while i:
            a = t[2 * i]
            b = t[2 * i + 1]
            t[i] = a if a < b else b
            i >>= 1

    def query(self, l, r):
        t = self.t
        res = INF
        l += self.n
        r += self.n + 1
        while l < r:
            if l & 1:
                if t[l] < res:
                    res = t[l]
                l += 1
            if r & 1:
                r -= 1
                if t[r] < res:
                    res = t[r]
            l >>= 1
            r >>= 1
        return res


class Engine:
    def __init__(self, vs):
        vals = sorted(vs)
        self.vals = vals
        self.M = len(vals)
        self.idx = {v: i for i, v in enumerate(vals)}
        self.buy = Side(True, self.M, self.idx)
        self.sell = Side(False, self.M, self.idx)
        self.orders = {}
        self.seqs = {}
        self.nseq = 0
        n = max(self.M, 1)
        self.heaps = {True: [[] for _ in range(n)], False: [[] for _ in range(n)]}
        self.bseg = Seg(self.M)
        self.sseg = Seg(self.M)
        self.last = None
        self.T = 0
        self.V = 0
        self.X = 0
        self.out = []

    def mk(self, oid, is_buy, qty, price):
        o = Order()
        o.id = oid
        o.is_buy = is_buy
        o.price = price
        o.rem = qty
        o.filled = 0
        o.state = 'open'
        o.seq = 0
        o.is_stop = False
        o.tidx = -1
        return o

    def accept(self, o):
        o.seq = self.nseq
        self.nseq += 1
        self.orders[o.id] = o

    def side(self, o):
        return self.buy if o.is_buy else self.sell

    def match(self, o, limit):
        opp = self.sell if o.is_buy else self.buy
        idx = self.idx
        while o.rem > 0:
            p = opp.best()
            if p is None:
                break
            if limit is not None:
                if o.is_buy:
                    if p > limit:
                        break
                elif p < limit:
                    break
            lvl = opp.levels[p]
            head = next(iter(lvl.orders.values()))
            q = o.rem if o.rem < head.rem else head.rem
            if o.is_buy:
                bid = o.id
                sid = head.id
            else:
                bid = head.id
                sid = o.id
            self.out.append("trade %s %s %d %d" % (bid, sid, q, p))
            o.rem -= q
            o.filled += q
            head.rem -= q
            head.filled += q
            lvl.qty -= q
            opp.fadd(idx[p], -q)
            opp.total -= q
            if head.rem == 0:
                head.state = 'filled'
                lvl.orders.popitem(last=False)
                if not lvl.orders:
                    del opp.levels[p]
                    j = bisect.bisect_left(opp.prices, p)
                    del opp.prices[j]
            self.T += 1
            self.V += q
            self.X += q * p
            self.last = p

    def available(self, o, limit):
        i = self.idx[limit]
        if o.is_buy:
            return self.sell.pref(i + 1)
        return self.buy.total - self.buy.pref(i)

    def refresh(self, is_buy, t):
        h = self.heaps[is_buy][t]
        while h and h[0][1].state != 'pending':
            heapq.heappop(h)
        v = h[0][0] if h else INF
        (self.bseg if is_buy else self.sseg).set(t, v)

    def finish_market(self, o):
        if o.rem > 0:
            o.state = 'cancelled'
            self.out.append("expired %s %d" % (o.id, o.rem))
        else:
            o.state = 'filled'

    def cmd_order(self, c):
        oid = c[1]
        qty = int(c[2])
        is_buy = c[0] == 'buy'
        if oid in self.orders:
            self.out.append("reject %s duplicate" % oid)
            return
        if c[3] == 'market':
            o = self.mk(oid, is_buy, qty, None)
            self.accept(o)
            self.match(o, None)
            self.finish_market(o)
            return
        price = int(c[3])
        flag = c[4] if len(c) > 4 else None
        opp = self.sell if is_buy else self.buy
        if flag == 'post':
            b = opp.best()
            if b is not None and ((b <= price) if is_buy else (b >= price)):
                self.out.append("reject %s would trade" % oid)
                return
        o = self.mk(oid, is_buy, qty, price)
        self.accept(o)
        if flag == 'fok':
            if self.available(o, price) < qty:
                o.state = 'cancelled'
                self.out.append("killed %s" % oid)
                return
        self.match(o, price)
        if o.rem > 0:
            if flag is None or flag == 'post':
                o.state = 'open'
                self.side(o).add(o)
                self.out.append("open %s %d" % (oid, o.rem))
            else:
                o.state = 'cancelled'
                self.out.append("expired %s %d" % (oid, o.rem))
        else:
            o.state = 'filled'

    def cmd_stop(self, c):
        oid = c[1]
        qty = int(c[2])
        t = int(c[3])
        is_buy = c[0] == 'stopbuy'
        if oid in self.orders:
            self.out.append("reject %s duplicate" % oid)
            return
        o = self.mk(oid, is_buy, qty, None)
        o.is_stop = True
        o.tidx = self.idx[t]
        o.state = 'pending'
        self.accept(o)
        self.seqs[o.seq] = o
        heapq.heappush(self.heaps[is_buy][o.tidx], (o.seq, o))
        self.refresh(is_buy, o.tidx)
        self.out.append("pending %s" % oid)

    def cancel_active(self, o):
        rem = o.rem
        if o.state == 'open':
            self.side(o).remove(o)
            o.state = 'cancelled'
        else:
            o.state = 'cancelled'
            self.refresh(o.is_buy, o.tidx)
        self.out.append("cancelled %s %d" % (o.id, rem))

    def cmd_cancel(self, oid):
        o = self.orders.get(oid)
        if o is None or o.state not in ('open', 'pending'):
            self.out.append("reject %s not active" % oid)
        else:
            self.cancel_active(o)

    def cmd_reduce(self, oid, q):
        o = self.orders.get(oid)
        if o is None or o.state not in ('open', 'pending'):
            self.out.append("reject %s not active" % oid)
        elif q >= o.rem:
            self.cancel_active(o)
        else:
            if o.state == 'open':
                side = self.side(o)
                lvl = side.levels[o.price]
                lvl.qty -= q
                side.fadd(self.idx[o.price], -q)
                side.total -= q
            o.rem -= q
            self.out.append("reduced %s %d" % (oid, o.rem))

    def cmd_reprice(self, oid, P):
        o = self.orders.get(oid)
        if o is None or o.state not in ('open', 'pending'):
            self.out.append("reject %s not active" % oid)
            return
        if o.state == 'pending':
            self.out.append("reject %s is a stop" % oid)
            return
        side = self.side(o)
        side.remove(o)
        o.price = P
        self.match(o, P)
        if o.rem > 0:
            o.state = 'open'
            side.add(o)
            self.out.append("open %s %d" % (oid, o.rem))
        else:
            o.state = 'filled'

    def cmd_order(self, oid):
        o = self.orders.get(oid)
        if o is None:
            self.out.append("reject %s unknown" % oid)
            return
        R = o.rem if o.state in ('open', 'pending') else 0
        self.out.append("order %s %s filled %d remaining %d" % (oid, o.state, o.filled, R))

    def cmd_book(self, N):
        sells = self.sell.prices
        if not sells:
            self.out.append("S -")
        else:
            for p in reversed(sells[:N]):
                lvl = self.sell.levels[p]
                self.out.append("S %d %d %d" % (p, lvl.qty, len(lvl.orders)))
        buys = self.buy.prices
        if not buys:
            self.out.append("B -")
        else:
            for p in reversed(buys[-N:]):
                lvl = self.buy.levels[p]
                self.out.append("B %d %d %d" % (p, lvl.qty, len(lvl.orders)))

    def cmd_stats(self):
        if self.T == 0:
            self.out.append("trades 0 volume 0 notional 0 last - vwap -")
            return
        V = self.V
        num = self.X * 10000
        q = (2 * num + V) // (2 * V)
        ip = q // 10000
        fr = q % 10000
        self.out.append("trades %d volume %d notional %d last %d vwap %d.%04d" %
                        (self.T, V, self.X, self.last, ip, fr))

    def run_stops(self):
        vals = self.vals
        M = self.M
        while self.last is not None:
            last = self.last
            cand = None
            li = bisect.bisect_right(vals, last) - 1
            if li >= 0:
                v = self.bseg.query(0, li)
                if v < INF:
                    cand = v
            ri = bisect.bisect_left(vals, last)
            if ri < M:
                v2 = self.sseg.query(ri, M - 1)
                if v2 < INF and (cand is None or v2 < cand):
                    cand = v2
            if cand is None:
                return
            o = self.seqs[cand]
            o.state = 'triggered'
            self.refresh(o.is_buy, o.tidx)
            self.out.append("triggered %s" % o.id)
            self.match(o, None)
            self.finish_market(o)

    def handle(self, c):
        k = c[0]
        if k == 'buy' or k == 'sell':
            self.cmd_order(c)
        elif k == 'stopbuy' or k == 'stopsell':
            self.cmd_stop(c)
        elif k == 'cancel':
            self.cmd_cancel(c[1])
        elif k == 'reduce':
            self.cmd_reduce(c[1], int(c[2]))
        elif k == 'reprice':
            self.cmd_reprice(c[1], int(c[2]))
        elif k == 'order':
            self.cmd_order_query(c[1])
        elif k == 'book':
            self.cmd_book(int(c[1]))
        elif k == 'stats':
            self.cmd_stats()

    def cmd_order_query(self, oid):
        self.cmd_order(oid)


def main():
    lines = sys.stdin.read().split('\n')
    cmds = []
    for l in lines:
        t = l.split()
        if t:
            cmds.append(t)
    vs = set()
    for c in cmds:
        k = c[0]
        if k == 'buy' or k == 'sell':
            if c[3] != 'market':
                vs.add(int(c[3]))
        elif k == 'stopbuy' or k == 'stopsell':
            vs.add(int(c[3]))
        elif k == 'reprice':
            vs.add(int(c[2]))
    eng = Engine(vs)
    for c in cmds:
        eng.handle(c)
        eng.run_stops()
    if eng.out:
        sys.stdout.write('\n'.join(eng.out) + '\n')


main()
```