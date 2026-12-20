```zepto
class Road:
    a: int
    b: int
    length: int
    toll: bool
    closed: bool = False
    alive: bool = True


class Net:
    idx: dict[str, int] = {}
    names: list[str] = []
    adj: list[list[Road]] = []
    roads: dict[tuple[int, int], Road] = {}
    all_roads: list[Road] = []


def usable(r: Road) -> bool:
    return r.alive and not r.closed


def other(r: Road, v: int) -> int:
    if r.a == v:
        return r.b
    return r.a


def norm_key(a: int, b: int) -> tuple[int, int]:
    if a < b:
        return (a, b)
    return (b, a)


def find_road(net: Net, a: int, b: int) -> Road | None:
    r = net.roads.get(norm_key(a, b))
    if r is None:
        return None
    if not r.alive:
        return None
    return r


def road_between(net: Net, an: str, bn: str) -> Road | None:
    ai = net.idx.get(an)
    if ai is None:
        return None
    bi = net.idx.get(bn)
    if bi is None:
        return None
    return find_road(net, ai, bi)


def add_town(net: Net, name: str) -> int:
    i = len(net.names)
    net.idx[name] = i
    net.names.append(name)
    empty: list[Road] = []
    net.adj.append(empty)
    return i


def ensure_town(net: Net, name: str) -> int:
    i = net.idx.get(name)
    if i is None:
        return add_town(net, name)
    return i


def cmd_town(net: Net, name: str):
    if net.idx.get(name) is not None:
        print(f"error: town {name} exists")
        return
    add_town(net, name)


def cmd_road(net: Net, an: str, bn: str, ln: int, toll: bool):
    if an == bn:
        print("error: same town")
        return
    if road_between(net, an, bn) is not None:
        print(f"error: road {an} {bn} exists")
        return
    ai = ensure_town(net, an)
    bi = ensure_town(net, bn)
    r = Road(ai, bi, ln, toll)
    net.roads[norm_key(ai, bi)] = r
    net.all_roads.append(r)
    net.adj[ai].append(r)
    net.adj[bi].append(r)


def cmd_change(net: Net, cmd: str, an: str, bn: str):
    r = road_between(net, an, bn)
    if r is None:
        print(f"error: no road {an} {bn}")
        return
    if cmd == "remove":
        r.alive = False
    elif cmd == "close":
        if r.closed:
            print(f"error: road {an} {bn} is closed")
        else:
            r.closed = True
    else:
        if not r.closed:
            print(f"error: road {an} {bn} is open")
        else:
            r.closed = False


def cmd_route(net: Net, an: str, bn: str, limited: bool, k: int):
    a = net.idx.get(an)
    if a is None:
        print(f"error: unknown town {an}")
        return
    b = net.idx.get(bn)
    if b is None:
        print(f"error: unknown town {bn}")
        return
    if a == b:
        print(f"0: {an}")
        return
    INF = 4611686018427387904
    maxb = 0
    if limited:
        maxb = k
    L = maxb + 1
    n = len(net.names)
    dist: list[int] = [INF] * (n * L)
    h: list[tuple[int, int]] = []
    for s in range(L):
        st0 = b * L + s
        dist[st0] = 0
        heappush(h, (0, st0))
    target = a * L + maxb
    while len(h) > 0:
        item = heappop(h)
        d = item[0]
        st = item[1]
        if d > dist[st]:
            continue
        if st == target:
            break
        v = st // L
        s = st % L
        for r in net.adj[v]:
            if usable(r):
                u = other(r, v)
                sp = s
                if limited and r.toll:
                    sp = s + 1
                if sp <= maxb:
                    nd = d + r.length
                    ns = u * L + sp
                    if nd < dist[ns]:
                        dist[ns] = nd
                        heappush(h, (nd, ns))
    total = dist[target]
    if total >= INF:
        print("no route")
        return
    path: list[str] = [an]
    cur: list[int] = [target]
    while True:
        cu: list[int] = []
        cs: list[int] = []
        for st in cur:
            v = st // L
            s = st % L
            dv = dist[st]
            for r in net.adj[v]:
                if usable(r):
                    u = other(r, v)
                    dec = 0
                    if limited and r.toll:
                        dec = 1
                    sp = s - dec
                    if sp >= 0:
                        ns = u * L + sp
                        if dist[ns] < INF and r.length + dist[ns] == dv:
                            cu.append(u)
                            cs.append(ns)
        best = cu[0]
        for u in cu:
            if net.names[u] < net.names[best]:
                best = u
        nxt: list[int] = []
        for i in range(len(cu)):
            if cu[i] == best:
                if cs[i] not in nxt:
                    nxt.append(cs[i])
        path.append(net.names[best])
        if best == b:
            break
        cur = nxt
    print(f"{total}: " + " > ".join(path))


def cmd_near(net: Net, an: str, d: int):
    a = net.idx.get(an)
    if a is None:
        print(f"error: unknown town {an}")
        return
    n = len(net.names)
    INF = 4611686018427387904
    dist: list[int] = [INF] * n
    dist[a] = 0
    h: list[tuple[int, int]] = [(0, a)]
    res: list[tuple[int, str]] = []
    while len(h) > 0:
        item = heappop(h)
        du = item[0]
        v = item[1]
        if du > dist[v]:
            continue
        if v != a:
            res.append((du, net.names[v]))
        for r in net.adj[v]:
            if usable(r):
                u = other(r, v)
                nd = du + r.length
                if nd <= d and nd < dist[u]:
                    dist[u] = nd
                    heappush(h, (nd, u))
    res.sort()
    if len(res) == 0:
        print("none")
        return
    pieces: list[str] = []
    for t in res:
        pieces.append(f"{t[1]}={t[0]}")
    print(" ".join(pieces))


def cmd_regions(net: Net):
    n = len(net.names)
    seen: list[bool] = [False] * n
    found: list[tuple[int, str]] = []
    for s in range(n):
        if seen[s]:
            continue
        seen[s] = True
        stack: list[int] = [s]
        size = 0
        best = net.names[s]
        while len(stack) > 0:
            v = stack.pop()
            size += 1
            if net.names[v] < best:
                best = net.names[v]
            for r in net.adj[v]:
                if usable(r):
                    u = other(r, v)
                    if not seen[u]:
                        seen[u] = True
                        stack.append(u)
        found.append((-size, best))
    found.sort()
    line = f"regions {len(found)}:"
    for t in found:
        sz = -t[0]
        line = line + f" {sz}/{t[1]}"
    print(line)


def dfs_bridge(net: Net, v: int, parent: int, tin: list[int], low: list[int], timer: list[int], out: list[tuple[str, str]]):
    tin[v] = timer[0]
    low[v] = timer[0]
    timer[0] = timer[0] + 1
    for r in net.adj[v]:
        if usable(r):
            u = other(r, v)
            if u != parent:
                if tin[u] == -1:
                    dfs_bridge(net, u, v, tin, low, timer, out)
                    if low[u] < low[v]:
                        low[v] = low[u]
                    if low[u] > tin[v]:
                        na = net.names[v]
                        nb = net.names[u]
                        if na < nb:
                            out.append((na, nb))
                        else:
                            out.append((nb, na))
                else:
                    if tin[u] < low[v]:
                        low[v] = tin[u]


def cmd_critical(net: Net):
    n = len(net.names)
    tin: list[int] = [-1] * n
    low: list[int] = [0] * n
    timer: list[int] = [0]
    out: list[tuple[str, str]] = []
    for s in range(n):
        if tin[s] == -1:
            dfs_bridge(net, s, -1, tin, low, timer, out)
    out.sort()
    if len(out) == 0:
        print("none")
        return
    pieces: list[str] = []
    for t in out:
        pieces.append(f"{t[0]}-{t[1]}")
    print(" ".join(pieces))


def find(dsu: list[int], x: int) -> int:
    while dsu[x] != x:
        dsu[x] = dsu[dsu[x]]
        x = dsu[x]
    return x


def cmd_network(net: Net):
    n = len(net.names)
    cand: list[Road] = []
    for r in net.all_roads:
        if usable(r):
            cand.append(r)
    keys: list[tuple[int, int]] = []
    for i in range(len(cand)):
        keys.append((cand[i].length, i))
    keys.sort()
    dsu: list[int] = [i for i in range(n)]
    cnt = 0
    total = 0
    for k in keys:
        r = cand[k[1]]
        x = find(dsu, r.a)
        y = find(dsu, r.b)
        if x != y:
            dsu[x] = y
            cnt += 1
            total += r.length
    print(f"network {cnt} {total}")


def main():
    net = Net()
    for raw in read_lines():
        line = raw.strip()
        if line == "":
            continue
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "town":
            cmd_town(net, parts[1])
        elif cmd == "road":
            cmd_road(net, parts[1], parts[2], int(parts[3]), len(parts) == 5)
        elif cmd == "remove" or cmd == "close" or cmd == "open":
            cmd_change(net, cmd, parts[1], parts[2])
        elif cmd == "route":
            if len(parts) == 4:
                cmd_route(net, parts[1], parts[2], True, int(parts[3]))
            else:
                cmd_route(net, parts[1], parts[2], False, 0)
        elif cmd == "near":
            cmd_near(net, parts[1], int(parts[2]))
        elif cmd == "regions":
            cmd_regions(net)
        elif cmd == "critical":
            cmd_critical(net)
        elif cmd == "network":
            cmd_network(net)


main()
```