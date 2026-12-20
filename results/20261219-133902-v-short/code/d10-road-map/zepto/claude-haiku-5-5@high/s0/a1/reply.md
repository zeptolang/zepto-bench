```zepto
struct Road { a: int, b: int, cost: int, toll: bool, closed: bool, alive: bool }

struct World { tid: {str: int}, names: [str], adj: [[Road]], roads: {int: Road}, allroads: [Road] }

fn inf() -> int {
    return 4611686018427387904
}

fn pkey(a: int, b: int) -> int {
    if a < b {
        return a * 5000 + b
    }
    return b * 5000 + a
}

fn idx(w: World, name: str) -> int {
    let g = w.tid.get(name)
    if g == none {
        return -1
    }
    return g
}

fn ensure(w: World, name: str) -> int {
    let got = idx(w, name)
    if got >= 0 {
        return got
    }
    let newid = len(w.names)
    let empty: [Road] = []
    w.names.append(name)
    w.adj.append(empty)
    w.tid[name] = newid
    return newid
}

fn find_road(w: World, a: int, b: int) -> Road? {
    let r = w.roads.get(pkey(a, b))
    if r == none {
        return none
    }
    if r.alive == false {
        return none
    }
    return r
}

fn road_by_name(w: World, a: str, b: str) -> Road? {
    let ia = idx(w, a)
    let ib = idx(w, b)
    if ia < 0 or ib < 0 {
        return none
    }
    return find_road(w, ia, ib)
}

fn usable(r: Road) -> bool {
    return r.alive and r.closed == false
}

fn other(r: Road, u: int) -> int {
    if r.a == u {
        return r.b
    }
    return r.a
}

fn join(parts: [str], sep: str) -> str {
    let out = ""
    for i in range(len(parts)) {
        if i > 0 {
            out = out + sep
        }
        out = out + parts[i]
    }
    return out
}

fn route_line(w: World, ia: int, ib: int, k: int) -> str {
    let n = len(w.names)
    let nb = 1
    if k >= 0 {
        nb = k + 1
    }
    let tolled = k >= 0
    let dist: [int] = []
    for i in range(n * nb) {
        dist.append(inf())
    }
    let heap: [(int, int)] = []
    for sb in range(nb) {
        let st0 = ib * nb + sb
        dist[st0] = 0
        heappush(heap, (0, st0))
    }
    while len(heap) > 0 {
        let top = heappop(heap)
        let d = top[0]
        let st = top[1]
        if d == dist[st] {
            let u = st // nb
            let s = st % nb
            for r in w.adj[u] {
                if usable(r) {
                    let v = other(r, u)
                    let tc = 0
                    if tolled and r.toll {
                        tc = 1
                    }
                    let s2 = s + tc
                    if s2 < nb {
                        let nd = d + r.cost
                        let ns = v * nb + s2
                        if nd < dist[ns] {
                            dist[ns] = nd
                            heappush(heap, (nd, ns))
                        }
                    }
                }
            }
        }
    }
    let startst = ia * nb + nb - 1
    if dist[startst] >= inf() {
        return "no route"
    }
    let total = dist[startst]
    let path = w.names[ia]
    let cur = ia
    let curs = nb - 1
    while cur != ib {
        let best = -1
        let bests = 0
        for r in w.adj[cur] {
            if usable(r) {
                let v = other(r, cur)
                let tc = 0
                if tolled and r.toll {
                    tc = 1
                }
                if tc <= curs {
                    let s2 = curs - tc
                    let dv = dist[v * nb + s2]
                    if dv < inf() and r.cost + dv == dist[cur * nb + curs] {
                        if best < 0 {
                            best = v
                            bests = s2
                        } else if w.names[v] < w.names[best] {
                            best = v
                            bests = s2
                        }
                    }
                }
            }
        }
        path = path + " > " + w.names[best]
        cur = best
        curs = bests
    }
    return f"{total}: {path}"
}

fn near_line(w: World, ia: int, lim: int) -> str {
    let n = len(w.names)
    let dist: [int] = []
    for i in range(n) {
        dist.append(inf())
    }
    dist[ia] = 0
    let heap: [(int, int)] = []
    heappush(heap, (0, ia))
    while len(heap) > 0 {
        let top = heappop(heap)
        let d = top[0]
        let u = top[1]
        if d == dist[u] {
            for r in w.adj[u] {
                if usable(r) {
                    let v = other(r, u)
                    let nd = d + r.cost
                    if nd <= lim and nd < dist[v] {
                        dist[v] = nd
                        heappush(heap, (nd, v))
                    }
                }
            }
        }
    }
    let items: [(int, str)] = []
    for v in range(n) {
        if v != ia and dist[v] < inf() {
            items.append((dist[v], w.names[v]))
        }
    }
    items.sort(key=q => (q[0], q[1]))
    let parts: [str] = []
    for q in items {
        parts.append(f"{q[1]}={q[0]}")
    }
    if len(parts) == 0 {
        return "none"
    }
    return join(parts, " ")
}

fn dsu_find(p: [int], x: int) -> int {
    let r = x
    while p[r] != r {
        r = p[r]
    }
    let y = x
    while p[y] != r {
        let nxt = p[y]
        p[y] = r
        y = nxt
    }
    return r
}

fn regions_line(w: World) -> str {
    let n = len(w.names)
    let p: [int] = []
    let size: [int] = []
    let best: [str] = []
    for i in range(n) {
        p.append(i)
        size.append(0)
        best.append("")
    }
    for r in w.allroads {
        if usable(r) {
            let ra = dsu_find(p, r.a)
            let rb = dsu_find(p, r.b)
            if ra != rb {
                p[ra] = rb
            }
        }
    }
    for v in range(n) {
        let rt = dsu_find(p, v)
        size[rt] = size[rt] + 1
        if best[rt] == "" or w.names[v] < best[rt] {
            best[rt] = w.names[v]
        }
    }
    let items: [(int, str)] = []
    for v in range(n) {
        if p[v] == v {
            items.append((size[v], best[v]))
        }
    }
    items.sort(key=q => (-q[0], q[1]))
    let parts: [str] = []
    for q in items {
        parts.append(f" {q[0]}/{q[1]}")
    }
    let cnt = len(items)
    return f"regions {cnt}:" + join(parts, "")
}

fn bridge_dfs(w: World, u: int, par: int, tin: [int], low: [int], timer: [int], out: [(str, str)]) {
    timer[0] = timer[0] + 1
    tin[u] = timer[0]
    low[u] = timer[0]
    for r in w.adj[u] {
        if usable(r) {
            let v = other(r, u)
            if v != par {
                if tin[v] == -1 {
                    bridge_dfs(w, v, u, tin, low, timer, out)
                    if low[v] < low[u] {
                        low[u] = low[v]
                    }
                    if low[v] > tin[u] {
                        let x = w.names[u]
                        let y = w.names[v]
                        if x < y {
                            out.append((x, y))
                        } else {
                            out.append((y, x))
                        }
                    }
                } else {
                    if tin[v] < low[u] {
                        low[u] = tin[v]
                    }
                }
            }
        }
    }
}

fn critical_line(w: World) -> str {
    let n = len(w.names)
    let tin: [int] = []
    let low: [int] = []
    for i in range(n) {
        tin.append(-1)
        low.append(0)
    }
    let timer: [int] = [0]
    let out: [(str, str)] = []
    for u in range(n) {
        if tin[u] == -1 {
            bridge_dfs(w, u, -1, tin, low, timer, out)
        }
    }
    out.sort(key=q => (q[0], q[1]))
    let parts: [str] = []
    for q in out {
        parts.append(f"{q[0]}-{q[1]}")
    }
    if len(parts) == 0 {
        return "none"
    }
    return join(parts, " ")
}

fn network_line(w: World) -> str {
    let n = len(w.names)
    let p: [int] = []
    for i in range(n) {
        p.append(i)
    }
    let edges: [Road] = []
    for r in w.allroads {
        if usable(r) {
            edges.append(r)
        }
    }
    edges.sort(key=q => q.cost)
    let cnt = 0
    let total = 0
    for r in edges {
        let ra = dsu_find(p, r.a)
        let rb = dsu_find(p, r.b)
        if ra != rb {
            p[ra] = rb
            cnt = cnt + 1
            total = total + r.cost
        }
    }
    return f"network {cnt} {total}"
}

fn main() {
    let tid: {str: int} = {}
    let names: [str] = []
    let adj: [[Road]] = []
    let roads: {int: Road} = {}
    let allroads: [Road] = []
    let w = World(tid, names, adj, roads, allroads)
    for line in read_lines() {
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "town" {
            let name = p[1]
            if idx(w, name) >= 0 {
                print(f"error: town {name} exists")
            } else {
                ensure(w, name)
            }
        } else if cmd == "road" {
            let a = p[1]
            let b = p[2]
            if a == b {
                print("error: same town")
            } else if road_by_name(w, a, b) != none {
                print(f"error: road {a} {b} exists")
            } else {
                let ln = int(p[3])
                let toll = len(p) == 5
                let ia = ensure(w, a)
                let ib = ensure(w, b)
                let r = Road(ia, ib, ln, toll, false, true)
                w.roads[pkey(ia, ib)] = r
                w.allroads.append(r)
                w.adj[ia].append(r)
                w.adj[ib].append(r)
            }
        } else if cmd == "remove" {
            let r = road_by_name(w, p[1], p[2])
            if r != none {
                r.alive = false
            } else {
                print(f"error: no road {p[1]} {p[2]}")
            }
        } else if cmd == "close" {
            let r = road_by_name(w, p[1], p[2])
            if r != none {
                if r.closed {
                    print(f"error: road {p[1]} {p[2]} is closed")
                } else {
                    r.closed = true
                }
            } else {
                print(f"error: no road {p[1]} {p[2]}")
            }
        } else if cmd == "open" {
            let r = road_by_name(w, p[1], p[2])
            if r != none {
                if r.closed == false {
                    print(f"error: road {p[1]} {p[2]} is open")
                } else {
                    r.closed = false
                }
            } else {
                print(f"error: no road {p[1]} {p[2]}")
            }
        } else if cmd == "route" {
            let a = p[1]
            let b = p[2]
            let ia = idx(w, a)
            let ib = idx(w, b)
            if ia < 0 {
                print(f"error: unknown town {a}")
            } else if ib < 0 {
                print(f"error: unknown town {b}")
            } else if ia == ib {
                print(f"0: {a}")
            } else {
                let k = -1
                if len(p) >= 4 {
                    k = int(p[3])
                }
                print(route_line(w, ia, ib, k))
            }
        } else if cmd == "near" {
            let ia = idx(w, p[1])
            if ia < 0 {
                print(f"error: unknown town {p[1]}")
            } else {
                print(near_line(w, ia, int(p[2])))
            }
        } else if cmd == "regions" {
            print(regions_line(w))
        } else if cmd == "critical" {
            print(critical_line(w))
        } else if cmd == "network" {
            print(network_line(w))
        }
    }
}
```