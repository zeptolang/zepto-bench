```zepto
class Road:
    length: int
    toll: bool
    is_open: bool

class Graph:
    ids: dict[str, int]
    names: list[str]
    nbr: list[dict[int, Road]]

def get_id(g: Graph, name: str) -> int:
    if name in g.ids:
        return g.ids[name]
    i = len(g.names)
    g.ids[name] = i
    g.names.append(name)
    empty: dict[int, Road] = {}
    g.nbr.append(empty)
    return i

def get_road(g: Graph, a: str, b: str) -> Road | None:
    if a not in g.ids or b not in g.ids:
        return None
    ia = g.ids[a]
    ib = g.ids[b]
    return g.nbr[ia].get(ib)

def dijk(g: Graph, sources: list[int], L: int, lim: bool, rev: bool) -> list[int]:
    n = len(g.names)
    inf = 9223372036854775807
    dist = [inf] * (n * L)
    h: list[tuple[int, int]] = []
    for s in sources:
        dist[s] = 0
        heappush(h, (0, s))
    while len(h) > 0:
        item = heappop(h)
        d = item[0]
        st = item[1]
        if d > dist[st]:
            continue
        x = st // L
        s = st % L
        for y, r in g.nbr[x].items():
            if not r.is_open:
                continue
            sh = 0
            if lim and r.toll:
                sh = 1
            t = s + sh
            if rev:
                t = s - sh
            if t < 0 or t >= L:
                continue
            ns = y * L + t
            nd = d + r.length
            if nd < dist[ns]:
                dist[ns] = nd
                heappush(h, (nd, ns))
    return dist

def route_cmd(g: Graph, a: str, b: str, lim: bool, K: int):
    A = g.ids[a]
    B = g.ids[b]
    if A == B:
        print(f"0: {a}")
        return
    L = 1
    if lim:
        L = K + 1
    targets: list[int] = []
    for s in range(L):
        targets.append(B * L + s)
    gd = dijk(g, targets, L, lim, True)
    inf = 9223372036854775807
    total = gd[A * L]
    if total == inf:
        print("no route")
        return
    path: list[str] = [a]
    cur = A
    s = 0
    while cur != B:
        cd = gd[cur * L + s]
        best = -1
        bestname = ""
        bests = 0
        for y, r in g.nbr[cur].items():
            if not r.is_open:
                continue
            sh = 0
            if lim and r.toll:
                sh = 1
            t = s + sh
            if t >= L:
                continue
            gy = gd[y * L + t]
            if gy == inf:
                continue
            if gy + r.length == cd:
                nm = g.names[y]
                if best < 0 or nm < bestname:
                    best = y
                    bestname = nm
                    bests = t
        cur = best
        s = bests
        path.append(bestname)
    print(f"{total}: " + " > ".join(path))

def near_cmd(g: Graph, a: str, d: int):
    A = g.ids[a]
    dist = dijk(g, [A], 1, False, False)
    res: list[tuple[int, str]] = []
    for i in range(len(g.names)):
        if i != A and dist[i] <= d:
            res.append((dist[i], g.names[i]))
    res.sort()
    if len(res) == 0:
        print("none")
    else:
        print(" ".join([f"{t[1]}={t[0]}" for t in res]))

def regions_cmd(g: Graph):
    n = len(g.names)
    comp = [-1] * n
    comps: list[tuple[int, str]] = []
    for i in range(n):
        if comp[i] == -1:
            comp[i] = i
            stack = [i]
            size = 0
            best = g.names[i]
            while len(stack) > 0:
                x = stack.pop()
                size += 1
                if g.names[x] < best:
                    best = g.names[x]
                for y, r in g.nbr[x].items():
                    if r.is_open and comp[y] == -1:
                        comp[y] = i
                        stack.append(y)
            comps.append((-size, best))
    comps.sort()
    line = f"regions {len(comps)}:"
    for c in comps:
        sz = -c[0]
        line = line + f" {sz}/{c[1]}"
    print(line)

def dfs(g: Graph, u: int, parent: int, tin: list[int], low: list[int], timer: list[int], out: list[tuple[int, int]]):
    timer[0] += 1
    tin[u] = timer[0]
    low[u] = timer[0]
    for v, r in g.nbr[u].items():
        if not r.is_open or v == parent:
            continue
        if tin[v] != 0:
            if tin[v] < low[u]:
                low[u] = tin[v]
        else:
            dfs(g, v, u, tin, low, timer, out)
            if low[v] < low[u]:
                low[u] = low[v]
            if low[v] > tin[u]:
                out.append((u, v))

def critical_cmd(g: Graph):
    n = len(g.names)
    tin = [0] * n
    low = [0] * n
    timer = [0]
    out: list[tuple[int, int]] = []
    for i in range(n):
        if tin[i] == 0:
            dfs(g, i, -1, tin, low, timer, out)
    pairs: list[tuple[str, str]] = []
    for e in out:
        a = g.names[e[0]]
        b = g.names[e[1]]
        if a < b:
            pairs.append((a, b))
        else:
            pairs.append((b, a))
    pairs.sort()
    if len(pairs) == 0:
        print("none")
    else:
        print(" ".join([f"{p[0]}-{p[1]}" for p in pairs]))

def find(uf: list[int], x: int) -> int:
    while uf[x] != x:
        uf[x] = uf[uf[x]]
        x = uf[x]
    return x

def network_cmd(g: Graph):
    n = len(g.names)
    edges: list[tuple[int, int, int]] = []
    for i in range(n):
        for j, r in g.nbr[i].items():
            if i < j and r.is_open:
                edges.append((r.length, i, j))
    edges.sort()
    uf = [i for i in range(n)]
    cnt = 0
    total = 0
    for e in edges:
        ra = find(uf, e[1])
        rb = find(uf, e[2])
        if ra != rb:
            uf[ra] = rb
            cnt += 1
            total += e[0]
    print(f"network {cnt} {total}")

def handle(g: Graph, line: str):
    parts = line.split(" ")
    cmd = parts[0]
    if cmd == "town":
        name = parts[1]
        if name in g.ids:
            print(f"error: town {name} exists")
        else:
            get_id(g, name)
    elif cmd == "road":
        a = parts[1]
        b = parts[2]
        ln = int(parts[3])
        toll = len(parts) == 5
        if a == b:
            print("error: same town")
        elif get_road(g, a, b) is not None:
            print(f"error: road {a} {b} exists")
        else:
            ia = get_id(g, a)
            ib = get_id(g, b)
            r = Road(length=ln, toll=toll, is_open=True)
            g.nbr[ia][ib] = r
            g.nbr[ib][ia] = r
    elif cmd == "remove":
        a = parts[1]
        b = parts[2]
        r = get_road(g, a, b)
        if r is None:
            print(f"error: no road {a} {b}")
        else:
            ia = g.ids[a]
            ib = g.ids[b]
            g.nbr[ia].pop(ib)
            g.nbr[ib].pop(ia)
    elif cmd == "close":
        a = parts[1]
        b = parts[2]
        r = get_road(g, a, b)
        if r is None:
            print(f"error: no road {a} {b}")
        elif not r.is_open:
            print(f"error: road {a} {b} is closed")
        else:
            r.is_open = False
    elif cmd == "open":
        a = parts[1]
        b = parts[2]
        r = get_road(g, a, b)
        if r is None:
            print(f"error: no road {a} {b}")
        elif r.is_open:
            print(f"error: road {a} {b} is open")
        else:
            r.is_open = True
    elif cmd == "route":
        a = parts[1]
        b = parts[2]
        if a not in g.ids:
            print(f"error: unknown town {a}")
            return
        if b not in g.ids:
            print(f"error: unknown town {b}")
            return
        if len(parts) == 4:
            route_cmd(g, a, b, True, int(parts[3]))
        else:
            route_cmd(g, a, b, False, 0)
    elif cmd == "near":
        a = parts[1]
        d = int(parts[2])
        if a not in g.ids:
            print(f"error: unknown town {a}")
            return
        near_cmd(g, a, d)
    elif cmd == "regions":
        regions_cmd(g)
    elif cmd == "critical":
        critical_cmd(g)
    elif cmd == "network":
        network_cmd(g)

def main():
    ids: dict[str, int] = {}
    names: list[str] = []
    nbr: list[dict[int, Road]] = []
    g = Graph(ids=ids, names=names, nbr=nbr)
    for line in read_lines():
        if len(line) > 0:
            handle(g, line)
```