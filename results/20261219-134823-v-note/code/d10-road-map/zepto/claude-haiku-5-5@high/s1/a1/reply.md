```zepto
struct Edge { cost: int, toll: bool, is_open: bool }

let BIG = 9223372036854775807
let names: [str] = []
let idx: {str: int} = {}
let nbr: [{int: Edge}] = []

fn ensure(name: str) -> int {
    if name in idx { return idx[name] }
    let i = len(names)
    names.append(name)
    idx[name] = i
    let m: {int: Edge} = {}
    nbr.append(m)
    return i
}

fn get_edge(a: str, b: str) -> Edge? {
    if (a not in idx) or (b not in idx) { return none }
    return nbr[idx[a]].get(idx[b])
}

fn uf_find(par: [int], x: int) -> int {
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

# Dijkstra over states (town, budget). Budget = number of toll roads still allowed.
fn run_dijkstra(src: int, nl: int, limited: bool, bound: int, stop: int) -> [int] {
    let n = len(names)
    let dist = [BIG] * (n * nl)
    let h: [(int, int)] = []
    for j in range(nl) {
        dist[src * nl + j] = 0
        heappush(h, (0, src * nl + j))
    }
    while len(h) > 0 {
        let d, s = heappop(h)
        if d > dist[s] { continue }
        if d > bound or s == stop { break }
        let v = s // nl
        let j = s % nl
        for w, e in nbr[v].items() {
            if e.is_open {
                let jw = j
                if limited and e.toll { jw = j + 1 }
                if jw < nl {
                    let nd = d + e.cost
                    let ix = w * nl + jw
                    if nd < dist[ix] {
                        dist[ix] = nd
                        heappush(h, (nd, ix))
                    }
                }
            }
        }
    }
    return dist
}

fn route(a: str, b: str, kk: int, limited: bool) -> str {
    if a == b { return f"0: {a}" }
    let nl = 1
    if limited { nl = kk + 1 }
    let ia = idx[a]
    let ib = idx[b]
    let s_a = ia * nl + (nl - 1)
    let dist = run_dijkstra(ib, nl, limited, BIG, s_a)
    let total = dist[s_a]
    if total >= BIG { return "no route" }
    let path: [str] = [a]
    let u = ia
    let j = nl - 1
    while u != ib {
        let cur = dist[u * nl + j]
        let best = -1
        let bj = 0
        for w, e in nbr[u].items() {
            if e.is_open {
                let jw = j
                if limited and e.toll { jw = j - 1 }
                if jw >= 0 {
                    let hw = dist[w * nl + jw]
                    if hw < BIG and e.cost + hw == cur {
                        if best == -1 or names[w] < names[best] {
                            best = w
                            bj = jw
                        }
                    }
                }
            }
        }
        u = best
        j = bj
        path.append(names[u])
    }
    return f"{total}: " + " > ".join(path)
}

fn near(a: str, d: int) -> str {
    let s = idx[a]
    let dist = run_dijkstra(s, 1, false, d, -1)
    let items: [(int, str)] = []
    for i in range(len(names)) {
        if i != s and dist[i] <= d {
            items.append((dist[i], names[i]))
        }
    }
    if len(items) == 0 { return "none" }
    items.sort()
    let parts: [str] = []
    for dd, nm in items {
        parts.append(f"{nm}={dd}")
    }
    return " ".join(parts)
}

# returns (-size, smallest name) for each region of open roads
fn components() -> [(int, str)] {
    let n = len(names)
    let comp = [-1] * n
    let res: [(int, str)] = []
    for i in range(n) {
        if comp[i] != -1 { continue }
        let stack = [i]
        comp[i] = i
        let size = 0
        let mn = names[i]
        while len(stack) > 0 {
            let v = stack.pop()
            size += 1
            if names[v] < mn { mn = names[v] }
            for w, e in nbr[v].items() {
                if e.is_open and comp[w] == -1 {
                    comp[w] = i
                    stack.append(w)
                }
            }
        }
        res.append((-size, mn))
    }
    return res
}

fn regions_str() -> str {
    let comps = components()
    comps.sort()
    let s = f"regions {len(comps)}:"
    for negsz, nm in comps {
        let sz = 0 - negsz
        s += f" {sz}/{nm}"
    }
    return s
}

fn bridge_dfs(u: int, pu: int, disc: [int], low: [int], timer: [int], out: [(int, int)]) {
    timer[0] += 1
    disc[u] = timer[0]
    low[u] = timer[0]
    for w, e in nbr[u].items() {
        if e.is_open and w != pu {
            if disc[w] == 0 {
                bridge_dfs(w, u, disc, low, timer, out)
                if low[w] < low[u] { low[u] = low[w] }
                if low[w] > disc[u] { out.append((u, w)) }
            } else {
                if disc[w] < low[u] { low[u] = disc[w] }
            }
        }
    }
}

fn critical() -> str {
    let n = len(names)
    let disc = [0] * n
    let low = [0] * n
    let timer = [0]
    let out: [(int, int)] = []
    for i in range(n) {
        if disc[i] == 0 {
            bridge_dfs(i, -1, disc, low, timer, out)
        }
    }
    let pairs: [(str, str)] = []
    for a, b in out {
        if names[a] < names[b] {
            pairs.append((names[a], names[b]))
        } else {
            pairs.append((names[b], names[a]))
        }
    }
    pairs.sort()
    if len(pairs) == 0 { return "none" }
    let parts: [str] = []
    for x, y in pairs {
        parts.append(f"{x}-{y}")
    }
    return " ".join(parts)
}

fn network() -> str {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for v, e in nbr[u].items() {
            if u < v and e.is_open {
                edges.append((e.cost, u, v))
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
    for c, u, v in edges {
        let ru = uf_find(par, u)
        let rv = uf_find(par, v)
        if ru != rv {
            par[ru] = rv
            cnt += 1
            total += c
        }
    }
    return f"network {cnt} {total}"
}

fn main() {
    for line in read_lines() {
        let p = line.split()
        if len(p) == 0 { continue }
        let cmd = p[0]
        if cmd == "town" {
            let a = p[1]
            if a in idx {
                print(f"error: town {a} exists")
            } else {
                ensure(a)
            }
        } elif cmd == "road" {
            let a = p[1]
            let b = p[2]
            let cost = int(p[3])
            let toll = len(p) > 4
            if a == b {
                print("error: same town")
            } elif get_edge(a, b) != none {
                print(f"error: road {a} {b} exists")
            } else {
                let ia = ensure(a)
                let ib = ensure(b)
                let ed = Edge(cost, toll, true)
                nbr[ia][ib] = ed
                nbr[ib][ia] = ed
            }
        } elif cmd == "remove" {
            let a = p[1]
            let b = p[2]
            if get_edge(a, b) == none {
                print(f"error: no road {a} {b}")
            } else {
                nbr[idx[a]].pop(idx[b])
                nbr[idx[b]].pop(idx[a])
            }
        } elif cmd == "close" {
            let a = p[1]
            let b = p[2]
            let e = get_edge(a, b)
            if e == none {
                print(f"error: no road {a} {b}")
            } else {
                let ed = e!
                if not ed.is_open {
                    print(f"error: road {a} {b} is closed")
                } else {
                    ed.is_open = false
                }
            }
        } elif cmd == "open" {
            let a = p[1]
            let b = p[2]
            let e = get_edge(a, b)
            if e == none {
                print(f"error: no road {a} {b}")
            } else {
                let ed = e!
                if ed.is_open {
                    print(f"error: road {a} {b} is open")
                } else {
                    ed.is_open = true
                }
            }
        } elif cmd == "route" {
            let a = p[1]
            let b = p[2]
            if a not in idx {
                print(f"error: unknown town {a}")
            } elif b not in idx {
                print(f"error: unknown town {b}")
            } elif len(p) > 3 {
                print(route(a, b, int(p[3]), true))
            } else {
                print(route(a, b, 0, false))
            }
        } elif cmd == "near" {
            let a = p[1]
            if a not in idx {
                print(f"error: unknown town {a}")
            } else {
                print(near(a, int(p[2])))
            }
        } elif cmd == "regions" {
            print(regions_str())
        } elif cmd == "critical" {
            print(critical())
        } elif cmd == "network" {
            print(network())
        }
    }
}
```