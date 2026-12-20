```zepto
struct Road { length: int, toll: bool, closed: bool }

let names: [str] = []
let idx: {str: int} = {}
let adj: [{int: Road}] = []
let INF = 9000000000000000000
let disc: [int] = []
let low: [int] = []
let timer = 0
let found: [(int, int)] = []

fn add_town(name: str) -> int {
    let i = len(names)
    names.append(name)
    idx[name] = i
    let m: {int: Road} = {}
    adj.append(m)
    return i
}

fn town_id(name: str) -> int {
    if name in idx {
        return idx[name]
    }
    return add_town(name)
}

fn get_road(a: str, b: str) -> Road? {
    if a not in idx or b not in idx {
        return none
    }
    return adj[idx[a]].get(idx[b])
}

fn cmd_town(name: str) {
    if name in idx {
        print(f"error: town {name} exists")
    } else {
        add_town(name)
    }
}

fn cmd_road(a: str, b: str, n: int, toll: bool) {
    if a == b {
        print("error: same town")
        return
    }
    if get_road(a, b) != none {
        print(f"error: road {a} {b} exists")
        return
    }
    let ia = town_id(a)
    let ib = town_id(b)
    let road = Road(n, toll, false)
    adj[ia][ib] = road
    adj[ib][ia] = road
}

fn cmd_remove(a: str, b: str) {
    if get_road(a, b) == none {
        print(f"error: no road {a} {b}")
        return
    }
    let ia = idx[a]
    let ib = idx[b]
    adj[ia].pop(ib)
    adj[ib].pop(ia)
}

fn set_closed(a: str, b: str, shut: bool) {
    let r = get_road(a, b)
    if r == none {
        print(f"error: no road {a} {b}")
        return
    }
    let road = r!
    if shut {
        if road.closed {
            print(f"error: road {a} {b} is closed")
            return
        }
        road.closed = true
    } else {
        if not road.closed {
            print(f"error: road {a} {b} is open")
            return
        }
        road.closed = false
    }
}

# tab[r][v] = shortest length from v to target using at most r toll roads
# (unlim: all roads free, single layer)
fn budget_table(target: int, kmax: int, unlim: bool) -> [[int]] {
    let n = len(names)
    let tab: [[int]] = []
    let layers = 1
    if not unlim {
        layers = kmax + 1
    }
    for r in range(layers) {
        let g: [int] = [INF] * n
        if r > 0 {
            for v in range(n) {
                for w, road in adj[v].items() {
                    if road.closed or not road.toll {
                        continue
                    }
                    if tab[r - 1][w] < INF {
                        let c = tab[r - 1][w] + road.length
                        if c < g[v] {
                            g[v] = c
                        }
                    }
                }
            }
        }
        g[target] = 0
        let h: [(int, int)] = []
        for v in range(n) {
            if g[v] < INF {
                heappush(h, (g[v], v))
            }
        }
        while len(h) > 0 {
            let cur = heappop(h)
            let d = cur[0]
            let u = cur[1]
            if d > g[u] {
                continue
            }
            for w, road in adj[u].items() {
                if road.closed {
                    continue
                }
                if road.toll and not unlim {
                    continue
                }
                let nd = d + road.length
                if nd < g[w] {
                    g[w] = nd
                    heappush(h, (nd, w))
                }
            }
        }
        tab.append(g)
    }
    return tab
}

fn cmd_route(a: str, b: str, k: int) {
    if a not in idx {
        print(f"error: unknown town {a}")
        return
    }
    if b not in idx {
        print(f"error: unknown town {b}")
        return
    }
    let s = idx[a]
    let t = idx[b]
    if s == t {
        print(f"0: {a}")
        return
    }
    let unlim = k < 0
    let top = 0
    if k > 0 {
        top = k
    }
    let tab = budget_table(t, top, unlim)
    if tab[top][s] >= INF {
        print("no route")
        return
    }
    let total = tab[top][s]
    let path: [str] = [a]
    let v = s
    let r = top
    while v != t {
        let cur = tab[r][v]
        let best = -1
        let best_r = r
        for w, road in adj[v].items() {
            if road.closed {
                continue
            }
            let cand_r = r
            if road.toll and not unlim {
                if r < 1 {
                    continue
                }
                cand_r = r - 1
            }
            if tab[cand_r][w] < INF and tab[cand_r][w] + road.length == cur {
                if best == -1 or names[w] < names[best] {
                    best = w
                    best_r = cand_r
                }
            }
        }
        path.append(names[best])
        v = best
        r = best_r
    }
    print(str(total) + ": " + " > ".join(path))
}

fn cmd_near(a: str, d: int) {
    if a not in idx {
        print(f"error: unknown town {a}")
        return
    }
    let s = idx[a]
    let dist = budget_table(s, 0, true)[0]
    let res: [(int, str)] = []
    for v in range(len(names)) {
        if v != s and dist[v] <= d {
            res.append((dist[v], names[v]))
        }
    }
    if len(res) == 0 {
        print("none")
        return
    }
    res.sort()
    let parts: [str] = []
    for p in res {
        let nm = p[1]
        let dd = p[0]
        parts.append(nm + "=" + str(dd))
    }
    print(" ".join(parts))
}

fn cmd_regions() {
    let n = len(names)
    let seen: [bool] = [false] * n
    let comps: [(int, str)] = []
    for v in range(n) {
        if seen[v] {
            continue
        }
        let stack: [int] = [v]
        seen[v] = true
        let size = 0
        let best = names[v]
        while len(stack) > 0 {
            let u = stack.pop()
            size += 1
            if names[u] < best {
                best = names[u]
            }
            for w, road in adj[u].items() {
                if road.closed {
                    continue
                }
                if not seen[w] {
                    seen[w] = true
                    stack.append(w)
                }
            }
        }
        comps.append((-size, best))
    }
    comps.sort()
    let s = "regions " + str(len(comps)) + ":"
    for c in comps {
        s += " " + str(-c[0]) + "/" + c[1]
    }
    print(s)
}

fn dfs_bridge(u: int, parent: int) {
    timer += 1
    disc[u] = timer
    low[u] = timer
    for w, road in adj[u].items() {
        if road.closed or w == parent {
            continue
        }
        if disc[w] == 0 {
            dfs_bridge(w, u)
            if low[w] < low[u] {
                low[u] = low[w]
            }
            if low[w] > disc[u] {
                found.append((min(u, w), max(u, w)))
            }
        } else {
            if disc[w] < low[u] {
                low[u] = disc[w]
            }
        }
    }
}

fn cmd_critical() {
    let n = len(names)
    disc = [0] * n
    low = [0] * n
    timer = 0
    found = []
    for v in range(n) {
        if disc[v] == 0 {
            dfs_bridge(v, -1)
        }
    }
    let pairs: [(str, str)] = []
    for p in found {
        let x = names[p[0]]
        let y = names[p[1]]
        if x < y {
            pairs.append((x, y))
        } else {
            pairs.append((y, x))
        }
    }
    if len(pairs) == 0 {
        print("none")
        return
    }
    pairs.sort()
    let parts: [str] = []
    for p in pairs {
        parts.append(p[0] + "-" + p[1])
    }
    print(" ".join(parts))
}

fn uf_find(p: [int], x: int) -> int {
    let r = x
    while p[r] != r {
        r = p[r]
    }
    let c = x
    while p[c] != r {
        let nx = p[c]
        p[c] = r
        c = nx
    }
    return r
}

fn cmd_network() {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for w, road in adj[u].items() {
            if u < w and not road.closed {
                edges.append((road.length, u, w))
            }
        }
    }
    edges.sort()
    let p: [int] = []
    for i in range(n) {
        p.append(i)
    }
    let cnt = 0
    let total = 0
    for e in edges {
        let ra = uf_find(p, e[1])
        let rb = uf_find(p, e[2])
        if ra != rb {
            p[ra] = rb
            cnt += 1
            total += e[0]
        }
    }
    print(f"network {cnt} {total}")
}

fn main() {
    for line in read_lines() {
        let t = line.strip().split(" ")
        if t[0] == "" {
            continue
        }
        let c = t[0]
        if c == "town" {
            cmd_town(t[1])
        } elif c == "road" {
            let n = int(t[3])
            cmd_road(t[1], t[2], n, len(t) == 5)
        } elif c == "remove" {
            cmd_remove(t[1], t[2])
        } elif c == "close" {
            set_closed(t[1], t[2], true)
        } elif c == "open" {
            set_closed(t[1], t[2], false)
        } elif c == "route" {
            let k = -1
            if len(t) == 4 {
                k = int(t[3])
            }
            cmd_route(t[1], t[2], k)
        } elif c == "near" {
            cmd_near(t[1], int(t[2]))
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