```zepto
struct Road { a: int, b: int, cost: int, toll: bool, is_open: bool, alive: bool }

struct Graph { names: [str], ids: {str: int}, roads: [Road], edges: {(int, int): int}, adj: [[int]] }

fn inf() -> int {
    return 9000000000000000000
}

fn new_graph() -> Graph {
    let names: [str] = []
    let ids: {str: int} = {}
    let roads: [Road] = []
    let edges: {(int, int): int} = {}
    let adj: [[int]] = []
    return Graph(names, ids, roads, edges, adj)
}

fn find_town(g: Graph, name: str) -> int {
    return g.ids.get(name, -1)
}

fn add_town(g: Graph, name: str) -> int {
    let id = len(g.names)
    g.names.append(name)
    g.ids[name] = id
    g.adj.append([])
    return id
}

fn edge_of(g: Graph, a: int, b: int) -> int {
    if a < 0 or b < 0 {
        return -1
    }
    let e = g.edges.get((a, b), -1)
    if e >= 0 and g.roads[e].alive {
        return e
    }
    return -1
}

fn edge_by_name(g: Graph, a: str, b: str) -> int {
    return edge_of(g, find_town(g, a), find_town(g, b))
}

fn add_road(g: Graph, a: int, b: int, cost: int, toll: bool) {
    let e = len(g.roads)
    g.roads.append(Road(a, b, cost, toll, true, true))
    g.edges[(a, b)] = e
    g.edges[(b, a)] = e
    g.adj[a].append(e)
    g.adj[b].append(e)
}

fn other(r: Road, v: int) -> int {
    if r.a == v {
        return r.b
    }
    return r.a
}

fn budget_dist(g: Graph, target: int, lim: bool, layers: int) -> [[int]] {
    let n = len(g.names)
    let fd: [[int]] = []
    for j in range(layers) {
        let dist: [int] = []
        for v in range(n) {
            dist.append(inf())
        }
        if j > 0 {
            for v in range(n) {
                for e in g.adj[v] {
                    let r = g.roads[e]
                    if r.is_open and r.alive and lim and r.toll {
                        let w = other(r, v)
                        let fw = fd[j - 1][w]
                        if fw < inf() and fw + r.cost < dist[v] {
                            dist[v] = fw + r.cost
                        }
                    }
                }
            }
        }
        dist[target] = 0
        let h: [(int, int)] = []
        for v in range(n) {
            if dist[v] < inf() {
                heappush(h, (dist[v], v))
            }
        }
        while len(h) > 0 {
            let d, u = heappop(h)
            if d == dist[u] {
                for e in g.adj[u] {
                    let r = g.roads[e]
                    if r.is_open and r.alive and not (lim and r.toll) {
                        let w = other(r, u)
                        if d + r.cost < dist[w] {
                            dist[w] = d + r.cost
                            heappush(h, (dist[w], w))
                        }
                    }
                }
            }
        }
        fd.append(dist)
    }
    return fd
}

fn route_line(g: Graph, a: str, b: str, lim: bool, k: int) -> str {
    let ia = find_town(g, a)
    let ib = find_town(g, b)
    if ia < 0 {
        return "error: unknown town " + a
    }
    if ib < 0 {
        return "error: unknown town " + b
    }
    if ia == ib {
        return "0: " + a
    }
    let layers = 1
    if lim {
        layers = k + 1
    }
    let fd = budget_dist(g, ib, lim, layers)
    let j = layers - 1
    let total = fd[j][ia]
    if total >= inf() {
        return "no route"
    }
    let parts: [str] = [a]
    let u = ia
    while u != ib {
        let best = -1
        let bestj = 0
        for e in g.adj[u] {
            let r = g.roads[e]
            if r.is_open and r.alive {
                let tau = 0
                if lim and r.toll {
                    tau = 1
                }
                let nj = j - tau
                if nj >= 0 {
                    let w = other(r, u)
                    if fd[nj][w] < inf() and r.cost + fd[nj][w] == fd[j][u] {
                        if best < 0 {
                            best = w
                            bestj = nj
                        } elif g.names[w] < g.names[best] {
                            best = w
                            bestj = nj
                        }
                    }
                }
            }
        }
        parts.append(g.names[best])
        u = best
        j = bestj
    }
    return f"{total}: " + " > ".join(parts)
}

fn near_line(g: Graph, a: str, limit: int) -> str {
    let ia = find_town(g, a)
    if ia < 0 {
        return "error: unknown town " + a
    }
    let n = len(g.names)
    let dist: [int] = []
    for v in range(n) {
        dist.append(inf())
    }
    dist[ia] = 0
    let h: [(int, int)] = [(0, ia)]
    while len(h) > 0 {
        let d, u = heappop(h)
        if d == dist[u] {
            for e in g.adj[u] {
                let r = g.roads[e]
                if r.is_open and r.alive {
                    let w = other(r, u)
                    let nd = d + r.cost
                    if nd <= limit and nd < dist[w] {
                        dist[w] = nd
                        heappush(h, (nd, w))
                    }
                }
            }
        }
    }
    let cand: [int] = []
    for v in range(n) {
        if v != ia and dist[v] <= limit {
            cand.append(v)
        }
    }
    if len(cand) == 0 {
        return "none"
    }
    cand.sort(key=v => (dist[v], g.names[v]))
    let parts: [str] = []
    for v in cand {
        let nm = g.names[v]
        let dv = dist[v]
        parts.append(f"{nm}={dv}")
    }
    return " ".join(parts)
}

fn uf_find(p: [int], x: int) -> int {
    let y = x
    while p[y] != y {
        p[y] = p[p[y]]
        y = p[y]
    }
    return y
}

fn regions_line(g: Graph) -> str {
    let n = len(g.names)
    let p: [int] = []
    let cnt: [int] = []
    let best: [int] = []
    for v in range(n) {
        p.append(v)
        cnt.append(0)
        best.append(v)
    }
    for r in g.roads {
        if r.is_open and r.alive {
            let x = uf_find(p, r.a)
            let y = uf_find(p, r.b)
            if x != y {
                p[x] = y
            }
        }
    }
    for v in range(n) {
        let root = uf_find(p, v)
        cnt[root] = cnt[root] + 1
        if g.names[v] < g.names[best[root]] {
            best[root] = v
        }
    }
    let roots: [int] = []
    for v in range(n) {
        if p[v] == v {
            roots.append(v)
        }
    }
    roots.sort(key=r => (-cnt[r], g.names[best[r]]))
    let parts: [str] = []
    for r in roots {
        let c = cnt[r]
        let nm = g.names[best[r]]
        parts.append(f"{c}/{nm}")
    }
    let big_r = len(roots)
    if big_r == 0 {
        return "regions 0:"
    }
    return f"regions {big_r}: " + " ".join(parts)
}

fn dfs_bridge(g: Graph, v: int, pe: int, tin: [int], low: [int], timer: [int], bridges: [int]) {
    timer[0] = timer[0] + 1
    tin[v] = timer[0]
    low[v] = timer[0]
    for e in g.adj[v] {
        let r = g.roads[e]
        if e != pe and r.alive and r.is_open {
            let w = other(r, v)
            if tin[w] == 0 {
                dfs_bridge(g, w, e, tin, low, timer, bridges)
                if low[w] < low[v] {
                    low[v] = low[w]
                }
                if low[w] > tin[v] {
                    bridges.append(e)
                }
            } else {
                if tin[w] < low[v] {
                    low[v] = tin[w]
                }
            }
        }
    }
}

fn critical_line(g: Graph) -> str {
    let n = len(g.names)
    let tin: [int] = []
    let low: [int] = []
    for v in range(n) {
        tin.append(0)
        low.append(0)
    }
    let timer: [int] = [0]
    let bridges: [int] = []
    for v in range(n) {
        if tin[v] == 0 {
            dfs_bridge(g, v, -1, tin, low, timer, bridges)
        }
    }
    let strs: [str] = []
    for e in bridges {
        let r = g.roads[e]
        let x = g.names[r.a]
        let y = g.names[r.b]
        if x < y {
            strs.append(x + "-" + y)
        } else {
            strs.append(y + "-" + x)
        }
    }
    if len(strs) == 0 {
        return "none"
    }
    strs.sort()
    return " ".join(strs)
}

fn network_line(g: Graph) -> str {
    let n = len(g.names)
    let order: [int] = []
    for e in range(len(g.roads)) {
        let r = g.roads[e]
        if r.is_open and r.alive {
            order.append(e)
        }
    }
    order.sort(key=e => g.roads[e].cost)
    let p: [int] = []
    for v in range(n) {
        p.append(v)
    }
    let cnt = 0
    let total = 0
    for e in order {
        let r = g.roads[e]
        let x = uf_find(p, r.a)
        let y = uf_find(p, r.b)
        if x != y {
            p[x] = y
            cnt += 1
            total += r.cost
        }
    }
    return f"network {cnt} {total}"
}

fn main() {
    let g = new_graph()
    for line in read_lines() {
        let t = line.split(" ")
        let cmd = t[0]
        if cmd == "town" {
            let name = t[1]
            if find_town(g, name) >= 0 {
                print(f"error: town {name} exists")
            } else {
                add_town(g, name)
            }
        } elif cmd == "road" {
            let a = t[1]
            let b = t[2]
            let cost = int(t[3])
            let toll = len(t) > 4
            let ia = find_town(g, a)
            let ib = find_town(g, b)
            if a == b {
                print("error: same town")
            } elif edge_of(g, ia, ib) >= 0 {
                print(f"error: road {a} {b} exists")
            } else {
                let x = ia
                let y = ib
                if x < 0 {
                    x = add_town(g, a)
                }
                if y < 0 {
                    y = add_town(g, b)
                }
                add_road(g, x, y, cost, toll)
            }
        } elif cmd == "remove" {
            let a = t[1]
            let b = t[2]
            let e = edge_by_name(g, a, b)
            if e < 0 {
                print(f"error: no road {a} {b}")
            } else {
                let r = g.roads[e]
                r.alive = false
            }
        } elif cmd == "close" {
            let a = t[1]
            let b = t[2]
            let e = edge_by_name(g, a, b)
            if e < 0 {
                print(f"error: no road {a} {b}")
            } else {
                let r = g.roads[e]
                if not r.is_open {
                    print(f"error: road {a} {b} is closed")
                } else {
                    r.is_open = false
                }
            }
        } elif cmd == "open" {
            let a = t[1]
            let b = t[2]
            let e = edge_by_name(g, a, b)
            if e < 0 {
                print(f"error: no road {a} {b}")
            } else {
                let r = g.roads[e]
                if r.is_open {
                    print(f"error: road {a} {b} is open")
                } else {
                    r.is_open = true
                }
            }
        } elif cmd == "route" {
            let lim = len(t) > 3
            let k = 0
            if lim {
                k = int(t[3])
            }
            print(route_line(g, t[1], t[2], lim, k))
        } elif cmd == "near" {
            print(near_line(g, t[1], int(t[2])))
        } elif cmd == "regions" {
            print(regions_line(g))
        } elif cmd == "critical" {
            print(critical_line(g))
        } elif cmd == "network" {
            print(network_line(g))
        }
    }
}
```