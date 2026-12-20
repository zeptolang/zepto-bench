```zepto
import sys
import heapq

INF = 9223372036854775807


class Road:
    a: int
    b: int
    length: int
    toll: bool
    is_open: bool


def ensure_town(name: str, index: dict[str, int], names: list[str], adj: list[dict[int, Road]]) -> int:
    if name in index:
        return index[name]
    i = len(names)
    index[name] = i
    names.append(name)
    e: dict[int, Road] = {}
    adj.append(e)
    return i


def known_road(a: str, b: str, index: dict[str, int], adj: list[dict[int, Road]]) -> bool:
    if a not in index or b not in index:
        return False
    return index[b] in adj[index[a]]


def layered(adj: list[dict[int, Road]], n: int, L: int, lim: bool, target: int) -> list[int]:
    # f[v*L+k] = shortest distance from state (v, k) to any state (target, j)
    f: list[int] = [INF] * (n * L)
    h: list[tuple[int, int]] = []
    for k in range(L):
        s0 = target * L + k
        f[s0] = 0
        heapq.heappush(h, (0, s0))
    while len(h) > 0:
        d, s = heapq.heappop(h)
        if d > f[s]:
            continue
        v = s // L
        k = s % L
        for u in adj[v]:
            r = adj[v][u]
            if not r.is_open:
                continue
            step = 0
            if lim and r.toll:
                step = 1
            k0 = k - step
            if k0 < 0:
                continue
            w = r.length
            if w > INF - d:
                continue
            nd = d + w
            s2 = u * L + k0
            if nd < f[s2]:
                f[s2] = nd
                heapq.heappush(h, (nd, s2))
    return f


def dijkstra(adj: list[dict[int, Road]], n: int, src: int, limit: int) -> list[int]:
    dist: list[int] = [INF] * n
    dist[src] = 0
    h: list[tuple[int, int]] = [(0, src)]
    while len(h) > 0:
        d, v = heapq.heappop(h)
        if d > dist[v]:
            continue
        for u in adj[v]:
            r = adj[v][u]
            if not r.is_open:
                continue
            w = r.length
            if w > limit - d:
                continue
            nd = d + w
            if nd < dist[u]:
                dist[u] = nd
                heapq.heappush(h, (nd, u))
    return dist


def find(uf: list[int], x: int) -> int:
    while uf[x] != x:
        uf[x] = uf[uf[x]]
        x = uf[x]
    return x


def critical_pairs(adj: list[dict[int, Road]], n: int, names: list[str]) -> list[tuple[str, str]]:
    nbrs: list[list[int]] = []
    for v in range(n):
        lst: list[int] = []
        for u in adj[v]:
            if adj[v][u].is_open:
                lst.append(u)
        nbrs.append(lst)
    disc: list[int] = [-1] * n
    low: list[int] = [0] * n
    par: list[int] = [-1] * n
    it: list[int] = [0] * n
    res: list[tuple[str, str]] = []
    stack: list[int] = []
    timer = 0
    for s in range(n):
        if disc[s] != -1:
            continue
        disc[s] = timer
        low[s] = timer
        timer += 1
        stack.append(s)
        while len(stack) > 0:
            v = stack[-1]
            if it[v] < len(nbrs[v]):
                u = nbrs[v][it[v]]
                it[v] += 1
                if u == par[v]:
                    continue
                if disc[u] == -1:
                    par[u] = v
                    disc[u] = timer
                    low[u] = timer
                    timer += 1
                    stack.append(u)
                else:
                    if disc[u] < low[v]:
                        low[v] = disc[u]
            else:
                stack.pop()
                p = par[v]
                if p != -1:
                    if low[v] < low[p]:
                        low[p] = low[v]
                    if low[v] > disc[p]:
                        na = names[v]
                        nb = names[p]
                        if na < nb:
                            res.append((na, nb))
                        else:
                            res.append((nb, na))
    res.sort()
    return res


def main() -> None:
    data = sys.stdin.read().splitlines()
    index: dict[str, int] = {}
    names: list[str] = []
    adj: list[dict[int, Road]] = []
    out: list[str] = []
    for line in data:
        parts = line.split()
        if len(parts) == 0:
            continue
        cmd = parts[0]
        if cmd == "town":
            a = parts[1]
            if a in index:
                out.append(f"error: town {a} exists")
            else:
                ensure_town(a, index, names, adj)
        elif cmd == "road":
            a = parts[1]
            b = parts[2]
            w = int(parts[3])
            toll = len(parts) > 4 and parts[4] == "toll"
            if a == b:
                out.append("error: same town")
            elif known_road(a, b, index, adj):
                out.append(f"error: road {a} {b} exists")
            else:
                ia = ensure_town(a, index, names, adj)
                ib = ensure_town(b, index, names, adj)
                r = Road(ia, ib, w, toll, True)
                adj[ia][ib] = r
                adj[ib][ia] = r
        elif cmd == "remove":
            a = parts[1]
            b = parts[2]
            if known_road(a, b, index, adj):
                ia = index[a]
                ib = index[b]
                adj[ia].pop(ib)
                adj[ib].pop(ia)
            else:
                out.append(f"error: no road {a} {b}")
        elif cmd == "close":
            a = parts[1]
            b = parts[2]
            if not known_road(a, b, index, adj):
                out.append(f"error: no road {a} {b}")
            else:
                r = adj[index[a]][index[b]]
                if not r.is_open:
                    out.append(f"error: road {a} {b} is closed")
                else:
                    r.is_open = False
        elif cmd == "open":
            a = parts[1]
            b = parts[2]
            if not known_road(a, b, index, adj):
                out.append(f"error: no road {a} {b}")
            else:
                r = adj[index[a]][index[b]]
                if r.is_open:
                    out.append(f"error: road {a} {b} is open")
                else:
                    r.is_open = True
        elif cmd == "route":
            a = parts[1]
            b = parts[2]
            lim = len(parts) > 3
            K = 0
            if lim:
                K = int(parts[3])
            if a not in index:
                out.append(f"error: unknown town {a}")
            elif b not in index:
                out.append(f"error: unknown town {b}")
            elif a == b:
                out.append(f"0: {a}")
            else:
                ia = index[a]
                ib = index[b]
                n = len(names)
                L = 1
                if lim:
                    L = K + 1
                f = layered(adj, n, L, lim, ib)
                if f[ia * L] >= INF:
                    out.append("no route")
                else:
                    total_len = f[ia * L]
                    path: list[str] = [a]
                    u = ia
                    k = 0
                    while u != ib:
                        cur = f[u * L + k]
                        bestv = -1
                        bestk = 0
                        for v in adj[u]:
                            r = adj[u][v]
                            if not r.is_open:
                                continue
                            step = 0
                            if lim and r.toll:
                                step = 1
                            k2 = k + step
                            if k2 >= L:
                                continue
                            f2 = f[v * L + k2]
                            if f2 >= INF:
                                continue
                            if cur - f2 == r.length:
                                if bestv == -1 or names[v] < names[bestv]:
                                    bestv = v
                                    bestk = k2
                        u = bestv
                        k = bestk
                        path.append(names[u])
                    out.append(f"{total_len}: " + " > ".join(path))
        elif cmd == "near":
            a = parts[1]
            D = int(parts[2])
            if a not in index:
                out.append(f"error: unknown town {a}")
            else:
                ia = index[a]
                n = len(names)
                dist = dijkstra(adj, n, ia, D)
                items: list[tuple[int, str]] = []
                for v in range(n):
                    if v != ia and dist[v] <= D:
                        items.append((dist[v], names[v]))
                items.sort()
                if len(items) == 0:
                    out.append("none")
                else:
                    strs: list[str] = []
                    for it2 in items:
                        strs.append(f"{it2[1]}={it2[0]}")
                    out.append(" ".join(strs))
        elif cmd == "regions":
            n = len(names)
            comp: list[int] = [-1] * n
            groups: list[tuple[int, str]] = []
            stack2: list[int] = []
            for s in range(n):
                if comp[s] != -1:
                    continue
                comp[s] = s
                size = 0
                best = names[s]
                stack2.append(s)
                while len(stack2) > 0:
                    v = stack2.pop()
                    size += 1
                    if names[v] < best:
                        best = names[v]
                    for u in adj[v]:
                        if adj[v][u].is_open and comp[u] == -1:
                            comp[u] = s
                            stack2.append(u)
                groups.append((-size, best))
            groups.sort()
            line = f"regions {len(groups)}:"
            for g in groups:
                line += f" {-g[0]}/{g[1]}"
            out.append(line)
        elif cmd == "critical":
            pairs = critical_pairs(adj, len(names), names)
            if len(pairs) == 0:
                out.append("none")
            else:
                strs2: list[str] = []
                for p in pairs:
                    strs2.append(f"{p[0]}-{p[1]}")
                out.append(" ".join(strs2))
        elif cmd == "network":
            n = len(names)
            edges: list[tuple[int, int, int]] = []
            for v in range(n):
                for u in adj[v]:
                    if u > v and adj[v][u].is_open:
                        edges.append((adj[v][u].length, v, u))
            edges.sort()
            uf: list[int] = []
            for i in range(n):
                uf.append(i)
            cnt = 0
            tot = 0
            for e in edges:
                ra = find(uf, e[1])
                rb = find(uf, e[2])
                if ra != rb:
                    uf[ra] = rb
                    cnt += 1
                    tot += e[0]
            out.append(f"network {cnt} {tot}")
    if len(out) > 0:
        sys.stdout.write("\n".join(out) + "\n")


main()
```