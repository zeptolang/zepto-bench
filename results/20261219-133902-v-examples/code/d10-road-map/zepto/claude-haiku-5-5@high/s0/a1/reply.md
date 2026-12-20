```zepto
# Road map: towns and roads with route, near, regions, critical, network queries.

struct Road {
    a: int
    b: int
    w: int
    toll: bool
    isopen: bool
    live: bool
}

struct Graph {
    ids: {str: int}
    names: [str]
    adj: [{int: Road}]
}

let INF = 9000000000000000000

fn add_town(g: Graph, name: str) -> int {
    if name in g.ids {
        return g.ids[name]
    }
    let id = len(g.names)
    g.ids[name] = id
    g.names.append(name)
    let empty: {int: Road} = {}
    g.adj.append(empty)
    return id
}

fn is_live(g: Graph, a: str, b: str) -> bool {
    if a not in g.ids or b not in g.ids {
        return false
    }
    let ia = g.ids[a]
    let ib = g.ids[b]
    if ib in g.adj[ia] {
        return g.adj[ia][ib].live
    }
    return false
}

fn road_of(g: Graph, a: str, b: str) -> Road {
    return g.adj[g.ids[a]][g.ids[b]]
}

fn layers(K: int, unlimited: bool) -> int {
    if unlimited {
        return 1
    }
    return K + 1
}

# dist[v * L + j] = shortest length from v to target using at most j toll roads
fn sp(g: Graph, target: int, K: int, unlimited: bool) -> [int] {
    let L = layers(K, unlimited)
    let n = len(g.names)
    let dist: [int] = [INF] * (n * L)
    let heap: [(int, int)] = []
    for j in range(L) {
        dist[target * L + j] = 0
        heappush(heap, (0, target * L + j))
    }
    while len(heap) > 0 {
        let d, s = heappop(heap)
        if d == dist[s] {
            let u = s // L
            let j = s % L
            for v, r in g.adj[u].items() {
                if r.live and r.isopen {
                    let tl = r.toll and not unlimited
                    let nj = (j + 1) if tl else j
                    if nj < L {
                        let nd = d + r.w
                        let ns = v * L + nj
                        if nd < dist[ns] {
                            dist[ns] = nd
                            heappush(heap, (nd, ns))
                        }
                    }
                }
            }
        }
    }
    return dist
}

fn do_route(g: Graph, a: str, b: str, K: int, unlimited: bool) {
    if a not in g.ids {
        print(f"error: unknown town {a}")
        return
    }
    if b not in g.ids {
        print(f"error: unknown town {b}")
        return
    }
    let ia = g.ids[a]
    let ib = g.ids[b]
    if ia == ib {
        print(f"0: {a}")
        return
    }
    let L = layers(K, unlimited)
    let jmax = L - 1
    let dist = sp(g, ib, K, unlimited)
    let total = dist[ia * L + jmax]
    if total >= INF {
        print("no route")
        return
    }
    let path: [str] = [a]
    let cur = ia
    let j = jmax
    let rem = total
    while cur != ib {
        let best = -1
        let bestj = 0
        let bestw = 0
        for u, r in g.adj[cur].items() {
            if r.live and r.isopen {
                let tl = r.toll and not unlimited
                let nj = (j - 1) if tl else j
                if nj >= 0 {
                    if dist[u * L + nj] + r.w == rem {
                        if best < 0 {
                            best = u
                            bestj = nj
                            bestw = r.w
                        } else {
                            if g.names[u] < g.names[best] {
                                best = u
                                bestj = nj
                                bestw = r.w
                            }
                        }
                    }
                }
            }
        }
        if best < 0 {
            break
        }
        path.append(g.names[best])
        rem = rem - bestw
        cur = best
        j = bestj
    }
    print(f"{total}: " + " > ".join(path))
}

fn do_near(g: Graph, a: str, D: int) {
    if a not in g.ids {
        print(f"error: unknown town {a}")
        return
    }
    let ia = g.ids[a]
    let dist = sp(g, ia, 0, true)
    let cand: [(int, str)] = []
    for v in range(len(g.names)) {
        if v != ia and dist[v] <= D {
            cand.append((dist[v], g.names[v]))
        }
    }
    if len(cand) == 0 {
        print("none")
        return
    }
    let items = sorted(cand)
    print(" ".join([f"{nm}={d}" for d, nm in items]))
}

fn find(p: [int], x: int) -> int {
    let r = x
    while p[r] != r {
        r = p[r]
    }
    return r
}

fn do_regions(g: Graph) {
    let n = len(g.names)
    let parent: [int] = []
    for i in range(n) {
        parent.append(i)
    }
    for u in range(n) {
        for v, r in g.adj[u].items() {
            if u < v and r.live and r.isopen {
                let ru = find(parent, u)
                let rv = find(parent, v)
                if ru != rv {
                    parent[ru] = rv
                }
            }
        }
    }
    let sz: [int] = [0] * n
    let mn: [str] = [""] * n
    for v in range(n) {
        let r = find(parent, v)
        sz[r] = sz[r] + 1
        if mn[r] == "" or g.names[v] < mn[r] {
            mn[r] = g.names[v]
        }
    }
    let raw: [(int, str)] = []
    for v in range(n) {
        if find(parent, v) == v {
            raw.append((0 - sz[v], mn[v]))
        }
    }
    let items = sorted(raw)
    let R = len(items)
    let out = f"regions {R}:"
    for s, nm in items {
        let size = 0 - s
        out = out + f" {size}/{nm}"
    }
    print(out)
}

fn bridge_dfs(u: int, p: int, adj: [{int: Road}], tin: [int], low: [int], timer: [int], out: [(int, int)]) {
    timer[0] = timer[0] + 1
    tin[u] = timer[0]
    low[u] = timer[0]
    for v, r in adj[u].items() {
        if r.live and r.isopen and v != p {
            if tin[v] != 0 {
                if tin[v] < low[u] {
                    low[u] = tin[v]
                }
            } else {
                bridge_dfs(v, u, adj, tin, low, timer, out)
                if low[v] < low[u] {
                    low[u] = low[v]
                }
                if low[v] > tin[u] {
                    out.append((u, v))
                }
            }
        }
    }
}

fn do_critical(g: Graph) {
    let n = len(g.names)
    let tin: [int] = [0] * n
    let low: [int] = [0] * n
    let timer: [int] = [0]
    let found: [(int, int)] = []
    for v in range(n) {
        if tin[v] == 0 {
            bridge_dfs(v, -1, g.adj, tin, low, timer, found)
        }
    }
    let pairs: [(str, str)] = []
    for u, v in found {
        let x = g.names[u]
        let y = g.names[v]
        if x < y {
            pairs.append((x, y))
        } else {
            pairs.append((y, x))
        }
    }
    if len(pairs) == 0 {
        print("none")
        return
    }
    let items = sorted(pairs)
    print(" ".join([f"{x}-{y}" for x, y in items]))
}

fn do_network(g: Graph) {
    let n = len(g.names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for v, r in g.adj[u].items() {
            if u < v and r.live and r.isopen {
                edges.append((r.w, u, v))
            }
        }
    }
    let parent: [int] = []
    for i in range(n) {
        parent.append(i)
    }
    let cnt = 0
    let total = 0
    for w, u, v in sorted(edges) {
        let ru = find(parent, u)
        let rv = find(parent, v)
        if ru != rv {
            parent[ru] = rv
            cnt += 1
            total += w
        }
    }
    print(f"network {cnt} {total}")
}

fn main() {
    let ids: {str: int} = {}
    let names: [str] = []
    let adj: [{int: Road}] = []
    let g = Graph(ids, names, adj)
    for line in read_lines() {
        let p = line.strip().split(" ")
        let cmd = p[0]
        if cmd == "town" {
            let name = p[1]
            if name in g.ids {
                print(f"error: town {name} exists")
            } else {
                add_town(g, name)
            }
        } else if cmd == "road" {
            let a = p[1]
            let b = p[2]
            let w = int(p[3])
            let toll = len(p) > 4
            if a == b {
                print("error: same town")
            } else if is_live(g, a, b) {
                print(f"error: road {a} {b} exists")
            } else {
                let ia = add_town(g, a)
                let ib = add_town(g, b)
                let r = Road(ia, ib, w, toll, true, true)
                g.adj[ia][ib] = r
                g.adj[ib][ia] = r
            }
        } else if cmd == "remove" {
            let a = p[1]
            let b = p[2]
            if is_live(g, a, b) {
                let r = road_of(g, a, b)
                r.live = false
            } else {
                print(f"error: no road {a} {b}")
            }
        } else if cmd == "close" {
            let a = p[1]
            let b = p[2]
            if not is_live(g, a, b) {
                print(f"error: no road {a} {b}")
            } else {
                let r = road_of(g, a, b)
                if not r.isopen {
                    print(f"error: road {a} {b} is closed")
                } else {
                    r.isopen = false
                }
            }
        } else if cmd == "open" {
            let a = p[1]
            let b = p[2]
            if not is_live(g, a, b) {
                print(f"error: no road {a} {b}")
            } else {
                let r = road_of(g, a, b)
                if r.isopen {
                    print(f"error: road {a} {b} is open")
                } else {
                    r.isopen = true
                }
            }
        } else if cmd == "route" {
            let k = 0
            let unl = true
            if len(p) > 3 {
                k = int(p[3])
                unl = false
            }
            do_route(g, p[1], p[2], k, unl)
        } else if cmd == "near" {
            do_near(g, p[1], int(p[2]))
        } else if cmd == "regions" {
            do_regions(g)
        } else if cmd == "critical" {
            do_critical(g)
        } else if cmd == "network" {
            do_network(g)
        }
    }
}
```