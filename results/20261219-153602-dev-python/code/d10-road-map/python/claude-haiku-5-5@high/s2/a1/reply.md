```python
import sys
import heapq


def compute_layers(B, Keff, opn, nodes):
    INF = 1 << 80
    layers = []
    prev = None
    heappush = heapq.heappush
    heappop = heapq.heappop
    for r in range(Keff + 1):
        d = dict.fromkeys(nodes, INF)
        d[B] = 0
        if prev is not None:
            for v in nodes:
                best = d[v]
                for u, ln, tl in opn[v]:
                    if tl:
                        c = prev[u] + ln
                        if c < best:
                            best = c
                d[v] = best
        heap = [(dv, v) for v, dv in d.items() if dv < INF]
        heapq.heapify(heap)
        while heap:
            dv, v = heappop(heap)
            if dv != d[v]:
                continue
            for u, ln, tl in opn[v]:
                if tl:
                    continue
                nd = dv + ln
                if nd < d[u]:
                    d[u] = nd
                    heappush(heap, (nd, u))
        layers.append(d)
        prev = d
    return layers, INF


def bridges(nbrs):
    tin = {}
    low = {}
    timer = 0
    res = []
    for s in nbrs:
        if s in tin:
            continue
        tin[s] = low[s] = timer
        timer += 1
        stack = [(s, None, iter(nbrs[s]))]
        while stack:
            v, p, it = stack[-1]
            pushed = False
            for u in it:
                if u == p:
                    continue
                if u in tin:
                    if tin[u] < low[v]:
                        low[v] = tin[u]
                else:
                    tin[u] = low[u] = timer
                    timer += 1
                    stack.append((u, v, iter(nbrs[u])))
                    pushed = True
                    break
            if not pushed:
                stack.pop()
                if p is not None:
                    if low[v] < low[p]:
                        low[p] = low[v]
                    if low[v] > tin[p]:
                        res.append((p, v) if p < v else (v, p))
    return res


def main():
    adj = {}
    out = []
    for raw in sys.stdin.read().split('\n'):
        t = raw.split()
        if not t:
            continue
        c = t[0]
        if c == 'town':
            a = t[1]
            if a in adj:
                out.append(f"error: town {a} exists")
            else:
                adj[a] = {}
        elif c == 'road':
            a, b = t[1], t[2]
            ln = int(t[3])
            tl = len(t) > 4 and t[4] == 'toll'
            if a == b:
                out.append("error: same town")
            elif a in adj and b in adj[a]:
                out.append(f"error: road {a} {b} exists")
            else:
                adj.setdefault(a, {})
                adj.setdefault(b, {})
                e = [ln, tl, True]
                adj[a][b] = e
                adj[b][a] = e
        elif c == 'remove':
            a, b = t[1], t[2]
            e = adj.get(a, {}).get(b)
            if e is None:
                out.append(f"error: no road {a} {b}")
            else:
                del adj[a][b]
                del adj[b][a]
        elif c == 'close':
            a, b = t[1], t[2]
            e = adj.get(a, {}).get(b)
            if e is None:
                out.append(f"error: no road {a} {b}")
            elif not e[2]:
                out.append(f"error: road {a} {b} is closed")
            else:
                e[2] = False
        elif c == 'open':
            a, b = t[1], t[2]
            e = adj.get(a, {}).get(b)
            if e is None:
                out.append(f"error: no road {a} {b}")
            elif e[2]:
                out.append(f"error: road {a} {b} is open")
            else:
                e[2] = True
        elif c == 'route':
            a, b = t[1], t[2]
            K = int(t[3]) if len(t) > 3 else None
            if a not in adj:
                out.append(f"error: unknown town {a}")
            elif b not in adj:
                out.append(f"error: unknown town {b}")
            elif a == b:
                out.append(f"0: {a}")
            else:
                Keff = K if K is not None else 0
                opn = {}
                for v, nb in adj.items():
                    lst = []
                    for u, e in nb.items():
                        if e[2]:
                            lst.append((u, e[0], 1 if (K is not None and e[1]) else 0))
                    opn[v] = lst
                layers, INF = compute_layers(b, Keff, opn, list(adj.keys()))
                r = Keff
                L = layers[r][a]
                if L >= INF:
                    out.append("no route")
                else:
                    cur = a
                    path = [a]
                    while cur != b:
                        target = layers[r][cur]
                        best = None
                        for u, ln, tl in opn[cur]:
                            r2 = r - tl
                            if r2 < 0:
                                continue
                            if layers[r2][u] + ln == target:
                                if best is None or u < best[0]:
                                    best = (u, tl)
                        u, tl = best
                        cur = u
                        r -= tl
                        path.append(u)
                    out.append(f"{L}: " + " > ".join(path))
        elif c == 'near':
            a = t[1]
            D = int(t[2])
            if a not in adj:
                out.append(f"error: unknown town {a}")
            else:
                INF = 1 << 200
                dist = {a: 0}
                heap = [(0, a)]
                res = []
                while heap:
                    d, v = heapq.heappop(heap)
                    if d > dist.get(v, INF):
                        continue
                    if d > D:
                        break
                    if v != a:
                        res.append(f"{v}={d}")
                    for u, e in adj[v].items():
                        if e[2]:
                            nd = d + e[0]
                            if nd <= D and nd < dist.get(u, INF):
                                dist[u] = nd
                                heapq.heappush(heap, (nd, u))
                out.append(" ".join(res) if res else "none")
        elif c == 'regions':
            seen = set()
            comps = []
            for s in adj:
                if s in seen:
                    continue
                seen.add(s)
                stack = [s]
                size = 0
                mn = s
                while stack:
                    v = stack.pop()
                    size += 1
                    if v < mn:
                        mn = v
                    for u, e in adj[v].items():
                        if e[2] and u not in seen:
                            seen.add(u)
                            stack.append(u)
                comps.append((size, mn))
            comps.sort(key=lambda x: (-x[0], x[1]))
            out.append(f"regions {len(comps)}:" + "".join(f" {s}/{m}" for s, m in comps))
        elif c == 'critical':
            nbrs = {v: [u for u, e in nb.items() if e[2]] for v, nb in adj.items()}
            br = bridges(nbrs)
            br.sort()
            if br:
                out.append(" ".join(f"{x}-{y}" for x, y in br))
            else:
                out.append("none")
        elif c == 'network':
            parent = {v: v for v in adj}

            def find(x):
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            edges = []
            for a, nb in adj.items():
                for b, e in nb.items():
                    if e[2] and a < b:
                        edges.append((e[0], a, b))
            edges.sort()
            cnt = 0
            total = 0
            for ln, a, b in edges:
                ra = find(a)
                rb = find(b)
                if ra != rb:
                    parent[ra] = rb
                    cnt += 1
                    total += ln
            out.append(f"network {cnt} {total}")
        # unknown commands are ignored

    if out:
        sys.stdout.write("\n".join(out) + "\n")


main()
```