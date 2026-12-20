```zepto
struct Road { wt: int, toll: bool, up: bool }

let INF = 9000000000000000000
let names: [str] = []
let ids: {str: int} = {}
let adj: [{int: Road}] = []
let tin: [int] = []
let low: [int] = []
let timer = 0
let bridges: [(int, int)] = []
let par: [int] = []

fn new_adj() -> {int: Road} {
    return {}
}

fn get_town(name: str) -> int {
    if name in ids {
        return ids[name]
    }
    names.append(name)
    let nid = len(names) - 1
    ids[name] = nid
    adj.append(new_adj())
    return nid
}

fn has_road(a: str, b: str) -> bool {
    if a not in ids {
        return false
    }
    if b not in ids {
        return false
    }
    return ids[b] in adj[ids[a]]
}

fn cmd_town(name: str) {
    if name in ids {
        print(f"error: town {name} exists")
        return
    }
    get_town(name)
}

fn cmd_road(a: str, b: str, wt: int, toll: bool) {
    if a == b {
        print("error: same town")
        return
    }
    if has_road(a, b) {
        print(f"error: road {a} {b} exists")
        return
    }
    let ia = get_town(a)
    let ib = get_town(b)
    let r = Road(wt, toll, true)
    adj[ia][ib] = r
    adj[ib][ia] = r
}

fn cmd_remove(a: str, b: str) {
    if not has_road(a, b) {
        print(f"error: no road {a} {b}")
        return
    }
    let ia = ids[a]
    let ib = ids[b]
    adj[ia].pop(ib)
    adj[ib].pop(ia)
}

fn cmd_close(a: str, b: str) {
    if not has_road(a, b) {
        print(f"error: no road {a} {b}")
        return
    }
    let r = adj[ids[a]][ids[b]]
    if not r.up {
        print(f"error: road {a} {b} is closed")
        return
    }
    r.up = false
}

fn cmd_open(a: str, b: str) {
    if not has_road(a, b) {
        print(f"error: no road {a} {b}")
        return
    }
    let r = adj[ids[a]][ids[b]]
    if r.up {
        print(f"error: road {a} {b} is open")
        return
    }
    r.up = true
}

fn route_cmd(a: str, b: str, kmax: int, lim: bool) {
    if a not in ids {
        print(f"error: unknown town {a}")
        return
    }
    if b not in ids {
        print(f"error: unknown town {b}")
        return
    }
    let src = ids[a]
    let dst = ids[b]
    if src == dst {
        print(f"0: {a}")
        return
    }
    let top_r = 0
    if lim {
        top_r = kmax
    }
    let lv = top_r + 1
    let n = len(names)
    let total = n * lv
    let dist = [INF] * total
    let done = [false] * total
    let h: [(int, int)] = []
    for r in range(lv) {
        let s0 = dst * lv + r
        dist[s0] = 0
        heappush(h, (0, s0))
    }
    let target = src * lv + top_r
    while len(h) > 0 {
        let d, s = heappop(h)
        if not done[s] {
            done[s] = true
            if s == target {
                break
            }
            let v = s // lv
            let r = s % lv
            for w, e in adj[v].items() {
                if e.up {
                    let dd = 0
                    if lim and e.toll {
                        dd = 1
                    }
                    let nr = r + dd
                    if nr <= top_r {
                        let t = w * lv + nr
                        let nd = d + e.wt
                        if nd < dist[t] {
                            dist[t] = nd
                            heappush(h, (nd, t))
                        }
                    }
                }
            }
        }
    }
    let best_len = dist[target]
    if best_len >= INF {
        print("no route")
        return
    }
    let path: [str] = [a]
    let cur = src
    let rem = top_r
    while cur != dst {
        let cd = dist[cur * lv + rem]
        let best = -1
        let best_r = 0
        for w, e in adj[cur].items() {
            if e.up {
                let dd = 0
                if lim and e.toll {
                    dd = 1
                }
                let nr = rem - dd
                if nr >= 0 {
                    let t = w * lv + nr
                    if done[t] and dist[t] + e.wt == cd {
                        let take = false
                        if best < 0 {
                            take = true
                        } elif names[w] < names[best] {
                            take = true
                        }
                        if take {
                            best = w
                            best_r = nr
                        }
                    }
                }
            }
        }
        path.append(names[best])
        cur = best
        rem = best_r
    }
    let text = " > ".join(path)
    print(f"{best_len}: {text}")
}

fn near_cmd(a: str, maxd: int) {
    if a not in ids {
        print(f"error: unknown town {a}")
        return
    }
    let src = ids[a]
    let n = len(names)
    let dist = [INF] * n
    let done = [false] * n
    let h: [(int, int)] = []
    dist[src] = 0
    heappush(h, (0, src))
    let res: [(int, str)] = []
    while len(h) > 0 {
        let d, v = heappop(h)
        if d > maxd {
            break
        }
        if not done[v] {
            done[v] = true
            if v != src {
                res.append((d, names[v]))
            }
            for w, e in adj[v].items() {
                if e.up {
                    let nd = d + e.wt
                    if nd < dist[w] {
                        dist[w] = nd
                        heappush(h, (nd, w))
                    }
                }
            }
        }
    }
    res.sort()
    if len(res) == 0 {
        print("none")
        return
    }
    let parts: [str] = []
    for d, nm in res {
        parts.append(f"{nm}={d}")
    }
    print(" ".join(parts))
}

fn regions_cmd() {
    let n = len(names)
    let comp = [-1] * n
    let sizes: [int] = []
    let mins: [str] = []
    for s in range(n) {
        if comp[s] < 0 {
            let cid = len(sizes)
            sizes.append(0)
            mins.append(names[s])
            comp[s] = cid
            let stack: [int] = [s]
            while len(stack) > 0 {
                let v = stack.pop()
                sizes[cid] += 1
                if names[v] < mins[cid] {
                    mins[cid] = names[v]
                }
                for w, e in adj[v].items() {
                    if e.up and comp[w] < 0 {
                        comp[w] = cid
                        stack.append(w)
                    }
                }
            }
        }
    }
    let keys: [(int, str)] = []
    for i in range(len(sizes)) {
        keys.append((-sizes[i], mins[i]))
    }
    keys.sort()
    let nreg = len(keys)
    let line = f"regions {nreg}:"
    for ng, nm in keys {
        let sz = -ng
        line += f" {sz}/{nm}"
    }
    print(line)
}

fn dfs_bridge(v: int, p: int) {
    timer += 1
    tin[v] = timer
    low[v] = timer
    for w, e in adj[v].items() {
        if e.up and w != p {
            if tin[w] > 0 {
                if tin[w] < low[v] {
                    low[v] = tin[w]
                }
            } else {
                dfs_bridge(w, v)
                if low[w] < low[v] {
                    low[v] = low[w]
                }
                if low[w] > tin[v] {
                    bridges.append((v, w))
                }
            }
        }
    }
}

fn critical_cmd() {
    let n = len(names)
    tin = [0] * n
    low = [0] * n
    timer = 0
    bridges = []
    for v in range(n) {
        if tin[v] == 0 {
            dfs_bridge(v, -1)
        }
    }
    let pairs: [(str, str)] = []
    for v, w in bridges {
        let x = names[v]
        let y = names[w]
        if x < y {
            pairs.append((x, y))
        } else {
            pairs.append((y, x))
        }
    }
    pairs.sort()
    let parts: [str] = []
    for x, y in pairs {
        parts.append(f"{x}-{y}")
    }
    if len(parts) == 0 {
        print("none")
    } else {
        print(" ".join(parts))
    }
}

fn root(x: int) -> int {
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
    for v in range(n) {
        for w, e in adj[v].items() {
            if v < w and e.up {
                edges.append((e.wt, v, w))
            }
        }
    }
    edges.sort()
    par = [i for i in range(n)]
    let cnt = 0
    let total = 0
    for wt, x, y in edges {
        let ra = root(x)
        let rb = root(y)
        if ra != rb {
            par[ra] = rb
            cnt += 1
            total += wt
        }
    }
    print(f"network {cnt} {total}")
}

fn main() {
    for line in read_lines() {
        let p = line.split()
        if len(p) == 0 {
            continue
        }
        let c = p[0]
        if c == "town" {
            cmd_town(p[1])
        } elif c == "road" {
            let toll = len(p) > 4
            cmd_road(p[1], p[2], int(p[3]), toll)
        } elif c == "remove" {
            cmd_remove(p[1], p[2])
        } elif c == "close" {
            cmd_close(p[1], p[2])
        } elif c == "open" {
            cmd_open(p[1], p[2])
        } elif c == "route" {
            if len(p) > 3 {
                route_cmd(p[1], p[2], int(p[3]), true)
            } else {
                route_cmd(p[1], p[2], 0, false)
            }
        } elif c == "near" {
            near_cmd(p[1], int(p[2]))
        } elif c == "regions" {
            regions_cmd()
        } elif c == "critical" {
            critical_cmd()
        } elif c == "network" {
            network_cmd()
        }
    }
}
```