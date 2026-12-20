```zepto
struct Road { cost: int, toll: bool, closed: bool }

let INF: int = 9000000000000000000
let ids: {str: int} = {}
let names: [str] = []
let adj: [{int: Road}] = []

fn add_town(name: str) -> int {
    let i = len(names)
    ids[name] = i
    names.append(name)
    let m: {int: Road} = {}
    adj.append(m)
    return i
}

fn town_index(name: str) -> int {
    if name in ids {
        return ids[name]
    }
    return add_town(name)
}

fn get_road(a: str, b: str) -> Road? {
    if a not in ids {
        return none
    }
    if b not in ids {
        return none
    }
    let ia = ids[a]
    let ib = ids[b]
    if ib in adj[ia] {
        return adj[ia][ib]
    }
    return none
}

fn route_search(src: int, dst: int, kmax: int, count: bool) -> (int, [int]) {
    let n = len(names)
    let levels = kmax + 1
    let h: [[int]] = []
    for j in range(levels) {
        h.append([INF] * n)
    }
    let j = levels - 1
    while j >= 0 {
        let hj = h[j]
        hj[dst] = 0
        if j + 1 < levels {
            let hn = h[j + 1]
            for v in range(n) {
                for w, r in adj[v].items() {
                    if r.closed {
                        continue
                    }
                    if count and r.toll and hn[w] < INF {
                        let cand = r.cost + hn[w]
                        if cand < hj[v] {
                            hj[v] = cand
                        }
                    }
                }
            }
        }
        let heap: [(int, int)] = []
        for v in range(n) {
            if hj[v] < INF {
                heappush(heap, (hj[v], v))
            }
        }
        while len(heap) > 0 {
            let d, u = heappop(heap)
            if d > hj[u] {
                continue
            }
            for w, r in adj[u].items() {
                if r.closed {
                    continue
                }
                if count and r.toll {
                    continue
                }
                let nd = d + r.cost
                if nd < hj[w] {
                    hj[w] = nd
                    heappush(heap, (nd, w))
                }
            }
        }
        j -= 1
    }
    let total = h[0][src]
    let empty: [int] = []
    if total >= INF {
        return (-1, empty)
    }
    let path: [int] = [src]
    let v = src
    let rem = total
    let S: [int] = [0]
    while v != dst {
        let best = -1
        let bestlen = 0
        let newS: [int] = []
        for jj in S {
            for w, r in adj[v].items() {
                if r.closed {
                    continue
                }
                let t = 0
                if count and r.toll {
                    t = 1
                }
                let j2 = jj + t
                if j2 < levels and h[j2][w] < INF and r.cost + h[j2][w] == rem {
                    if best == -1 or names[w] < names[best] {
                        best = w
                        bestlen = r.cost
                        newS = [j2]
                    } elif w == best {
                        if not (j2 in newS) {
                            newS.append(j2)
                        }
                    }
                }
            }
        }
        v = best
        rem = rem - bestlen
        S = newS
        path.append(v)
    }
    return (total, path)
}

fn dist_all(src: int) -> [int] {
    let n = len(names)
    let dist = [INF] * n
    dist[src] = 0
    let heap: [(int, int)] = [(0, src)]
    while len(heap) > 0 {
        let d, u = heappop(heap)
        if d > dist[u] {
            continue
        }
        for w, r in adj[u].items() {
            if r.closed {
                continue
            }
            let nd = d + r.cost
            if nd < dist[w] {
                dist[w] = nd
                heappush(heap, (nd, w))
            }
        }
    }
    return dist
}

fn near_cmd(ia: int, lim: int) {
    let dist = dist_all(ia)
    let res: [(int, str)] = []
    for v in range(len(names)) {
        if v != ia and dist[v] <= lim {
            res.append((dist[v], names[v]))
        }
    }
    res.sort()
    if len(res) == 0 {
        print("none")
    } else {
        let parts: [str] = []
        for e in res {
            let d, nm = e
            parts.append(nm + "=" + str(d))
        }
        print(" ".join(parts))
    }
}

fn region_cmd() {
    let n = len(names)
    let seen = [false] * n
    let out: [(int, str)] = []
    for s in range(n) {
        if seen[s] {
            continue
        }
        seen[s] = true
        let stack: [int] = [s]
        let size = 0
        let mn = names[s]
        while len(stack) > 0 {
            let u = stack.pop()
            size += 1
            if names[u] < mn {
                mn = names[u]
            }
            for w, r in adj[u].items() {
                if r.closed {
                    continue
                }
                if not seen[w] {
                    seen[w] = true
                    stack.append(w)
                }
            }
        }
        out.append((-size, mn))
    }
    out.sort()
    let line = "regions " + str(len(out)) + ":"
    for e in out {
        let sz, mn = e
        line = line + " " + str(-sz) + "/" + mn
    }
    print(line)
}

fn bridge_dfs(u: int, p: int, disc: [int], low: [int], st: [int], out: [(int, int)]) {
    st[0] = st[0] + 1
    disc[u] = st[0]
    low[u] = st[0]
    for w, r in adj[u].items() {
        if r.closed {
            continue
        }
        if w == p {
            continue
        }
        if disc[w] == 0 {
            bridge_dfs(w, u, disc, low, st, out)
            if low[w] < low[u] {
                low[u] = low[w]
            }
            if low[w] > disc[u] {
                out.append((u, w))
            }
        } else {
            if disc[w] < low[u] {
                low[u] = disc[w]
            }
        }
    }
}

fn critical_cmd() {
    let n = len(names)
    let disc = [0] * n
    let low = [0] * n
    let st = [0]
    let out: [(int, int)] = []
    for i in range(n) {
        if disc[i] == 0 {
            bridge_dfs(i, -1, disc, low, st, out)
        }
    }
    let res: [(str, str)] = []
    for e in out {
        let u, w = e
        let a = names[u]
        let b = names[w]
        if b < a {
            res.append((b, a))
        } else {
            res.append((a, b))
        }
    }
    res.sort()
    if len(res) == 0 {
        print("none")
    } else {
        let parts: [str] = []
        for e in res {
            let x, y = e
            parts.append(x + "-" + y)
        }
        print(" ".join(parts))
    }
}

fn uf_find(x: int, par: [int]) -> int {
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
    for i in range(n) {
        for j, r in adj[i].items() {
            if j > i and not r.closed {
                edges.append((r.cost, i, j))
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
    for e in edges {
        let c, a, b = e
        let ra = uf_find(a, par)
        let rb = uf_find(b, par)
        if ra != rb {
            par[ra] = rb
            cnt += 1
            total += c
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    for raw in read_lines() {
        let line = raw.strip()
        if line == "" {
            continue
        }
        let p = line.split(" ")
        let cmd = p[0]
        if cmd == "town" {
            let name = p[1]
            if name in ids {
                print("error: town " + name + " exists")
            } else {
                add_town(name)
            }
        } elif cmd == "road" {
            let a = p[1]
            let b = p[2]
            if a == b {
                print("error: same town")
            } elif get_road(a, b) != none {
                print("error: road " + a + " " + b + " exists")
            } else {
                let cost = int(p[3])
                let toll = len(p) == 5
                let ia = town_index(a)
                let ib = town_index(b)
                let rd = Road(cost, toll, false)
                adj[ia][ib] = rd
                adj[ib][ia] = rd
            }
        } elif cmd == "remove" {
            let r = get_road(p[1], p[2])
            if r == none {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let ia = ids[p[1]]
                let ib = ids[p[2]]
                adj[ia].pop(ib)
                adj[ib].pop(ia)
            }
        } elif cmd == "close" {
            let r = get_road(p[1], p[2])
            if r == none {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let rd = r!
                if rd.closed {
                    print("error: road " + p[1] + " " + p[2] + " is closed")
                } else {
                    rd.closed = true
                }
            }
        } elif cmd == "open" {
            let r = get_road(p[1], p[2])
            if r == none {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let rd = r!
                if not rd.closed {
                    print("error: road " + p[1] + " " + p[2] + " is open")
                } else {
                    rd.closed = false
                }
            }
        } elif cmd == "route" {
            let a = p[1]
            let b = p[2]
            if a not in ids {
                print("error: unknown town " + a)
            } elif b not in ids {
                print("error: unknown town " + b)
            } elif a == b {
                print("0: " + a)
            } else {
                let kmax = 0
                let cnt = false
                if len(p) == 4 {
                    kmax = int(p[3])
                    cnt = true
                }
                let total, path = route_search(ids[a], ids[b], kmax, cnt)
                if total < 0 {
                    print("no route")
                } else {
                    let names_on: [str] = []
                    for i in path {
                        names_on.append(names[i])
                    }
                    print(str(total) + ": " + " > ".join(names_on))
                }
            }
        } elif cmd == "near" {
            let a = p[1]
            if a not in ids {
                print("error: unknown town " + a)
            } else {
                near_cmd(ids[a], int(p[2]))
            }
        } elif cmd == "regions" {
            region_cmd()
        } elif cmd == "critical" {
            critical_cmd()
        } elif cmd == "network" {
            network_cmd()
        }
    }
}
```