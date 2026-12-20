```python
import sys
from heapq import heappush, heappop, heapify


def main():
    adj = {}
    out = []
    cache = {}

    def build(B, K):
        if K is None:
            dist = {B: 0}
            heap = [(0, B)]
            while heap:
                d, v = heappop(heap)
                if d > dist[v]:
                    continue
                for w, e in adj[v].items():
                    if e[2]:
                        nd = d + e[0]
                        od = dist.get(w)
                        if od is None or nd < od:
                            dist[w] = nd
                            heappush(heap, (nd, w))
            return [dist]
        layers = []
        for j in range(K + 1):
            dist = {}
            if j == 0:
                dist[B] = 0
            else:
                prev = layers[j - 1]
                for v, nb in adj.items():
                    best = None
                    for w, e in nb.items():
                        if e[2] and e[1]:
                            pw = prev.get(w)
                            if pw is not None:
                                c = pw + e[0]
                                if best is None or c < best:
                                    best = c
                    if best is not None:
                        dist[v] = best
                dist[B] = 0
            heap = [(d, v) for v, d in dist.items()]
            heapify(heap)
            while heap:
                d, v = heappop(heap)
                if d > dist[v]:
                    continue
                for w, e in adj[v].items():
                    if e[2] and not e[1]:
                        nd = d + e[0]
                        od = dist.get(w)
                        if od is None or nd < od:
                            dist[w] = nd
                            heappush(heap, (nd, w))
            layers.append(dist)
        return layers

    for raw in sys.stdin.read().split('\n'):
        p = raw.split()
        if not p:
            continue
        c = p[0]
        n = len(p)
        if c == 'town' and n == 2:
            A = p[1]
            if A in adj:
                out.append("error: town %s exists" % A)
            else:
                adj[A] = {}
        elif c == 'road' and n in (4, 5):
            A, B = p[1], p[2]
            L = int(p[3])
            toll = (n == 5)
            if A == B:
                out.append("error: same town")
            elif A in adj and B in adj[A]:
                out.append("error: road %s %s exists" % (A, B))
            else:
                adj.setdefault(A, {})
                adj.setdefault(B, {})
                e = [L, toll, True]
                adj[A][B] = e
                adj[B][A] = e
                cache.clear()
        elif c in ('remove', 'close', 'open') and n == 3:
            A, B = p[1], p[2]
            e = adj.get(A, {}).get(B)
            if e is None:
                out.append("error: no road %s %s" % (A, B))
            elif c == 'remove':
                del adj[A][B]
                del adj[B][A]
                cache.clear()
            elif c == 'close':
                if not e[2]:
                    out.append("error: road %s %s is closed" % (A, B))
                else:
                    e[2] = False
                    cache.clear()
            else:
                if e[2]:
                    out.append("error: road %s %s is open" % (A, B))
                else:
                    e[2] = True
                    cache.clear()
        elif c == 'route' and n in (3, 4):
            A, B = p[1], p[2]
            if A not in adj:
                out.append("error: unknown town %s" % A)
                continue
            if B not in adj:
                out.append("error: unknown town %s" % B)
                continue
            if A == B:
                out.append("0: %s" % A)
                continue
            K = int(p[3]) if n == 4 else None
            key = (B, -1 if K is None else K)
            Lay = cache.get(key)
            if Lay is None:
                Lay = build(B, K)
                cache[key] = Lay
            top = Lay[-1]
            if A not in top:
                out.append("no route")
                continue
            total = top[A]
            path = [A]
            v = A
            j = len(Lay) - 1
            while v != B:
                cur = Lay[j][v]
                best = None
                bj = j
                for w, e in adj[v].items():
                    if not e[2]:
                        continue
                    if K is None:
                        r = Lay[0].get(w)
                        nj = 0
                        if r is None or e[0] + r != cur:
                            continue
                    elif e[1]:
                        if j == 0:
                            continue
                        r = Lay[j - 1].get(w)
                        nj = j - 1
                        if r is None or e[0] + r != cur:
                            continue
                    else:
                        r = Lay[j].get(w)
                        nj = j
                        if r is None or e[0] + r != cur:
                            continue
                    if best is None or w < best:
                        best = w
                        bj = nj
                v = best
                j = bj
                path.append(v)
            out.append("%d: %s" % (total, " > ".join(path)))
        elif c == 'near' and n == 3:
            A = p[1]
            D = int(p[2])
            if A not in adj:
                out.append("error: unknown town %s" % A)
                continue
            dist = {A: 0}
            heap = [(0, A)]
            while heap:
                d, v = heappop(heap)
                if d > dist[v]:
                    continue
                if d > D:
                    break
                for w, e in adj[v].items():
                    if e[2]:
                        nd = d + e[0]
                        if nd <= D and (w not in dist or nd < dist[w]):
                            dist[w] = nd
                            heappush(heap, (nd, w))
            res = sorted((d, w) for w, d in dist.items() if w != A and d <= D)
            if not res:
                out.append("none")
            else:
                out.append(" ".join("%s=%d" % (w, d) for d, w in res))
        elif c == 'regions' and n == 1:
            seen = set()
            comps = []
            for s in adj:
                if s in seen:
                    continue
                seen.add(s)
                stack = [s]
                members = [s]
                while stack:
                    v = stack.pop()
                    for w, e in adj[v].items():
                        if e[2] and w not in seen:
                            seen.add(w)
                            stack.append(w)
                            members.append(w)
                comps.append((-len(members), min(members)))
            comps.sort()
            line = "regions %d:" % len(comps)
            for sz, nm in comps:
                line += " %d/%s" % (-sz, nm)
            out.append(line)
        elif c == 'critical' and n == 1:
            tin = {}
            low = {}
            timer = 0
            bridges = []
            for s in adj:
                if s in tin:
                    continue
                tin[s] = low[s] = timer
                timer += 1
                stack = [(s, None, iter([x for x, e in adj[s].items() if e[2]]))]
                while stack:
                    v, par, it = stack[-1]
                    pushed = False
                    for w in it:
                        if w == par:
                            continue
                        if w in tin:
                            if tin[w] < low[v]:
                                low[v] = tin[w]
                        else:
                            tin[w] = low[w] = timer
                            timer += 1
                            stack.append((w, v, iter([x for x, e in adj[w].items() if e[2]])))
                            pushed = True
                            break
                    if not pushed:
                        stack.pop()
                        if par is not None:
                            if low[v] < low[par]:
                                low[par] = low[v]
                            if low[v] > tin[par]:
                                bridges.append((min(par, v), max(par, v)))
            bridges.sort()
            if not bridges:
                out.append("none")
            else:
                out.append(" ".join("%s-%s" % (a, b) for a, b in bridges))
        elif c == 'network' and n == 1:
            edges = sorted((e[0], u, w) for u in adj for w, e in adj[u].items() if e[2] and u < w)
            parent = {}

            def find(x):
                if x not in parent:
                    parent[x] = x
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            cnt = 0
            tot = 0
            for L, u, w in edges:
                ru = find(u)
                rw = find(w)
                if ru != rw:
                    parent[ru] = rw
                    cnt += 1
                    tot += L
            out.append("network %d %d" % (cnt, tot))

    if out:
        sys.stdout.write("\n".join(out) + "\n")


main()
```