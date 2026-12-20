```zepto
struct Road { a: int, b: int, cost: int, toll: bool, open: bool, alive: bool }

struct World { names: [str], ids: {str: int}, adj: [[Road]], edges: {int: Road} }

fn inf() -> int {
    return 9223372036854775807
}

fn sadd(a: int, b: int) -> int {
    if a > inf() - b {
        return inf()
    }
    return a + b
}

fn ekey(a: int, b: int) -> int {
    if a < b {
        return a * 4096 + b
    }
    return b * 4096 + a
}

fn usable(r: Road) -> bool {
    return r.alive and r.open
}

fn live_road(w: World, a: int, b: int) -> Road? {
    let r = w.edges.get(ekey(a, b))
    if r == none {
        return none
    }
    let rr = r!
    if rr.alive {
        return rr
    }
    return none
}

fn lookup(w: World, a: str, b: str) -> Road? {
    let ia = w.ids.get(a)
    let ib = w.ids.get(b)
    if ia == none or ib == none {
        return none
    }
    return live_road(w, ia!, ib!)
}

fn add_town(w: World, name: str) -> int {
    let id = len(w.names)
    w.names.append(name)
    w.ids[name] = id
    let empty: [Road] = []
    w.adj.append(empty)
    return id
}

fn town_or_add(w: World, name: str) -> int {
    let got = w.ids.get(name)
    if got != none {
        return got!
    }
    return add_town(w, name)
}

fn join_sp(xs: [str]) -> str {
    let line = ""
    for i in range(len(xs)) {
        if i == 0 {
            line = xs[i]
        } else {
            line = line + " " + xs[i]
        }
    }
    return line
}

fn root_of(uf: [int], x: int) -> int {
    let y = x
    while uf[y] != y {
        uf[y] = uf[uf[y]]
        y = uf[y]
    }
    return y
}

fn hpush(hk: [int], hv: [int], k: int, v: int) {
    hk.append(k)
    hv.append(v)
    let i = len(hk) - 1
    while i > 0 {
        let p = (i - 1) // 2
        if hk[p] <= hk[i] {
            break
        }
        let tk = hk[p]
        hk[p] = hk[i]
        hk[i] = tk
        let tv = hv[p]
        hv[p] = hv[i]
        hv[i] = tv
        i = p
    }
}

fn hpop(hk: [int], hv: [int]) -> (int, int) {
    let rk = hk[0]
    let rv = hv[0]
    let last = len(hk) - 1
    hk[0] = hk[last]
    hv[0] = hv[last]
    hk.pop()
    hv.pop()
    let m = last
    let i = 0
    while true {
        let l = 2 * i + 1
        let r = l + 1
        let s = i
        if l < m and hk[l] < hk[s] {
            s = l
        }
        if r < m and hk[r] < hk[s] {
            s = r
        }
        if s == i {
            break
        }
        let tk = hk[s]
        hk[s] = hk[i]
        hk[i] = tk
        let tv = hv[s]
        hv[s] = hv[i]
        hv[i] = tv
        i = s
    }
    return (rk, rv)
}

# Distance from every state (town, tolls used) to the target t (tolls used so far
# counted from the start, end anywhere with at most kmax tolls).
fn dist_to(w: World, t: int, kmax: int, use_toll: bool) -> [int] {
    let nt = len(w.names)
    let lay = kmax + 1
    let total = nt * lay
    let dist: [int] = []
    for i in range(total) {
        dist.append(inf())
    }
    let hk: [int] = []
    let hv: [int] = []
    for k in range(lay) {
        let st = t * lay + k
        dist[st] = 0
        hpush(hk, hv, 0, st)
    }
    while len(hk) > 0 {
        let d, s = hpop(hk, hv)
        if d > dist[s] {
            continue
        }
        let v = s // lay
        let k2 = s % lay
        for r in w.adj[v] {
            if not usable(r) {
                continue
            }
            let u = r.b
            if r.a != v {
                u = r.a
            }
            let tt = 0
            if use_toll and r.toll {
                tt = 1
            }
            let k1 = k2 - tt
            if k1 < 0 {
                continue
            }
            let nd = sadd(d, r.cost)
            let ns = u * lay + k1
            if nd < dist[ns] {
                dist[ns] = nd
                hpush(hk, hv, nd, ns)
            }
        }
    }
    return dist
}

fn route_cmd(w: World, s: int, t: int, kk: int) {
    let limited = kk >= 0
    let kmax = 0
    if limited {
        kmax = kk
    }
    let lay = kmax + 1
    let dist = dist_to(w, t, kmax, limited)
    if dist[s * lay] == inf() {
        print("no route")
        return
    }
    let total = dist[s * lay]
    let path = w.names[s]
    let u = s
    let k = 0
    let cur = total
    while u != t {
        let best = -1
        let bestk = 0
        for r in w.adj[u] {
            if not usable(r) {
                continue
            }
            let v = r.b
            if r.a != u {
                v = r.a
            }
            let tt = 0
            if limited and r.toll {
                tt = 1
            }
            let k2 = k + tt
            if k2 > kmax {
                continue
            }
            if sadd(dist[v * lay + k2], r.cost) == cur {
                if best == -1 {
                    best = v
                    bestk = k2
                } else {
                    if w.names[v] < w.names[best] {
                        best = v
                        bestk = k2
                    }
                }
            }
        }
        u = best
        k = bestk
        cur = dist[u * lay + k]
        path = path + " > " + w.names[u]
    }
    print(f"{total}: {path}")
}

fn near_cmd(w: World, s: int, d: int) {
    let dist = dist_to(w, s, 0, false)
    let cand: [int] = []
    for x in range(len(w.names)) {
        if x != s and dist[x] <= d {
            cand.append(x)
        }
    }
    cand.sort(key=q => (dist[q], w.names[q]))
    if len(cand) == 0 {
        print("none")
        return
    }
    let items: [str] = []
    for x in cand {
        let nm = w.names[x]
        let dv = dist[x]
        items.append(f"{nm}={dv}")
    }
    print(join_sp(items))
}

fn regions_cmd(w: World) {
    let nt = len(w.names)
    let comp: [int] = []
    for i in range(nt) {
        comp.append(-1)
    }
    let csize: [int] = []
    let cmin: [str] = []
    for s in range(nt) {
        if comp[s] != -1 {
            continue
        }
        let c = len(csize)
        csize.append(0)
        cmin.append(w.names[s])
        comp[s] = c
        let stack: [int] = [s]
        while len(stack) > 0 {
            let u = stack.pop()
            csize[c] = csize[c] + 1
            if w.names[u] < cmin[c] {
                cmin[c] = w.names[u]
            }
            for r in w.adj[u] {
                if not usable(r) {
                    continue
                }
                let v = r.b
                if r.a != u {
                    v = r.a
                }
                if comp[v] == -1 {
                    comp[v] = c
                    stack.append(v)
                }
            }
        }
    }
    let nc = len(csize)
    let order: [int] = []
    for c in range(nc) {
        order.append(c)
    }
    order.sort(key=q => (-csize[q], cmin[q]))
    let line = f"regions {nc}:"
    for c in order {
        let sz = csize[c]
        let nm = cmin[c]
        line = line + f" {sz}/{nm}"
    }
    print(line)
}

fn critical_cmd(w: World) {
    let nt = len(w.names)
    let disc: [int] = []
    let low: [int] = []
    let par: [int] = []
    let pos: [int] = []
    for i in range(nt) {
        disc.append(-1)
        low.append(0)
        par.append(-1)
        pos.append(0)
    }
    let timer = 0
    let out: [str] = []
    for root in range(nt) {
        if disc[root] != -1 {
            continue
        }
        disc[root] = timer
        low[root] = timer
        timer = timer + 1
        let stack: [int] = [root]
        while len(stack) > 0 {
            let u = stack[len(stack) - 1]
            if pos[u] < len(w.adj[u]) {
                let r = w.adj[u][pos[u]]
                pos[u] = pos[u] + 1
                if usable(r) {
                    let v = r.b
                    if r.a != u {
                        v = r.a
                    }
                    if v != par[u] {
                        if disc[v] == -1 {
                            par[v] = u
                            disc[v] = timer
                            low[v] = timer
                            timer = timer + 1
                            stack.append(v)
                        } else {
                            if disc[v] < low[u] {
                                low[u] = disc[v]
                            }
                        }
                    }
                }
            } else {
                stack.pop()
                let p = par[u]
                if p != -1 {
                    if low[u] < low[p] {
                        low[p] = low[u]
                    }
                    if low[u] > disc[p] {
                        let x = w.names[p]
                        let y = w.names[u]
                        if x < y {
                            out.append(x + "-" + y)
                        } else {
                            out.append(y + "-" + x)
                        }
                    }
                }
            }
        }
    }
    if len(out) == 0 {
        print("none")
        return
    }
    out.sort()
    print(join_sp(out))
}

fn network_cmd(w: World) {
    let nt = len(w.names)
    let edgs: [Road] = []
    for u in range(nt) {
        for r in w.adj[u] {
            if usable(r) and r.a == u {
                edgs.append(r)
            }
        }
    }
    edgs.sort(key=q => q.cost)
    let uf: [int] = []
    for i in range(nt) {
        uf.append(i)
    }
    let cnt = 0
    let total = 0
    for r in edgs {
        let x = root_of(uf, r.a)
        let y = root_of(uf, r.b)
        if x != y {
            uf[x] = y
            cnt = cnt + 1
            total = total + r.cost
        }
    }
    print(f"network {cnt} {total}")
}

fn main() {
    let names: [str] = []
    let ids: {str: int} = {}
    let adj: [[Road]] = []
    let edges: {int: Road} = {}
    let w = World(names, ids, adj, edges)
    for line in read_lines() {
        if line == "" {
            continue
        }
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "town" {
            let name = p[1]
            if w.ids.get(name) != none {
                print(f"error: town {name} exists")
            } else {
                add_town(w, name)
            }
            continue
        }
        if cmd == "road" {
            let a = p[1]
            let b = p[2]
            let cost = int(p[3])
            let toll = len(p) > 4 and p[4] == "toll"
            if a == b {
                print("error: same town")
            } else {
                if lookup(w, a, b) != none {
                    print(f"error: road {a} {b} exists")
                } else {
                    let ia = town_or_add(w, a)
                    let ib = town_or_add(w, b)
                    let r = Road(ia, ib, cost, toll, true, true)
                    w.adj[ia].append(r)
                    w.adj[ib].append(r)
                    w.edges[ekey(ia, ib)] = r
                }
            }
            continue
        }
        if cmd == "remove" or cmd == "close" or cmd == "open" {
            let a = p[1]
            let b = p[2]
            let r = lookup(w, a, b)
            if r == none {
                print(f"error: no road {a} {b}")
            } else {
                let rr = r!
                if cmd == "remove" {
                    rr.alive = false
                } else {
                    if cmd == "close" {
                        if rr.open {
                            rr.open = false
                        } else {
                            print(f"error: road {a} {b} is closed")
                        }
                    } else {
                        if rr.open {
                            print(f"error: road {a} {b} is open")
                        } else {
                            rr.open = true
                        }
                    }
                }
            }
            continue
        }
        if cmd == "route" {
            let a = p[1]
            let b = p[2]
            let sid = w.ids.get(a)
            let tid = w.ids.get(b)
            if sid == none {
                print(f"error: unknown town {a}")
            } else {
                if tid == none {
                    print(f"error: unknown town {b}")
                } else {
                    let kk = -1
                    if len(p) > 3 {
                        kk = int(p[3])
                    }
                    route_cmd(w, sid!, tid!, kk)
                }
            }
            continue
        }
        if cmd == "near" {
            let a = p[1]
            let sid = w.ids.get(a)
            if sid == none {
                print(f"error: unknown town {a}")
            } else {
                near_cmd(w, sid!, int(p[2]))
            }
            continue
        }
        if cmd == "regions" {
            regions_cmd(w)
            continue
        }
        if cmd == "critical" {
            critical_cmd(w)
            continue
        }
        if cmd == "network" {
            network_cmd(w)
            continue
        }
    }
}
```