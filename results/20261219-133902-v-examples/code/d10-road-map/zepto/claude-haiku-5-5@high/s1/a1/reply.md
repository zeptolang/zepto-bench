```zepto
# Road map: towns and roads with route, near, regions, critical and network queries.

struct Road {
    u: int
    v: int
    wt: int
    toll: bool
    alive: bool
    closed: bool
}

struct World {
    names: [str]
    ids: {str: int}
    adj: [{int: Road}]

    fn find(self, name: str) -> int {
        if name in self.ids { return self.ids[name] }
        return -1
    }

    fn add(self, name: str) -> int {
        let i = len(self.names)
        self.names.append(name)
        self.ids[name] = i
        let m: {int: Road} = {}
        self.adj.append(m)
        return i
    }

    fn live(self, u: int, v: int) -> Road? {
        if u < 0 or v < 0 { return none }
        if v in self.adj[u] {
            let r = self.adj[u][v]
            if r.alive { return r }
        }
        return none
    }
}

fn tcost(r: Road, limited: bool) -> int {
    if limited and r.toll { return 1 }
    return 0
}

fn cmd_road(w: World, a: str, b: str, n: int, toll: bool) {
    if a == b {
        print("error: same town")
        return
    }
    let ia = w.find(a)
    let ib = w.find(b)
    if w.live(ia, ib) != none {
        print("error: road " + a + " " + b + " exists")
        return
    }
    let u = ia
    if u < 0 { u = w.add(a) }
    let v = ib
    if v < 0 { v = w.add(b) }
    let r = Road(u, v, n, toll, true, false)
    w.adj[u][v] = r
    w.adj[v][u] = r
}

fn cmd_edit(w: World, a: str, b: str, cmd: str) {
    let r = w.live(w.find(a), w.find(b))
    if r == none {
        print("error: no road " + a + " " + b)
        return
    }
    if cmd == "remove" {
        r.alive = false
    } else if cmd == "close" {
        if r.closed {
            print("error: road " + a + " " + b + " is closed")
        } else {
            r.closed = true
        }
    } else {
        if not r.closed {
            print("error: road " + a + " " + b + " is open")
        } else {
            r.closed = false
        }
    }
}

fn show_route(w: World, a: str, b: str, limited: bool, k: int) {
    let ia = w.find(a)
    if ia < 0 {
        print("error: unknown town " + a)
        return
    }
    let ib = w.find(b)
    if ib < 0 {
        print("error: unknown town " + b)
        return
    }
    if ia == ib {
        print("0: " + a)
        return
    }
    let levels = k + 1
    let total = len(w.names) * levels
    let best = [-1] * total
    let fin = [-1] * total
    let heap: [(int, int)] = []
    for j in range(levels) {
        let s = ib * levels + j
        best[s] = 0
        heappush(heap, (0, s))
    }
    let start = ia * levels
    while len(heap) > 0 {
        let d, s = heappop(heap)
        if fin[s] != -1 { continue }
        fin[s] = d
        if s == start { break }
        let v = s // levels
        let j = s % levels
        for u, r in w.adj[v].items() {
            if not r.alive or r.closed { continue }
            let c = tcost(r, limited)
            if j - c < 0 { continue }
            let t = u * levels + (j - c)
            if fin[t] != -1 { continue }
            let nd = d + r.wt
            if best[t] == -1 or nd < best[t] {
                best[t] = nd
                heappush(heap, (nd, t))
            }
        }
    }
    if fin[start] == -1 {
        print("no route")
        return
    }
    let total_len = fin[start]
    let names_out: [str] = [a]
    let cur = ia
    let j = 0
    let rem = total_len
    while cur != ib {
        let nxt = -1
        let nj = 0
        for v, r in w.adj[cur].items() {
            if not r.alive or r.closed { continue }
            let c = tcost(r, limited)
            if j + c > k { continue }
            let f = fin[v * levels + j + c]
            if f == -1 or f + r.wt != rem { continue }
            if nxt == -1 or w.names[v] < w.names[nxt] {
                nxt = v
                nj = j + c
            }
        }
        if nxt == -1 { break }
        rem = fin[nxt * levels + nj]
        cur = nxt
        j = nj
        names_out.append(w.names[cur])
    }
    print(str(total_len) + ": " + " > ".join(names_out))
}

fn cmd_near(w: World, a: str, lim: int) {
    let ia = w.find(a)
    if ia < 0 {
        print("error: unknown town " + a)
        return
    }
    let n = len(w.names)
    let dist = [-1] * n
    let seen = [false] * n
    let heap: [(int, int)] = []
    dist[ia] = 0
    heappush(heap, (0, ia))
    let res: [(int, str)] = []
    while len(heap) > 0 {
        let d, v = heappop(heap)
        if seen[v] { continue }
        if d > lim { break }
        seen[v] = true
        if v != ia { res.append((d, w.names[v])) }
        for u, r in w.adj[v].items() {
            if not r.alive or r.closed { continue }
            let nd = d + r.wt
            if nd > lim or seen[u] { continue }
            if dist[u] == -1 or nd < dist[u] {
                dist[u] = nd
                heappush(heap, (nd, u))
            }
        }
    }
    if len(res) == 0 {
        print("none")
        return
    }
    let sres = sorted(res)
    let parts: [str] = []
    for d, nm in sres {
        parts.append(nm + "=" + str(d))
    }
    print(" ".join(parts))
}

fn cmd_regions(w: World) {
    let n = len(w.names)
    let seen = [false] * n
    let comps: [(int, str)] = []
    for s in range(n) {
        if seen[s] { continue }
        seen[s] = true
        let queue: [int] = [s]
        let head = 0
        let minname = w.names[s]
        while head < len(queue) {
            let v = queue[head]
            head += 1
            if w.names[v] < minname { minname = w.names[v] }
            for u, r in w.adj[v].items() {
                if not r.alive or r.closed or seen[u] { continue }
                seen[u] = true
                queue.append(u)
            }
        }
        comps.append((-len(queue), minname))
    }
    let sc = sorted(comps)
    let line = "regions " + str(len(sc)) + ":"
    for negsz, nm in sc {
        line = line + " " + str(-negsz) + "/" + nm
    }
    print(line)
}

fn bridge_dfs(w: World, u: int, p: int, disc: [int], low: [int], timer: [int], out: [(str, str)]) {
    timer[0] = timer[0] + 1
    disc[u] = timer[0]
    low[u] = timer[0]
    for v, r in w.adj[u].items() {
        if not r.alive or r.closed or v == p { continue }
        if disc[v] == 0 {
            bridge_dfs(w, v, u, disc, low, timer, out)
            if low[v] < low[u] { low[u] = low[v] }
            if low[v] > disc[u] {
                if w.names[u] < w.names[v] {
                    out.append((w.names[u], w.names[v]))
                } else {
                    out.append((w.names[v], w.names[u]))
                }
            }
        } else if disc[v] < low[u] {
            low[u] = disc[v]
        }
    }
}

fn cmd_critical(w: World) {
    let n = len(w.names)
    let disc = [0] * n
    let low = [0] * n
    let timer = [0]
    let out: [(str, str)] = []
    for s in range(n) {
        if disc[s] == 0 {
            bridge_dfs(w, s, -1, disc, low, timer, out)
        }
    }
    if len(out) == 0 {
        print("none")
        return
    }
    let so = sorted(out)
    let parts: [str] = []
    for a, b in so {
        parts.append(a + "-" + b)
    }
    print(" ".join(parts))
}

fn root(par: [int], x: int) -> int {
    let y = x
    while par[y] != y {
        par[y] = par[par[y]]
        y = par[y]
    }
    return y
}

fn cmd_network(w: World) {
    let n = len(w.names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for v, r in w.adj[u].items() {
            if v > u and r.alive and not r.closed {
                edges.append((r.wt, u, v))
            }
        }
    }
    let se = sorted(edges)
    let par: [int] = []
    for i in range(n) {
        par.append(i)
    }
    let cnt = 0
    let total = 0
    for wt, u, v in se {
        let ru = root(par, u)
        let rv = root(par, v)
        if ru != rv {
            par[ru] = rv
            cnt += 1
            total += wt
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    let names: [str] = []
    let ids: {str: int} = {}
    let adj: [{int: Road}] = []
    let w = World(names, ids, adj)
    for line in read_lines() {
        let parts = line.split(" ")
        if len(parts) == 0 { continue }
        let cmd = parts[0]
        if cmd == "town" {
            if parts[1] in w.ids {
                print("error: town " + parts[1] + " exists")
            } else {
                w.add(parts[1])
            }
        } else if cmd == "road" {
            let toll = len(parts) == 5
            cmd_road(w, parts[1], parts[2], int(parts[3]), toll)
        } else if cmd == "remove" or cmd == "close" or cmd == "open" {
            cmd_edit(w, parts[1], parts[2], cmd)
        } else if cmd == "route" {
            if len(parts) == 4 {
                show_route(w, parts[1], parts[2], true, int(parts[3]))
            } else {
                show_route(w, parts[1], parts[2], false, 0)
            }
        } else if cmd == "near" {
            cmd_near(w, parts[1], int(parts[2]))
        } else if cmd == "regions" {
            cmd_regions(w)
        } else if cmd == "critical" {
            cmd_critical(w)
        } else if cmd == "network" {
            cmd_network(w)
        }
    }
}
```