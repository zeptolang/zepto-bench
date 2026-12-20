```zepto
struct Road { w: int, toll: bool, closed: bool }

let INF: int = 9000000000000000000
let names: [str] = []
let idx: {str: int} = {}
let adj: [{int: Road}] = []

fn add_town(name: str) -> int {
    let nid = len(names)
    names.append(name)
    idx[name] = nid
    let m: {int: Road} = {}
    adj.append(m)
    return nid
}

fn id_of(name: str) -> int {
    if name in idx {
        return idx[name]
    }
    return -1
}

fn has_road(ia: int, ib: int) -> bool {
    if ia < 0 or ib < 0 {
        return false
    }
    return ib in adj[ia]
}

fn cmd_road(a: str, b: str, w: int, toll: bool) {
    if a == b {
        print("error: same town")
        return
    }
    let ia = id_of(a)
    let ib = id_of(b)
    if has_road(ia, ib) {
        print("error: road " + a + " " + b + " exists")
        return
    }
    if ia < 0 {
        ia = add_town(a)
    }
    if ib < 0 {
        ib = add_town(b)
    }
    let r = Road(w, toll, false)
    let ma = adj[ia]
    ma[ib] = r
    let mb = adj[ib]
    mb[ia] = r
}

fn cmd_remove(a: str, b: str) {
    let ia = id_of(a)
    let ib = id_of(b)
    if not has_road(ia, ib) {
        print("error: no road " + a + " " + b)
        return
    }
    let ma = adj[ia]
    ma.pop(ib)
    let mb = adj[ib]
    mb.pop(ia)
}

fn cmd_set_closed(a: str, b: str, closing: bool) {
    let ia = id_of(a)
    let ib = id_of(b)
    if not has_road(ia, ib) {
        print("error: no road " + a + " " + b)
        return
    }
    let ma = adj[ia]
    let r = ma[ib]
    if closing {
        if r.closed {
            print("error: road " + a + " " + b + " is closed")
            return
        }
        r.closed = true
    } else {
        if not r.closed {
            print("error: road " + a + " " + b + " is open")
            return
        }
        r.closed = false
    }
}

fn back_dist(dst: int, levels: int, use_toll: bool, stop: int) -> [int] {
    let n = len(names)
    let dist = [INF] * (n * levels)
    let h: [(int, int)] = []
    for r in range(levels) {
        let s0 = dst * levels + r
        dist[s0] = 0
        heappush(h, (0, s0))
    }
    while len(h) > 0 {
        let item = heappop(h)
        let d = item.0
        let s = item.1
        if d > dist[s] {
            continue
        }
        if s == stop {
            break
        }
        let v = s // levels
        let sv = s % levels
        for u, e in adj[v].items() {
            if e.closed {
                continue
            }
            let t = 0
            if use_toll and e.toll {
                t = 1
            }
            let r2 = sv + t
            if r2 < levels {
                let nd = d + e.w
                let ns = u * levels + r2
                if nd < dist[ns] {
                    dist[ns] = nd
                    heappush(h, (nd, ns))
                }
            }
        }
    }
    return dist
}

fn cmd_route(a: str, b: str, k: int, lim: bool) {
    let ia = id_of(a)
    let ib = id_of(b)
    if ia < 0 {
        print("error: unknown town " + a)
        return
    }
    if ib < 0 {
        print("error: unknown town " + b)
        return
    }
    let levels = 1
    let budget = 0
    if lim {
        levels = k + 1
        budget = k
    }
    let dist = back_dist(ib, levels, lim, ia * levels + budget)
    let total = dist[ia * levels + budget]
    if total >= INF {
        print("no route")
        return
    }
    let path: [str] = [names[ia]]
    let u = ia
    let r = budget
    while u != ib {
        let best = -1
        let bestr = 0
        for v, e in adj[u].items() {
            if e.closed {
                continue
            }
            let t = 0
            if lim and e.toll {
                t = 1
            }
            if t <= r {
                let rr = r - t
                if dist[v * levels + rr] + e.w == dist[u * levels + r] {
                    if best < 0 {
                        best = v
                        bestr = rr
                    } elif names[v] < names[best] {
                        best = v
                        bestr = rr
                    }
                }
            }
        }
        path.append(names[best])
        u = best
        r = bestr
    }
    print(str(total) + ": " + " > ".join(path))
}

fn cmd_near(a: str, d: int) {
    let ia = id_of(a)
    if ia < 0 {
        print("error: unknown town " + a)
        return
    }
    let dist = back_dist(ia, 1, false, -1)
    let items: [(int, str)] = []
    for u in range(len(names)) {
        if u != ia and dist[u] <= d {
            items.append((dist[u], names[u]))
        }
    }
    items.sort()
    let outs: [str] = []
    for p in items {
        outs.append(p.1 + "=" + str(p.0))
    }
    if len(outs) == 0 {
        print("none")
    } else {
        print(" ".join(outs))
    }
}

fn comp_list() -> [[int]] {
    let n = len(names)
    let seen = [false] * n
    let comps: [[int]] = []
    for s in range(n) {
        if seen[s] {
            continue
        }
        seen[s] = true
        let stack: [int] = [s]
        let members: [int] = []
        while len(stack) > 0 {
            let u = stack.pop()
            members.append(u)
            for v, e in adj[u].items() {
                if e.closed {
                    continue
                }
                if not seen[v] {
                    seen[v] = true
                    stack.append(v)
                }
            }
        }
        comps.append(members)
    }
    return comps
}

fn cmd_regions() {
    let comps = comp_list()
    let keys: [(int, str)] = []
    for m in comps {
        let mn = names[m[0]]
        for u in m {
            if names[u] < mn {
                mn = names[u]
            }
        }
        keys.append((-len(m), mn))
    }
    keys.sort()
    let line = "regions " + str(len(keys)) + ":"
    for kk in keys {
        let sz = 0 - kk.0
        line += " " + str(sz) + "/" + kk.1
    }
    print(line)
}

fn bridge_dfs(u: int, p: int, tin: [int], low: [int], timer: [int], out: [(int, int)]) {
    timer[0] += 1
    tin[u] = timer[0]
    low[u] = timer[0]
    for v, e in adj[u].items() {
        if e.closed {
            continue
        }
        if v == p {
            continue
        }
        if tin[v] > 0 {
            if tin[v] < low[u] {
                low[u] = tin[v]
            }
        } else {
            bridge_dfs(v, u, tin, low, timer, out)
            if low[v] < low[u] {
                low[u] = low[v]
            }
            if low[v] > tin[u] {
                out.append((u, v))
            }
        }
    }
}

fn cmd_critical() {
    let n = len(names)
    let tin = [0] * n
    let low = [0] * n
    let timer = [0]
    let out: [(int, int)] = []
    for s in range(n) {
        if tin[s] == 0 {
            bridge_dfs(s, -1, tin, low, timer, out)
        }
    }
    let pairs: [(str, str)] = []
    for be in out {
        let x = names[be.0]
        let y = names[be.1]
        if x < y {
            pairs.append((x, y))
        } else {
            pairs.append((y, x))
        }
    }
    pairs.sort()
    let res: [str] = []
    for pr in pairs {
        res.append(pr.0 + "-" + pr.1)
    }
    if len(res) == 0 {
        print("none")
    } else {
        print(" ".join(res))
    }
}

fn uf_find(par: [int], x: int) -> int {
    let r = x
    while par[r] != r {
        r = par[r]
    }
    let y = x
    while par[y] != r {
        let nx = par[y]
        par[y] = r
        y = nx
    }
    return r
}

fn cmd_network() {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for v, e in adj[u].items() {
            if v > u and not e.closed {
                edges.append((e.w, u, v))
            }
        }
    }
    edges.sort()
    let par: [int] = []
    for i in range(n) {
        par.append(i)
    }
    let cnt = 0
    let total = 0
    for ed in edges {
        let ra = uf_find(par, ed.1)
        let rb = uf_find(par, ed.2)
        if ra != rb {
            par[ra] = rb
            cnt += 1
            total += ed.0
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    for line in read_lines() {
        let p = line.split()
        if len(p) == 0 {
            continue
        }
        let cmd = p[0]
        if cmd == "town" {
            if p[1] in idx {
                print("error: town " + p[1] + " exists")
            } else {
                add_town(p[1])
            }
        } elif cmd == "road" {
            cmd_road(p[1], p[2], int(p[3]), len(p) >= 5)
        } elif cmd == "remove" {
            cmd_remove(p[1], p[2])
        } elif cmd == "close" {
            cmd_set_closed(p[1], p[2], true)
        } elif cmd == "open" {
            cmd_set_closed(p[1], p[2], false)
        } elif cmd == "route" {
            let k = 0
            let lim = false
            if len(p) >= 4 {
                lim = true
                k = int(p[3])
            }
            cmd_route(p[1], p[2], k, lim)
        } elif cmd == "near" {
            cmd_near(p[1], int(p[2]))
        } elif cmd == "regions" {
            cmd_regions()
        } elif cmd == "critical" {
            cmd_critical()
        } elif cmd == "network" {
            cmd_network()
        }
    }
}
```