```zepto
struct Road { w: int, toll: bool, is_open: bool }

let INF: int = 8000000000000000000
let ids: {str: int} = {}
let names: [str] = []
let adj: [{int: Road}] = []

fn get_town(name: str) -> int {
    if name in ids {
        return ids[name]
    }
    let id = len(names)
    ids[name] = id
    names.append(name)
    let m: {int: Road} = {}
    adj.append(m)
    return id
}

fn find_road(a: str, b: str) -> Road? {
    if a in ids and b in ids {
        let ma = adj[ids[a]]
        return ma.get(ids[b])
    }
    return none
}

# layers[m][x] = shortest length from x to target using at most m toll roads
fn compute_dist(t: int, kmax: int, limited: bool) -> [[int]] {
    let n = len(names)
    let res: [[int]] = []
    for m in range(kmax + 1) {
        let d = [INF] * n
        if m > 0 {
            for u in range(n) {
                for v, e in adj[u].items() {
                    if e.is_open and limited and e.toll and res[m - 1][v] < INF {
                        let c = e.w + res[m - 1][v]
                        if c < d[u] {
                            d[u] = c
                        }
                    }
                }
            }
        }
        d[t] = 0
        let h: [(int, int)] = []
        for u in range(n) {
            if d[u] < INF {
                heappush(h, (d[u], u))
            }
        }
        while len(h) > 0 {
            let p = heappop(h)
            let du = p.0
            let u = p.1
            if du > d[u] {
                continue
            }
            for v, e in adj[u].items() {
                if e.is_open and not (limited and e.toll) {
                    let nd = du + e.w
                    if nd < d[v] {
                        d[v] = nd
                        heappush(h, (nd, v))
                    }
                }
            }
        }
        res.append(d)
    }
    return res
}

fn next_budget(cur: int, m: int, v: int, r: [[int]], limited: bool, e: Road) -> int {
    if not e.is_open {
        return -1
    }
    let t = 0
    if limited and e.toll {
        t = 1
    }
    if m < t {
        return -1
    }
    let rv = r[m - t][v]
    if rv >= INF {
        return -1
    }
    if e.w + rv != r[m][cur] {
        return -1
    }
    return m - t
}

fn do_route(a: int, b: int, limited: bool, big_k: int) {
    if a == b {
        print("0: " + names[a])
        return
    }
    let kk = big_k
    if not limited {
        kk = 0
    }
    let r = compute_dist(b, kk, limited)
    let total = r[kk][a]
    if total >= INF {
        print("no route")
        return
    }
    let budget = [false] * (kk + 1)
    budget[kk] = true
    let cur = a
    let path = [names[a]]
    while cur != b {
        let best = -1
        for m in range(kk + 1) {
            if budget[m] {
                for v, e in adj[cur].items() {
                    if next_budget(cur, m, v, r, limited, e) >= 0 {
                        if best < 0 {
                            best = v
                        } elif names[v] < names[best] {
                            best = v
                        }
                    }
                }
            }
        }
        let nb = [false] * (kk + 1)
        let ca = adj[cur]
        let be = ca[best]
        for m in range(kk + 1) {
            if budget[m] {
                let nm = next_budget(cur, m, best, r, limited, be)
                if nm >= 0 {
                    nb[nm] = true
                }
            }
        }
        budget = nb
        cur = best
        path.append(names[cur])
    }
    print(str(total) + ": " + " > ".join(path))
}

fn do_near(a: int, d: int) {
    let layers = compute_dist(a, 0, false)
    let dist = layers[0]
    let items: [(int, str)] = []
    for x in range(len(names)) {
        if x != a and dist[x] < INF and dist[x] <= d {
            items.append((dist[x], names[x]))
        }
    }
    let s = sorted(items)
    if len(s) == 0 {
        print("none")
    } else {
        print(" ".join([p.1 + "=" + str(p.0) for p in s]))
    }
}

fn do_regions() {
    let n = len(names)
    let seen = [false] * n
    let comps: [(int, str)] = []
    for s in range(n) {
        if seen[s] {
            continue
        }
        let stack = [s]
        seen[s] = true
        let size = 0
        let best = names[s]
        while len(stack) > 0 {
            let u = stack.pop()
            size += 1
            if names[u] < best {
                best = names[u]
            }
            for v, e in adj[u].items() {
                if e.is_open and not seen[v] {
                    seen[v] = true
                    stack.append(v)
                }
            }
        }
        comps.append((0 - size, best))
    }
    let sc = sorted(comps)
    let out = "regions " + str(len(sc)) + ":"
    for p in sc {
        out = out + " " + str(0 - p.0) + "/" + p.1
    }
    print(out)
}

fn bridge_dfs(u: int, parent: int, tin: [int], low: [int], timer: [int], out: [(str, str)]) {
    timer[0] = timer[0] + 1
    tin[u] = timer[0]
    low[u] = timer[0]
    for v, e in adj[u].items() {
        if not e.is_open or v == parent {
            continue
        }
        if tin[v] >= 0 {
            if tin[v] < low[u] {
                low[u] = tin[v]
            }
        } else {
            bridge_dfs(v, u, tin, low, timer, out)
            if low[v] < low[u] {
                low[u] = low[v]
            }
            if low[v] > tin[u] {
                let x = names[u]
                let y = names[v]
                if x < y {
                    out.append((x, y))
                } else {
                    out.append((y, x))
                }
            }
        }
    }
}

fn do_critical() {
    let n = len(names)
    let tin = [-1] * n
    let low = [0] * n
    let timer = [0]
    let out: [(str, str)] = []
    for s in range(n) {
        if tin[s] < 0 {
            bridge_dfs(s, -1, tin, low, timer, out)
        }
    }
    let res = sorted(out)
    if len(res) == 0 {
        print("none")
    } else {
        print(" ".join([p.0 + "-" + p.1 for p in res]))
    }
}

fn uf_find(uf: [int], x: int) -> int {
    let r = x
    while uf[r] != r {
        r = uf[r]
    }
    let y = x
    while uf[y] != r {
        let nx = uf[y]
        uf[y] = r
        y = nx
    }
    return r
}

fn do_network() {
    let n = len(names)
    let edges: [(int, int, int)] = []
    for u in range(n) {
        for v, e in adj[u].items() {
            if e.is_open and u < v {
                edges.append((e.w, u, v))
            }
        }
    }
    let es = sorted(edges)
    let uf: [int] = []
    for i in range(n) {
        uf.append(i)
    }
    let cnt = 0
    let total = 0
    for e in es {
        let ra = uf_find(uf, e.1)
        let rb = uf_find(uf, e.2)
        if ra != rb {
            uf[ra] = rb
            cnt += 1
            total += e.0
        }
    }
    print("network " + str(cnt) + " " + str(total))
}

fn handle(parts: [str]) {
    let cmd = parts[0]
    if cmd == "town" {
        let a = parts[1]
        if a in ids {
            print("error: town " + a + " exists")
        } else {
            get_town(a)
        }
    } elif cmd == "road" {
        let a = parts[1]
        let b = parts[2]
        let w = int(parts[3])
        let toll = len(parts) == 5
        if a == b {
            print("error: same town")
        } elif find_road(a, b) != none {
            print("error: road " + a + " " + b + " exists")
        } else {
            let ia = get_town(a)
            let ib = get_town(b)
            let r = Road(w=w, toll=toll, is_open=true)
            let ma = adj[ia]
            ma[ib] = r
            let mb = adj[ib]
            mb[ia] = r
        }
    } elif cmd == "remove" {
        let a = parts[1]
        let b = parts[2]
        if find_road(a, b) == none {
            print("error: no road " + a + " " + b)
        } else {
            let ma = adj[ids[a]]
            ma.pop(ids[b])
            let mb = adj[ids[b]]
            mb.pop(ids[a])
        }
    } elif cmd == "close" {
        let a = parts[1]
        let b = parts[2]
        let r = find_road(a, b)
        if r == none {
            print("error: no road " + a + " " + b)
        } else {
            let rd = r!
            if rd.is_open {
                rd.is_open = false
            } else {
                print("error: road " + a + " " + b + " is closed")
            }
        }
    } elif cmd == "open" {
        let a = parts[1]
        let b = parts[2]
        let r = find_road(a, b)
        if r == none {
            print("error: no road " + a + " " + b)
        } else {
            let rd = r!
            if rd.is_open {
                print("error: road " + a + " " + b + " is open")
            } else {
                rd.is_open = true
            }
        }
    } elif cmd == "route" {
        let a = parts[1]
        let b = parts[2]
        if a not in ids {
            print("error: unknown town " + a)
        } elif b not in ids {
            print("error: unknown town " + b)
        } elif len(parts) == 4 {
            do_route(ids[a], ids[b], true, int(parts[3]))
        } else {
            do_route(ids[a], ids[b], false, 0)
        }
    } elif cmd == "near" {
        let a = parts[1]
        if a not in ids {
            print("error: unknown town " + a)
        } else {
            do_near(ids[a], int(parts[2]))
        }
    } elif cmd == "regions" {
        do_regions()
    } elif cmd == "critical" {
        do_critical()
    } elif cmd == "network" {
        do_network()
    }
}

fn main() {
    for line in read_lines() {
        let parts = line.split()
        if len(parts) > 0 {
            handle(parts)
        }
    }
}
```