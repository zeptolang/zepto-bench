```zepto
struct Road { cost: int, toll: bool, closed: bool, limit: int }

let names: [str] = []
let ids: {str: int} = {}
let adj: [{int: Road}] = []
let INF = 9000000000000000000

fn tid(name: str) -> int {
    if name in ids { return ids[name] }
    let id = len(names)
    names.append(name)
    ids[name] = id
    let m: {int: Road} = {}
    adj.append(m)
    return id
}

fn find_road(a: str, b: str) -> Road? {
    if a not in ids { return none }
    if b not in ids { return none }
    return adj[ids[a]].get(ids[b])
}

# A road can be used with load wl (0 means no load given).
fn ok(r: Road, wl: int) -> bool {
    if r.closed { return false }
    if wl == 0 or r.limit == 0 { return true }
    return r.limit >= wl
}

# The value of the first token "load=W" at or after index from, or 0.
fn load_of(p: [str], from: int) -> int {
    for i in range(from, len(p)) {
        if p[i].startswith("load=") { return int(p[i][5:]) }
    }
    return 0
}

fn do_road(p: [str]) {
    let a = p[1]
    let b = p[2]
    if a == b {
        print("error: same town")
        return
    }
    if find_road(a, b) != none {
        print("error: road " + a + " " + b + " exists")
        return
    }
    let cost = int(p[3])
    let toll = false
    let lim = 0
    for i in range(4, len(p)) {
        if p[i] == "toll" {
            toll = true
        } elif p[i].startswith("limit=") {
            lim = int(p[i][6:])
        }
    }
    let ia = tid(a)
    let ib = tid(b)
    let r = Road(cost, toll, false, lim)
    let ma = adj[ia]
    ma[ib] = r
    let mb = adj[ib]
    mb[ia] = r
}

fn do_limit(p: [str]) {
    let a = p[1]
    let b = p[2]
    let lim = 0
    if p[3] != "none" { lim = int(p[3]) }
    let r0 = find_road(a, b)
    if r0 == none {
        print("error: no road " + a + " " + b)
        return
    }
    let r = r0!
    r.limit = lim
}

fn do_remove(a: str, b: str) {
    let r0 = find_road(a, b)
    if r0 == none {
        print("error: no road " + a + " " + b)
        return
    }
    adj[ids[a]].pop(ids[b])
    adj[ids[b]].pop(ids[a])
}

fn set_closed(a: str, b: str, closing: bool) {
    let r0 = find_road(a, b)
    if r0 == none {
        print("error: no road " + a + " " + b)
        return
    }
    let r = r0!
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

fn layers(src: int, kmax: int, lim: bool, wl: int) -> [[int]] {
    let nl = 1
    if lim { nl = kmax + 1 }
    let n = len(names)
    let res: [[int]] = []
    for k in range(nl) {
        let dist: [int] = []
        for v in range(n) {
            dist.append(INF)
        }
        if lim and k >= 1 {
            let prev = res[k - 1]
            for v in range(n) {
                for w, r in adj[v].items() {
                    if r.toll and ok(r, wl) and prev[w] < INF {
                        let c = r.cost + prev[w]
                        if c < dist[v] { dist[v] = c }
                    }
                }
            }
        }
        dist[src] = 0
        let h: [(int, int)] = []
        for v in range(n) {
            if dist[v] < INF { heappush(h, (dist[v], v)) }
        }
        while len(h) > 0 {
            let d, u = heappop(h)
            if d > dist[u] { continue }
            for w, r in adj[u].items() {
                if not ok(r, wl) or (lim and r.toll) { continue }
                let c = d + r.cost
                if c < dist[w] {
                    dist[w] = c
                    heappush(h, (c, w))
                }
            }
        }
        res.append(dist)
    }
    return res
}

fn route_text(a: int, b: int, lim: bool, kmax: int, wl: int) -> str {
    let f = layers(b, kmax, lim, wl)
    let kstart = len(f) - 1
    if f[kstart][a] >= INF { return "no route" }
    let total = f[kstart][a]
    let path: [str] = [names[a]]
    let v = a
    let k = kstart
    while v != b {
        let cur = f[k][v]
        let best = -1
        let bestk = 0
        for w, r in adj[v].items() {
            if not ok(r, wl) { continue }
            let nk = k
            if lim and r.toll {
                if k < 1 { continue }
                nk = k - 1
            }
            if f[nk][w] >= INF { continue }
            if r.cost + f[nk][w] != cur { continue }
            if best < 0 {
                best = w
                bestk = nk
            } elif names[w] < names[best] {
                best = w
                bestk = nk
            }
        }
        v = best
        k = bestk
        path.append(names[v])
    }
    return str(total) + ": " + " > ".join(path)
}

fn do_route(p: [str]) {
    let a = p[1]
    let b = p[2]
    if a not in ids {
        print("error: unknown town " + a)
        return
    }
    if b not in ids {
        print("error: unknown town " + b)
        return
    }
    if a == b {
        print("0: " + a)
        return
    }
    let has_k = false
    let kmax = 0
    for i in range(3, len(p)) {
        if not p[i].startswith("load=") {
            has_k = true
            kmax = int(p[i])
        }
    }
    let wl = load_of(p, 3)
    print(route_text(ids[a], ids[b], has_k, kmax, wl))
}

fn do_near(p: [str]) {
    let a = p[1]
    if a not in ids {
        print("error: unknown town " + a)
        return
    }
    let d = int(p[2])
    let wl = load_of(p, 3)
    let src = ids[a]
    let f = layers(src, 0, false, wl)
    let dist = f[0]
    let lst: [(int, str)] = []
    for v in range(len(names)) {
        if v != src and dist[v] <= d { lst.append((dist[v], names[v])) }
    }
    lst.sort()
    if len(lst) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for dd, nm in lst {
        parts.append(nm + "=" + str(dd))
    }
    print(" ".join(parts))
}

fn regions_text(wl: int) -> str {
    let n = len(names)
    let seen: [bool] = []
    for v in range(n) {
        seen.append(false)
    }
    let comps: [(int, str)] = []
    for s in range(n) {
        if seen[s] { continue }
        seen[s] = true
        let stack: [int] = [s]
        let size = 0
        let mn = names[s]
        while len(stack) > 0 {
            let v = stack.pop()
            size += 1
            if names[v] < mn { mn = names[v] }
            for w, r in adj[v].items() {
                if not ok(r, wl) { continue }
                if not seen[w] {
                    seen[w] = true
                    stack.append(w)
                }
            }
        }
        comps.append((-size, mn))
    }
    comps.sort()
    let out = "regions " + str(len(comps)) + ":"
    for sz, nm in comps {
        out += " " + str(-sz) + "/" + nm
    }
    return out
}

fn bridge_dfs(v: int, pe: int, tin: [int], low: [int], timer: [int], out: [(str, str)], wl: int) {
    timer[0] = timer[0] + 1
    tin[v] = timer[0]
    low[v] = timer[0]
    for w, r in adj[v].items() {
        if not ok(r, wl) or w == pe { continue }
        if tin[w] >= 0 {
            if tin[w] < low[v] { low[v] = tin[w] }
        } else {
            bridge_dfs(w, v, tin, low, timer, out, wl)
            if low[w] < low[v] { low[v] = low[w] }
            if low[w] > tin[v] {
                let x = names[v]
                let y = names[w]
                if x < y {
                    out.append((x, y))
                } else {
                    out.append((y, x))
                }
            }
        }
    }
}

fn do_critical(wl: int) {
    let n = len(names)
    let tin: [int] = []
    let low: [int] = []
    for v in range(n) {
        tin.append(-1)
        low.append(-1)
    }
    let timer = [0]
    let out: [(str, str)] = []
    for v in range(n) {
        if tin[v] < 0 { bridge_dfs(v, -1, tin, low, timer, out, wl) }
    }
    out.sort()
    if len(out) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for x, y in out {
        parts.append(x + "-" + y)
    }
    print(" ".join(parts))
}

fn uf_find(par: [int], x: int) -> int {
    let y = x
    while par[y] != y {
        par[y] = par[par[y]]
        y = par[y]
    }
    return y
}

fn do_network(wl: int) {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for v in range(n) {
        for w, r in adj[v].items() {
            if w > v and ok(r, wl) { edges.append((r.cost, v, w)) }
        }
    }
    edges.sort()
    let par: [int] = []
    for v in range(n) {
        par.append(v)
    }
    let cnt = 0
    let total = 0
    for c, x, y in edges {
        let rx = uf_find(par, x)
        let ry = uf_find(par, y)
        if rx != ry {
            par[rx] = ry
            cnt += 1
            total += c
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    for line in read_lines() {
        let s = line.strip()
        if s == "" { continue }
        let p = s.split(" ")
        let cmd = p[0]
        if cmd == "town" {
            if p[1] in ids {
                print("error: town " + p[1] + " exists")
            } else {
                tid(p[1])
            }
        } elif cmd == "road" {
            do_road(p)
        } elif cmd == "remove" {
            do_remove(p[1], p[2])
        } elif cmd == "close" {
            set_closed(p[1], p[2], true)
        } elif cmd == "open" {
            set_closed(p[1], p[2], false)
        } elif cmd == "limit" {
            do_limit(p)
        } elif cmd == "route" {
            do_route(p)
        } elif cmd == "near" {
            do_near(p)
        } elif cmd == "regions" {
            print(regions_text(load_of(p, 1)))
        } elif cmd == "critical" {
            do_critical(load_of(p, 1))
        } elif cmd == "network" {
            do_network(load_of(p, 1))
        }
    }
}
```