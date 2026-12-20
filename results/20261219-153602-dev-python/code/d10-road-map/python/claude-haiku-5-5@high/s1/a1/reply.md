```python
import sys
import heapq


def main():
    data = sys.stdin.read().split('\n')
    towns = set()
    roads = {}      # (min,max) -> (len, toll, open)
    adj = {}        # town -> {neighbour: (len, toll)} for open roads only
    version = 0
    cache = {}
    cache_ver = -1
    out = []
    INF = float('inf')

    def key(a, b):
        return (a, b) if a < b else (b, a)

    def compute_h(target, Kc, ign):
        h = {(target, 0): 0}
        pq = [(0, target, 0)]
        while pq:
            d, w, j = heapq.heappop(pq)
            if h.get((w, j)) != d:
                continue
            for v, (ln, t) in adj[w].items():
                te = 0 if ign else t
                nj = j + te
                if nj > Kc:
                    continue
                nd = d + ln
                k = (v, nj)
                if nd < h.get(k, INF):
                    h[k] = nd
                    heapq.heappush(pq, (nd, v, nj))
        best = {}
        for (v, j), d in h.items():
            arr = best.get(v)
            if arr is None:
                arr = [INF] * (Kc + 1)
                best[v] = arr
            if d < arr[j]:
                arr[j] = d
        for arr in best.values():
            for r in range(1, Kc + 1):
                if arr[r - 1] < arr[r]:
                    arr[r] = arr[r - 1]
        return best

    for line in data:
        p = line.split()
        if not p:
            continue
        cmd = p[0]
        if cmd == 'town':
            a = p[1]
            if a in towns:
                out.append(f"error: town {a} exists")
            else:
                towns.add(a)
                adj[a] = {}
                version += 1
        elif cmd == 'road':
            a, b = p[1], p[2]
            ln = int(p[3])
            t = 1 if (len(p) > 4 and p[4] == 'toll') else 0
            if a == b:
                out.append("error: same town")
            elif key(a, b) in roads:
                out.append(f"error: road {a} {b} exists")
            else:
                for x in (a, b):
                    if x not in towns:
                        towns.add(x)
                        adj[x] = {}
                roads[key(a, b)] = (ln, t, True)
                adj[a][b] = (ln, t)
                adj[b][a] = (ln, t)
                version += 1
        elif cmd == 'remove':
            a, b = p[1], p[2]
            k = key(a, b)
            if k not in roads:
                out.append(f"error: no road {a} {b}")
            else:
                ln, t, op = roads.pop(k)
                if op:
                    del adj[a][b]
                    del adj[b][a]
                version += 1
        elif cmd == 'close':
            a, b = p[1], p[2]
            k = key(a, b)
            if k not in roads:
                out.append(f"error: no road {a} {b}")
            else:
                ln, t, op = roads[k]
                if not op:
                    out.append(f"error: road {a} {b} is closed")
                else:
                    roads[k] = (ln, t, False)
                    del adj[a][b]
                    del adj[b][a]
                    version += 1
        elif cmd == 'open':
            a, b = p[1], p[2]
            k = key(a, b)
            if k not in roads:
                out.append(f"error: no road {a} {b}")
            else:
                ln, t, op = roads[k]
                if op:
                    out.append(f"error: road {a} {b} is open")
                else:
                    roads[k] = (ln, t, True)
                    adj[a][b] = (ln, t)
                    adj[b][a] = (ln, t)
                    version += 1
        elif cmd == 'route':
            a, b = p[1], p[2]
            K = int(p[3]) if len(p) > 3 else None
            unknown = None
            for x in (a, b):
                if x not in towns:
                    unknown = x
                    break
            if unknown is not None:
                out.append(f"error: unknown town {unknown}")
                continue
            if a == b:
                out.append(f"0: {a}")
                continue
            if K is None:
                Kc, ign = 0, True
            else:
                Kc, ign = K, False
            if cache_ver != version:
                cache = {}
                cache_ver = version
            ck = (b, Kc, ign)
            if ck not in cache:
                cache[ck] = compute_h(b, Kc, ign)
            best = cache[ck]

            def G(v, r):
                arr = best.get(v)
                if arr is None:
                    return INF
                return arr[r]

            L = G(a, Kc)
            if L == INF:
                out.append("no route")
                continue
            v = a
            u = 0
            R = L
            path = [a]
            ok = True
            while v != b:
                bw = None
                bln = 0
                bnu = 0
                for w, (ln, t) in adj[v].items():
                    te = 0 if ign else t
                    nu = u + te
                    if nu > Kc:
                        continue
                    rem = G(w, Kc - nu)
                    if rem == INF:
                        continue
                    if ln + rem == R and (bw is None or w < bw):
                        bw = w
                        bln = ln
                        bnu = nu
                if bw is None:
                    ok = False
                    break
                v = bw
                u = bnu
                R -= bln
                path.append(v)
            if not ok:
                out.append("no route")
            else:
                out.append(f"{L}: " + " > ".join(path))
        elif cmd == 'near':
            a = p[1]
            D = int(p[2])
            if a not in towns:
                out.append(f"error: unknown town {a}")
                continue
            dist = {a: 0}
            pq = [(0, a)]
            while pq:
                d, u = heapq.heappop(pq)
                if dist.get(u) != d:
                    continue
                for v, (ln, t) in adj[u].items():
                    nd = d + ln
                    if nd > D:
                        continue
                    if nd < dist.get(v, INF):
                        dist[v] = nd
                        heapq.heappush(pq, (nd, v))
            res = sorted((d, v) for v, d in dist.items() if v != a and d <= D)
            if not res:
                out.append("none")
            else:
                out.append(" ".join(f"{v}={d}" for d, v in res))
        elif cmd == 'regions':
            if not towns:
                out.append("regions 0:")
                continue
            visited = set()
            comps = []
            for s in sorted(towns):
                if s in visited:
                    continue
                visited.add(s)
                stack = [s]
                size = 0
                while stack:
                    u = stack.pop()
                    size += 1
                    for v in adj[u]:
                        if v not in visited:
                            visited.add(v)
                            stack.append(v)
                comps.append((-size, s))
            comps.sort()
            out.append(f"regions {len(comps)}:" + "".join(f" {-sz}/{nm}" for sz, nm in comps))
        elif cmd == 'critical':
            disc = {}
            low = {}
            timer = 0
            bridges = []
            for s in sorted(towns):
                if s in disc:
                    continue
                disc[s] = low[s] = timer
                timer += 1
                stack = [(s, None, iter(sorted(adj[s])))]
                while stack:
                    node, par, it = stack[-1]
                    adv = False
                    for nb in it:
                        if nb == par:
                            continue
                        if nb in disc:
                            if disc[nb] < low[node]:
                                low[node] = disc[nb]
                        else:
                            disc[nb] = low[nb] = timer
                            timer += 1
                            stack.append((nb, node, iter(sorted(adj[nb]))))
                            adv = True
                            break
                    if not adv:
                        stack.pop()
                        if par is not None:
                            if low[node] < low[par]:
                                low[par] = low[node]
                            if low[node] > disc[par]:
                                bridges.append((min(par, node), max(par, node)))
            bridges.sort()
            if not bridges:
                out.append("none")
            else:
                out.append(" ".join(f"{x}-{y}" for x, y in bridges))
        elif cmd == 'network':
            edges = sorted((ln, a, b) for (a, b), (ln, t, op) in roads.items() if op)
            parent = {}

            def find(x):
                while parent.get(x, x) != x:
                    px = parent[x]
                    parent[x] = parent.get(px, px)
                    x = parent[x]
                return x

            total = 0
            cnt = 0
            for ln, a, b in edges:
                ra = find(a)
                rb = find(b)
                if ra != rb:
                    parent[ra] = rb
                    total += ln
                    cnt += 1
            out.append(f"network {cnt} {total}")

    if out:
        sys.stdout.write("\n".join(out) + "\n")


main()
```