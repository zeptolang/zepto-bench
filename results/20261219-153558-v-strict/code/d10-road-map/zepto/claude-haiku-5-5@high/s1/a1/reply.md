```zepto
import sys
import heapq

names: list[str] = []
tindex: dict[str, int] = {}
adj: list[list[int]] = []
ea: list[int] = []
eb: list[int] = []
el: list[int] = []
et: list[bool] = []
eopen: list[bool] = []
ealive: list[bool] = []
pairs: dict[int, int] = {}

CAP: int = 4000000000000000000
INF: int = 4100000000000000000


def add_town(name: str) -> int:
    idx: int = len(names)
    names.append(name)
    tindex[name] = idx
    adj.append([])
    return idx


def town_id(name: str) -> int:
    if name in tindex:
        return tindex[name]
    return -1


def pair_key(i: int, j: int) -> int:
    if i < j:
        return i * 4096 + j
    return j * 4096 + i


def other(e: int, v: int) -> int:
    if ea[e] == v:
        return eb[e]
    return ea[e]


def usable(e: int) -> bool:
    return ealive[e] and eopen[e]


def add_edge(ia: int, ib: int, length: int, toll: bool) -> None:
    e: int = len(ea)
    ea.append(ia)
    eb.append(ib)
    el.append(length)
    et.append(toll)
    eopen.append(True)
    ealive.append(True)
    adj[ia].append(e)
    adj[ib].append(e)
    pairs[pair_key(ia, ib)] = e


def route(ia: int, ib: int, K: int, a: str) -> None:
    L: int = 1
    if K >= 0:
        L = K + 1
    n: int = len(names)
    h: list[int] = [INF] * (n * L)
    heap: list[tuple[int, int]] = []
    for k in range(L):
        s0: int = ib * L + k
        h[s0] = 0
        heapq.heappush(heap, (0, s0))
    while len(heap) > 0:
        item: tuple[int, int] = heapq.heappop(heap)
        d: int = item[0]
        s: int = item[1]
        if d > h[s]:
            continue
        w: int = s // L
        t: int = s - w * L
        for e in adj[w]:
            if not usable(e):
                continue
            v: int = other(e, w)
            pt: int = 0
            if K >= 0:
                pt = t
                if et[e]:
                    pt = t - 1
                if pt < 0:
                    continue
            nd: int = d + el[e]
            if nd > CAP:
                continue
            ps: int = v * L + pt
            if nd < h[ps]:
                h[ps] = nd
                heapq.heappush(heap, (nd, ps))
    D: int = h[ia * L]
    if D >= INF:
        print("no route")
        return
    path: list[str] = [a]
    frontier: list[int] = [ia * L]
    while True:
        cw: list[int] = []
        cs: list[int] = []
        for s in frontier:
            v2: int = s // L
            t2: int = s - v2 * L
            hs: int = h[s]
            for e in adj[v2]:
                if not usable(e):
                    continue
                w2: int = other(e, v2)
                pt2: int = 0
                if K >= 0:
                    pt2 = t2
                    if et[e]:
                        pt2 = t2 + 1
                    if pt2 > K:
                        continue
                s2: int = w2 * L + pt2
                if hs == el[e] + h[s2]:
                    cw.append(w2)
                    cs.append(s2)
        bw: int = cw[0]
        for w3 in cw:
            if names[w3] < names[bw]:
                bw = w3
        seen: set[int] = set()
        nf: list[int] = []
        for i in range(len(cw)):
            if cw[i] == bw and cs[i] not in seen:
                seen.add(cs[i])
                nf.append(cs[i])
        path.append(names[bw])
        if bw == ib:
            break
        frontier = nf
    print(str(D) + ": " + " > ".join(path))


def near(ia: int, D: int) -> None:
    n: int = len(names)
    dist: list[int] = [INF] * n
    dist[ia] = 0
    heap: list[tuple[int, int]] = []
    heapq.heappush(heap, (0, ia))
    res: list[tuple[int, str]] = []
    while len(heap) > 0:
        item: tuple[int, int] = heapq.heappop(heap)
        d: int = item[0]
        v: int = item[1]
        if d > dist[v]:
            continue
        if v != ia:
            res.append((d, names[v]))
        for e in adj[v]:
            if not usable(e):
                continue
            w: int = other(e, v)
            nd: int = d + el[e]
            if nd <= D and nd < dist[w]:
                dist[w] = nd
                heapq.heappush(heap, (nd, w))
    res.sort()
    if len(res) == 0:
        print("none")
        return
    out: list[str] = []
    for rec in res:
        out.append(rec[1] + "=" + str(rec[0]))
    print(" ".join(out))


def regions() -> None:
    n: int = len(names)
    comp: list[int] = []
    for i in range(n):
        comp.append(-1)
    infos: list[tuple[int, str]] = []
    for s in range(n):
        if comp[s] >= 0:
            continue
        comp[s] = s
        stack: list[int] = [s]
        size: int = 0
        best: str = names[s]
        while len(stack) > 0:
            v: int = stack.pop()
            size += 1
            if names[v] < best:
                best = names[v]
            for e in adj[v]:
                if usable(e):
                    w: int = other(e, v)
                    if comp[w] < 0:
                        comp[w] = s
                        stack.append(w)
        infos.append((-size, best))
    infos.sort()
    line: str = "regions " + str(len(infos)) + ":"
    for info in infos:
        line = line + " " + str(-info[0]) + "/" + info[1]
    print(line)


def critical() -> None:
    n: int = len(names)
    tin: list[int] = []
    low: list[int] = []
    ptr: list[int] = []
    for i in range(n):
        tin.append(-1)
        low.append(0)
        ptr.append(0)
    timer: int = 0
    res: list[tuple[str, str]] = []
    for root in range(n):
        if tin[root] >= 0:
            continue
        tin[root] = timer
        low[root] = timer
        timer += 1
        sv: list[int] = [root]
        spe: list[int] = [-1]
        while len(sv) > 0:
            v: int = sv[-1]
            pe: int = spe[-1]
            if ptr[v] < len(adj[v]):
                e: int = adj[v][ptr[v]]
                ptr[v] = ptr[v] + 1
                if e == pe or not usable(e):
                    continue
                w: int = other(e, v)
                if tin[w] < 0:
                    tin[w] = timer
                    low[w] = timer
                    timer += 1
                    sv.append(w)
                    spe.append(e)
                elif tin[w] < low[v]:
                    low[v] = tin[w]
            else:
                sv.pop()
                spe.pop()
                if len(sv) > 0:
                    p: int = sv[-1]
                    if low[v] < low[p]:
                        low[p] = low[v]
                    if low[v] > tin[p]:
                        x: str = names[ea[pe]]
                        y: str = names[eb[pe]]
                        if x < y:
                            res.append((x, y))
                        else:
                            res.append((y, x))
    res.sort()
    if len(res) == 0:
        print("none")
        return
    out: list[str] = []
    for rec in res:
        out.append(rec[0] + "-" + rec[1])
    print(" ".join(out))


def find(parent: list[int], x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def network() -> None:
    cand: list[tuple[int, int]] = []
    for e in range(len(ea)):
        if usable(e):
            cand.append((el[e], e))
    cand.sort()
    n: int = len(names)
    parent: list[int] = []
    for i in range(n):
        parent.append(i)
    cnt: int = 0
    total: int = 0
    for item in cand:
        ra: int = find(parent, ea[item[1]])
        rb: int = find(parent, eb[item[1]])
        if ra != rb:
            parent[ra] = rb
            cnt += 1
            total += item[0]
    print("network " + str(cnt) + " " + str(total))


def main() -> None:
    text: str = sys.stdin.read()
    for raw in text.splitlines():
        line: str = raw.strip()
        if line == "":
            continue
        parts: list[str] = line.split(" ")
        cmd: str = parts[0]
        a: str = ""
        b: str = ""
        if len(parts) > 1:
            a = parts[1]
        if len(parts) > 2:
            b = parts[2]
        ia: int = -1
        ib: int = -1
        if cmd == "town":
            if a in tindex:
                print("error: town " + a + " exists")
            else:
                ia = add_town(a)
        elif cmd == "road":
            ln: int = int(parts[3])
            toll: bool = len(parts) > 4
            if a == b:
                print("error: same town")
            else:
                ia = town_id(a)
                ib = town_id(b)
                if ia >= 0 and ib >= 0 and (pair_key(ia, ib) in pairs):
                    print("error: road " + a + " " + b + " exists")
                else:
                    if ia < 0:
                        ia = add_town(a)
                    if ib < 0:
                        ib = add_town(b)
                    add_edge(ia, ib, ln, toll)
        elif cmd == "remove" or cmd == "close" or cmd == "open":
            ia = town_id(a)
            ib = town_id(b)
            if ia < 0 or ib < 0 or (pair_key(ia, ib) not in pairs):
                print("error: no road " + a + " " + b)
            else:
                e: int = pairs[pair_key(ia, ib)]
                if cmd == "remove":
                    ealive[e] = False
                    del pairs[pair_key(ia, ib)]
                elif cmd == "close":
                    if eopen[e]:
                        eopen[e] = False
                    else:
                        print("error: road " + a + " " + b + " is closed")
                else:
                    if eopen[e]:
                        print("error: road " + a + " " + b + " is open")
                    else:
                        eopen[e] = True
        elif cmd == "route":
            K: int = -1
            if len(parts) > 3:
                K = int(parts[3])
            ia = town_id(a)
            ib = town_id(b)
            if ia < 0:
                print("error: unknown town " + a)
            elif ib < 0:
                print("error: unknown town " + b)
            elif ia == ib:
                print("0: " + a)
            else:
                route(ia, ib, K, a)
        elif cmd == "near":
            D: int = int(b)
            ia = town_id(a)
            if ia < 0:
                print("error: unknown town " + a)
            else:
                near(ia, D)
        elif cmd == "regions":
            regions()
        elif cmd == "critical":
            critical()
        elif cmd == "network":
            network()


main()
```