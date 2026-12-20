```zepto
struct Road { a: int, b: int, cost: int, toll: bool, isopen: bool }

struct World { names: [str], idx: {str: int}, adj: [{int: Road}] }

let INF: int = 4611686018427387904

fn add_town(w: World, name: str) -> int {
    if name in w.idx {
        return w.idx[name]
    }
    let i = len(w.names)
    w.names.append(name)
    let ix = w.idx
    ix[name] = i
    let m: {int: Road} = {}
    w.adj.append(m)
    return i
}

fn cmd_town(w: World, name: str) {
    if name in w.idx {
        print(f"error: town {name} exists")
        return
    }
    add_town(w, name)
}

fn cmd_road(w: World, a: str, b: str, cost: int, toll: bool) {
    if a == b {
        print("error: same town")
        return
    }
    if a in w.idx and b in w.idx {
        let ia = w.idx[a]
        let ib = w.idx[b]
        let ma = w.adj[ia]
        if ib in ma {
            print(f"error: road {a} {b} exists")
            return
        }
    }
    let i = add_town(w, a)
    let j = add_town(w, b)
    let r = Road(i, j, cost, toll, true)
    let mi = w.adj[i]
    mi[j] = r
    let mj = w.adj[j]
    mj[i] = r
}

fn find_road(w: World, a: str, b: str) -> Road? {
    if a not in w.idx or b not in w.idx {
        return none
    }
    let i = w.idx[a]
    let j = w.idx[b]
    let m = w.adj[i]
    return m.get(j)
}

fn cmd_remove(w: World, a: str, b: str) {
    let r = find_road(w, a, b)
    if r == none {
        print(f"error: no road {a} {b}")
        return
    }
    let road = r!
    let ma = w.adj[road.a]
    ma.pop(road.b)
    let mb = w.adj[road.b]
    mb.pop(road.a)
}

fn cmd_set(w: World, a: str, b: str, opening: bool) {
    let r = find_road(w, a, b)
    if r == none {
        print(f"error: no road {a} {b}")
        return
    }
    let road = r!
    if road.isopen == opening {
        if opening {
            print(f"error: road {a} {b} is open")
        } else {
            print(f"error: road {a} {b} is closed")
        }
        return
    }
    road.isopen = opening
}

# Dijkstra backwards from target over states (town, tolls still allowed).
# g[v*k1+j] = shortest length from v to target using at most j tolls.
fn budget_dist(w: World, target: int, kmax: int, limited: bool, limit: int, stop_at: int) -> [int] {
    let n = len(w.names)
    let k1 = kmax + 1
    let g = [INF] * (n * k1)
    let h: [(int, int)] = []
    for j in range(k1) {
        g[target * k1 + j] = 0
        heappush(h, (0, target * k1 + j))
    }
    while len(h) > 0 {
        let top = heappop(h)
        let d = top[0]
        let s = top[1]
        if d > limit {
            break
        }
        if d > g[s] {
            continue
        }
        if s == stop_at {
            break
        }
        let u = s // k1
        let jp = s % k1
        for v, road in w.adj[u].items() {
            if not road.isopen {
                continue
            }
            let tt = 0
            if limited and road.toll {
                tt = 1
            }
            let j = jp + tt
            if j > kmax {
                continue
            }
            let t = v * k1 + j
            let nd = d + road.cost
            if nd < g[t] {
                g[t] = nd
                heappush(h, (nd, t))
            }
        }
    }
    return g
}

fn cmd_route(w: World, a: str, b: str, has_k: bool, kk: int) {
    if a not in w.idx {
        print(f"error: unknown town {a}")
        return
    }
    if b not in w.idx {
        print(f"error: unknown town {b}")
        return
    }
    let limited = has_k
    let kmax = 0
    if has_k {
        kmax = kk
    }
    let k1 = kmax + 1
    let ai = w.idx[a]
    let bi = w.idx[b]
    let start = ai * k1 + kmax
    let g = budget_dist(w, bi, kmax, limited, INF, start)
    if g[start] >= INF {
        print("no route")
        return
    }
    let total = g[start]
    let path: [str] = [a]
    let cur = ai
    let j = kmax
    while cur != bi {
        let best = -1
        let bestj = 0
        let bestname = ""
        let cur_g = g[cur * k1 + j]
        for v, road in w.adj[cur].items() {
            if not road.isopen {
                continue
            }
            let tt = 0
            if limited and road.toll {
                tt = 1
            }
            if tt > j {
                continue
            }
            let rem = j - tt
            let gv = g[v * k1 + rem]
            if gv < INF and gv + road.cost == cur_g {
                if best == -1 or w.names[v] < bestname {
                    best = v
                    bestj = rem
                    bestname = w.names[v]
                }
            }
        }
        cur = best
        j = bestj
        path.append(w.names[cur])
    }
    print(str(total) + ": " + " > ".join(path))
}

fn cmd_near(w: World, a: str, d: int) {
    if a not in w.idx {
        print(f"error: unknown town {a}")
        return
    }
    let ai = w.idx[a]
    let g = budget_dist(w, ai, 0, false, d, -1)
    let res: [(int, str)] = []
    for i in range(len(w.names)) {
        if i != ai and g[i] <= d {
            res.append((g[i], w.names[i]))
        }
    }
    if len(res) == 0 {
        print("none")
        return
    }
    res.sort()
    let parts2: [str] = []
    for t in res {
        parts2.append(t[1] + "=" + str(t[0]))
    }
    print(" ".join(parts2))
}

fn find_root(p: [int], x: int) -> int {
    let r = x
    while p[r] != r {
        r = p[r]
    }
    let y = x
    while p[y] != r {
        let nx = p[y]
        p[y] = r
        y = nx
    }
    return r
}

fn cmd_regions(w: World) {
    let n = len(w.names)
    if n == 0 {
        print("regions 0:")
        return
    }
    let p: [int] = []
    for i in range(n) {
        p.append(i)
    }
    for i in range(n) {
        for k, road in w.adj[i].items() {
            if road.isopen and road.a == i {
                let ra = find_root(p, i)
                let rb = find_root(p, k)
                if ra != rb {
                    p[ra] = rb
                }
            }
        }
    }
    let size = [0] * n
    let best = [""] * n
    for i in range(n) {
        let r = find_root(p, i)
        size[r] = size[r] + 1
        if best[r] == "" or w.names[i] < best[r] {
            best[r] = w.names[i]
        }
    }
    let items: [(int, str)] = []
    for i in range(n) {
        if p[i] == i {
            items.append((-size[i], best[i]))
        }
    }
    items.sort()
    let s = "regions " + str(len(items)) + ":"
    for t in items {
        s = s + " " + str(-t[0]) + "/" + t[1]
    }
    print(s)
}

fn cmd_critical(w: World) {
    let n = len(w.names)
    let nbr: [[int]] = []
    for i in range(n) {
        let lst: [int] = []
        for k, road in w.adj[i].items() {
            if road.isopen {
                lst.append(k)
            }
        }
        nbr.append(lst)
    }
    let tin = [-1] * n
    let low = [0] * n
    let parent = [-1] * n
    let ptr = [0] * n
    let timer = 0
    let found: [(str, str)] = []
    for s in range(n) {
        if tin[s] != -1 {
            continue
        }
        let stack: [int] = [s]
        tin[s] = timer
        low[s] = timer
        timer += 1
        while len(stack) > 0 {
            let v = stack[len(stack) - 1]
            if ptr[v] < len(nbr[v]) {
                let u = nbr[v][ptr[v]]
                ptr[v] = ptr[v] + 1
                if u == parent[v] {
                    continue
                }
                if tin[u] == -1 {
                    parent[u] = v
                    tin[u] = timer
                    low[u] = timer
                    timer += 1
                    stack.append(u)
                } else {
                    if tin[u] < low[v] {
                        low[v] = tin[u]
                    }
                }
            } else {
                stack.pop()
                let pv = parent[v]
                if pv != -1 {
                    if low[v] < low[pv] {
                        low[pv] = low[v]
                    }
                    if low[v] > tin[pv] {
                        let x = w.names[pv]
                        let y = w.names[v]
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
    let parts2: [str] = []
    for t in found {
        parts2.append(t[0] + "-" + t[1])
    }
    print(" ".join(parts2))
}

fn cmd_network(w: World) {
    let n = len(w.names)
    let edges: [(int, int, int)] = []
    for i in range(n) {
        for k, road in w.adj[i].items() {
            if road.isopen and i < k {
                edges.append((road.cost, i, k))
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
        let ra = find_root(p, e[1])
        let rb = find_root(p, e[2])
        if ra != rb {
            p[ra] = rb
            cnt = cnt + 1
            total = total + e[0]
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn main() {
    let names: [str] = []
    let idx: {str: int} = {}
    let adj: [{int: Road}] = []
    let w = World(names, idx, adj)
    for raw in read_lines() {
        let line = raw.strip()
        if line == "" {
            continue
        }
        let parts = line.split(" ")
        let cmd = parts[0]
        if cmd == "town" {
            cmd_town(w, parts[1])
        } elif cmd == "road" {
            let toll = len(parts) > 4
            cmd_road(w, parts[1], parts[2], int(parts[3]), toll)
        } elif cmd == "remove" {
            cmd_remove(w, parts[1], parts[2])
        } elif cmd == "close" {
            cmd_set(w, parts[1], parts[2], false)
        } elif cmd == "open" {
            cmd_set(w, parts[1], parts[2], true)
        } elif cmd == "route" {
            if len(parts) > 3 {
                cmd_route(w, parts[1], parts[2], true, int(parts[3]))
            } else {
                cmd_route(w, parts[1], parts[2], false, 0)
            }
        } elif cmd == "near" {
            cmd_near(w, parts[1], int(parts[2]))
        } elif cmd == "regions" {
            cmd_regions(w)
        } elif cmd == "critical" {
            cmd_critical(w)
        } elif cmd == "network" {
            cmd_network(w)
        }
    }
}
```