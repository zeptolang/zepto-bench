```zepto
class Road:
    a: str
    b: str
    length: int
    toll: bool
    alive: bool
    isopen: bool


def pkey(a: str, b: str) -> tuple[str, str]:
    if a < b:
        return (a, b)
    return (b, a)


def find_root(par: list[int], x: int) -> int:
    while par[x] != x:
        par[x] = par[par[x]]
        x = par[x]
    return x


class World:
    names: list[str] = []
    tid: dict[str, int] = {}
    rmap: dict[tuple[str, str], Road] = {}
    roads: list[Road] = []

    def add_town(self, name: str) -> int:
        if name in self.tid:
            return self.tid[name]
        self.names.append(name)
        k = len(self.names) - 1
        self.tid[name] = k
        return k

    def find(self, a: str, b: str) -> Road | None:
        k = pkey(a, b)
        if k in self.rmap:
            r = self.rmap[k]
            if r.alive:
                return r
        return None

    def build_adj(self) -> list[list[tuple[int, int, int]]]:
        n = len(self.names)
        adj: list[list[tuple[int, int, int]]] = []
        for i in range(n):
            adj.append([])
        for r in self.roads:
            if r.alive and r.isopen:
                u = self.tid[r.a]
                v = self.tid[r.b]
                t = 0
                if r.toll:
                    t = 1
                adj[u].append((v, r.length, t))
                adj[v].append((u, r.length, t))
        return adj

    def dijk(self, adj: list[list[tuple[int, int, int]]], src: int, layers: int, unl: bool) -> list[int]:
        n = len(self.names)
        INF = 9223372036854775807
        total = n * layers
        dist: list[int] = []
        for i in range(total):
            dist.append(INF)
        dist[src * layers] = 0
        h: list[tuple[int, int]] = []
        heappush(h, (0, src * layers))
        while len(h) > 0:
            item = heappop(h)
            d = item[0]
            st = item[1]
            if d > dist[st]:
                continue
            u = st // layers
            s = st % layers
            for e in adj[u]:
                w = e[0]
                ln = e[1]
                ns = s
                if not unl:
                    ns = s + e[2]
                if ns < layers and ln < INF - d:
                    nd = d + ln
                    nst = w * layers + ns
                    if nd < dist[nst]:
                        dist[nst] = nd
                        heappush(h, (nd, nst))
        return dist

    def cmd_town(self, a: str):
        if a in self.tid:
            print(f"error: town {a} exists")
            return
        self.add_town(a)

    def cmd_road(self, a: str, b: str, n: int, toll: bool):
        if a == b:
            print("error: same town")
            return
        k = pkey(a, b)
        if k in self.rmap:
            if self.rmap[k].alive:
                print(f"error: road {a} {b} exists")
                return
        self.add_town(a)
        self.add_town(b)
        r = Road(a, b, n, toll, True, True)
        self.rmap[k] = r
        self.roads.append(r)

    def cmd_remove(self, a: str, b: str):
        r = self.find(a, b)
        if r is None:
            print(f"error: no road {a} {b}")
            return
        r.alive = False

    def cmd_close(self, a: str, b: str):
        r = self.find(a, b)
        if r is None:
            print(f"error: no road {a} {b}")
            return
        if not r.isopen:
            print(f"error: road {a} {b} is closed")
            return
        r.isopen = False

    def cmd_open(self, a: str, b: str):
        r = self.find(a, b)
        if r is None:
            print(f"error: no road {a} {b}")
            return
        if r.isopen:
            print(f"error: road {a} {b} is open")
            return
        r.isopen = True

    def cmd_route(self, a: str, b: str, limited: bool, K: int):
        if a not in self.tid:
            print(f"error: unknown town {a}")
            return
        if b not in self.tid:
            print(f"error: unknown town {b}")
            return
        if a == b:
            print(f"0: {a}")
            return
        ia = self.tid[a]
        ib = self.tid[b]
        layers = 1
        if limited:
            layers = K + 1
        unl = not limited
        n = len(self.names)
        adj = self.build_adj()
        R = self.dijk(adj, ib, layers, unl)
        INF = 9223372036854775807
        rle: list[int] = []
        for i in range(n * layers):
            rle.append(INF)
        for v in range(n):
            m = INF
            for bb in range(layers):
                if R[v * layers + bb] < m:
                    m = R[v * layers + bb]
                rle[v * layers + bb] = m
        L = rle[ia * layers + layers - 1]
        if L >= INF:
            print("no route")
            return
        rem = L
        bud = layers - 1
        u = ia
        path: list[str] = [a]
        while u != ib:
            bw = -1
            bl = 0
            bnb = 0
            for e in adj[u]:
                w = e[0]
                ln = e[1]
                t = 0
                if not unl:
                    t = e[2]
                nb = bud - t
                if nb < 0 or ln > rem:
                    continue
                if rle[w * layers + nb] == rem - ln:
                    if bw == -1 or self.names[w] < self.names[bw]:
                        bw = w
                        bl = ln
                        bnb = nb
            rem = rem - bl
            bud = bnb
            u = bw
            path.append(self.names[u])
        print(f"{L}: " + " > ".join(path))

    def cmd_near(self, a: str, D: int):
        if a not in self.tid:
            print(f"error: unknown town {a}")
            return
        ia = self.tid[a]
        adj = self.build_adj()
        n = len(self.names)
        dist = self.dijk(adj, ia, 1, True)
        items: list[tuple[int, str]] = []
        for v in range(n):
            if v != ia and dist[v] <= D:
                items.append((dist[v], self.names[v]))
        items.sort()
        if len(items) == 0:
            print("none")
            return
        parts: list[str] = []
        for itm in items:
            nm = itm[1]
            dd = itm[0]
            parts.append(f"{nm}={dd}")
        print(" ".join(parts))

    def cmd_regions(self):
        n = len(self.names)
        par: list[int] = []
        for i in range(n):
            par.append(i)
        for r in self.roads:
            if r.alive and r.isopen:
                x = find_root(par, self.tid[r.a])
                y = find_root(par, self.tid[r.b])
                if x != y:
                    par[x] = y
        size: list[int] = []
        mn: list[str] = []
        for i in range(n):
            size.append(0)
            mn.append("")
        for v in range(n):
            rt = find_root(par, v)
            size[rt] = size[rt] + 1
            if mn[rt] == "" or self.names[v] < mn[rt]:
                mn[rt] = self.names[v]
        items: list[tuple[int, str]] = []
        for v in range(n):
            if par[v] == v:
                items.append((-size[v], mn[v]))
        items.sort()
        if len(items) == 0:
            print("regions 0:")
            return
        line = f"regions {len(items)}:"
        for itm in items:
            sz = -itm[0]
            nm = itm[1]
            line = line + f" {sz}/{nm}"
        print(line)

    def cmd_critical(self):
        adj = self.build_adj()
        n = len(self.names)
        tin: list[int] = []
        low: list[int] = []
        it: list[int] = []
        parent: list[int] = []
        for i in range(n):
            tin.append(-1)
            low.append(0)
            it.append(0)
            parent.append(-1)
        timer = 0
        res: list[tuple[str, str]] = []
        stack: list[int] = []
        for s in range(n):
            if tin[s] != -1:
                continue
            stack.append(s)
            tin[s] = timer
            low[s] = timer
            timer += 1
            while len(stack) > 0:
                u = stack[len(stack) - 1]
                if it[u] < len(adj[u]):
                    e = adj[u][it[u]]
                    it[u] = it[u] + 1
                    v = e[0]
                    if v != parent[u]:
                        if tin[v] == -1:
                            parent[v] = u
                            tin[v] = timer
                            low[v] = timer
                            timer += 1
                            stack.append(v)
                        elif tin[v] < low[u]:
                            low[u] = tin[v]
                else:
                    stack.pop()
                    p = parent[u]
                    if p != -1:
                        if low[u] < low[p]:
                            low[p] = low[u]
                        if low[u] > tin[p]:
                            na = self.names[p]
                            nb = self.names[u]
                            if na < nb:
                                res.append((na, nb))
                            else:
                                res.append((nb, na))
        res.sort()
        if len(res) == 0:
            print("none")
            return
        parts: list[str] = []
        for pr in res:
            parts.append(f"{pr[0]}-{pr[1]}")
        print(" ".join(parts))

    def cmd_network(self):
        n = len(self.names)
        par: list[int] = []
        for i in range(n):
            par.append(i)
        edges: list[tuple[int, int, int]] = []
        for r in self.roads:
            if r.alive and r.isopen:
                edges.append((r.length, self.tid[r.a], self.tid[r.b]))
        edges.sort()
        cnt = 0
        total = 0
        for e in edges:
            x = find_root(par, e[1])
            y = find_root(par, e[2])
            if x != y:
                par[x] = y
                cnt += 1
                total += e[0]
        print(f"network {cnt} {total}")


def main():
    w = World()
    for line in read_lines():
        p = line.split(" ")
        c = p[0]
        if c == "town":
            w.cmd_town(p[1])
        elif c == "road":
            w.cmd_road(p[1], p[2], int(p[3]), len(p) > 4)
        elif c == "remove":
            w.cmd_remove(p[1], p[2])
        elif c == "close":
            w.cmd_close(p[1], p[2])
        elif c == "open":
            w.cmd_open(p[1], p[2])
        elif c == "route":
            if len(p) > 3:
                w.cmd_route(p[1], p[2], True, int(p[3]))
            else:
                w.cmd_route(p[1], p[2], False, 0)
        elif c == "near":
            w.cmd_near(p[1], int(p[2]))
        elif c == "regions":
            w.cmd_regions()
        elif c == "critical":
            w.cmd_critical()
        elif c == "network":
            w.cmd_network()
```