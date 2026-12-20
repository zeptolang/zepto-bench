```zepto
struct Edge { a: int, b: int, w: int, toll: bool, is_open: bool }

let ids: {str: int} = {}
let names: [str] = []
let adj: [{int: Edge}] = []

fn add_town(name: str) -> int {
    if name in ids {
        return ids[name]
    }
    let i = len(names)
    ids[name] = i
    names.append(name)
    let empty: {int: Edge} = {}
    adj.append(empty)
    return i
}

fn find_edge(a: str, b: str) -> Edge? {
    if a not in ids or b not in ids {
        return none
    }
    return adj[ids[a]].get(ids[b])
}

fn cmd_town(p: [str]) {
    if p[1] in ids {
        print("error: town", p[1], "exists")
    } else {
        add_town(p[1])
    }
}

fn cmd_road(p: [str]) {
    let a = p[1]
    let b = p[2]
    if a == b {
        print("error: same town")
        return
    }
    if find_edge(a, b) != none {
        print("error: road", a, b, "exists")
        return
    }
    let w = int(p[3])
    let toll = len(p) == 5
    let ia = add_town(a)
    let ib = add_town(b)
    let e = Edge(ia, ib, w, toll, true)
    adj[ia][ib] = e
    adj[ib][ia] = e
}

fn cmd_remove(p: [str]) {
    let e = find_edge(p[1], p[2])
    if e == none {
        print("error: no road", p[1], p[2])
        return
    }
    let ed = e!
    adj[ed.a].pop(ed.b)
    adj[ed.b].pop(ed.a)
}

fn cmd_close(p: [str]) {
    let e = find_edge(p[1], p[2])
    if e == none {
        print("error: no road", p[1], p[2])
        return
    }
    let ed = e!
    if not ed.is_open {
        print("error: road", p[1], p[2], "is closed")
        return
    }
    ed.is_open = false
}

fn cmd_open(p: [str]) {
    let e = find_edge(p[1], p[2])
    if e == none {
        print("error: no road", p[1], p[2])
        return
    }
    let ed = e!
    if ed.is_open {
        print("error: road", p[1], p[2], "is open")
        return
    }
    ed.is_open = true
}

# Dijkstra over states (town, budget). Edges go backwards from sources.
fn dij(sources: [int], L: int, has_k: bool, stop: int) -> [int] {
    let total = len(names) * L
    let best: [int] = [-1] * total
    let h: [(int, int)] = []
    for s in sources {
        best[s] = 0
        heappush(h, (0, s))
    }
    while len(h) > 0 {
        let d, s = heappop(h)
        if d > best[s] {
            continue
        }
        if s == stop {
            break
        }
        let v = s // L
        let k = s % L
        for u, e in adj[v].items() {
            if not e.is_open {
                continue
            }
            let t = if has_k and e.toll { 1 } else { 0 }
            let nk = k + t
            if nk >= L {
                continue
            }
            let ns = u * L + nk
            let nd = d + e.w
            if best[ns] < 0 or nd < best[ns] {
                best[ns] = nd
                heappush(h, (nd, ns))
            }
        }
    }
    return best
}

fn cmd_route(p: [str]) {
    let a = p[1]
    let b = p[2]
    if a not in ids {
        print("error: unknown town", a)
        return
    }
    if b not in ids {
        print("error: unknown town", b)
        return
    }
    let has_k = len(p) == 4
    let bud = 0
    if has_k {
        bud = int(p[3])
    }
    if a == b {
        print("0: " + a)
        return
    }
    let L = bud + 1
    let ia = ids[a]
    let tg = ids[b]
    let sources: [int] = []
    for k in range(L) {
        sources.append(tg * L + k)
    }
    let src = ia * L + bud
    let best = dij(sources, L, has_k, src)
    let D = best[src]
    if D < 0 {
        print("no route")
        return
    }
    let path: [str] = [a]
    let u = ia
    let kb = bud
    while u != tg {
        let cur = best[u * L + kb]
        let bv = -1
        let bk = 0
        for v, e in adj[u].items() {
            if not e.is_open {
                continue
            }
            let t = if has_k and e.toll { 1 } else { 0 }
            if t > kb {
                continue
            }
            let nk = kb - t
            let fv = best[v * L + nk]
            if fv < 0 {
                continue
            }
            if fv + e.w == cur {
                if bv < 0 or names[v] < names[bv] {
                    bv = v
                    bk = nk
                }
            }
        }
        path.append(names[bv])
        u = bv
        kb = bk
    }
    print(str(D) + ": " + " > ".join(path))
}

fn cmd_near(p: [str]) {
    let a = p[1]
    if a not in ids {
        print("error: unknown town", a)
        return
    }
    let D = int(p[2])
    let ia = ids[a]
    let best = dij([ia], 1, false, -1)
    let res: [(int, str)] = []
    for i in range(len(names)) {
        if i != ia and best[i] >= 0 and best[i] <= D {
            res.append((best[i], names[i]))
        }
    }
    if len(res) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for item in sorted(res) {
        parts.append(item.1 + "=" + str(item.0))
    }
    print(" ".join(parts))
}

fn cmd_regions() {
    let n = len(names)
    let seen: [bool] = [false] * n
    let comps: [(int, str)] = []
    for i in range(n) {
        if seen[i] {
            continue
        }
        seen[i] = true
        let stack: [int] = [i]
        let size = 0
        let mn = names[i]
        while len(stack) > 0 {
            let v = stack.pop()
            size += 1
            if names[v] < mn {
                mn = names[v]
            }
            for u, e in adj[v].items() {
                if e.is_open and not seen[u] {
                    seen[u] = true
                    stack.append(u)
                }
            }
        }
        comps.append((0 - size, mn))
    }
    let cs = sorted(comps)
    let line = "regions " + str(len(cs)) + ":"
    for c in cs {
        line += " " + str(0 - c.0) + "/" + c.1
    }
    print(line)
}

fn bridge_dfs(v: int, par: int, disc: [int], low: [int], cnt: [int], out: [(str, str)]) {
    disc[v] = cnt[0]
    low[v] = cnt[0]
    cnt[0] += 1
    for u, e in adj[v].items() {
        if not e.is_open or u == par {
            continue
        }
        if disc[u] < 0 {
            bridge_dfs(u, v, disc, low, cnt, out)
            if low[u] < low[v] {
                low[v] = low[u]
            }
            if low[u] > disc[v] {
                if names[v] < names[u] {
                    out.append((names[v], names[u]))
                } else {
                    out.append((names[u], names[v]))
                }
            }
        } else {
            if disc[u] < low[v] {
                low[v] = disc[u]
            }
        }
    }
}

fn cmd_critical() {
    let n = len(names)
    let disc: [int] = [-1] * n
    let low: [int] = [0] * n
    let cnt: [int] = [0]
    let out: [(str, str)] = []
    for i in range(n) {
        if disc[i] < 0 {
            bridge_dfs(i, -1, disc, low, cnt, out)
        }
    }
    if len(out) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for pr in sorted(out) {
        parts.append(pr.0 + "-" + pr.1)
    }
    print(" ".join(parts))
}

fn uf_find(uf: [int], x: int) -> int {
    let r = x
    while uf[r] != r {
        r = uf[r]
    }
    let y = x
    while uf[y] != r {
        let nx = uf[y]
        uf[y] = r
        y = nx
    }
    return r
}

fn cmd_network() {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for i in range(n) {
        for j, e in adj[i].items() {
            if e.is_open and e.a == i {
                edges.append((e.w, e.a, e.b))
            }
        }
    }
    let se = sorted(edges)
    let uf: [int] = []
    for i in range(n) {
        uf.append(i)
    }
    let cntE = 0
    let total = 0
    for item in se {
        let ra = uf_find(uf, item.1)
        let rb = uf_find(uf, item.2)
        if ra != rb {
            uf[ra] = rb
            cntE += 1
            total += item.0
        }
    }
    print("network " + str(cntE) + " " + str(total))
}

fn main() {
    for line in read_lines() {
        let p = line.split(" ")
        let c = p[0]
        if c == "town" {
            cmd_town(p)
        } elif c == "road" {
            cmd_road(p)
        } elif c == "remove" {
            cmd_remove(p)
        } elif c == "close" {
            cmd_close(p)
        } elif c == "open" {
            cmd_open(p)
        } elif c == "route" {
            cmd_route(p)
        } elif c == "near" {
            cmd_near(p)
        } elif c == "regions" {
            cmd_regions()
        } elif c == "critical" {
            cmd_critical()
        } elif c == "network" {
            cmd_network()
        }
    }
}
```