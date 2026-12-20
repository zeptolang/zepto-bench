```zepto
struct Road { a: int, b: int, w: int, toll: bool, closed: bool }

let INF = 9000000000000000000
let names: [str] = []
let idx: {str: int} = {}
let adj: [{int: Road}] = []

fn lookup(name: str) -> int {
    if name in idx {
        return idx[name]
    }
    return -1
}

fn get_town(name: str) -> int {
    if name in idx {
        return idx[name]
    }
    let i = len(names)
    idx[name] = i
    names.append(name)
    let m: {int: Road} = {}
    adj.append(m)
    return i
}

fn road_exists(x: int, y: int) -> bool {
    if x < 0 or y < 0 {
        return false
    }
    return y in adj[x]
}

fn uf_find(par: [int], x: int) -> int {
    let y = x
    while par[y] != y {
        par[y] = par[par[y]]
        y = par[y]
    }
    return y
}

fn route_search(adj: [{int: Road}], names: [str], n: int, a: int, b: int, K: int) -> (int, [int]) {
    let unl = K < 0
    let L = 1
    if K >= 0 {
        L = K + 1
    }
    let dist = [INF] * (n * L)
    let h: [(int, int)] = []
    for j in range(L) {
        let s = b * L + j
        dist[s] = 0
        heappush(h, (0, s))
    }
    let target = a * L
    while len(h) > 0 {
        let top = heappop(h)
        let d = top.0
        let s = top.1
        if d > dist[s] {
            continue
        }
        if s == target {
            break
        }
        let v = s // L
        let j = s % L
        for u, r in adj[v].items() {
            if r.closed {
                continue
            }
            let jp = 0
            if not unl {
                jp = j
                if r.toll {
                    jp = j - 1
                }
                if jp < 0 {
                    continue
                }
            }
            let ns = u * L + jp
            let nd = d + r.w
            if nd < dist[ns] {
                dist[ns] = nd
                heappush(h, (nd, ns))
            }
        }
    }
    let total = dist[target]
    if total >= INF {
        return (-1, [])
    }
    let path = [a]
    let u = a
    let j = 0
    while u != b {
        let cur = dist[u * L + j]
        let best = -1
        let bestj = 0
        for v, r in adj[u].items() {
            if r.closed {
                continue
            }
            let jn = 0
            if not unl {
                jn = j
                if r.toll {
                    jn = j + 1
                }
                if jn >= L {
                    continue
                }
            }
            let dv = dist[v * L + jn]
            if dv >= INF {
                continue
            }
            if dv + r.w != cur {
                continue
            }
            if best < 0 {
                best = v
                bestj = jn
            } elif names[v] < names[best] {
                best = v
                bestj = jn
            }
        }
        u = best
        j = bestj
        path.append(u)
    }
    return (total, path)
}

fn near_list(adj: [{int: Road}], n: int, a: int, D: int, names: [str]) -> str {
    let dist = [INF] * n
    let h: [(int, int)] = []
    dist[a] = 0
    heappush(h, (0, a))
    let res: [(int, str)] = []
    while len(h) > 0 {
        let top = heappop(h)
        let d = top.0
        let v = top.1
        if d > dist[v] {
            continue
        }
        if v != a {
            res.append((d, names[v]))
        }
        for u, r in adj[v].items() {
            if r.closed {
                continue
            }
            let nd = d + r.w
            if nd <= D and nd < dist[u] {
                dist[u] = nd
                heappush(h, (nd, u))
            }
        }
    }
    if len(res) == 0 {
        return "none"
    }
    let srt = sorted(res)
    let parts: [str] = []
    for p in srt {
        parts.append(p.1 + "=" + str(p.0))
    }
    return " ".join(parts)
}

fn bridge_dfs(adj: [{int: Road}], names: [str], u: int, p: int, disc: [int], low: [int], timer: [int], out: [(str, str)]) {
    timer[0] += 1
    disc[u] = timer[0]
    low[u] = timer[0]
    for v, r in adj[u].items() {
        if r.closed {
            continue
        }
        if v == p {
            continue
        }
        if disc[v] == 0 {
            bridge_dfs(adj, names, v, u, disc, low, timer, out)
            if low[v] < low[u] {
                low[u] = low[v]
            }
            if low[v] > disc[u] {
                if names[u] < names[v] {
                    out.append((names[u], names[v]))
                } else {
                    out.append((names[v], names[u]))
                }
            }
        } else {
            if disc[v] < low[u] {
                low[u] = disc[v]
            }
        }
    }
}

fn regions_str(adj: [{int: Road}], names: [str]) -> str {
    let n = len(names)
    let comp = [-1] * n
    let info: [(int, str)] = []
    for s in range(n) {
        if comp[s] >= 0 {
            continue
        }
        let stack = [s]
        comp[s] = s
        let size = 0
        let mn = names[s]
        while len(stack) > 0 {
            let v = stack.pop()
            size += 1
            if names[v] < mn {
                mn = names[v]
            }
            for u, r in adj[v].items() {
                if r.closed {
                    continue
                }
                if comp[u] < 0 {
                    comp[u] = s
                    stack.append(u)
                }
            }
        }
        info.append((-size, mn))
    }
    let srt = sorted(info)
    let out = "regions " + str(len(srt)) + ":"
    for p in srt {
        let sz = -p.0
        out += " " + str(sz) + "/" + p.1
    }
    return out
}

fn critical_str(adj: [{int: Road}], names: [str]) -> str {
    let n = len(names)
    let disc = [0] * n
    let low = [0] * n
    let timer = [0]
    let out: [(str, str)] = []
    for s in range(n) {
        if disc[s] == 0 {
            bridge_dfs(adj, names, s, -1, disc, low, timer, out)
        }
    }
    if len(out) == 0 {
        return "none"
    }
    let srt = sorted(out)
    let parts: [str] = []
    for p in srt {
        parts.append(p.0 + "-" + p.1)
    }
    return " ".join(parts)
}

fn network_str(adj: [{int: Road}], names: [str]) -> str {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for v, r in adj[u].items() {
            if not r.closed and u < v {
                edges.append((r.w, u, v))
            }
        }
    }
    let srt = sorted(edges)
    let par: [int] = []
    for i in range(n) {
        par.append(i)
    }
    let cnt = 0
    let total = 0
    for e in srt {
        let ra = uf_find(par, e.1)
        let rb = uf_find(par, e.2)
        if ra != rb {
            par[ra] = rb
            cnt += 1
            total += e.0
        }
    }
    return "network " + str(cnt) + " " + str(total)
}

fn main() {
    for line in read_lines() {
        let parts = line.split()
        if len(parts) == 0 {
            continue
        }
        let cmd = parts[0]
        if cmd == "town" {
            let name = parts[1]
            if name in idx {
                print(f"error: town {name} exists")
            } else {
                get_town(name)
            }
        } elif cmd == "road" {
            let an = parts[1]
            let bn = parts[2]
            let w = int(parts[3])
            let toll = len(parts) > 4
            if an == bn {
                print("error: same town")
            } elif road_exists(lookup(an), lookup(bn)) {
                print(f"error: road {an} {bn} exists")
            } else {
                let x = get_town(an)
                let y = get_town(bn)
                let r = Road(x, y, w, toll, false)
                let mx = adj[x]
                mx[y] = r
                let my = adj[y]
                my[x] = r
            }
        } elif cmd == "remove" {
            let an = parts[1]
            let bn = parts[2]
            let x = lookup(an)
            let y = lookup(bn)
            if not road_exists(x, y) {
                print(f"error: no road {an} {bn}")
            } else {
                let mx = adj[x]
                mx.pop(y)
                let my = adj[y]
                my.pop(x)
            }
        } elif cmd == "close" {
            let an = parts[1]
            let bn = parts[2]
            let x = lookup(an)
            let y = lookup(bn)
            if not road_exists(x, y) {
                print(f"error: no road {an} {bn}")
            } else {
                let mx = adj[x]
                let r = mx[y]
                if r.closed {
                    print(f"error: road {an} {bn} is closed")
                } else {
                    r.closed = true
                }
            }
        } elif cmd == "open" {
            let an = parts[1]
            let bn = parts[2]
            let x = lookup(an)
            let y = lookup(bn)
            if not road_exists(x, y) {
                print(f"error: no road {an} {bn}")
            } else {
                let mx = adj[x]
                let r = mx[y]
                if not r.closed {
                    print(f"error: road {an} {bn} is open")
                } else {
                    r.closed = false
                }
            }
        } elif cmd == "route" {
            let an = parts[1]
            let bn = parts[2]
            let ua = lookup(an)
            let ub = lookup(bn)
            if ua < 0 {
                print(f"error: unknown town {an}")
            } elif ub < 0 {
                print(f"error: unknown town {bn}")
            } elif ua == ub {
                print(f"0: {an}")
            } else {
                let K = -1
                if len(parts) > 3 {
                    K = int(parts[3])
                }
                let res = route_search(adj, names, len(names), ua, ub, K)
                if res.0 < 0 {
                    print("no route")
                } else {
                    let tot = res.0
                    let pathnames: [str] = []
                    for x in res.1 {
                        pathnames.append(names[x])
                    }
                    let body = " > ".join(pathnames)
                    print(str(tot) + ": " + body)
                }
            }
        } elif cmd == "near" {
            let an = parts[1]
            let ua = lookup(an)
            if ua < 0 {
                print(f"error: unknown town {an}")
            } else {
                let D = int(parts[2])
                print(near_list(adj, len(names), ua, D, names))
            }
        } elif cmd == "regions" {
            print(regions_str(adj, names))
        } elif cmd == "critical" {
            print(critical_str(adj, names))
        } elif cmd == "network" {
            print(network_str(adj, names))
        }
    }
}
```