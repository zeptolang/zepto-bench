```zepto
class Edge:
    a: int
    b: int
    length: int
    toll: bool
    closed: bool = False
    alive: bool = True


def usable(e: Edge) -> bool:
    return e.alive and not e.closed


def uf_find(par: list[int], x: int) -> int:
    while par[x] != x:
        par[x] = par[par[x]]
        x = par[x]
    return x


class Graph:
    names: list[str] = []
    index: dict[str, int] = {}
    adj: list[dict[int, Edge]] = []

    def add_town(self, name: str) -> int:
        got = self.index.get(name)
        if got is not None:
            return got
        n = len(self.names)
        self.names.append(name)
        self.index[name] = n
        fresh: dict[int, Edge] = {}
        self.adj.append(fresh)
        return n

    def find(self, a: str, b: str) -> Edge | None:
        ia = self.index.get(a)
        if ia is not None:
            ib = self.index.get(b)
            if ib is not None:
                e = self.adj[ia].get(ib)
                if e is not None:
                    if e.alive:
                        return e
        return None

    def route_text(self, ia: int, ib: int, kk: int, limited: bool) -> str:
        INF = 9000000000000000000
        L = 1
        r0 = 0
        if limited:
            L = kk + 1
            r0 = kk
        nv = len(self.names)
        h: list[int] = []
        for i in range(nv * L):
            h.append(INF)
        heap: list[tuple[int, int]] = []
        for r in range(L):
            s = ib * L + r
            h[s] = 0
            heappush(heap, (0, s))
        while len(heap) > 0:
            top = heappop(heap)
            d = top[0]
            s = top[1]
            if d > h[s]:
                continue
            u = s // L
            nr = s % L
            for v, e in self.adj[u].items():
                if not usable(e):
                    continue
                r = nr
                if limited and e.toll:
                    r = nr + 1
                    if r >= L:
                        continue
                ns = v * L + r
                nd = d + e.length
                if nd < h[ns]:
                    h[ns] = nd
                    heappush(heap, (nd, ns))
        total = h[ia * L + r0]
        if total >= INF:
            return "no route"
        path: list[str] = [self.names[ia]]
        cur = ia
        cr = r0
        while cur != ib:
            curh = h[cur * L + cr]
            best = -1
            bestr = 0
            bestname = ""
            for v, e in self.adj[cur].items():
                if not usable(e):
                    continue
                nr = cr
                if limited and e.toll:
                    if cr == 0:
                        continue
                    nr = cr - 1
                hv = h[v * L + nr]
                if hv >= INF:
                    continue
                if hv + e.length != curh:
                    continue
                nm = self.names[v]
                if best < 0 or nm < bestname:
                    best = v
                    bestname = nm
                    bestr = nr
            cur = best
            cr = bestr
            path.append(bestname)
        return f"{total}: " + " > ".join(path)

    def near_text(self, ia: int, lim: int) -> str:
        INF = 9000000000000000000
        nv = len(self.names)
        dist: list[int] = []
        for i in range(nv):
            dist.append(INF)
        dist[ia] = 0
        heap: list[tuple[int, int]] = []
        heappush(heap, (0, ia))
        while len(heap) > 0:
            top = heappop(heap)
            d = top[0]
            u = top[1]
            if d > dist[u]:
                continue
            for v, e in self.adj[u].items():
                if not usable(e):
                    continue
                nd = d + e.length
                if nd <= lim and nd < dist[v]:
                    dist[v] = nd
                    heappush(heap, (nd, v))
        res: list[tuple[int, str]] = []
        for v in range(nv):
            if v != ia and dist[v] < INF:
                res.append((dist[v], self.names[v]))
        res.sort()
        if len(res) == 0:
            return "none"
        parts: list[str] = []
        for item in res:
            parts.append(f"{item[1]}={item[0]}")
        return " ".join(parts)

    def regions_text(self) -> str:
        nv = len(self.names)
        seen: list[bool] = []
        for i in range(nv):
            seen.append(False)
        res: list[tuple[int, str]] = []
        for s in range(nv):
            if seen[s]:
                continue
            seen[s] = True
            stack: list[int] = [s]
            size = 0
            best = self.names[s]
            while len(stack) > 0:
                u = stack.pop()
                size += 1
                nmu = self.names[u]
                if nmu < best:
                    best = nmu
                for v, e in self.adj[u].items():
                    if usable(e) and not seen[v]:
                        seen[v] = True
                        stack.append(v)
            res.append((0 - size, best))
        res.sort()
        out = f"regions {len(res)}:"
        for item in res:
            out = out + f" {0 - item[0]}/{item[1]}"
        return out

    def bridge_dfs(self, v: int, p: int, tin: list[int], low: list[int], st: list[int], out: list[tuple[str, str]]):
        st[0] += 1
        tin[v] = st[0]
        low[v] = st[0]
        for u, e in self.adj[v].items():
            if not usable(e) or u == p:
                continue
            if tin[u] >= 0:
                if tin[u] < low[v]:
                    low[v] = tin[u]
            else:
                self.bridge_dfs(u, v, tin, low, st, out)
                if low[u] < low[v]:
                    low[v] = low[u]
                if low[u] > tin[v]:
                    x = self.names[v]
                    y = self.names[u]
                    if x < y:
                        out.append((x, y))
                    else:
                        out.append((y, x))

    def critical_text(self) -> str:
        nv = len(self.names)
        tin: list[int] = []
        low: list[int] = []
        for i in range(nv):
            tin.append(-1)
            low.append(-1)
        st: list[int] = [0]
        out: list[tuple[str, str]] = []
        for v in range(nv):
            if tin[v] < 0:
                self.bridge_dfs(v, -1, tin, low, st, out)
        out.sort()
        if len(out) == 0:
            return "none"
        parts: list[str] = []
        for item in out:
            parts.append(item[0] + "-" + item[1])
        return " ".join(parts)

    def network_text(self) -> str:
        nv = len(self.names)
        edges: list[tuple[int, int, int]] = []
        for v in range(nv):
            for u, e in self.adj[v].items():
                if u > v and usable(e):
                    edges.append((e.length, v, u))
        edges.sort()
        par: list[int] = []
        for i in range(nv):
            par.append(i)
        cnt = 0
        total = 0
        for item in edges:
            ra = uf_find(par, item[1])
            rb = uf_find(par, item[2])
            if ra != rb:
                par[ra] = rb
                cnt += 1
                total += item[0]
        return f"network {cnt} {total}"


def cmd_town(g: Graph, t: list[str]):
    name = t[1]
    if g.index.get(name) is not None:
        print(f"error: town {name} exists")
    else:
        g.add_town(name)


def cmd_road(g: Graph, t: list[str]):
    a = t[1]
    b = t[2]
    w = int(t[3])
    toll = len(t) > 4
    if a == b:
        print("error: same town")
    elif g.find(a, b) is not None:
        print(f"error: road {a} {b} exists")
    else:
        ia = g.add_town(a)
        ib = g.add_town(b)
        ne = Edge(ia, ib, w, toll)
        g.adj[ia][ib] = ne
        g.adj[ib][ia] = ne


def cmd_remove(g: Graph, t: list[str]):
    ed = g.find(t[1], t[2])
    if ed is None:
        print(f"error: no road {t[1]} {t[2]}")
    else:
        ed.alive = False


def cmd_close_open(g: Graph, t: list[str], closing: bool):
    a = t[1]
    b = t[2]
    ed = g.find(a, b)
    if ed is None:
        print(f"error: no road {a} {b}")
    elif closing:
        if ed.closed:
            print(f"error: road {a} {b} is closed")
        else:
            ed.closed = True
    else:
        if ed.closed:
            ed.closed = False
        else:
            print(f"error: road {a} {b} is open")


def cmd_route(g: Graph, t: list[str]):
    a = t[1]
    b = t[2]
    qa = g.index.get(a)
    qb = g.index.get(b)
    if qa is None:
        print(f"error: unknown town {a}")
    elif qb is None:
        print(f"error: unknown town {b}")
    elif len(t) > 3:
        print(g.route_text(qa, qb, int(t[3]), True))
    else:
        print(g.route_text(qa, qb, 0, False))


def cmd_near(g: Graph, t: list[str]):
    qa = g.index.get(t[1])
    if qa is None:
        print(f"error: unknown town {t[1]}")
    else:
        print(g.near_text(qa, int(t[2])))


def main():
    g = Graph()
    for line in read_lines():
        t = line.split(" ")
        cmd = t[0]
        if cmd == "town":
            cmd_town(g, t)
        elif cmd == "road":
            cmd_road(g, t)
        elif cmd == "remove":
            cmd_remove(g, t)
        elif cmd == "close":
            cmd_close_open(g, t, True)
        elif cmd == "open":
            cmd_close_open(g, t, False)
        elif cmd == "route":
            cmd_route(g, t)
        elif cmd == "near":
            cmd_near(g, t)
        elif cmd == "regions":
            print(g.regions_text())
        elif cmd == "critical":
            print(g.critical_text())
        elif cmd == "network":
            print(g.network_text())
```