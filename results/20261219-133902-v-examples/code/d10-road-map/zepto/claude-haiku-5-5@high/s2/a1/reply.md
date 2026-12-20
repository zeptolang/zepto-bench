```zepto
# Road map: towns and roads with route, near, regions, critical and network queries.

let INF = 4611686018427387904

struct Edge { a: int, b: int, cost: int, toll: bool, isopen: bool, alive: bool }

struct World {
    ids: {str: int}
    names: [str]
    adj: [[int]]
    edges: [Edge]
    eidx: {int: int}
}

struct Hit { d: int, name: str }

struct Region { size: int, name: str }

struct Lowlink { tin: [int], low: [int], timer: int, found: [str] }

fn town_id(w: World, name: str) -> int {
    return w.ids.get(name, -1)
}

fn add_town(w: World, name: str) -> int {
    let tid = town_id(w, name)
    if tid >= 0 { return tid }
    let n = len(w.names)
    w.ids[name] = n
    w.names.append(name)
    w.adj.append([])
    return n
}

fn ekey(a: int, b: int) -> int {
    return a * 4096 + b if a < b else b * 4096 + a
}

fn find_edge(w: World, a: int, b: int) -> int {
    if a < 0 or b < 0 { return -1 }
    let e = w.eidx.get(ekey(a, b), -1)
    if e >= 0 and w.edges[e].alive { return e }
    return -1
}

fn add_road(w: World, a: int, b: int, cost: int, toll: bool) {
    let k = ekey(a, b)
    let e = w.eidx.get(k, -1)
    if e >= 0 {
        let ed = w.edges[e]
        ed.a = a
        ed.b = b
        ed.cost = cost
        ed.toll = toll
        ed.isopen = true
        ed.alive = true
    } else {
        let idx = len(w.edges)
        w.eidx[k] = idx
        w.edges.append(Edge(a, b, cost, toll, true, true))
        w.adj[a].append(idx)
        w.adj[b].append(idx)
    }
}

fn layers(unl: bool, kmax: int) -> int {
    if unl { return 1 }
    return kmax + 1
}

fn pred_t(t2: int, tl: int, unl: bool) -> int {
    if unl { return 0 }
    if t2 - tl >= 0 { return t2 - tl }
    return -1
}

fn succ_t(t: int, tl: int, kmax: int, unl: bool) -> int {
    if unl { return 0 }
    if t + tl <= kmax { return t + tl }
    return -1
}

# Distances to dst over states (town, tolls used). Undirected graph, so this is
# also the distance from dst to every state.
fn dijkstra_to(w: World, dst: int, kmax: int, unl: bool) -> [int] {
    let n = len(w.names)
    let nl = layers(unl, kmax)
    let dg: [int] = [INF] * (n * nl)
    let heap: [(int, int)] = []
    for t in range(nl) {
        dg[dst * nl + t] = 0
        heappush(heap, (0, dst * nl + t))
    }
    while len(heap) > 0 {
        let d, s = heappop(heap)
        if d == dg[s] {
            let v = s // nl
            let t2 = s % nl
            for e in w.adj[v] {
                let ed = w.edges[e]
                if ed.alive and ed.isopen {
                    let u = ed.a + ed.b - v
                    let tl = 1 if ed.toll else 0
                    let t = pred_t(t2, tl, unl)
                    if t >= 0 {
                        let nd = d + ed.cost
                        let ns = u * nl + t
                        if nd < dg[ns] {
                            dg[ns] = nd
                            heappush(heap, (nd, ns))
                        }
                    }
                }
            }
        }
    }
    return dg
}

fn best_route(w: World, src: int, dst: int, kmax: int, unl: bool) -> (int, [int]) {
    let nl = layers(unl, kmax)
    let dg = dijkstra_to(w, dst, kmax, unl)
    if dg[src * nl] >= INF { return (-1, []) }
    let total = dg[src * nl]
    let path: [int] = [src]
    let u = src
    let t = 0
    while u != dst {
        let d = dg[u * nl + t]
        let bv = -1
        let bt = -1
        for e in w.adj[u] {
            let ed = w.edges[e]
            if ed.alive and ed.isopen {
                let v = ed.a + ed.b - u
                let tl = 1 if ed.toll else 0
                let t2 = succ_t(t, tl, kmax, unl)
                if t2 >= 0 {
                    let dv = dg[v * nl + t2]
                    if dv < INF and dv + ed.cost == d {
                        if bv < 0 or w.names[v] < w.names[bv] {
                            bv = v
                            bt = t2
                        }
                    }
                }
            }
        }
        path.append(bv)
        u = bv
        t = bt
    }
    return (total, path)
}

fn cmd_town(w: World, name: str) {
    if town_id(w, name) >= 0 {
        print("error: town " + name + " exists")
        return
    }
    add_town(w, name)
}

fn cmd_road(w: World, t: [str]) {
    let a = t[1]
    let b = t[2]
    if a == b {
        print("error: same town")
        return
    }
    let ia = town_id(w, a)
    let ib = town_id(w, b)
    if find_edge(w, ia, ib) >= 0 {
        print("error: road " + a + " " + b + " exists")
        return
    }
    let ua = add_town(w, a)
    let ub = add_town(w, b)
    let toll = len(t) > 4 and t[4] == "toll"
    add_road(w, ua, ub, int(t[3]), toll)
}

fn cmd_remove(w: World, a: str, b: str) {
    let e = find_edge(w, town_id(w, a), town_id(w, b))
    if e < 0 {
        print("error: no road " + a + " " + b)
        return
    }
    let ed = w.edges[e]
    ed.alive = false
}

fn cmd_close(w: World, a: str, b: str) {
    let e = find_edge(w, town_id(w, a), town_id(w, b))
    if e < 0 {
        print("error: no road " + a + " " + b)
        return
    }
    let ed = w.edges[e]
    if ed.isopen == false {
        print("error: road " + a + " " + b + " is closed")
        return
    }
    ed.isopen = false
}

fn cmd_open(w: World, a: str, b: str) {
    let e = find_edge(w, town_id(w, a), town_id(w, b))
    if e < 0 {
        print("error: no road " + a + " " + b)
        return
    }
    let ed = w.edges[e]
    if ed.isopen == true {
        print("error: road " + a + " " + b + " is open")
        return
    }
    ed.isopen = true
}

fn cmd_route(w: World, t: [str]) {
    let a = town_id(w, t[1])
    let b = town_id(w, t[2])
    if a < 0 {
        print("error: unknown town " + t[1])
        return
    }
    if b < 0 {
        print("error: unknown town " + t[2])
        return
    }
    if a == b {
        print("0: " + t[1])
        return
    }
    let kmax = 0
    let unl = true
    if len(t) > 3 {
        kmax = int(t[3])
        unl = false
    }
    let total, path = best_route(w, a, b, kmax, unl)
    if total < 0 {
        print("no route")
        return
    }
    let names: [str] = []
    for v in path { names.append(w.names[v]) }
    print(str(total) + ": " + " > ".join(names))
}

fn cmd_near(w: World, a: str, d: int) {
    let s = town_id(w, a)
    if s < 0 {
        print("error: unknown town " + a)
        return
    }
    let dg = dijkstra_to(w, s, 0, true)
    let hits: [Hit] = []
    for v in range(len(w.names)) {
        if v != s and dg[v] < INF and dg[v] <= d {
            hits.append(Hit(dg[v], w.names[v]))
        }
    }
    hits.sort(key=h => (h.d, h.name))
    if len(hits) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for h in hits { parts.append(h.name + "=" + str(h.d)) }
    print(" ".join(parts))
}

fn comp_list(w: World) -> [Region] {
    let n = len(w.names)
    let comp: [int] = [-1] * n
    let regs: [Region] = []
    for name in sorted(w.names) {
        let root = w.ids[name]
        if comp[root] < 0 {
            let c = len(regs)
            comp[root] = c
            let queue: [int] = [root]
            let qi = 0
            while qi < len(queue) {
                let v = queue[qi]
                qi += 1
                for e in w.adj[v] {
                    let ed = w.edges[e]
                    if ed.alive and ed.isopen {
                        let u = ed.a + ed.b - v
                        if comp[u] < 0 {
                            comp[u] = c
                            queue.append(u)
                        }
                    }
                }
            }
            regs.append(Region(len(queue), name))
        }
    }
    return regs
}

fn cmd_regions(w: World) {
    let regs = comp_list(w)
    regs.sort(key=r => (-r.size, r.name))
    let line = "regions " + str(len(regs)) + ":"
    for r in regs {
        line = line + " " + str(r.size) + "/" + r.name
    }
    print(line)
}

fn dfs_bridge(w: World, v: int, pe: int, st: Lowlink) {
    st.timer += 1
    st.tin[v] = st.timer
    st.low[v] = st.timer
    for e in w.adj[v] {
        let ed = w.edges[e]
        if e != pe and ed.alive and ed.isopen {
            let u = ed.a + ed.b - v
            if st.tin[u] == 0 {
                dfs_bridge(w, u, e, st)
                if st.low[u] < st.low[v] { st.low[v] = st.low[u] }
                if st.low[u] > st.tin[v] {
                    let x = w.names[v]
                    let y = w.names[u]
                    let label = (x + "-" + y) if x < y else (y + "-" + x)
                    st.found.append(label)
                }
            } else {
                if st.tin[u] < st.low[v] { st.low[v] = st.tin[u] }
            }
        }
    }
}

fn cmd_critical(w: World) {
    let n = len(w.names)
    let tin: [int] = [0] * n
    let low: [int] = [0] * n
    let st = Lowlink(tin, low, 0, [])
    for v in range(n) {
        if tin[v] == 0 { dfs_bridge(w, v, -1, st) }
    }
    let fs = sorted(st.found)
    if len(fs) == 0 {
        print("none")
    } else {
        print(" ".join(fs))
    }
}

fn uf_find(parent: [int], x: int) -> int {
    let r = x
    while parent[r] != r { r = parent[r] }
    let y = x
    while parent[y] != r {
        let nx = parent[y]
        parent[y] = r
        y = nx
    }
    return r
}

fn cmd_network(w: World) {
    let n = len(w.names)
    let parent: [int] = []
    for i in range(n) { parent.append(i) }
    let cand: [int] = []
    for i in range(len(w.edges)) {
        let ed = w.edges[i]
        if ed.alive and ed.isopen { cand.append(i) }
    }
    cand.sort(key=i => w.edges[i].cost)
    let cnt = 0
    let total = 0
    for i in cand {
        let ed = w.edges[i]
        let ra = uf_find(parent, ed.a)
        let rb = uf_find(parent, ed.b)
        if ra != rb {
            parent[ra] = rb
            cnt += 1
            total += ed.cost
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn handle(w: World, t: [str]) {
    let cmd = t[0]
    match cmd {
        "town" => { cmd_town(w, t[1]) }
        "road" => { cmd_road(w, t) }
        "remove" => { cmd_remove(w, t[1], t[2]) }
        "close" => { cmd_close(w, t[1], t[2]) }
        "open" => { cmd_open(w, t[1], t[2]) }
        "route" => { cmd_route(w, t) }
        "near" => { cmd_near(w, t[1], int(t[2])) }
        "regions" => { cmd_regions(w) }
        "critical" => { cmd_critical(w) }
        "network" => { cmd_network(w) }
        _ => { }
    }
}

fn main() {
    let ids: {str: int} = {}
    let names: [str] = []
    let adj: [[int]] = []
    let edges: [Edge] = []
    let eidx: {int: int} = {}
    let w = World(ids, names, adj, edges, eidx)
    for line in read_lines() {
        let t = line.split()
        if len(t) > 0 { handle(w, t) }
    }
}
```