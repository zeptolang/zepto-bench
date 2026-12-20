```zepto
class Road:
    a: int
    b: int
    length: int
    toll: bool
    is_open: bool

INF: int = 9000000000000000000

ids: dict[str, int] = {}
names: list[str] = []
adj: list[list[Road]] = []
roads: dict[tuple[int, int], Road] = {}

def key(a: int, b: int) -> tuple[int, int]:
    if a < b:
        return (a, b)
    return (b, a)

def other(rd: Road, u: int) -> int:
    if rd.a == u:
        return rd.b
    return rd.a

def add_town(name: str) -> int:
    t = len(names)
    ids[name] = t
    names.append(name)
    row: list[Road] = []
    adj.append(row)
    return t

def layered(target: int, kmax: int, use_toll: bool) -> list[list[int]]:
    n = len(names)
    layers: list[list[int]] = []
    heap: list[tuple[int, int]] = []
    for r in range(kmax + 1):
        g = [INF] * n
        if use_toll and r > 0:
            prev = layers[r - 1]
            for v in range(n):
                for rd in adj[v]:
                    if rd.is_open and rd.toll:
                        pw = prev[other(rd, v)]
                        if pw < INF and pw + rd.length < g[v]:
                            g[v] = pw + rd.length
        g[target] = 0
        for v in range(n):
            if g[v] < INF:
                heappush(heap, (g[v], v))
        while len(heap) > 0:
            item = heappop(heap)
            d = item[0]
            u = item[1]
            if d <= g[u]:
                for rd in adj[u]:
                    if rd.is_open and not (use_toll and rd.toll):
                        w = other(rd, u)
                        nd = d + rd.length
                        if nd < g[w]:
                            g[w] = nd
                            heappush(heap, (nd, w))
        layers.append(g)
    return layers

def do_route(ia: int, ib: int, kmax: int, use_toll: bool) -> str:
    layers = layered(ib, kmax, use_toll)
    r = kmax
    total = layers[r][ia]
    if total >= INF:
        return "no route"
    path: list[str] = [names[ia]]
    v = ia
    while v != ib:
        best = -1
        bt = 0
        cur = layers[r][v]
        for rd in adj[v]:
            if rd.is_open:
                t = 0
                if use_toll and rd.toll:
                    t = 1
                r2 = r - t
                if r2 >= 0:
                    w = other(rd, v)
                    gw = layers[r2][w]
                    if gw < INF and gw + rd.length == cur:
                        if best < 0 or names[w] < names[best]:
                            best = w
                            bt = t
        r = r - bt
        v = best
        path.append(names[v])
    return str(total) + ": " + " > ".join(path)

def do_near(ia: int, d: int) -> str:
    g = layered(ia, 0, False)[0]
    items: list[tuple[int, str]] = []
    for v in range(len(names)):
        if v != ia and g[v] <= d:
            items.append((g[v], names[v]))
    items.sort()
    if len(items) == 0:
        return "none"
    parts: list[str] = []
    for it in items:
        parts.append(it[1] + "=" + str(it[0]))
    return " ".join(parts)

def do_regions() -> str:
    n = len(names)
    seen: list[bool] = [False] * n
    items: list[tuple[int, str]] = []
    stack: list[int] = []
    for s in range(n):
        if seen[s]:
            continue
        seen[s] = True
        stack.append(s)
        size = 0
        best = names[s]
        while len(stack) > 0:
            u = stack.pop()
            size += 1
            if names[u] < best:
                best = names[u]
            for rd in adj[u]:
                if rd.is_open:
                    w = other(rd, u)
                    if not seen[w]:
                        seen[w] = True
                        stack.append(w)
        items.append((-size, best))
    items.sort()
    out = "regions " + str(len(items)) + ":"
    for it in items:
        out = out + " " + str(-it[0]) + "/" + it[1]
    return out

def do_critical() -> str:
    n = len(names)
    disc: list[int] = []
    low: list[int] = []
    par: list[int] = []
    it: list[int] = []
    for i in range(n):
        disc.append(-1)
        low.append(0)
        par.append(-1)
        it.append(0)
    res: list[tuple[str, str]] = []
    timer = 0
    stack: list[int] = []
    for root in range(n):
        if disc[root] != -1:
            continue
        disc[root] = timer
        low[root] = timer
        timer += 1
        stack.append(root)
        while len(stack) > 0:
            u = stack[len(stack) - 1]
            if it[u] < len(adj[u]):
                rd = adj[u][it[u]]
                it[u] = it[u] + 1
                if rd.is_open:
                    w = other(rd, u)
                    if w != par[u]:
                        if disc[w] == -1:
                            disc[w] = timer
                            low[w] = timer
                            timer += 1
                            par[w] = u
                            stack.append(w)
                        elif disc[w] < low[u]:
                            low[u] = disc[w]
            else:
                stack.pop()
                p = par[u]
                if p != -1:
                    if low[u] < low[p]:
                        low[p] = low[u]
                    if low[u] > disc[p]:
                        a = names[p]
                        b = names[u]
                        if a < b:
                            res.append((a, b))
                        else:
                            res.append((b, a))
    res.sort()
    if len(res) == 0:
        return "none"
    parts: list[str] = []
    for pr in res:
        parts.append(pr[0] + "-" + pr[1])
    return " ".join(parts)

def find(par: list[int], x: int) -> int:
    y = x
    while par[y] != y:
        par[y] = par[par[y]]
        y = par[y]
    return y

def do_network() -> str:
    n = len(names)
    edges: list[tuple[int, int, int]] = []
    for u in range(n):
        for rd in adj[u]:
            if rd.is_open and rd.a == u:
                edges.append((rd.length, rd.a, rd.b))
    edges.sort()
    par: list[int] = []
    for i in range(n):
        par.append(i)
    cnt = 0
    total = 0
    for e in edges:
        x = find(par, e[1])
        y = find(par, e[2])
        if x != y:
            par[x] = y
            cnt += 1
            total += e[0]
    return "network " + str(cnt) + " " + str(total)

def main():
    for line in read_lines():
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "town":
            name = parts[1]
            if name in ids:
                print("error: town " + name + " exists")
            else:
                add_town(name)
        elif cmd == "road":
            na = parts[1]
            nb = parts[2]
            L = int(parts[3])
            tl = len(parts) > 4
            if na == nb:
                print("error: same town")
            else:
                ia = ids.get(na, -1)
                ib = ids.get(nb, -1)
                if ia >= 0 and ib >= 0 and key(ia, ib) in roads:
                    print("error: road " + na + " " + nb + " exists")
                else:
                    if ia < 0:
                        ia = add_town(na)
                    if ib < 0:
                        ib = add_town(nb)
                    rd = Road(a=ia, b=ib, length=L, toll=tl, is_open=True)
                    roads[key(ia, ib)] = rd
                    adj[ia].append(rd)
                    adj[ib].append(rd)
        elif cmd == "remove" or cmd == "close" or cmd == "open":
            na = parts[1]
            nb = parts[2]
            ia = ids.get(na, -1)
            ib = ids.get(nb, -1)
            k = key(ia, ib)
            if ia < 0 or ib < 0 or k not in roads:
                print("error: no road " + na + " " + nb)
            else:
                rd = roads[k]
                if cmd == "remove":
                    roads.pop(k)
                    adj[ia].remove(rd)
                    adj[ib].remove(rd)
                elif cmd == "close":
                    if not rd.is_open:
                        print("error: road " + na + " " + nb + " is closed")
                    else:
                        rd.is_open = False
                else:
                    if rd.is_open:
                        print("error: road " + na + " " + nb + " is open")
                    else:
                        rd.is_open = True
        elif cmd == "route":
            na = parts[1]
            nb = parts[2]
            ia = ids.get(na, -1)
            ib = ids.get(nb, -1)
            if ia < 0:
                print("error: unknown town " + na)
            elif ib < 0:
                print("error: unknown town " + nb)
            elif ia == ib:
                print("0: " + na)
            elif len(parts) > 3:
                print(do_route(ia, ib, int(parts[3]), True))
            else:
                print(do_route(ia, ib, 0, False))
        elif cmd == "near":
            na = parts[1]
            ia = ids.get(na, -1)
            if ia < 0:
                print("error: unknown town " + na)
            else:
                print(do_near(ia, int(parts[2])))
        elif cmd == "regions":
            print(do_regions())
        elif cmd == "critical":
            print(do_critical())
        elif cmd == "network":
            print(do_network())
```