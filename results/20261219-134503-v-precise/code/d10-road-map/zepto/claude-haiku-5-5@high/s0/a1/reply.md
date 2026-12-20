```zepto
struct Road { w: int, toll: bool, isopen: bool }

let ids: {str: int} = {}
let names: [str] = []
let adj: [{int: Road}] = []
let BIG: int = 4611686018427387903
let tin: [int] = []
let low: [int] = []
let timer: int = 0
let bridges: [(str, str)] = []
let par: [int] = []

fn known(name: str) -> int {
    if name in ids { return ids[name] }
    return -1
}

fn new_town(name: str) -> int {
    let id = len(names)
    ids[name] = id
    names.append(name)
    let m: {int: Road} = {}
    adj.append(m)
    return id
}

fn has_road(a: int, b: int) -> bool {
    if a < 0 or b < 0 { return false }
    return b in adj[a]
}

fn cmd_town(name: str) {
    if name in ids {
        print("error: town " + name + " exists")
        return
    }
    new_town(name)
}

fn cmd_road(an: str, bn: str, w: int, toll: bool) {
    if an == bn {
        print("error: same town")
        return
    }
    let a = known(an)
    let b = known(bn)
    if has_road(a, b) {
        print("error: road " + an + " " + bn + " exists")
        return
    }
    if a < 0 { a = new_town(an) }
    if b < 0 { b = new_town(bn) }
    let r = Road(w, toll, true)
    adj[a][b] = r
    adj[b][a] = r
}

fn cmd_remove(an: str, bn: str) {
    let a = known(an)
    let b = known(bn)
    if not has_road(a, b) {
        print("error: no road " + an + " " + bn)
        return
    }
    adj[a].pop(b)
    adj[b].pop(a)
}

fn set_open(an: str, bn: str, want: bool) {
    let a = known(an)
    let b = known(bn)
    if not has_road(a, b) {
        print("error: no road " + an + " " + bn)
        return
    }
    let r = adj[a][b]
    if r.isopen == want {
        if want {
            print("error: road " + an + " " + bn + " is open")
        } else {
            print("error: road " + an + " " + bn + " is closed")
        }
        return
    }
    r.isopen = want
}

fn do_route(an: str, bn: str, limited: bool, kk: int) {
    let a = known(an)
    if a < 0 {
        print("error: unknown town " + an)
        return
    }
    let b = known(bn)
    if b < 0 {
        print("error: unknown town " + bn)
        return
    }
    if a == b {
        print("0: " + an)
        return
    }
    let layers = kk + 1
    let nst = len(names) * layers
    let h: [int] = [BIG] * nst
    let heap: [(int, int)] = []
    for t in range(layers) {
        let s0 = b * layers + t
        h[s0] = 0
        heappush(heap, (0, s0))
    }
    let start = a * layers
    while len(heap) > 0 {
        let d, s = heappop(heap)
        if d > h[s] { continue }
        if s == start { break }
        let u = s // layers
        let t2 = s % layers
        for v in adj[u] {
            let r = adj[u][v]
            if not r.isopen { continue }
            let tc = 0
            if limited and r.toll { tc = 1 }
            let t1 = t2 - tc
            if t1 >= 0 {
                let s1 = v * layers + t1
                let nd = d + r.w
                if nd < h[s1] {
                    h[s1] = nd
                    heappush(heap, (nd, s1))
                }
            }
        }
    }
    if h[start] >= BIG {
        print("no route")
        return
    }
    let dtot = h[start]
    let path: [int] = [a]
    let cur: [int] = [start]
    let cur_town = a
    while cur_town != b {
        let best = -1
        let bestname = ""
        let nxt: [int] = []
        let seen: {int} = set()
        for s in cur {
            let u0 = s // layers
            let t0 = s % layers
            for v in adj[u0] {
                let r = adj[u0][v]
                if not r.isopen { continue }
                let tc = 0
                if limited and r.toll { tc = 1 }
                let t2 = t0 + tc
                if t2 > kk { continue }
                let s2 = v * layers + t2
                if h[s2] + r.w != h[s] { continue }
                if best == -1 or names[v] < bestname {
                    best = v
                    bestname = names[v]
                    nxt = [s2]
                    seen = set()
                    seen.add(s2)
                } elif v == best and s2 not in seen {
                    seen.add(s2)
                    nxt.append(s2)
                }
            }
        }
        path.append(best)
        cur_town = best
        cur = nxt
    }
    let outs: [str] = []
    for t in path { outs.append(names[t]) }
    print(str(dtot) + ": " + " > ".join(outs))
}

fn do_near(an: str, d: int) {
    let a = known(an)
    if a < 0 {
        print("error: unknown town " + an)
        return
    }
    let n = len(names)
    let dist: [int] = [BIG] * n
    dist[a] = 0
    let heap: [(int, int)] = []
    heappush(heap, (0, a))
    while len(heap) > 0 {
        let dd, u = heappop(heap)
        if dd > dist[u] { continue }
        for v in adj[u] {
            let r = adj[u][v]
            if not r.isopen { continue }
            let nd = dd + r.w
            if nd <= d and nd < dist[v] {
                dist[v] = nd
                heappush(heap, (nd, v))
            }
        }
    }
    let res: [(int, str)] = []
    for v in range(n) {
        if v != a and dist[v] <= d {
            res.append((dist[v], names[v]))
        }
    }
    res.sort()
    let parts: [str] = []
    for p in res {
        parts.append(p.1 + "=" + str(p.0))
    }
    if len(parts) == 0 {
        print("none")
    } else {
        print(" ".join(parts))
    }
}

fn do_regions() {
    let n = len(names)
    let comp: [int] = [-1] * n
    let groups: [(int, str)] = []
    for i in range(n) {
        if comp[i] == -1 {
            comp[i] = i
            let queue: [int] = [i]
            let qi = 0
            let minname = names[i]
            while qi < len(queue) {
                let u = queue[qi]
                qi += 1
                if names[u] < minname { minname = names[u] }
                for v in adj[u] {
                    if adj[u][v].isopen and comp[v] == -1 {
                        comp[v] = i
                        queue.append(v)
                    }
                }
            }
            groups.append((0 - len(queue), minname))
        }
    }
    groups.sort()
    let line = "regions " + str(len(groups)) + ":"
    for g in groups {
        line = line + " " + str(0 - g.0) + "/" + g.1
    }
    print(line)
}

fn dfs_bridge(u: int, parent: int) {
    timer += 1
    tin[u] = timer
    low[u] = timer
    for v in adj[u] {
        let r = adj[u][v]
        if not r.isopen or v == parent { continue }
        if tin[v] == 0 {
            dfs_bridge(v, u)
            if low[v] < low[u] { low[u] = low[v] }
            if low[v] > tin[u] {
                if names[u] < names[v] {
                    bridges.append((names[u], names[v]))
                } else {
                    bridges.append((names[v], names[u]))
                }
            }
        } else {
            if tin[v] < low[u] { low[u] = tin[v] }
        }
    }
}

fn do_critical() {
    let n = len(names)
    tin = [0] * n
    low = [0] * n
    timer = 0
    bridges = []
    for i in range(n) {
        if tin[i] == 0 { dfs_bridge(i, -1) }
    }
    bridges.sort()
    if len(bridges) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for p in bridges {
        parts.append(p.0 + "-" + p.1)
    }
    print(" ".join(parts))
}

fn find_root(x: int) -> int {
    let r = x
    while par[r] != r { r = par[r] }
    let y = x
    while par[y] != r {
        let nx = par[y]
        par[y] = r
        y = nx
    }
    return r
}

fn do_network() {
    let n = len(names)
    let es: [(int, int, int)] = []
    for u in range(n) {
        for v in adj[u] {
            if v > u and adj[u][v].isopen {
                es.append((adj[u][v].w, u, v))
            }
        }
    }
    es.sort()
    par = []
    for i in range(n) { par.append(i) }
    let total = 0
    let cnt = 0
    for e in es {
        let ra = find_root(e.1)
        let rb = find_root(e.2)
        if ra != rb {
            par[ra] = rb
            total += e.0
            cnt += 1
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    for raw in read_lines() {
        let line = raw.strip()
        if line == "" { continue }
        let parts = line.split(" ")
        let cmd = parts[0]
        if cmd == "road" {
            let w = int(parts[3])
            let toll = len(parts) == 5
            cmd_road(parts[1], parts[2], w, toll)
        } elif cmd == "town" {
            cmd_town(parts[1])
        } elif cmd == "remove" {
            cmd_remove(parts[1], parts[2])
        } elif cmd == "close" {
            set_open(parts[1], parts[2], false)
        } elif cmd == "open" {
            set_open(parts[1], parts[2], true)
        } elif cmd == "route" {
            if len(parts) == 4 {
                do_route(parts[1], parts[2], true, int(parts[3]))
            } else {
                do_route(parts[1], parts[2], false, 0)
            }
        } elif cmd == "near" {
            do_near(parts[1], int(parts[2]))
        } elif cmd == "regions" {
            do_regions()
        } elif cmd == "critical" {
            do_critical()
        } elif cmd == "network" {
            do_network()
        }
    }
}
```