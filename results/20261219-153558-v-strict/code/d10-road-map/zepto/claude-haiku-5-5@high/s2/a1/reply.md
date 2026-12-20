```zepto
import sys
import heapq


class Road:
    length: int
    toll: bool
    closed: bool


INF: int = 9000000000000000000

names: list[str] = []
idx: dict[str, int] = {}
adj: list[dict[int, Road]] = []


def get_town(name: str) -> int:
    if name in idx:
        return idx[name]
    i: int = len(names)
    names.append(name)
    idx[name] = i
    empty: dict[int, Road] = {}
    adj.append(empty)
    return i


def find_road(a: str, b: str) -> Road | None:
    if a not in idx or b not in idx:
        return None
    ia: int = idx[a]
    ib: int = idx[b]
    if ib in adj[ia]:
        return adj[ia][ib]
    return None


def find(par: list[int], x: int) -> int:
    y: int = x
    while par[y] != y:
        par[y] = par[par[y]]
        y = par[y]
    return y


def budget_dp(target: int, levels: int, limited: bool, stop: int, limit: int) -> list[int]:
    n: int = len(names)
    dist: list[int] = [INF] * (n * levels)
    heap: list[tuple[int, int]] = []
    for j in range(levels):
        s0: int = target * levels + j
        dist[s0] = 0
        heap.append((0, s0))
    heapq.heapify(heap)
    cut: int = limit
    while len(heap) > 0:
        item: tuple[int, int] = heapq.heappop(heap)
        d: int = item[0]
        s: int = item[1]
        if d > cut:
            break
        if d > dist[s]:
            continue
        if s == stop:
            cut = d
        w: int = s // levels
        jp: int = s % levels
        tau: int = 0
        for v, rd in adj[w].items():
            if rd.closed:
                continue
            tau = 0
            if limited and rd.toll:
                tau = 1
            nj: int = jp + tau
            if nj >= levels:
                continue
            nd: int = d + rd.length
            t: int = v * levels + nj
            if nd < dist[t]:
                dist[t] = nd
                heapq.heappush(heap, (nd, t))
    return dist


def route_cmd(a: int, b: int, limited: bool, levels: int) -> str:
    if a == b:
        return "0: " + names[a]
    dist: list[int] = budget_dp(b, levels, limited, a * levels + levels - 1, INF)
    start: int = levels - 1
    total: int = dist[a * levels + start]
    if total >= INF:
        return "no route"
    path: list[str] = [names[a]]
    u: int = a
    rem: int = total
    r: int = start
    best: int = -1
    best_len: int = 0
    best_tau: int = 0
    tau: int = 0
    while u != b:
        best = -1
        best_len = 0
        best_tau = 0
        for v, rd in adj[u].items():
            if rd.closed:
                continue
            tau = 0
            if limited and rd.toll:
                tau = 1
            if tau > r:
                continue
            if dist[v * levels + r - tau] + rd.length == rem:
                if best == -1 or names[v] < names[best]:
                    best = v
                    best_len = rd.length
                    best_tau = tau
        path.append(names[best])
        rem -= best_len
        r -= best_tau
        u = best
    return str(total) + ": " + " > ".join(path)


def near_cmd(a: int, D: int) -> str:
    dist: list[int] = budget_dp(a, 1, False, -1, D)
    items: list[tuple[int, str]] = []
    for t in range(len(names)):
        if t != a and dist[t] <= D:
            items.append((dist[t], names[t]))
    if len(items) == 0:
        return "none"
    items.sort()
    out: list[str] = []
    for dd, nm in items:
        out.append(nm + "=" + str(dd))
    return " ".join(out)


def regions_cmd() -> str:
    n: int = len(names)
    par: list[int] = []
    for i in range(n):
        par.append(i)
    for u in range(n):
        for v, rd in adj[u].items():
            if u < v and not rd.closed:
                ru: int = find(par, u)
                rv: int = find(par, v)
                if ru != rv:
                    par[ru] = rv
    size: list[int] = [0] * n
    mn: list[int] = [-1] * n
    for i in range(n):
        root: int = find(par, i)
        size[root] += 1
        if mn[root] == -1 or names[i] < names[mn[root]]:
            mn[root] = i
    entries: list[tuple[int, str]] = []
    for i in range(n):
        if par[i] == i:
            entries.append((-size[i], names[mn[i]]))
    entries.sort()
    out: str = "regions " + str(len(entries)) + ":"
    for sz, nm in entries:
        out += " " + str(-sz) + "/" + nm
    return out


def critical_cmd() -> str:
    n: int = len(names)
    nb: list[list[int]] = []
    for u in range(n):
        row: list[int] = []
        for v, rd in adj[u].items():
            if not rd.closed:
                row.append(v)
        nb.append(row)
    tin: list[int] = [-1] * n
    low: list[int] = [0] * n
    par: list[int] = [-1] * n
    ptr: list[int] = [0] * n
    timer: int = 0
    res: list[tuple[str, str]] = []
    stack: list[int] = []
    for s in range(n):
        if tin[s] != -1:
            continue
        tin[s] = timer
        low[s] = timer
        timer += 1
        stack.append(s)
        while len(stack) > 0:
            v: int = stack[len(stack) - 1]
            if ptr[v] < len(nb[v]):
                w: int = nb[v][ptr[v]]
                ptr[v] += 1
                if w == par[v]:
                    continue
                if tin[w] == -1:
                    par[w] = v
                    tin[w] = timer
                    low[w] = timer
                    timer += 1
                    stack.append(w)
                elif tin[w] < low[v]:
                    low[v] = tin[w]
            else:
                stack.pop()
                p: int = par[v]
                if p != -1:
                    if low[v] < low[p]:
                        low[p] = low[v]
                    if low[v] > tin[p]:
                        na: str = names[p]
                        nbb: str = names[v]
                        if na < nbb:
                            res.append((na, nbb))
                        else:
                            res.append((nbb, na))
    if len(res) == 0:
        return "none"
    res.sort()
    out: list[str] = []
    for x, y in res:
        out.append(x + "-" + y)
    return " ".join(out)


def network_cmd() -> str:
    n: int = len(names)
    edges: list[tuple[int, int, int]] = []
    for u in range(n):
        for v, rd in adj[u].items():
            if u < v and not rd.closed:
                edges.append((rd.length, u, v))
    edges.sort()
    par: list[int] = []
    for i in range(n):
        par.append(i)
    cnt: int = 0
    total: int = 0
    for L, u, v in edges:
        ru: int = find(par, u)
        rv: int = find(par, v)
        if ru != rv:
            par[ru] = rv
            cnt += 1
            total += L
    return "network " + str(cnt) + " " + str(total)


def main() -> None:
    lines: list[str] = sys.stdin.read().splitlines()
    for line in lines:
        parts: list[str] = line.split(" ")
        cmd: str = parts[0]
        if cmd == "":
            continue
        if cmd == "town":
            name: str = parts[1]
            if name in idx:
                print("error: town " + name + " exists")
            else:
                get_town(name)
        elif cmd == "road":
            a: str = parts[1]
            b: str = parts[2]
            if a == b:
                print("error: same town")
            elif find_road(a, b) is not None:
                print("error: road " + a + " " + b + " exists")
            else:
                ia: int = get_town(a)
                ib: int = get_town(b)
                L: int = int(parts[3])
                toll: bool = False
                if len(parts) > 4 and parts[4] == "toll":
                    toll = True
                nr: Road = Road(L, toll, False)
                adj[ia][ib] = nr
                adj[ib][ia] = nr
        elif cmd == "remove":
            a = parts[1]
            b = parts[2]
            rr: Road | None = find_road(a, b)
            if rr is None:
                print("error: no road " + a + " " + b)
            else:
                ia2: int = idx[a]
                ib2: int = idx[b]
                del adj[ia2][ib2]
                del adj[ib2][ia2]
        elif cmd == "close":
            a = parts[1]
            b = parts[2]
            rr = find_road(a, b)
            if rr is None:
                print("error: no road " + a + " " + b)
            elif rr.closed:
                print("error: road " + a + " " + b + " is closed")
            else:
                rr.closed = True
        elif cmd == "open":
            a = parts[1]
            b = parts[2]
            rr = find_road(a, b)
            if rr is None:
                print("error: no road " + a + " " + b)
            elif not rr.closed:
                print("error: road " + a + " " + b + " is open")
            else:
                rr.closed = False
        elif cmd == "route":
            a = parts[1]
            b = parts[2]
            if a not in idx:
                print("error: unknown town " + a)
            elif b not in idx:
                print("error: unknown town " + b)
            elif len(parts) > 3:
                k: int = int(parts[3])
                print(route_cmd(idx[a], idx[b], True, k + 1))
            else:
                print(route_cmd(idx[a], idx[b], False, 1))
        elif cmd == "near":
            a = parts[1]
            if a not in idx:
                print("error: unknown town " + a)
            else:
                print(near_cmd(idx[a], int(parts[2])))
        elif cmd == "regions":
            print(regions_cmd())
        elif cmd == "critical":
            print(critical_cmd())
        elif cmd == "network":
            print(network_cmd())


main()
```