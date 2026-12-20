The trace shows `dist` is empty when `route` runs, even though towns were added earlier. The likely cause is that the global `names`/`adj`/`roadmap` lists are not shared the way I assumed. I've removed all globals. A `World` struct now holds the state, `main` creates it, and every function receives it as a parameter.

```zepto
struct Edge { u: int, v: int, w: int, toll: bool, isopen: bool, alive: bool }

struct World {
    names: [str],
    town_ix: {str: int},
    adj: [[Edge]],
    roadmap: {int: Edge},
}

fn pkey(a: int, b: int) -> int {
    if a < b { return a * 10000 + b }
    return b * 10000 + a
}

fn town_id(wd: World, name: str) -> int {
    if name in wd.town_ix { return wd.town_ix[name] }
    let id = len(wd.names)
    wd.names.append(name)
    wd.town_ix[name] = id
    let lst: [Edge] = []
    wd.adj.append(lst)
    return id
}

fn find_town(wd: World, name: str) -> int {
    if name in wd.town_ix { return wd.town_ix[name] }
    return -1
}

fn road_alive(wd: World, a: int, b: int) -> bool {
    if a < 0 or b < 0 { return false }
    let k = pkey(a, b)
    if k in wd.roadmap { return wd.roadmap[k].alive }
    return false
}

fn live(e: Edge) -> bool {
    return e.alive and e.isopen
}

fn other(e: Edge, x: int) -> int {
    if e.u == x { return e.v }
    return e.u
}

fn add_road(wd: World, a: int, b: int, w: int, t: bool) {
    let e = Edge(u=a, v=b, w=w, toll=t, isopen=true, alive=true)
    wd.roadmap[pkey(a, b)] = e
    wd.adj[a].append(e)
    wd.adj[b].append(e)
}

# Distances to target over states (vertex, remaining toll budget).
fn compute_dist(wd: World, nv: int, target: int, lay: int, limited: bool) -> [int] {
    let infinity_v = 9000000000000000000
    let dist: [int] = []
    let total_states = nv * lay
    for i in range(total_states) {
        dist.append(infinity_v)
    }
    let heap: [(int, int)] = []
    for r in range(lay) {
        dist[target * lay + r] = 0
        heappush(heap, (0, target * lay + r))
    }
    while len(heap) > 0 {
        let d, s = heappop(heap)
        if d > dist[s] { continue }
        let u = s // lay
        let r = s % lay
        for e in wd.adj[u] {
            if not live(e) { continue }
            let t = 0
            if limited and e.toll { t = 1 }
            let nr = r + t
            if nr >= lay { continue }
            let v = other(e, u)
            let nd = d + e.w
            let ns = v * lay + nr
            if nd < dist[ns] {
                dist[ns] = nd
                heappush(heap, (nd, ns))
            }
        }
    }
    return dist
}

fn route_cmd(wd: World, a: int, b: int, kb: int, limited: bool) {
    if a == b {
        print("0: " + wd.names[a])
        return
    }
    let infinity_v = 9000000000000000000
    let nv = len(wd.names)
    let lay = 1
    let r0 = 0
    if limited {
        lay = kb + 1
        r0 = kb
    }
    let dist = compute_dist(wd, nv, b, lay, limited)
    let total = dist[a * lay + r0]
    if total >= infinity_v {
        print("no route")
        return
    }
    let sep = " > "
    let path: [str] = [wd.names[a]]
    let v = a
    let r = r0
    while v != b {
        let best = -1
        let bestname = ""
        let bestr = 0
        let want = dist[v * lay + r]
        for e in wd.adj[v] {
            if not live(e) { continue }
            let t = 0
            if limited and e.toll { t = 1 }
            if t > r { continue }
            let u = other(e, v)
            let hu = dist[u * lay + (r - t)]
            if hu < infinity_v and e.w + hu == want {
                if best < 0 or wd.names[u] < bestname {
                    best = u
                    bestname = wd.names[u]
                    bestr = r - t
                }
            }
        }
        v = best
        r = bestr
        path.append(wd.names[v])
    }
    print(str(total) + ": " + sep.join(path))
}

fn near_cmd(wd: World, a: int, d: int) {
    let infinity_v = 9000000000000000000
    let nv = len(wd.names)
    let dist = compute_dist(wd, nv, a, 1, false)
    let res: [(int, str)] = []
    for i in range(nv) {
        if i != a and dist[i] <= d {
            res.append((dist[i], wd.names[i]))
        }
    }
    if len(res) == 0 {
        print("none")
        return
    }
    let s = sorted(res)
    let sp = " "
    let parts: [str] = []
    for dd, nm in s {
        parts.append(nm + "=" + str(dd))
    }
    print(sp.join(parts))
}

fn regions_cmd(wd: World) {
    let n = len(wd.names)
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
            let mn = wd.names[i]
            while len(stack) > 0 {
                let v = stack.pop()
                size = size + 1
                if wd.names[v] < mn { mn = wd.names[v] }
                for e in wd.adj[v] {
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

fn dfs(wd: World, v: int, parent: int, tin: [int], low: [int], clock: [int], out: [(str, str)]) {
    tin[v] = clock[0]
    low[v] = clock[0]
    clock[0] = clock[0] + 1
    for e in wd.adj[v] {
        if not live(e) { continue }
        let u = other(e, v)
        if u == parent { continue }
        if tin[u] >= 0 {
            if tin[u] < low[v] { low[v] = tin[u] }
        } else {
            dfs(wd, u, v, tin, low, clock, out)
            if low[u] < low[v] { low[v] = low[u] }
            if low[u] > tin[v] {
                if wd.names[v] < wd.names[u] {
                    out.append((wd.names[v], wd.names[u]))
                } else {
                    out.append((wd.names[u], wd.names[v]))
                }
            }
        }
    }
}

fn critical_cmd(wd: World) {
    let n = len(wd.names)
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
            dfs(wd, i, -1, tin, low, clock, out)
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

fn network_cmd(wd: World) {
    let n = len(wd.names)
    let edges: [(int, int, int)] = []
    for e in wd.roadmap.values() {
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
    let nm_list: [str] = []
    let ix_map: {str: int} = {}
    let adj_list: [[Edge]] = []
    let road_map: {int: Edge} = {}
    let wd = World(names=nm_list, town_ix=ix_map, adj=adj_list, roadmap=road_map)

    for line in read_lines() {
        let p = line.split()
        if len(p) == 0 { continue }
        let cmd = p[0]
        if cmd == "town" {
            let name = p[1]
            if name in wd.town_ix {
                print("error: town " + name + " exists")
            } else {
                town_id(wd, name)
            }
        } elif cmd == "road" {
            let a = p[1]
            let b = p[2]
            let w = int(p[3])
            let t = len(p) >= 5
            if a == b {
                print("error: same town")
            } else {
                let ia = find_town(wd, a)
                let ib = find_town(wd, b)
                if road_alive(wd, ia, ib) {
                    print("error: road " + a + " " + b + " exists")
                } else {
                    if ia < 0 { ia = town_id(wd, a) }
                    if ib < 0 { ib = town_id(wd, b) }
                    add_road(wd, ia, ib, w, t)
                }
            }
        } elif cmd == "remove" {
            let ia = find_town(wd, p[1])
            let ib = find_town(wd, p[2])
            if road_alive(wd, ia, ib) {
                let e = wd.roadmap[pkey(ia, ib)]
                e.alive = false
            } else {
                print("error: no road " + p[1] + " " + p[2])
            }
        } elif cmd == "close" {
            let ia = find_town(wd, p[1])
            let ib = find_town(wd, p[2])
            if not road_alive(wd, ia, ib) {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let e = wd.roadmap[pkey(ia, ib)]
                if e.isopen {
                    e.isopen = false
                } else {
                    print("error: road " + p[1] + " " + p[2] + " is closed")
                }
            }
        } elif cmd == "open" {
            let ia = find_town(wd, p[1])
            let ib = find_town(wd, p[2])
            if not road_alive(wd, ia, ib) {
                print("error: no road " + p[1] + " " + p[2])
            } else {
                let e = wd.roadmap[pkey(ia, ib)]
                if e.isopen {
                    print("error: road " + p[1] + " " + p[2] + " is open")
                } else {
                    e.isopen = true
                }
            }
        } elif cmd == "route" {
            let ia = find_town(wd, p[1])
            let ib = find_town(wd, p[2])
            if ia < 0 {
                print("error: unknown town " + p[1])
            } elif ib < 0 {
                print("error: unknown town " + p[2])
            } else {
                if len(p) >= 4 {
                    route_cmd(wd, ia, ib, int(p[3]), true)
                } else {
                    route_cmd(wd, ia, ib, 0, false)
                }
            }
        } elif cmd == "near" {
            let ia = find_town(wd, p[1])
            if ia < 0 {
                print("error: unknown town " + p[1])
            } else {
                near_cmd(wd, ia, int(p[2]))
            }
        } elif cmd == "regions" {
            regions_cmd(wd)
        } elif cmd == "critical" {
            critical_cmd(wd)
        } elif cmd == "network" {
            network_cmd(wd)
        }
    }
}
```