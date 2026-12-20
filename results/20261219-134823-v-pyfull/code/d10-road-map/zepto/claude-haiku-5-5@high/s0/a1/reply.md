```zepto
# Road map: towns and roads with route, near, regions, critical and network queries.

class Road:
    length: int
    toll: bool
    is_open: bool

INF: int = 4611686018427387904

names: list[str] = []
ids: dict[str, int] = {}
adj: list[dict[int, Road]] = []

def find(name: str) -> int:
    if name in ids:
        return ids[name]
    return -1

def add_town(name: str) -> int:
    i = len(names)
    names.append(name)
    ids[name] = i
    d: dict[int, Road] = {}
    adj.append(d)
    return i

def get_road(an: str, bn: str) -> Road | None:
    ia = find(an)
    ib = find(bn)
    if ia < 0 or ib < 0:
        return None
    return adj[ia].get(ib)

# Distances to target. Index of state (v, k) is v * L + k, where k is the
# remaining toll budget (at most k tolls remain). Unlimited uses L = 1.
def dist_to(target: int, L: int, limited: bool) -> list[int]:
    n = len(names)
    g: list[int] = [INF] * (n * L)
    h: list[tuple[int, int]] = []
    for k in range(L):
        s = target * L + k
        g[s] = 0
        heappush(h, (0, s))
    while len(h) > 0:
        d, s = heappop(h)
        if d > g[s]:
            continue
        v = s // L
        k = s % L
        for u, rd in adj[v].items():
            if not rd.is_open:
                continue
            kk = 0
            if limited:
                kk = k
                if rd.toll:
                    kk = k + 1
                if kk >= L:
                    continue
            ns = u * L + kk
            nd = d + rd.length
            if nd < g[ns]:
                g[ns] = nd
                heappush(h, (nd, ns))
    return g

def do_route(a: int, b: int, limited: bool, k_max: int):
    L = 1
    if limited:
        L = k_max + 1
    g = dist_to(b, L, limited)
    total = g[a * L + (L - 1)]
    if total >= INF:
        print("no route")
        return
    path: list[str] = [names[a]]
    v = a
    k = L - 1
    while v != b:
        cur = g[v * L + k]
        best = -1
        bestk = 0
        for u, rd in adj[v].items():
            if not rd.is_open:
                continue
            kk = 0
            if limited:
                kk = k
                if rd.toll:
                    kk = k - 1
                if kk < 0:
                    continue
            gu = g[u * L + kk]
            if gu >= INF:
                continue
            if gu + rd.length == cur:
                if best == -1:
                    best = u
                    bestk = kk
                elif names[u] < names[best]:
                    best = u
                    bestk = kk
        if best == -1:
            break
        v = best
        k = bestk
        path.append(names[v])
    print(f"{total}: " + " > ".join(path))

def cmd_near(an: str, D: int):
    ia = find(an)
    if ia < 0:
        print(f"error: unknown town {an}")
        return
    g = dist_to(ia, 1, False)
    res: list[tuple[int, str]] = []
    for v in range(len(names)):
        if v != ia and g[v] < INF and g[v] <= D:
            res.append((g[v], names[v]))
    res.sort()
    if len(res) == 0:
        print("none")
    else:
        out_parts: list[str] = []
        for d, nm in res:
            out_parts.append(f"{nm}={d}")
        print(" ".join(out_parts))

def cmd_regions():
    n = len(names)
    seen: list[bool] = [False] * n
    comps: list[tuple[int, str]] = []
    for s in range(n):
        if seen[s]:
            continue
        seen[s] = True
        stack: list[int] = [s]
        size = 0
        best = names[s]
        while len(stack) > 0:
            v = stack.pop()
            size += 1
            if names[v] < best:
                best = names[v]
            for u, rd in adj[v].items():
                if rd.is_open and not seen[u]:
                    seen[u] = True
                    stack.append(u)
        comps.append((-size, best))
    comps.sort()
    out = f"regions {len(comps)}:"
    for sz, nm in comps:
        out += f" {-sz}/{nm}"
    print(out)

def cmd_critical():
    n = len(names)
    g: list[list[int]] = []
    for v in range(n):
        lst: list[int] = []
        for u, rd in adj[v].items():
            if rd.is_open:
                lst.append(u)
        g.append(lst)
    tin: list[int] = [-1] * n
    low: list[int] = [0] * n
    par: list[int] = [-1] * n
    ptr: list[int] = [0] * n
    timer = 0
    pairs: list[tuple[str, str]] = []
    stack: list[int] = []
    for s in range(n):
        if tin[s] != -1:
            continue
        tin[s] = timer
        low[s] = timer
        timer += 1
        stack.append(s)
        while len(stack) > 0:
            v = stack[len(stack) - 1]
            if ptr[v] < len(g[v]):
                u = g[v][ptr[v]]
                ptr[v] += 1
                if u == par[v]:
                    continue
                if tin[u] == -1:
                    par[u] = v
                    tin[u] = timer
                    low[u] = timer
                    timer += 1
                    stack.append(u)
                elif tin[u] < low[v]:
                    low[v] = tin[u]
            else:
                stack.pop()
                p = par[v]
                if p != -1:
                    if low[v] < low[p]:
                        low[p] = low[v]
                    if low[v] > tin[p]:
                        x1 = names[p]
                        x2 = names[v]
                        if x1 < x2:
                            pairs.append((x1, x2))
                        else:
                            pairs.append((x2, x1))
    pairs.sort()
    if len(pairs) == 0:
        print("none")
    else:
        out: list[str] = []
        for x1, x2 in pairs:
            out.append(f"{x1}-{x2}")
        print(" ".join(out))

def root_of(parent: list[int], x: int) -> int:
    y = x
    while parent[y] != y:
        parent[y] = parent[parent[y]]
        y = parent[y]
    return y

def cmd_network():
    n = len(names)
    edges: list[tuple[int, int, int]] = []
    for u in range(n):
        for v, rd in adj[u].items():
            if v > u and rd.is_open:
                edges.append((rd.length, u, v))
    edges.sort()
    parent: list[int] = []
    for i in range(n):
        parent.append(i)
    cnt = 0
    total = 0
    for w, u, v in edges:
        ru = root_of(parent, u)
        rv = root_of(parent, v)
        if ru != rv:
            parent[ru] = rv
            cnt += 1
            total += w
    print(f"network {cnt} {total}")

def main():
    lines = read_lines()
    for raw in lines:
        line = raw.strip()
        if line == "":
            continue
        parts = line.split(" ")
        cmd = parts[0]
        if cmd == "town":
            name = parts[1]
            if name in ids:
                print(f"error: town {name} exists")
            else:
                add_town(name)
        elif cmd == "road":
            an = parts[1]
            bn = parts[2]
            ln = int(parts[3])
            toll = len(parts) == 5
            if an == bn:
                print("error: same town")
            else:
                ia = find(an)
                ib = find(bn)
                found = False
                if ia >= 0 and ib >= 0:
                    found = ib in adj[ia]
                if found:
                    print(f"error: road {an} {bn} exists")
                else:
                    if ia < 0:
                        ia = add_town(an)
                    if ib < 0:
                        ib = add_town(bn)
                    rd = Road(length=ln, toll=toll, is_open=True)
                    adj[ia][ib] = rd
                    adj[ib][ia] = rd
        elif cmd == "remove":
            an = parts[1]
            bn = parts[2]
            cur = get_road(an, bn)
            if cur is not None:
                ia = ids[an]
                ib = ids[bn]
                adj[ia].pop(ib)
                adj[ib].pop(ia)
            else:
                print(f"error: no road {an} {bn}")
        elif cmd == "close":
            an = parts[1]
            bn = parts[2]
            cr = get_road(an, bn)
            if cr is not None:
                if cr.is_open:
                    cr.is_open = False
                else:
                    print(f"error: road {an} {bn} is closed")
            else:
                print(f"error: no road {an} {bn}")
        elif cmd == "open":
            an = parts[1]
            bn = parts[2]
            orr = get_road(an, bn)
            if orr is not None:
                if orr.is_open:
                    print(f"error: road {an} {bn} is open")
                else:
                    orr.is_open = True
            else:
                print(f"error: no road {an} {bn}")
        elif cmd == "route":
            an = parts[1]
            bn = parts[2]
            ia = find(an)
            ib = find(bn)
            if ia < 0:
                print(f"error: unknown town {an}")
            elif ib < 0:
                print(f"error: unknown town {bn}")
            elif ia == ib:
                print(f"0: {an}")
            else:
                limited = len(parts) == 4
                kmax = 0
                if limited:
                    kmax = int(parts[3])
                do_route(ia, ib, limited, kmax)
        elif cmd == "near":
            an = parts[1]
            dmax = int(parts[2])
            cmd_near(an, dmax)
        elif cmd == "regions":
            cmd_regions()
        elif cmd == "critical":
            cmd_critical()
        elif cmd == "network":
            cmd_network()
```