```zepto
struct Cond { op: int, k: str, pv: bool }
struct Dep { pkg: int, alts: [[Cond]] }
struct Ver { s: str, k: str, pre: bool, yanked: bool, deps: [Dep] }

let names: [str] = []
let pid: {str: int} = {}
let pkgs: [[Ver]] = []
let reqs: [Dep] = []
let inst: {int: int} = {}

let npk = 0
let nreq = 0
let res_mode = false
let instv: [int] = []
let isreq: [bool] = []
let dec: [int] = []
let status: [int] = []
let ch: [int] = []
let wit: [int] = []

fn no_deps() -> [Dep] {
    let e: [Dep] = []
    return e
}

fn id_of(name: str) -> int {
    if name in pid {
        return pid[name]
    }
    let i = len(names)
    names.append(name)
    pid[name] = i
    let empty: [Ver] = []
    pkgs.append(empty)
    return i
}

fn key_of(a: int, b: int, c: int, t: int, n: int) -> str {
    return f"{a:06d}{b:06d}{c:06d}{t}{n:06d}"
}

fn tag_rank(tg: str) -> int {
    if tg == "alpha" {
        return 0
    }
    if tg == "beta" {
        return 1
    }
    return 2
}

fn nums_of(core: str) -> [int] {
    let out: [int] = []
    for p in core.split(".") {
        out.append(int(p))
    }
    return out
}

fn make_ver(s: str, deps: [Dep]) -> Ver {
    let parts = s.split("-")
    let nums = nums_of(parts[0])
    let t = 3
    let n = 0
    if len(parts) == 2 {
        let tp = parts[1].split(".")
        t = tag_rank(tp[0])
        n = int(tp[1])
    }
    let key = key_of(nums[0], nums[1], nums[2], t, n)
    return Ver(s, key, len(parts) == 2, false, deps)
}

fn version_key(s: str) -> str {
    return make_ver(s, no_deps()).k
}

fn add_cond(conds: [Cond], ct: str) {
    if ct == "*" {
        conds.append(Cond(0, "", false))
        return
    }
    if ct.startswith("~") or ct.startswith("^") {
        let v = ct[1:]
        let base = make_ver(v, no_deps())
        let nums = nums_of(v.split("-")[0])
        let a = nums[0]
        let b = nums[1]
        let c = nums[2]
        conds.append(Cond(6, base.k, base.pre))
        let up = key_of(0, 0, c + 1, 3, 0)
        if ct.startswith("~") {
            up = key_of(a, b + 1, 0, 3, 0)
        } elif a > 0 {
            up = key_of(a + 1, 0, 0, 3, 0)
        } elif b > 0 {
            up = key_of(0, b + 1, 0, 3, 0)
        }
        conds.append(Cond(3, up, false))
        return
    }
    let op = 0
    let rest = ct
    if ct.startswith("!=") {
        op = 2
        rest = ct[2:]
    } elif ct.startswith("<=") {
        op = 4
        rest = ct[2:]
    } elif ct.startswith(">=") {
        op = 6
        rest = ct[2:]
    } elif ct.startswith("<") {
        op = 3
        rest = ct[1:]
    } elif ct.startswith(">") {
        op = 5
        rest = ct[1:]
    } elif ct.startswith("=") {
        op = 1
        rest = ct[1:]
    }
    let cv = make_ver(rest, no_deps())
    conds.append(Cond(op, cv.k, cv.pre))
}

fn parse_cons(text: str) -> [[Cond]] {
    let alts: [[Cond]] = []
    for at in text.split("||") {
        let conds: [Cond] = []
        for ct in at.split(",") {
            add_cond(conds, ct)
        }
        alts.append(conds)
    }
    return alts
}

fn cond_ok(k: str, c: Cond) -> bool {
    if c.op == 0 {
        return true
    }
    if c.op == 1 {
        return k == c.k
    }
    if c.op == 2 {
        return k != c.k
    }
    if c.op == 3 {
        return k < c.k
    }
    if c.op == 4 {
        return k <= c.k
    }
    if c.op == 5 {
        return k > c.k
    }
    return k >= c.k
}

fn fits(v: Ver, alts: [[Cond]]) -> bool {
    for alt in alts {
        let ok = true
        for c in alt {
            if not cond_ok(v.k, c) {
                ok = false
            }
        }
        if ok and v.pre {
            ok = false
            for c in alt {
                if c.pv and c.k[0:18] == v.k[0:18] {
                    ok = true
                }
            }
        }
        if ok {
            return true
        }
    }
    return false
}

fn do_publish(t: [str]) {
    let p = id_of(t[1])
    let deps: [Dep] = []
    for i in range(3, len(t)) {
        let parts = t[i].split("@")
        let d = id_of(parts[0])
        deps.append(Dep(d, parse_cons(parts[1])))
    }
    let nv = make_ver(t[2], deps)
    for v in pkgs[p] {
        if v.k == nv.k {
            let nm = t[1]
            let vs = t[2]
            print(f"error: {nm} {vs} exists")
            return
        }
    }
    pkgs[p].append(nv)
}

fn do_yank(name: str, vs: str) {
    let key = version_key(vs)
    if name in pid {
        let p = pid[name]
        for i in range(len(pkgs[p])) {
            if pkgs[p][i].k == key {
                if pkgs[p][i].yanked {
                    print(f"error: {name} {vs} is yanked")
                } else {
                    pkgs[p][i].yanked = true
                }
                return
            }
        }
    }
    print(f"error: no {name} {vs}")
}

fn do_require(name: str, c: str) {
    let p = id_of(name)
    let alts = parse_cons(c)
    for r in reqs {
        if r.pkg == p {
            r.alts = alts
            return
        }
    }
    reqs.append(Dep(p, alts))
}

fn do_drop(name: str) {
    if name in pid {
        let p = pid[name]
        for i in range(len(reqs)) {
            if reqs[i].pkg == p {
                reqs.pop(i)
                return
            }
        }
    }
    print(f"error: {name} is not required")
}

fn byname() -> [int] {
    let ids: [int] = []
    for i in range(len(names)) {
        ids.append(i)
    }
    ids.sort(key=j => names[j])
    return ids
}

fn do_list(ids: [int]) {
    if len(inst) == 0 {
        print("nothing installed")
        return
    }
    for p in ids {
        if p in inst {
            let v = pkgs[p][inst[p]]
            let who: [str] = []
            for r in reqs {
                if r.pkg == p {
                    who.append("project")
                }
            }
            for q in ids {
                if q in inst {
                    for d in pkgs[q][inst[q]].deps {
                        if d.pkg == p {
                            who.append(names[q])
                        }
                    }
                }
            }
            let whos = "-"
            if len(who) > 0 {
                whos = ",".join(who)
            }
            let line = names[p] + " " + v.s + " by " + whos
            let best = -1
            for i in range(len(pkgs[p])) {
                let w = pkgs[p][i]
                if not w.yanked and not w.pre and w.k > v.k {
                    if best == -1 or w.k > pkgs[p][best].k {
                        best = i
                    }
                }
            }
            if best >= 0 {
                line = line + " (" + pkgs[p][best].s + " available)"
            }
            print(line)
        }
    }
}

fn desc_of(p: int) -> [int] {
    let idx: [int] = []
    let vs = pkgs[p]
    for v in range(len(vs)) {
        idx.append(v)
    }
    idx.sort(key=i => vs[i].k, reverse=true)
    return idx
}

fn options(p: int) -> [int] {
    let out: [int] = []
    if not isreq[p] {
        out.append(-1)
    }
    if res_mode and instv[p] >= 0 {
        out.append(instv[p])
    }
    let vs = pkgs[p]
    for v in desc_of(p) {
        if vs[v].yanked {
            continue
        }
        if res_mode and v == instv[p] {
            continue
        }
        out.append(v)
    }
    return out
}

fn candidates(p: int) -> [int] {
    let out: [int] = []
    if dec[p] == -1 {
        return out
    }
    let cons: [[[Cond]]] = []
    for i in range(nreq) {
        if reqs[i].pkg == p {
            cons.append(reqs[i].alts)
        }
    }
    for q in range(npk) {
        if status[q] == 2 {
            for d in pkgs[q][ch[q]].deps {
                if d.pkg == p {
                    cons.append(d.alts)
                }
            }
        }
    }
    let vs = pkgs[p]
    for v in range(len(vs)) {
        if dec[p] >= 0 and dec[p] != v {
            continue
        }
        if vs[v].yanked and not (res_mode and instv[p] == v) {
            continue
        }
        let ok = true
        for alts in cons {
            if not fits(vs[v], alts) {
                ok = false
            }
        }
        if ok {
            out.append(v)
        }
    }
    return out
}

fn can_choose(p: int, v: int) -> bool {
    for d in pkgs[p][v].deps {
        if dec[d.pkg] == -1 {
            return false
        }
        if status[d.pkg] == 2 {
            if not fits(pkgs[d.pkg][ch[d.pkg]], d.alts) {
                return false
            }
        }
    }
    return true
}

fn apply_choice(p: int, v: int, added: [int]) {
    status[p] = 2
    ch[p] = v
    for d in pkgs[p][v].deps {
        if status[d.pkg] == 0 {
            status[d.pkg] = 1
            added.append(d.pkg)
        }
    }
}

fn undo_choice(p: int, added: [int]) {
    for d in added {
        status[d] = 0
    }
    status[p] = 1
    ch[p] = -1
}

fn solve() -> bool {
    let best = -1
    let bestc: [int] = []
    for p in range(npk) {
        if status[p] == 1 {
            let c = candidates(p)
            if len(c) == 0 {
                return false
            }
            if best == -1 or len(c) < len(bestc) {
                best = p
                bestc = c
            }
        }
    }
    if best == -1 {
        for p in range(npk) {
            if dec[p] >= 0 and status[p] != 2 {
                return false
            }
        }
        return true
    }
    for v in bestc {
        if can_choose(best, v) {
            let added: [int] = []
            apply_choice(best, v, added)
            if solve() {
                return true
            }
            undo_choice(best, added)
        }
    }
    return false
}

fn feasible(k: int) -> bool {
    nreq = k
    for p in range(npk) {
        status[p] = 0
        ch[p] = -1
    }
    for i in range(k) {
        status[reqs[i].pkg] = 1
    }
    return solve()
}

fn snapshot() -> [int] {
    let out: [int] = []
    for p in range(npk) {
        if status[p] == 2 {
            out.append(ch[p])
        } else {
            out.append(-1)
        }
    }
    return out
}

fn do_resolve(res: bool, ids: [int]) {
    res_mode = res
    npk = len(names)
    instv = []
    isreq = []
    dec = []
    status = []
    ch = []
    for p in range(npk) {
        if p in inst {
            instv.append(inst[p])
        } else {
            instv.append(-1)
        }
        isreq.append(false)
        dec.append(-2)
        status.append(0)
        ch.append(-1)
    }
    for r in reqs {
        isreq[r.pkg] = true
    }
    let nr = len(reqs)
    if not feasible(nr) {
        for k in range(1, nr + 1) {
            if not feasible(k) {
                let cname = names[reqs[k - 1].pkg]
                print(f"conflict {cname}")
                return
            }
        }
        return
    }
    wit = snapshot()
    let order: [int] = []
    for r in reqs {
        order.append(r.pkg)
    }
    for p in ids {
        if not isreq[p] {
            order.append(p)
        }
    }
    for p in order {
        for t in options(p) {
            dec[p] = t
            if t == wit[p] {
                break
            }
            if feasible(nr) {
                wit = snapshot()
                break
            }
            dec[p] = -2
        }
    }
    let cnt = 0
    for p in range(npk) {
        if wit[p] >= 0 {
            cnt += 1
        }
    }
    print(f"ok {cnt}")
    for p in ids {
        let old = instv[p]
        let nw = wit[p]
        let nm = names[p]
        if old < 0 and nw >= 0 {
            let nvs = pkgs[p][nw].s
            print(f"+ {nm} {nvs}")
        } elif old >= 0 and nw < 0 {
            let ovs = pkgs[p][old].s
            print(f"- {nm} {ovs}")
        } elif old >= 0 and nw >= 0 and old != nw {
            let ovs = pkgs[p][old].s
            let nvs = pkgs[p][nw].s
            print(f"~ {nm} {ovs} -> {nvs}")
        }
    }
    let ni: {int: int} = {}
    for p in range(npk) {
        if wit[p] >= 0 {
            ni[p] = wit[p]
        }
    }
    inst = ni
}

fn main() {
    for raw in read_lines() {
        let line = raw.strip()
        if line == "" {
            continue
        }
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
            do_resolve(true, byname())
        } elif cmd == "upgrade" {
            do_resolve(false, byname())
        } elif cmd == "list" {
            do_list(byname())
        }
    }
}
```