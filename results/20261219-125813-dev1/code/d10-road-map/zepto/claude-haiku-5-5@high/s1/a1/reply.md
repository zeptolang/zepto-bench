```zepto
struct Edge { u: int, v: int, w: int, toll: bool, isopen: bool, alive: bool }

let INF: int = 9000000000000000000
let names: [str] = []
let town_ix: {str: int} = {}
let adj: [[Edge]] = []
let roadmap: {int: Edge} = {}

fn pkey(a: int, b: int) -> int {
    if a < b { return a * 10000 + b }
    return b * 10000 + a
}

fn town_id(name: str) -> int {
    if name in town_ix { return town_ix[name] }
    let id = len(names)
    names.append(name)
    town_ix[name] = id
    let lst: [Edge] = []
    adj.append(lst)
    return id
}

fn find_town(name: str) -> int {
    if name in town_ix { return town_ix[name] }
    return -1
}

fn road_alive(a: int, b: int) -> bool {
    if a < 0 or b < 0 { return false }
    let k = pkey(a, b)
    if k in roadmap { return roadmap[k].alive }
    return false
}

fn live(e: Edge) -> bool {
    return e.alive and e.isopen
}

fn other(e: Edge, x: int) -> int {
    if e.u == x { return e.v }
    return e.u
}

fn add_road(a: int, b: int, w: int, t: bool) {
    let e = Edge(u=a, v=b, w=w, toll=t, isopen=true, alive=true)
    roadmap[pkey(a, b)] = e
    adj[a].append(e)
    adj[b].append(e)
}

# Distances to target over states (vertex, remaining toll budget).
fn compute_h(target: int, L: int, limited: bool) -> [int] {
    let n = len(names)
    let H: [int] = []
    for i in range(n * L) {
        H.append(INF)
    }
    let heap: [(int, int)] = []
    for r in range(L) {
        H[target * L + r] = 0
        heappush(heap, (0, target * L + r))
    }
    while len(heap) > 0 {
        let d, s = heappop(heap)
        if d > H[s] { continue }
        let u = s // L
        let r = s % L
        for e in adj[u] {
            if not live(e) { continue }
            let t = 0
            if limited and e.toll { t = 1 }
            let nr = r + t
            if nr >= L { continue }
            let v = other(e, u)
            let nd = d + e.w
            let ns = v * L + nr
            if nd < H[ns] {
                H[ns] = nd
                heappush(heap, (nd, ns))
            }
        }
    }
    return H
}

fn route_cmd(a: int, b: int, kb: int, limited: bool) {
    if a == b {
        print("0: " + names[a])
        return
    }
    let L = 1
    let r0 = 0
    if limited {
        L = kb + 1
        r0 = kb
    }
    let H = compute_h(b, L, limited)
    let total = H[a * L + r0]
    if total >= INF {
        print("no route")
        return
    }
    let sep = " > "
    let path: [str] = [names[a]]
    let v = a
    let r = r0
    while v != b {
        let best = -1
        let bestname = ""
        let bestr = 0
        let want = H[v * L + r]
        for e in adj[v] {
            if not live(e) { continue }
            let t = 0
            if limited and e.toll { t = 1 }
            if t > r { continue }
            let u = other(e, v)
            let hu = H[u * L + (r - t)]
            if hu < INF and e.w + hu == want {
                if best < 0 or names[u] < bestname {
                    best = u
                    bestname = names[u]
                    bestr = r - t
                }
            }
        }
        v = best
        r = bestr
        path.append(names[v])
    }
    print(str(total) + ": " + sep.join(path))
}

fn near_cmd(a: int, d: int) {
    let H = compute_h(a, 1, false)
    let res: [(int, str)] = []
    for i in range(len(names)) {
        if i != a and H[i] <= d {
            res.append((H[i], names[i]))
        }
    }
    if len(res) == 0 {
        print("none")
        return
    }
    let s = sorted(res)
    let sp = " "
    let parts: [str] = []
    for dist, nm in s {
        parts.append(nm + "=" + str(dist))
    }
    print(sp.join(parts))
}

fn regions_cmd() {
    let n = len(names)
    let seen: [bool] = []
    for i in range(n) {
        seen.append(false)
    }
    let stack: [int] = []
    let res: [(int, str)] = []
    for i in range(n) {
        if not seen[i] {
            seen[i] = true
            stack.append(i)
            let size = 0
            let mn = names[i]
            while len(stack) > 0 {
                let v = stack.pop()
                size = size + 1
                if names[v] < mn { mn = names[v] }
                for e in adj[v] {
                    if live(e) {
                        let u = other(e, v)
                        if not seen[u] {
                            seen[u] = true
                            stack.append(u)
                        }
                    }
                }
            }
            res.append((-size, mn))
        }
    }
    let s = sorted(res)
    let line = "regions " + str(len(s)) + ":"
    for nsz, nm in s {
        line = line + " " + str(-nsz) + "/" + nm
    }
    print(line)
}

fn dfs(v: int, parent: int, tin: [int], low: [int], clock: [int], out: [(str, str)]) {
    tin[v] = clock[0]
    low[v] = clock[0]
    clock[0] = clock[0] + 1
    for e in adj[v] {
        if not live(e) { continue }
        let u = other(e, v)
        if u == parent { continue }
        if tin[u] >= 0 {
            if tin[u] < low[v] { low[v] = tin[u] }
        } else {
            dfs(u, v, tin, low, clock, out)
            if low[u] < low[v] { low[v] = low[u] }
            if low[u] > tin[v] {
                if names[v] < names[u] {
                    out.append((names[v], names[u]))
                } else {
                    out.append((names[u], names[v]))
                }
            }
        }
    }
}

fn critical_cmd() {
    let n = len(names)
    let tin: [int] = []
    let low: [int] = []
    for i in range(n) {
        tin.append(-1)
        low.append(0)
    }
    let clock: [int] = [0]
    let out: [(str, str)] = []
    for i in range(n) {
        if tin[i] < 0 {
            dfs(i, -1, tin, low, clock, out)
        }
    }
    let s = sorted(out)
    if len(s) == 0 {
        print("none")
        return
    }
    let sp = " "
    let parts: [str] = []
    for x, y in s {
        parts.append(x + "-" + y)
    }
    print(sp.join(parts))
}

fn find_root(par: [int], x: int) -> int {
    let y = x
    while par[y] != y {
        par[y] = par[par[y]]
        y = par[y]
    }
    return y
}

fn network_cmd() {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for e in roadmap.values() {
        if live(e) {
            edges.append((e.w, e.u, e.v))
        }
    }
    let par: [int] = []
    for i in range(n) {
        par.append(i)
    }
    let es = sorted(edges)
    let cnt = 0
    let total = 0
    for w, a, b in es {
        let ra = find_root(par, a)
        let rb = find_root(par, b)
        if ra != rb {
            par[ra] = rb
            cnt = cnt + 1
            total = total + w
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    for line in read_lines() {
        let p = line.split()
        if len(p) == 0 { continue }
        let cmd = p[0]
        if cmd == "town" {
            let name = p[1]
            if name in town_ix {
                print("error: town " + name + " exists")
            } else {
                town_id(name)
            }
        } elif cmd == "road" {
            let a = p[1]
            let b = p[2]
            let w = int(p[3])
            let t = len(p) >= 5
            if a == b {
                print("error: same town")
            } else {
                let ia = find_town(a)
                let ib = find_town(b)
                if road_alive(ia, ib) {
                    print("error: road " + a + " " + b + " exists")
                } else {
                    if ia < 0 { ia = town_id(a) }
                    if ib < 0 { ib = town_id(b) }
                    add_road(ia, ib, w, t)
                }
            }
        } elif cmd == "remove" {
            let ia = find_town(p[1])
            let ib = find_town(p[2])
            if road_alive(ia, ib) {
                let e = roadmap[pkey(ia, ib)]
                e.alive = false
            } else {
                print("error: no road " + p[1] + " " + p[2])
            }
        } elif cmd == "close" {
            let ia = find_town(p[1])
            let ib = find_town(p[2])
            if not road_alive(ia, ib) {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let e = roadmap[pkey(ia, ib)]
                if e.isopen {
                    e.isopen = false
                } else {
                    print("error: road " + p[1] + " " + p[2] + " is closed")
                }
            }
        } elif cmd == "open" {
            let ia = find_town(p[1])
            let ib = find_town(p[2])
            if not road_alive(ia, ib) {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let e = roadmap[pkey(ia, ib)]
                if e.isopen {
                    print("error: road " + p[1] + " " + p[2] + " is open")
                } else {
                    e.isopen = true
                }
            }
        } elif cmd == "route" {
            let ia = find_town(p[1])
            let ib = find_town(p[2])
            if ia < 0 {
                print("error: unknown town " + p[1])
            } elif ib < 0 {
                print("error: unknown town " + p[2])
            } else {
                if len(p) >= 4 {
                    route_cmd(ia, ib, int(p[3]), true)
                } else {
                    route_cmd(ia, ib, 0, false)
                }
            }
        } elif cmd == "near" {
            let ia = find_town(p[1])
            if ia < 0 {
                print("error: unknown town " + p[1])
            } else {
                near_cmd(ia, int(p[2]))
            }
        } elif cmd == "regions" {
            regions_cmd()
        } elif cmd == "critical" {
            critical_cmd()
        } elif cmd == "network" {
            network_cmd()
        }
    }
}
```