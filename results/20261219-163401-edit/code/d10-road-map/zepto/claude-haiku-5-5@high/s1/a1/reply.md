```zepto
struct Road { w: int, toll: bool, is_open: bool, limit: int = 0 }

let names: [str] = []
let ids: {str: int} = {}
let adj: [{int: Road}] = []
let INF: int = 4611686018427387904

fn add_town(name: str) -> int {
    if name in ids { return ids[name] }
    let id = len(names)
    names.append(name)
    ids[name] = id
    let m: {int: Road} = {}
    adj.append(m)
    return id
}

fn lookup(a: str, b: str) -> Road? {
    if a not in ids { return none }
    if b not in ids { return none }
    let ia = ids[a]
    let ib = ids[b]
    if ib in adj[ia] { return adj[ia][ib] }
    return none
}

fn usable_road(r: Road, load: int) -> bool {
    if not r.is_open { return false }
    return r.limit == 0 or r.limit >= load
}

fn cmd_town(a: str) {
    if a in ids {
        print("error: town " + a + " exists")
        return
    }
    add_town(a)
}

fn cmd_road(a: str, b: str, w: int, toll: bool, lim: int) {
    if a == b {
        print("error: same town")
        return
    }
    if lookup(a, b) != none {
        print("error: road " + a + " " + b + " exists")
        return
    }
    let ia = add_town(a)
    let ib = add_town(b)
    let r = Road(w, toll, true, lim)
    adj[ia][ib] = r
    adj[ib][ia] = r
}

fn cmd_remove(a: str, b: str) {
    let r = lookup(a, b)
    if r == none {
        print("error: no road " + a + " " + b)
        return
    }
    adj[ids[a]].pop(ids[b])
    adj[ids[b]].pop(ids[a])
}

fn cmd_close(a: str, b: str) {
    let r = lookup(a, b)
    if r == none {
        print("error: no road " + a + " " + b)
        return
    }
    if not r.is_open {
        print("error: road " + a + " " + b + " is closed")
        return
    }
    r.is_open = false
}

fn cmd_open(a: str, b: str) {
    let r = lookup(a, b)
    if r == none {
        print("error: no road " + a + " " + b)
        return
    }
    if r.is_open {
        print("error: road " + a + " " + b + " is open")
        return
    }
    r.is_open = true
}

fn cmd_limit(a: str, b: str, lim: int) {
    let r = lookup(a, b)
    if r == none {
        print("error: no road " + a + " " + b)
        return
    }
    r.limit = lim
}

fn route_cmd(a: str, b: str, k: int, unlimited: bool, load: int) {
    if a not in ids {
        print("error: unknown town " + a)
        return
    }
    if b not in ids {
        print("error: unknown town " + b)
        return
    }
    let ia = ids[a]
    let ib = ids[b]
    if ia == ib {
        print("0: " + a)
        return
    }
    let n = len(names)
    let L = 1
    if not unlimited { L = k + 1 }
    let dist: [int] = [INF] * (n * L)
    let h: [(int, int, int)] = []
    for r in range(L) {
        dist[ib * L + r] = 0
        heappush(h, (0, ib, r))
    }
    while len(h) > 0 {
        let top = heappop(h)
        let d = top[0]
        let v = top[1]
        let r = top[2]
        if d > dist[v * L + r] { continue }
        for u, rd in adj[v].items() {
            if not usable_road(rd, load) { continue }
            let cost = 0
            if rd.toll and not unlimited { cost = 1 }
            let s = r + cost
            if s >= L { continue }
            let nd = d + rd.w
            if nd < dist[u * L + s] {
                dist[u * L + s] = nd
                heappush(h, (nd, u, s))
            }
        }
    }
    let s0 = ia * L + (L - 1)
    if dist[s0] >= INF {
        print("no route")
        return
    }
    let total = dist[s0]
    let path: [str] = [a]
    let v = ia
    let r = L - 1
    while v != ib {
        let best = -1
        let best_s = 0
        let cur = dist[v * L + r]
        for u, rd in adj[v].items() {
            if not usable_road(rd, load) { continue }
            let cost = 0
            if rd.toll and not unlimited { cost = 1 }
            let s = r - cost
            if s < 0 { continue }
            let du = dist[u * L + s]
            if du >= INF { continue }
            if du + rd.w != cur { continue }
            if best == -1 {
                best = u
                best_s = s
            } elif names[u] < names[best] {
                best = u
                best_s = s
            }
        }
        path.append(names[best])
        v = best
        r = best_s
    }
    print(str(total) + ": " + " > ".join(path))
}

fn near_cmd(a: str, d: int, load: int) {
    if a not in ids {
        print("error: unknown town " + a)
        return
    }
    let ia = ids[a]
    let n = len(names)
    let dist: [int] = [INF] * n
    dist[ia] = 0
    let h: [(int, int)] = []
    heappush(h, (0, ia))
    while len(h) > 0 {
        let top = heappop(h)
        let dv = top[0]
        let v = top[1]
        if dv > dist[v] { continue }
        for u, rd in adj[v].items() {
            if not usable_road(rd, load) { continue }
            let nd = dv + rd.w
            if nd < dist[u] {
                dist[u] = nd
                heappush(h, (nd, u))
            }
        }
    }
    let res: [(int, str)] = []
    for i in range(n) {
        if i != ia and dist[i] <= d { res.append((dist[i], names[i])) }
    }
    res.sort()
    if len(res) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for p in res {
        parts.append(p[1] + "=" + str(p[0]))
    }
    print(" ".join(parts))
}

fn root(par: [int], x: int) -> int {
    let r = x
    while par[r] != r {
        r = par[r]
    }
    return r
}

fn unite(par: [int], sz: [int], a: int, b: int) {
    let ra = root(par, a)
    let rb = root(par, b)
    if ra == rb { return }
    if sz[ra] >= sz[rb] {
        par[rb] = ra
        sz[ra] += sz[rb]
    } else {
        par[ra] = rb
        sz[rb] += sz[ra]
    }
}

fn regions_cmd(load: int) {
    let n = len(names)
    let par: [int] = []
    let sz: [int] = []
    for i in range(n) {
        par.append(i)
        sz.append(1)
    }
    for v in range(n) {
        for u, rd in adj[v].items() {
            if usable_road(rd, load) and v < u { unite(par, sz, v, u) }
        }
    }
    let lowest: [str] = [""] * n
    for i in range(n) {
        let r = root(par, i)
        if lowest[r] == "" {
            lowest[r] = names[i]
        } elif names[i] < lowest[r] {
            lowest[r] = names[i]
        }
    }
    let comps: [(int, str)] = []
    for i in range(n) {
        if par[i] == i { comps.append((-sz[i], lowest[i])) }
    }
    comps.sort()
    let line = "regions " + str(len(comps)) + ":"
    for c in comps {
        line += " " + str(-c[0]) + "/" + c[1]
    }
    print(line)
}

fn critical_cmd(load: int) {
    let n = len(names)
    let nb: [[int]] = []
    for v in range(n) {
        let lst: [int] = []
        for u, rd in adj[v].items() {
            if usable_road(rd, load) { lst.append(u) }
        }
        nb.append(lst)
    }
    let disc: [int] = [-1] * n
    let low: [int] = [0] * n
    let par: [int] = [-1] * n
    let ptr: [int] = [0] * n
    let timer = 0
    let found: [(str, str)] = []
    for s in range(n) {
        if disc[s] != -1 { continue }
        disc[s] = timer
        low[s] = timer
        timer += 1
        let st: [int] = [s]
        while len(st) > 0 {
            let v = st[len(st) - 1]
            if ptr[v] < len(nb[v]) {
                let u = nb[v][ptr[v]]
                ptr[v] += 1
                if u != par[v] {
                    if disc[u] == -1 {
                        par[u] = v
                        disc[u] = timer
                        low[u] = timer
                        timer += 1
                        st.append(u)
                    } else {
                        if disc[u] < low[v] { low[v] = disc[u] }
                    }
                }
            } else {
                st.pop()
                let p = par[v]
                if p != -1 {
                    if low[v] < low[p] { low[p] = low[v] }
                    if low[v] > disc[p] {
                        let x = names[p]
                        let y = names[v]
                        if x < y {
                            found.append((x, y))
                        } else {
                            found.append((y, x))
                        }
                    }
                }
            }
        }
    }
    if len(found) == 0 {
        print("none")
        return
    }
    found.sort()
    let parts: [str] = []
    for p in found {
        parts.append(p[0] + "-" + p[1])
    }
    print(" ".join(parts))
}

fn network_cmd(load: int) {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for v in range(n) {
        for u, rd in adj[v].items() {
            if usable_road(rd, load) and v < u { edges.append((rd.w, v, u)) }
        }
    }
    edges.sort()
    let par: [int] = []
    let sz: [int] = []
    for i in range(n) {
        par.append(i)
        sz.append(1)
    }
    let cnt = 0
    let total = 0
    for e in edges {
        if root(par, e[1]) != root(par, e[2]) {
            unite(par, sz, e[1], e[2])
            cnt += 1
            total += e[0]
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    for raw in read_lines() {
        let line = raw.strip()
        if line == "" { continue }
        let t = line.split(" ")
        let load = 0
        let last = t[len(t) - 1]
        if last.startswith("load=") {
            load = int(last[5:])
            t = t[:len(t) - 1]
        }
        let cmd = t[0]
        if cmd == "town" {
            cmd_town(t[1])
        } elif cmd == "road" {
            let toll = false
            let lim = 0
            for i in range(4, len(t)) {
                if t[i] == "toll" {
                    toll = true
                } elif t[i].startswith("limit=") {
                    lim = int(t[i][6:])
                }
            }
            cmd_road(t[1], t[2], int(t[3]), toll, lim)
        } elif cmd == "remove" {
            cmd_remove(t[1], t[2])
        } elif cmd == "close" {
            cmd_close(t[1], t[2])
        } elif cmd == "open" {
            cmd_open(t[1], t[2])
        } elif cmd == "limit" {
            let lim = 0
            if t[3] != "none" { lim = int(t[3]) }
            cmd_limit(t[1], t[2], lim)
        } elif cmd == "route" {
            if len(t) == 4 {
                route_cmd(t[1], t[2], int(t[3]), false, load)
            } else {
                route_cmd(t[1], t[2], 0, true, load)
            }
        } elif cmd == "near" {
            near_cmd(t[1], int(t[2]), load)
        } elif cmd == "regions" {
            regions_cmd(load)
        } elif cmd == "critical" {
            critical_cmd(load)
        } elif cmd == "network" {
            network_cmd(load)
        }
    }
}
```