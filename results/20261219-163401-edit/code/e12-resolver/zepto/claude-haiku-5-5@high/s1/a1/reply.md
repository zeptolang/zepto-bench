## Approach

The solver already encodes each package's domain as a bitmask, with bit 0 meaning "not in the set". Optional dependencies fit into this with two small changes:

- **Edges.** A mandatory edge's mask holds only the fitting versions, so a version that depends on the package forces it into the set. An optional edge's mask also includes bit 0, so "absent" is always allowed. Its check is `(D[dep] & mask) != 0`, which is the same test the solver already applies to mandatory edges.
- **Forcing.** When a version is forced, the old code cleared bit 0 of each dependency after intersecting with the mask. That is only correct for mandatory edges. Since a mandatory mask already excludes bit 0, the clearing step can be dropped. Optional edges then never make a package needed.

Parsing stores the `?` as an `opt` flag on `Dep`. `list` appends `?` to optional dependants and keeps the usual name order. Everything else is unchanged.

I traced the example by hand. The first `resolve` gives `app`, `log 1.0.0` and `theme` absent. After `require theme *` and `resolve`, `theme 1.5.0` is chosen and `list` shows `project,app?`. The final `require theme >=2.0.0` gives `conflict theme`. I have not compiled or run the program.

```zepto
type Key = (int, int, int, int, int)

struct Cond { op: int, key: Key }
struct Dep { name: str, con: [[Cond]], opt: bool }
struct PV { key: Key, text: str, yanked: bool, deps: [Dep] }
struct Req { name: str, con: [[Cond]] }
struct Edge { d: int, mask: int }

let vers: {str: [PV]} = {}
let inst: {str: PV} = {}
let reqs: [Req] = []

fn parse_key(s: str) -> Key {
    let base = s
    let tag = 3
    let num = 0
    let dash = s.split("-")
    if len(dash) == 2 {
        base = dash[0]
        let tn = dash[1].split(".")
        if tn[0] == "alpha" {
            tag = 0
        } elif tn[0] == "beta" {
            tag = 1
        } else {
            tag = 2
        }
        num = int(tn[1])
    }
    let p = base.split(".")
    return (int(p[0]), int(p[1]), int(p[2]), tag, num)
}

fn parse_cond(c: str) -> [Cond] {
    if c == "*" { return [Cond(0, (0, 0, 0, 0, 0))] }
    if c.startswith("!=") { return [Cond(2, parse_key(c[2:len(c)]))] }
    if c.startswith("<=") { return [Cond(4, parse_key(c[2:len(c)]))] }
    if c.startswith(">=") { return [Cond(6, parse_key(c[2:len(c)]))] }
    if c.startswith("<") { return [Cond(3, parse_key(c[1:len(c)]))] }
    if c.startswith(">") { return [Cond(5, parse_key(c[1:len(c)]))] }
    if c.startswith("=") { return [Cond(1, parse_key(c[1:len(c)]))] }
    if c.startswith("~") {
        let v = parse_key(c[1:len(c)])
        let a, b, cc, t, n = v
        return [Cond(6, v), Cond(3, (a, b + 1, 0, 3, 0))]
    }
    let v = parse_key(c[1:len(c)])
    let a, b, cc, t, n = v
    if a > 0 { return [Cond(6, v), Cond(3, (a + 1, 0, 0, 3, 0))] }
    if b > 0 { return [Cond(6, v), Cond(3, (0, b + 1, 0, 3, 0))] }
    return [Cond(6, v), Cond(3, (0, 0, cc + 1, 3, 0))]
}

fn parse_con(s: str) -> [[Cond]] {
    let alts: [[Cond]] = []
    for alt in s.split("||") {
        let conds: [Cond] = []
        for c in alt.split(",") {
            for cd in parse_cond(c) {
                conds.append(cd)
            }
        }
        alts.append(conds)
    }
    return alts
}

fn cond_ok(x: Key, cd: Cond) -> bool {
    let k = cd.key
    if cd.op == 0 { return true }
    if cd.op == 1 { return x == k }
    if cd.op == 2 { return x != k }
    if cd.op == 3 { return x < k }
    if cd.op == 4 { return x <= k }
    if cd.op == 5 { return x > k }
    return x >= k
}

fn fits_alt(x: Key, alt: [Cond]) -> bool {
    let xa, xb, xc, xt, xn = x
    let ok = xt == 3
    for cd in alt {
        if not cond_ok(x, cd) { return false }
        if cd.op != 0 {
            let ka, kb, kc, kt, kn = cd.key
            if kt < 3 and ka == xa and kb == xb and kc == xc { ok = true }
        }
    }
    return ok
}

fn fits(x: Key, con: [[Cond]]) -> bool {
    for alt in con {
        if fits_alt(x, alt) { return true }
    }
    return false
}

fn fitmask(pl: [PV], con: [[Cond]]) -> int {
    let mask = 0
    for j in range(len(pl)) {
        if fits(pl[j].key, con) { mask = mask | (1 << (j + 1)) }
    }
    return mask
}

fn popcount(x: int) -> int {
    let c = 0
    let y = x
    while y > 0 {
        c += y & 1
        y = y >> 1
    }
    return c
}

fn lowbit(x: int) -> int {
    let i = 0
    let y = x
    while (y & 1) == 0 {
        y = y >> 1
        i += 1
    }
    return i
}

fn propagate(D: [int], edges: [[[Edge]]]) -> bool {
    let changed = true
    while changed {
        changed = false
        for p in range(len(D)) {
            if D[p] == 0 { return false }
            let row = edges[p]
            for v in range(1, len(row)) {
                if ((D[p] >> v) & 1) == 1 {
                    for e in row[v] {
                        if (D[e.d] & e.mask) == 0 {
                            D[p] = D[p] - (1 << v)
                            changed = true
                            break
                        }
                    }
                }
            }
            if (D[p] & 1) == 0 and popcount(D[p]) == 1 {
                let v = lowbit(D[p])
                for e in row[v] {
                    let nd = D[e.d] & e.mask
                    if nd != D[e.d] {
                        D[e.d] = nd
                        changed = true
                    }
                }
            }
        }
    }
    return true
}

fn search(D: [int], edges: [[[Edge]]], pref: [[int]]) -> [int]? {
    if not propagate(D, edges) { return none }
    let best = -1
    let bestc = 1000
    for p in range(len(D)) {
        if (D[p] & 1) == 0 {
            let c = popcount(D[p])
            if c > 1 and c < bestc {
                best = p
                bestc = c
            }
        }
    }
    if best < 0 {
        let sol: [int] = []
        for p in range(len(D)) {
            if (D[p] & 1) == 1 {
                sol.append(0)
            } else {
                sol.append(lowbit(D[p]))
            }
        }
        return sol
    }
    for v in pref[best] {
        if ((D[best] >> v) & 1) == 1 {
            let D2 = D.copy()
            D2[best] = 1 << v
            let r = search(D2, edges, pref)
            if r != none { return r }
        }
    }
    return none
}

fn init_dom(k: int, cand: [int], reqidx: [int], reqmask: [int]) -> [int] {
    let D: [int] = []
    for i in range(len(cand)) {
        let r = reqidx[i]
        if r >= 0 and r < k {
            D.append(cand[i] & reqmask[r])
        } else {
            D.append(cand[i] | 1)
        }
    }
    return D
}

fn is_release(k: Key) -> bool {
    let a, b, c, t, n = k
    return t == 3
}

fn is_req(nm: str) -> bool {
    for r in reqs {
        if r.name == nm { return true }
    }
    return false
}

fn do_resolve(rmode: bool) {
    let seen: {str: bool} = {}
    for nm in vers.keys() {
        seen[nm] = true
        for pv in vers[nm] {
            for dp in pv.deps {
                seen[dp.name] = true
            }
        }
    }
    for r in reqs {
        seen[r.name] = true
    }
    let names = sorted(seen.keys())
    let n = len(names)
    let ids: {str: int} = {}
    for i in range(n) {
        ids[names[i]] = i
    }
    let plist: [[PV]] = []
    for nm in names {
        if nm in vers {
            plist.append(sorted(vers[nm], key=pv => pv.key))
        } else {
            plist.append([])
        }
    }
    let total = len(reqs)
    let reqidx: [int] = []
    for i in range(n) {
        reqidx.append(-1)
    }
    for k in range(total) {
        reqidx[ids[reqs[k].name]] = k
    }
    let cand: [int] = []
    let pref: [[int]] = []
    let edges: [[[Edge]]] = []
    for i in range(n) {
        let nm = names[i]
        let pl = plist[i]
        let m = len(pl)
        let instext = ""
        if nm in inst { instext = inst[nm].text }
        let ibit = 0
        let cm = 0
        for j in range(m) {
            let isinst = rmode and (pl[j].text == instext)
            if isinst { ibit = j + 1 }
            if (not pl[j].yanked) or isinst { cm = cm | (1 << (j + 1)) }
        }
        cand.append(cm)
        let pr: [int] = [0]
        if ibit > 0 { pr.append(ibit) }
        for t2 in range(m) {
            let j = m - t2
            if (((cm >> j) & 1) == 1) and j != ibit { pr.append(j) }
        }
        pref.append(pr)
        let row: [[Edge]] = []
        row.append([])
        for j in range(1, m + 1) {
            let lst: [Edge] = []
            for dp in pl[j - 1].deps {
                let d = ids[dp.name]
                let msk = fitmask(plist[d], dp.con)
                if dp.opt { msk = msk | 1 }
                lst.append(Edge(d, msk))
            }
            row.append(lst)
        }
        edges.append(row)
    }
    let reqmask: [int] = []
    for k in range(total) {
        reqmask.append(fitmask(plist[ids[reqs[k].name]], reqs[k].con))
    }
    let order: [int] = []
    for r in reqs {
        order.append(ids[r.name])
    }
    for i in range(n) {
        if reqidx[i] < 0 { order.append(i) }
    }
    let first = search(init_dom(total, cand, reqidx, reqmask), edges, pref)
    if first == none {
        for k in range(1, total + 1) {
            let rk = search(init_dom(k, cand, reqidx, reqmask), edges, pref)
            if rk == none {
                let nm2 = reqs[k - 1].name
                print(f"conflict {nm2}")
                return
            }
        }
        return
    }
    let sol: [int] = first!
    let dfix = init_dom(total, cand, reqidx, reqmask)
    for p in order {
        let cur = sol[p]
        for v in pref[p] {
            if v == cur { break }
            if ((dfix[p] >> v) & 1) == 1 {
                let d2 = dfix.copy()
                d2[p] = 1 << v
                let r2 = search(d2, edges, pref)
                if r2 != none {
                    sol = r2!
                    break
                }
            }
        }
        dfix[p] = 1 << sol[p]
    }
    let lines: [str] = []
    let cnt = 0
    for i in range(n) {
        let nm = names[i]
        let old = ""
        if nm in inst { old = inst[nm].text }
        let nw = ""
        if sol[i] > 0 {
            nw = plist[i][sol[i] - 1].text
            cnt += 1
        }
        if old == "" and nw != "" {
            lines.append(f"+ {nm} {nw}")
        } elif old != "" and nw == "" {
            lines.append(f"- {nm} {old}")
        } elif old != nw {
            lines.append(f"~ {nm} {old} -> {nw}")
        }
    }
    print(f"ok {cnt}")
    for l in lines {
        print(l)
    }
    inst.clear()
    for i in range(n) {
        if sol[i] > 0 { inst[names[i]] = plist[i][sol[i] - 1] }
    }
}

fn cmd_publish(t: [str]) {
    let nm = t[1]
    let text = t[2]
    if nm not in vers { vers[nm] = [] }
    for pv in vers[nm] {
        if pv.text == text {
            print(f"error: {nm} {text} exists")
            return
        }
    }
    let deps: [Dep] = []
    for i in range(3, len(t)) {
        let parts = t[i].split("@")
        let dname = parts[0]
        let opt = dname.endswith("?")
        if opt { dname = dname.removesuffix("?") }
        deps.append(Dep(dname, parse_con(parts[1]), opt))
    }
    vers[nm].append(PV(parse_key(text), text, false, deps))
}

fn cmd_yank(nm: str, text: str) {
    if nm in vers {
        for pv in vers[nm] {
            if pv.text == text {
                if pv.yanked {
                    print(f"error: {nm} {text} is yanked")
                } else {
                    pv.yanked = true
                }
                return
            }
        }
    }
    print(f"error: no {nm} {text}")
}

fn cmd_require(nm: str, cs: str) {
    let con = parse_con(cs)
    for r in reqs {
        if r.name == nm {
            r.con = con
            return
        }
    }
    reqs.append(Req(nm, con))
}

fn cmd_drop(nm: str) {
    for i in range(len(reqs)) {
        if reqs[i].name == nm {
            reqs.pop(i)
            return
        }
    }
    print(f"error: {nm} is not required")
}

fn cmd_list() {
    if len(inst) == 0 {
        print("nothing installed")
        return
    }
    let names = sorted(inst.keys())
    for nm in names {
        let pv = inst[nm]
        let who: [str] = []
        if is_req(nm) { who.append("project") }
        for q in names {
            for dp in inst[q].deps {
                if dp.name == nm {
                    if dp.opt {
                        who.append(q + "?")
                    } else {
                        who.append(q)
                    }
                    break
                }
            }
        }
        let w = "-"
        if len(who) > 0 { w = ",".join(who) }
        let bk = pv.key
        let btext = ""
        for q2 in vers[nm] {
            if (not q2.yanked) and is_release(q2.key) and q2.key > bk {
                bk = q2.key
                btext = q2.text
            }
        }
        let line = f"{nm} {pv.text} by {w}"
        if btext != "" { line = line + f" ({btext} available)" }
        print(line)
    }
}

fn main() {
    for line in read_lines() {
        let t = line.split(" ")
        let cmd = t[0]
        if cmd == "publish" {
            cmd_publish(t)
        } elif cmd == "yank" {
            cmd_yank(t[1], t[2])
        } elif cmd == "require" {
            cmd_require(t[1], t[2])
        } elif cmd == "drop" {
            cmd_drop(t[1])
        } elif cmd == "resolve" {
            do_resolve(true)
        } elif cmd == "upgrade" {
            do_resolve(false)
        } elif cmd == "list" {
            cmd_list()
        }
    }
}
```