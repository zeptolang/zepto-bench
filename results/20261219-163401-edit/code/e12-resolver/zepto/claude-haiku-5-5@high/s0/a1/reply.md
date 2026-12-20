This adds optional dependencies in three places. `publish` strips a trailing `?` and records the dependency as optional. The solver applies an optional constraint only as a restriction on the package's allowed versions, so it never makes the package needed. `list` appends `?` to the dependent's name in WHO.

```zepto
struct Ver { a: int, b: int, c: int, rank: int, n: int }
struct Cond { kind: int, v: Ver, hi: Ver }
struct Cons { alts: [[Cond]], pkg: int, stamp: int, mask: int }
struct Dep { pkg: int, cons: Cons, opt: bool }
struct PV { ver: Ver, text: str, yanked: bool, deps: [Dep] }
struct Pkg { name: str, versions: [PV] }
struct Req { pkg: int, cons: Cons }
struct St { status: [int], allowed: [int], chosen: [int] }

let pkgs: [Pkg] = []
let pidx: {str: int} = {}
let reqs: [Req] = []
let installed: {int: int} = {}
let pub_count = 0
let is_resolve = false
let domain: [int] = []
let gwit: [int] = []

fn sgn(a: int, b: int) -> int {
    if a < b { return -1 }
    if a > b { return 1 }
    return 0
}

fn cmpv(x: Ver, y: Ver) -> int {
    let r = sgn(x.a, y.a)
    if r != 0 { return r }
    r = sgn(x.b, y.b)
    if r != 0 { return r }
    r = sgn(x.c, y.c)
    if r != 0 { return r }
    r = sgn(x.rank, y.rank)
    if r != 0 { return r }
    return sgn(x.n, y.n)
}

fn parse_ver(s: str) -> Ver {
    let core = s
    let rank = 3
    let n = 0
    if "-" in s {
        let parts = s.split("-")
        core = parts[0]
        let tp = parts[1].split(".")
        if tp[0] == "alpha" {
            rank = 0
        } elif tp[0] == "beta" {
            rank = 1
        } else {
            rank = 2
        }
        n = int(tp[1])
    }
    let nums = core.split(".")
    return Ver(int(nums[0]), int(nums[1]), int(nums[2]), rank, n)
}

fn parse_cond(c: str) -> Cond {
    let z = Ver(0, 0, 0, 3, 0)
    if c == "*" { return Cond(0, z, z) }
    let kind = 0
    let vs = c
    if c.startswith("!=") {
        kind = 2
        vs = c[2:]
    } elif c.startswith("<=") {
        kind = 4
        vs = c[2:]
    } elif c.startswith(">=") {
        kind = 6
        vs = c[2:]
    } elif c.startswith("=") {
        kind = 1
        vs = c[1:]
    } elif c.startswith("<") {
        kind = 3
        vs = c[1:]
    } elif c.startswith(">") {
        kind = 5
        vs = c[1:]
    } elif c.startswith("~") {
        kind = 7
        vs = c[1:]
    } else {
        kind = 8
        vs = c[1:]
    }
    let v = parse_ver(vs)
    let hi = z
    if kind == 7 { hi = Ver(v.a, v.b + 1, 0, 3, 0) }
    if kind == 8 {
        if v.a > 0 {
            hi = Ver(v.a + 1, 0, 0, 3, 0)
        } elif v.b > 0 {
            hi = Ver(0, v.b + 1, 0, 3, 0)
        } else {
            hi = Ver(0, 0, v.c + 1, 3, 0)
        }
    }
    return Cond(kind, v, hi)
}

fn parse_cons(s: str, pid: int) -> Cons {
    let alts: [[Cond]] = []
    let altl = s.split("||")
    for alt in altl {
        let conds: [Cond] = []
        let parts = alt.split(",")
        for part in parts {
            conds.append(parse_cond(part))
        }
        alts.append(conds)
    }
    return Cons(alts, pid, -1, 0)
}

fn cond_ok(x: Ver, c: Cond) -> bool {
    if c.kind == 0 { return true }
    let r = cmpv(x, c.v)
    if c.kind == 1 { return r == 0 }
    if c.kind == 2 { return r != 0 }
    if c.kind == 3 { return r < 0 }
    if c.kind == 4 { return r <= 0 }
    if c.kind == 5 { return r > 0 }
    if c.kind == 6 { return r >= 0 }
    return r >= 0 and cmpv(x, c.hi) < 0
}

fn alt_fits(x: Ver, alt: [Cond]) -> bool {
    for c in alt {
        if not cond_ok(x, c) { return false }
    }
    if x.rank == 3 { return true }
    for c in alt {
        if c.kind != 0 and c.v.rank != 3 and c.v.a == x.a and c.v.b == x.b and c.v.c == x.c {
            return true
        }
    }
    return false
}

fn fits(x: Ver, cons: Cons) -> bool {
    let altl = cons.alts
    for alt in altl {
        if alt_fits(x, alt) { return true }
    }
    return false
}

fn fitmask(cons: Cons) -> int {
    if cons.stamp == pub_count { return cons.mask }
    let m = 0
    let vs = pkgs[cons.pkg].versions
    for i in range(len(vs)) {
        if fits(vs[i].ver, cons) { m = m | (1 << i) }
    }
    cons.stamp = pub_count
    cons.mask = m
    return m
}

fn pkg_id(name: str) -> int {
    if name in pidx { return pidx[name] }
    let id = len(pkgs)
    pkgs.append(Pkg(name, []))
    pidx[name] = id
    return id
}

fn popcount(x: int) -> int {
    let c = 0
    let y = x
    while y != 0 {
        c += y & 1
        y = y >> 1
    }
    return c
}

fn copy_st(s: St) -> St {
    return St(s.status.copy(), s.allowed.copy(), s.chosen.copy())
}

fn demand(st: St, p: int, m: int) -> bool {
    st.allowed[p] = st.allowed[p] & m
    if st.allowed[p] == 0 { return false }
    if st.status[p] == 0 { st.status[p] = 1 }
    return true
}

# An optional dependency does not make the package needed; it only limits
# the versions the package may have if it is in the set anyway.
fn restrict(st: St, p: int, m: int) -> bool {
    st.allowed[p] = st.allowed[p] & m
    if st.allowed[p] == 0 and st.status[p] != 0 { return false }
    return true
}

fn decide(st: St, p: int, i: int) -> bool {
    st.status[p] = 2
    st.allowed[p] = 1 << i
    st.chosen[p] = i
    let deps = pkgs[p].versions[i].deps
    for d in deps {
        if d.opt {
            if not restrict(st, d.pkg, fitmask(d.cons)) { return false }
        } else {
            if not demand(st, d.pkg, fitmask(d.cons)) { return false }
        }
    }
    return true
}

fn dfs(st: St) -> bool {
    let n = len(st.status)
    let best = -1
    let bestc = 1000
    for p in range(n) {
        if st.status[p] == 1 {
            let c = popcount(st.allowed[p])
            if c < bestc {
                bestc = c
                best = p
            }
        }
    }
    if best < 0 {
        for p in range(n) {
            if st.status[p] == 2 {
                gwit[p] = st.chosen[p]
            } else {
                gwit[p] = -1
            }
        }
        return true
    }
    let m = st.allowed[best]
    let nv = len(pkgs[best].versions)
    for i in range(nv) {
        if ((m >> i) & 1) == 1 {
            let s2 = copy_st(st)
            if decide(s2, best, i) {
                if dfs(s2) { return true }
            }
        }
    }
    return false
}

fn feasible(fixed: [int], nreq: int) -> bool {
    let n = len(pkgs)
    while len(gwit) < n {
        gwit.append(-1)
    }
    let base: [int] = []
    let status: [int] = [0] * n
    for p in range(n) {
        let f = fixed[p]
        if f == -2 {
            base.append(domain[p])
        } elif f == -1 {
            base.append(0)
        } else {
            base.append(1 << f)
            status[p] = 1
        }
    }
    let st = St(status, base, [-1] * n)
    for i in range(nreq) {
        let r = reqs[i]
        let m = fitmask(r.cons)
        if not demand(st, r.pkg, m) { return false }
    }
    return dfs(st)
}

fn run_solve(resolving: bool) {
    is_resolve = resolving
    let n = len(pkgs)
    domain.clear()
    for p in range(n) {
        let vs = pkgs[p].versions
        let m = 0
        for i in range(len(vs)) {
            let ok = not vs[i].yanked
            if resolving and (p in installed) and installed[p] == i { ok = true }
            if ok { m = m | (1 << i) }
        }
        domain.append(m)
    }
    let nreq = len(reqs)
    let fixed: [int] = [-2] * n
    for k in range(1, nreq + 1) {
        if not feasible(fixed, k) {
            let cname = pkgs[reqs[k - 1].pkg].name
            print(f"conflict {cname}")
            return
        }
    }
    feasible(fixed, nreq)
    let cur: [int] = gwit.copy()

    let isreq: [bool] = [false] * n
    let order: [int] = []
    for r in reqs {
        order.append(r.pkg)
        isreq[r.pkg] = true
    }
    let others: [int] = []
    for p in range(n) {
        if not isreq[p] { others.append(p) }
    }
    others.sort(key=q => pkgs[q].name)
    order.extend(others)

    for p in order {
        let vs = pkgs[p].versions
        let cands: [int] = [-1]
        let skip = -1
        if resolving and (p in installed) {
            skip = installed[p]
            cands.append(skip)
        }
        let vis: [int] = []
        for i in range(len(vs)) {
            if ((domain[p] >> i) & 1) == 1 and i != skip { vis.append(i) }
        }
        let nv = len(vis)
        for x in range(nv) {
            for y in range(x + 1, nv) {
                if cmpv(vs[vis[y]].ver, vs[vis[x]].ver) > 0 {
                    let tmp = vis[x]
                    vis[x] = vis[y]
                    vis[y] = tmp
                }
            }
        }
        cands.extend(vis)
        for c in cands {
            if cur[p] == c {
                fixed[p] = c
                break
            }
            fixed[p] = c
            if feasible(fixed, nreq) {
                cur = gwit.copy()
                break
            }
        }
    }

    let newinst: {int: int} = {}
    let cnt = 0
    for p in range(n) {
        if cur[p] >= 0 {
            newinst[p] = cur[p]
            cnt += 1
        }
    }
    print(f"ok {cnt}")
    let byname: [int] = list(range(n))
    byname.sort(key=q => pkgs[q].name)
    for p in byname {
        let name = pkgs[p].name
        let has_old = p in installed
        let has_new = p in newinst
        if has_old and has_new {
            if installed[p] != newinst[p] {
                let ov = pkgs[p].versions[installed[p]].text
                let nt = pkgs[p].versions[newinst[p]].text
                print(f"~ {name} {ov} -> {nt}")
            }
        } elif has_new {
            let nt = pkgs[p].versions[newinst[p]].text
            print(f"+ {name} {nt}")
        } elif has_old {
            let ov = pkgs[p].versions[installed[p]].text
            print(f"- {name} {ov}")
        }
    }
    installed.clear()
    for p in newinst {
        installed[p] = newinst[p]
    }
}

fn do_list() {
    if len(installed) == 0 {
        print("nothing installed")
        return
    }
    let ks: [int] = list(installed.keys())
    ks.sort(key=p => pkgs[p].name)
    for p in ks {
        let pv = pkgs[p].versions[installed[p]]
        let who: [str] = []
        let isreq = false
        for r in reqs {
            if r.pkg == p { isreq = true }
        }
        if isreq { who.append("project") }
        for q in ks {
            let qv = pkgs[q].versions[installed[q]]
            let qdeps = qv.deps
            for d in qdeps {
                if d.pkg == p {
                    let tag = pkgs[q].name
                    if d.opt { tag = tag + "?" }
                    who.append(tag)
                    break
                }
            }
        }
        let ws = ",".join(who)
        if len(who) == 0 { ws = "-" }
        let line = f"{pkgs[p].name} {pv.text} by {ws}"
        let best = -1
        let vs = pkgs[p].versions
        for i in range(len(vs)) {
            let v = vs[i]
            if not v.yanked and v.ver.rank == 3 and cmpv(v.ver, pv.ver) > 0 {
                if best < 0 or cmpv(v.ver, vs[best].ver) > 0 { best = i }
            }
        }
        if best >= 0 { line = line + f" ({vs[best].text} available)" }
        print(line)
    }
}

fn find_ver(pid: int, text: str) -> int {
    let vs = pkgs[pid].versions
    for i in range(len(vs)) {
        if vs[i].text == text { return i }
    }
    return -1
}

fn do_publish(t: [str]) {
    let name = t[1]
    let vtext = t[2]
    let pid = pkg_id(name)
    if find_ver(pid, vtext) >= 0 {
        print(f"error: {name} {vtext} exists")
        return
    }
    let deps: [Dep] = []
    for j in range(3, len(t)) {
        let parts = t[j].split("@")
        let nm = parts[0]
        let opt = false
        if nm.endswith("?") {
            opt = true
            nm = nm.removesuffix("?")
        }
        let did = pkg_id(nm)
        deps.append(Dep(did, parse_cons(parts[1], did), opt))
    }
    let ver = parse_ver(vtext)
    pkgs[pid].versions.append(PV(ver, vtext, false, deps))
    pub_count += 1
}

fn do_yank(name: str, vtext: str) {
    let pid = pkg_id(name)
    let vi = find_ver(pid, vtext)
    if vi < 0 {
        print(f"error: no {name} {vtext}")
        return
    }
    if pkgs[pid].versions[vi].yanked {
        print(f"error: {name} {vtext} is yanked")
        return
    }
    pkgs[pid].versions[vi].yanked = true
}

fn do_require(name: str, ctext: str) {
    let pid = pkg_id(name)
    let cons = parse_cons(ctext, pid)
    for i in range(len(reqs)) {
        if reqs[i].pkg == pid {
            reqs[i] = Req(pid, cons)
            return
        }
    }
    reqs.append(Req(pid, cons))
}

fn do_drop(name: str) {
    let pid = pkg_id(name)
    for i in range(len(reqs)) {
        if reqs[i].pkg == pid {
            reqs.pop(i)
            return
        }
    }
    print(f"error: {name} is not required")
}

fn main() {
    for line in read_lines() {
        let t = line.split(" ")
        let cmd = t[0]
        if cmd == "publish" {
            do_publish(t)
        } elif cmd == "yank" {
            do_yank(t[1], t[2])
        } elif cmd == "require" {
            do_require(t[1], t[2])
        } elif cmd == "drop" {
            do_drop(t[1])
        } elif cmd == "resolve" {
            run_solve(true)
        } elif cmd == "upgrade" {
            run_solve(false)
        } elif cmd == "list" {
            do_list()
        }
    }
}
```