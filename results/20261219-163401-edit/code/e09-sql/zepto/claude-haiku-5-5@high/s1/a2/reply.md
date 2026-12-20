The compiler rejected the forward declarations of `parse_expr` and `parse_sum`. Zepto has no separate function declarations; top-level `fn`s can appear in any order, so I removed both lines and kept the definitions where they are.

```zepto
struct Tok { k: str, t: str }

struct V { k: int, n: int, s: str }

struct Node {
    kind: str
    s: str = ""
    t: str = ""
    n: int = 0
    l: int = -1
    r: int = -1
    args: [int] = []
    flag: bool = false
}

struct Src { tname: str, al: str, isleft: bool = false, onnode: int = -1 }

struct Table { name: str, cols: [str], types: [str], rows: [[V]] }

struct Q {
    distinct: bool = false
    star: bool = false
    items: [int] = []
    aliases: [str] = []
    srcs: [Src] = []
    wh: int = -1
    hav: int = -1
    grp: [int] = []
    keys: [int] = []
    kdesc: [bool] = []
    limit: int = -1
    offset: int = 0
    tidx: [int] = []
    offs: [int] = []
    grouped: bool = false
}

struct P { toks: [Tok], pos: int, onlim: int }

let NODES: [Node] = []
let COLREFS: [int] = []
let KWS: [str] = ["SELECT", "DISTINCT", "FROM", "JOIN", "LEFT", "ON", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "LIMIT", "OFFSET", "AS", "AND", "OR", "NOT", "IN", "IS", "NULL", "BETWEEN", "LIKE", "ASC", "DESC", "CASE", "WHEN", "THEN", "ELSE", "END"]

fn nul() -> V {
    return V(0, 0, "")
}

fn tv(b: bool) -> V {
    if b { return V(3, 1, "") }
    return V(3, 0, "")
}

fn truthy(v: V) -> bool {
    return v.k == 3 and v.n == 1
}

fn is_letter(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn tokenize(s: str) -> [Tok] {
    let toks: [Tok] = []
    let i = 0
    let n = len(s)
    while i < n {
        let c = s[i]
        if c == " " or c == "\t" {
            i += 1
        } elif is_letter(c) {
            let j = i
            while j < n and (is_letter(s[j]) or is_digit(s[j])) {
                j += 1
            }
            toks.append(Tok(k="id", t=s[i:j]))
            i = j
        } elif is_digit(c) {
            let j = i
            while j < n and is_digit(s[j]) {
                j += 1
            }
            toks.append(Tok(k="int", t=s[i:j]))
            i = j
        } elif c == "'" {
            let buf = ""
            let j = i + 1
            let cont = true
            while cont and j < n {
                if s[j] == "'" {
                    if j + 1 < n and s[j + 1] == "'" {
                        buf = buf + "'"
                        j += 2
                    } else {
                        j += 1
                        cont = false
                    }
                } else {
                    buf = buf + s[j]
                    j += 1
                }
            }
            toks.append(Tok(k="str", t=buf))
            i = j
        } else {
            let two = ""
            if i + 1 < n { two = s[i:i + 2] }
            if two == "<>" or two == "<=" or two == ">=" {
                toks.append(Tok(k="op", t=two))
                i += 2
            } else {
                toks.append(Tok(k="op", t=c))
                i += 1
            }
        }
    }
    toks.append(Tok(k="eof", t=""))
    return toks
}

fn pk(p: P) -> Tok {
    return p.toks[p.pos]
}

fn pk2(p: P) -> Tok {
    if p.pos + 1 < len(p.toks) { return p.toks[p.pos + 1] }
    return p.toks[p.pos]
}

fn adv(p: P) -> Tok {
    let t = p.toks[p.pos]
    if p.pos < len(p.toks) - 1 { p.pos += 1 }
    return t
}

fn is_kw(t: Tok, w: str) -> bool {
    if t.k != "id" { return false }
    let u = t.t.upper()
    return u == w
}

fn is_op(t: Tok, o: str) -> bool {
    return t.k == "op" and t.t == o
}

fn is_reserved(t: Tok) -> bool {
    if t.k != "id" { return false }
    let u = t.t.upper()
    return u in KWS
}

fn add_node(nd: Node) -> int {
    NODES.append(nd)
    return len(NODES) - 1
}

fn alias_index(q: Q, name: str) -> int {
    for i in range(len(q.aliases)) {
        if q.aliases[i] == name { return i }
    }
    return -1
}

fn parse_colref(p: P) -> int {
    let a = adv(p).t
    let qual = ""
    let name = a
    if is_op(pk(p), ".") {
        adv(p)
        qual = a
        name = adv(p).t
    }
    let nd = add_node(Node(kind="col", s=qual, t=name, l=p.onlim))
    COLREFS.append(nd)
    return nd
}

fn parse_factor(p: P) -> int {
    let t = pk(p)
    if is_op(t, "-") {
        adv(p)
        let c = parse_factor(p)
        return add_node(Node(kind="neg", l=c))
    }
    if t.k == "int" {
        adv(p)
        return add_node(Node(kind="int", n=int(t.t)))
    }
    if t.k == "str" {
        adv(p)
        return add_node(Node(kind="str", s=t.t))
    }
    if is_kw(t, "NULL") {
        adv(p)
        return add_node(Node(kind="null"))
    }
    if is_op(t, "(") {
        adv(p)
        let e = parse_expr(p)
        adv(p)
        return e
    }
    if is_kw(t, "CASE") {
        adv(p)
        let parts: [int] = []
        let hasel = false
        while is_kw(pk(p), "WHEN") {
            adv(p)
            parts.append(parse_expr(p))
            adv(p)
            parts.append(parse_sum(p))
        }
        if is_kw(pk(p), "ELSE") {
            adv(p)
            parts.append(parse_sum(p))
            hasel = true
        }
        adv(p)
        return add_node(Node(kind="case", args=parts, flag=hasel))
    }
    let u = t.t.upper()
    if t.k == "id" and (u == "COUNT" or u == "SUM" or u == "MIN" or u == "MAX") and is_op(pk2(p), "(") {
        adv(p)
        adv(p)
        if u == "COUNT" and is_op(pk(p), "*") {
            adv(p)
            adv(p)
            return add_node(Node(kind="agg", t="count*"))
        }
        let dist = false
        if is_kw(pk(p), "DISTINCT") {
            adv(p)
            dist = true
        }
        let c = parse_expr(p)
        adv(p)
        return add_node(Node(kind="agg", t=u.lower(), l=c, flag=dist))
    }
    return parse_colref(p)
}

fn parse_product(p: P) -> int {
    let l = parse_factor(p)
    while is_op(pk(p), "*") {
        adv(p)
        let r = parse_factor(p)
        l = add_node(Node(kind="*", l=l, r=r))
    }
    return l
}

fn parse_sum(p: P) -> int {
    let l = parse_product(p)
    while is_op(pk(p), "+") or is_op(pk(p), "-") {
        let op = adv(p).t
        let r = parse_product(p)
        l = add_node(Node(kind=op, l=l, r=r))
    }
    return l
}

fn parse_pred(p: P) -> int {
    let l = parse_sum(p)
    let t = pk(p)
    if is_op(t, "=") or is_op(t, "<>") or is_op(t, "<") or is_op(t, "<=") or is_op(t, ">") or is_op(t, ">=") {
        adv(p)
        let r = parse_sum(p)
        return add_node(Node(kind=t.t, l=l, r=r))
    }
    if is_kw(t, "IS") {
        adv(p)
        let isneg = false
        if is_kw(pk(p), "NOT") {
            adv(p)
            isneg = true
        }
        adv(p)
        return add_node(Node(kind="isnull", l=l, flag=isneg))
    }
    let neg = false
    if is_kw(t, "NOT") {
        adv(p)
        neg = true
    }
    let u = pk(p)
    if is_kw(u, "IN") {
        adv(p)
        adv(p)
        let args: [int] = []
        let more = true
        while more {
            args.append(parse_sum(p))
            if is_op(pk(p), ",") {
                adv(p)
            } else {
                more = false
            }
        }
        adv(p)
        return add_node(Node(kind="in", l=l, args=args, flag=neg))
    }
    if is_kw(u, "BETWEEN") {
        adv(p)
        let lo = parse_sum(p)
        adv(p)
        let hi = parse_sum(p)
        let bargs: [int] = [lo, hi]
        return add_node(Node(kind="between", l=l, args=bargs, flag=neg))
    }
    if is_kw(u, "LIKE") {
        adv(p)
        let pat = parse_sum(p)
        return add_node(Node(kind="like", l=l, r=pat, flag=neg))
    }
    return l
}

fn parse_neg(p: P) -> int {
    if is_kw(pk(p), "NOT") {
        adv(p)
        let c = parse_neg(p)
        return add_node(Node(kind="not", l=c))
    }
    return parse_pred(p)
}

fn parse_conj(p: P) -> int {
    let l = parse_neg(p)
    while is_kw(pk(p), "AND") {
        adv(p)
        let r = parse_neg(p)
        l = add_node(Node(kind="and", l=l, r=r))
    }
    return l
}

fn parse_expr(p: P) -> int {
    let l = parse_conj(p)
    while is_kw(pk(p), "OR") {
        adv(p)
        let r = parse_conj(p)
        l = add_node(Node(kind="or", l=l, r=r))
    }
    return l
}

fn parse_source(p: P) -> Src {
    let tn = adv(p).t
    let al = tn
    if is_kw(pk(p), "AS") {
        adv(p)
        al = adv(p).t
    } elif pk(p).k == "id" and not is_reserved(pk(p)) {
        al = adv(p).t
    }
    return Src(tname=tn, al=al)
}

fn parse_query(p: P) -> Q {
    let q = Q()
    adv(p)
    if is_kw(pk(p), "DISTINCT") {
        adv(p)
        q.distinct = true
    }
    if is_op(pk(p), "*") {
        adv(p)
        q.star = true
    } else {
        let more = true
        while more {
            let e = parse_expr(p)
            let al = ""
            if is_kw(pk(p), "AS") {
                adv(p)
                al = adv(p).t
            }
            q.items.append(e)
            q.aliases.append(al)
            if is_op(pk(p), ",") {
                adv(p)
            } else {
                more = false
            }
        }
    }
    adv(p)
    q.srcs.append(parse_source(p))
    while is_kw(pk(p), "JOIN") or is_kw(pk(p), "LEFT") {
        let isl = false
        if is_kw(pk(p), "LEFT") {
            adv(p)
            isl = true
        }
        adv(p)
        let src = parse_source(p)
        src.isleft = isl
        q.srcs.append(src)
        adv(p)
        p.onlim = len(q.srcs)
        src.onnode = parse_expr(p)
        p.onlim = -1
    }
    if is_kw(pk(p), "WHERE") {
        adv(p)
        q.wh = parse_expr(p)
    }
    if is_kw(pk(p), "GROUP") {
        adv(p)
        adv(p)
        let more = true
        while more {
            q.grp.append(parse_colref(p))
            if is_op(pk(p), ",") {
                adv(p)
            } else {
                more = false
            }
        }
    }
    if is_kw(pk(p), "HAVING") {
        adv(p)
        q.hav = parse_expr(p)
    }
    if is_kw(pk(p), "ORDER") {
        adv(p)
        adv(p)
        let more = true
        while more {
            let t = pk(p)
            let nxt = pk2(p)
            let ai = -1
            if t.k == "id" and not is_reserved(t) { ai = alias_index(q, t.t) }
            let kn = -1
            if ai >= 0 and (is_op(nxt, ",") or is_kw(nxt, "ASC") or is_kw(nxt, "DESC") or is_kw(nxt, "LIMIT") or nxt.k == "eof") {
                adv(p)
                kn = q.items[ai]
            } else {
                kn = parse_expr(p)
            }
            let desc = false
            if is_kw(pk(p), "ASC") {
                adv(p)
            } elif is_kw(pk(p), "DESC") {
                adv(p)
                desc = true
            }
            q.keys.append(kn)
            q.kdesc.append(desc)
            if is_op(pk(p), ",") {
                adv(p)
            } else {
                more = false
            }
        }
    }
    if is_kw(pk(p), "LIMIT") {
        adv(p)
        q.limit = int(adv(p).t)
        if is_kw(pk(p), "OFFSET") {
            adv(p)
            q.offset = int(adv(p).t)
        }
    }
    return q
}

fn kids(nd: int) -> [int] {
    let x = NODES[nd]
    let out: [int] = []
    if x.kind == "col" or x.kind == "int" or x.kind == "str" or x.kind == "null" { return out }
    if x.l >= 0 { out.append(x.l) }
    if x.r >= 0 { out.append(x.r) }
    for a in x.args {
        out.append(a)
    }
    return out
}

fn hasagg(nd: int) -> bool {
    if NODES[nd].kind == "agg" { return true }
    for c in kids(nd) {
        if hasagg(c) { return true }
    }
    return false
}

fn ungrouped(nd: int, gidx: [int]) -> str {
    let x = NODES[nd]
    if x.kind == "agg" { return "" }
    if x.kind == "col" {
        if x.n in gidx { return "" }
        if x.s != "" { return x.s + "." + x.t }
        return x.t
    }
    for c in kids(nd) {
        let bad = ungrouped(c, gidx)
        if bad != "" { return bad }
    }
    return ""
}

fn analyze(q: Q, tabs: [Table], tmap: {str: int}) -> str {
    for s in q.srcs {
        let there = s.tname in tmap
        if not there { return "error: unknown table " + s.tname }
    }
    for s in q.srcs {
        q.tidx.append(tmap[s.tname])
    }
    let off = 0
    for i in range(len(q.srcs)) {
        q.offs.append(off)
        off += len(tabs[q.tidx[i]].cols)
    }
    let nsrc = len(q.srcs)
    for nd in COLREFS {
        let x = NODES[nd]
        let lim = x.l
        if lim < 0 { lim = nsrc }
        let txt = x.t
        if x.s != "" { txt = x.s + "." + x.t }
        let found = -1
        let cnt = 0
        for i in range(lim) {
            if x.s != "" and q.srcs[i].al != x.s { continue }
            let cols = tabs[q.tidx[i]].cols
            for j in range(len(cols)) {
                if cols[j] == x.t {
                    cnt += 1
                    if found < 0 { found = q.offs[i] + j }
                }
            }
        }
        if cnt == 0 { return "error: unknown column " + txt }
        if cnt > 1 { return "error: ambiguous column " + txt }
        x.n = found
    }
    let grouped = len(q.grp) > 0 or q.hav >= 0
    for it in q.items {
        if hasagg(it) { grouped = true }
    }
    for kk in q.keys {
        if hasagg(kk) { grouped = true }
    }
    q.grouped = grouped
    if grouped {
        let gidx: [int] = []
        for g in q.grp {
            gidx.append(NODES[g].n)
        }
        let bad = ""
        for it in q.items {
            if bad == "" { bad = ungrouped(it, gidx) }
        }
        if bad == "" and q.hav >= 0 { bad = ungrouped(q.hav, gidx) }
        for kk in q.keys {
            if bad == "" { bad = ungrouped(kk, gidx) }
        }
        if bad != "" { return "error: column " + bad + " is not grouped" }
    }
    return ""
}

fn cmp_val(a: V, b: V) -> int {
    if a.k == 0 and b.k == 0 { return 0 }
    if a.k == 0 { return -1 }
    if b.k == 0 { return 1 }
    if a.k == 2 {
        if a.s < b.s { return -1 }
        if a.s == b.s { return 0 }
        return 1
    }
    if a.n < b.n { return -1 }
    if a.n == b.n { return 0 }
    return 1
}

fn cmp3(op: str, a: V, b: V) -> V {
    if a.k == 0 or b.k == 0 { return nul() }
    let c = cmp_val(a, b)
    let r = false
    if op == "=" {
        r = (c == 0)
    } elif op == "<>" {
        r = (c != 0)
    } elif op == "<" {
        r = (c < 0)
    } elif op == "<=" {
        r = (c <= 0)
    } elif op == ">" {
        r = (c > 0)
    } else {
        r = (c >= 0)
    }
    return tv(r)
}

fn and3(a: V, b: V) -> V {
    if (a.k == 3 and a.n == 0) or (b.k == 3 and b.n == 0) { return tv(false) }
    if a.k == 0 or b.k == 0 { return nul() }
    return tv(true)
}

fn or3(a: V, b: V) -> V {
    if truthy(a) or truthy(b) { return tv(true) }
    if a.k == 0 or b.k == 0 { return nul() }
    return tv(false)
}

fn not3(a: V) -> V {
    if a.k == 0 { return nul() }
    return tv(a.n == 0)
}

fn like_match(t: str, p: str) -> bool {
    let ti = 0
    let pj = 0
    let star = -1
    let mark = 0
    let tn = len(t)
    let pn = len(p)
    while ti < tn {
        if pj < pn and p[pj] == "%" {
            star = pj
            mark = ti
            pj += 1
        } elif pj < pn and (p[pj] == "_" or p[pj] == t[ti]) {
            ti += 1
            pj += 1
        } elif star >= 0 {
            pj = star + 1
            mark += 1
            ti = mark
        } else {
            return false
        }
    }
    while pj < pn and p[pj] == "%" {
        pj += 1
    }
    return pj == pn
}

fn ev(nd: int, row: [V], grp: [[V]]) -> V {
    let x = NODES[nd]
    let k = x.kind
    if k == "int" { return V(1, x.n, "") }
    if k == "str" { return V(2, 0, x.s) }
    if k == "null" { return nul() }
    if k == "col" {
        if x.n < len(row) { return row[x.n] }
        return nul()
    }
    if k == "neg" {
        let a = ev(x.l, row, grp)
        if a.k == 0 { return nul() }
        return V(1, 0 - a.n, "")
    }
    if k == "+" or k == "-" or k == "*" {
        let a = ev(x.l, row, grp)
        let b = ev(x.r, row, grp)
        if a.k == 0 or b.k == 0 { return nul() }
        if k == "+" { return V(1, a.n + b.n, "") }
        if k == "-" { return V(1, a.n - b.n, "") }
        return V(1, a.n * b.n, "")
    }
    if k == "=" or k == "<>" or k == "<" or k == "<=" or k == ">" or k == ">=" {
        let a = ev(x.l, row, grp)
        let b = ev(x.r, row, grp)
        return cmp3(k, a, b)
    }
    if k == "and" {
        let a = ev(x.l, row, grp)
        let b = ev(x.r, row, grp)
        return and3(a, b)
    }
    if k == "or" {
        let a = ev(x.l, row, grp)
        let b = ev(x.r, row, grp)
        return or3(a, b)
    }
    if k == "not" { return not3(ev(x.l, row, grp)) }
    if k == "isnull" {
        let a = ev(x.l, row, grp)
        let isn = (a.k == 0)
        if x.flag { isn = not isn }
        return tv(isn)
    }
    if k == "in" {
        let a = ev(x.l, row, grp)
        let anyt = false
        let anyn = (a.k == 0)
        for ai in x.args {
            let v = ev(ai, row, grp)
            if a.k == 0 or v.k == 0 {
                anyn = true
            } elif cmp_val(a, v) == 0 {
                anyt = true
            }
        }
        let res = nul()
        if anyt {
            res = tv(true)
        } elif anyn {
            res = nul()
        } else {
            res = tv(false)
        }
        if x.flag { res = not3(res) }
        return res
    }
    if k == "between" {
        let a = ev(x.l, row, grp)
        let lo = ev(x.args[0], row, grp)
        let hi = ev(x.args[1], row, grp)
        let res = and3(cmp3(">=", a, lo), cmp3("<=", a, hi))
        if x.flag { res = not3(res) }
        return res
    }
    if k == "like" {
        let a = ev(x.l, row, grp)
        let pt = ev(x.r, row, grp)
        if a.k == 0 or pt.k == 0 { return nul() }
        let m = like_match(a.s, pt.s)
        if x.flag { m = not m }
        return tv(m)
    }
    if k == "case" {
        let npairs = len(x.args) // 2
        for ci in range(npairs) {
            let cv = ev(x.args[2 * ci], row, grp)
            if truthy(cv) { return ev(x.args[2 * ci + 1], row, grp) }
        }
        if x.flag { return ev(x.args[len(x.args) - 1], row, grp) }
        return nul()
    }
    if k == "agg" {
        if x.t == "count*" { return V(1, len(grp), "") }
        let emptyg: [[V]] = []
        let vals: [V] = []
        let seen: {str} = set()
        for gr in grp {
            let v = ev(x.l, gr, emptyg)
            if v.k != 0 {
                let keep = true
                if x.flag {
                    let key = enc(v)
                    if key in seen {
                        keep = false
                    } else {
                        seen.add(key)
                    }
                }
                if keep { vals.append(v) }
            }
        }
        let cnt = 0
        let total = 0
        let best = nul()
        for v in vals {
            cnt += 1
            total += v.n
            if best.k == 0 or (x.t == "min" and cmp_val(v, best) < 0) or (x.t == "max" and cmp_val(v, best) > 0) {
                best = v
            }
        }
        if x.t == "count" { return V(1, cnt, "") }
        if x.t == "sum" {
            if cnt == 0 { return nul() }
            return V(1, total, "")
        }
        return best
    }
    return nul()
}

fn enc(v: V) -> str {
    if v.k == 0 { return "N;" }
    if v.k == 1 { return "I" + str(v.n) + ";" }
    if v.k == 2 { return "S" + str(len(v.s)) + ":" + v.s }
    return "B" + str(v.n) + ";"
}

fn show(v: V) -> str {
    if v.k == 0 { return "NULL" }
    if v.k == 1 { return str(v.n) }
    if v.k == 2 { return v.s }
    if v.n == 1 { return "true" }
    return "false"
}

fn cmp_keys(ka: [V], kb: [V], dirs: [bool]) -> int {
    let i = 0
    while i < len(ka) {
        let c = cmp_val(ka[i], kb[i])
        if c != 0 {
            if dirs[i] { return 0 - c }
            return c
        }
        i += 1
    }
    return 0
}

fn msort(ids: [int], kvs: [[V]], dirs: [bool]) -> [int] {
    let n = len(ids)
    if n <= 1 { return ids }
    let mid = n // 2
    let left = msort(ids[0:mid], kvs, dirs)
    let right = msort(ids[mid:n], kvs, dirs)
    let out: [int] = []
    let i = 0
    let j = 0
    while i < len(left) and j < len(right) {
        if cmp_keys(kvs[right[j]], kvs[left[i]], dirs) < 0 {
            out.append(right[j])
            j += 1
        } else {
            out.append(left[i])
            i += 1
        }
    }
    while i < len(left) {
        out.append(left[i])
        i += 1
    }
    while j < len(right) {
        out.append(right[j])
        j += 1
    }
    return out
}

fn execute(q: Q, tabs: [Table]) -> [[V]] {
    let emptyg: [[V]] = []
    let nsrc = len(q.srcs)
    let cur: [[V]] = []
    let t0 = tabs[q.tidx[0]]
    for tr in t0.rows {
        cur.append(tr)
    }
    for k in range(1, nsrc) {
        let src = q.srcs[k]
        let tb = tabs[q.tidx[k]]
        let width = len(tb.cols)
        let nxt: [[V]] = []
        for r in cur {
            let matched = false
            for tr in tb.rows {
                let comb = r + tr
                if truthy(ev(src.onnode, comb, emptyg)) {
                    nxt.append(comb)
                    matched = true
                }
            }
            if not matched and src.isleft {
                let comb = r.copy()
                for z in range(width) {
                    comb.append(nul())
                }
                nxt.append(comb)
            }
        }
        cur = nxt
    }
    if q.wh >= 0 {
        let filt: [[V]] = []
        for r in cur {
            if truthy(ev(q.wh, r, emptyg)) { filt.append(r) }
        }
        cur = filt
    }
    let gidx: [int] = []
    for gi in q.grp {
        gidx.append(NODES[gi].n)
    }
    let outs: [[V]] = []
    let kvs: [[V]] = []
    if q.grouped {
        let groups: [[[V]]] = []
        if len(gidx) == 0 {
            groups.append(cur)
        } else {
            let index: {str: int} = {}
            for r in cur {
                let key = ""
                for ci in gidx {
                    key = key + enc(r[ci])
                }
                if key in index {
                    groups[index[key]].append(r)
                } else {
                    index[key] = len(groups)
                    groups.append([r])
                }
            }
        }
        for g in groups {
            let first: [V] = []
            if len(g) > 0 { first = g[0] }
            if q.hav >= 0 {
                if not truthy(ev(q.hav, first, g)) { continue }
            }
            let o: [V] = []
            for it in q.items {
                o.append(ev(it, first, g))
            }
            let kv: [V] = []
            for kk in q.keys {
                kv.append(ev(kk, first, g))
            }
            outs.append(o)
            kvs.append(kv)
        }
    } else {
        for r in cur {
            if q.star {
                outs.append(r)
            } else {
                let o: [V] = []
                for it in q.items {
                    o.append(ev(it, r, emptyg))
                }
                outs.append(o)
            }
            let kv: [V] = []
            for kk in q.keys {
                kv.append(ev(kk, r, emptyg))
            }
            kvs.append(kv)
        }
    }
    if q.distinct {
        let seen: {str} = set()
        let o2: [[V]] = []
        let k2: [[V]] = []
        for i in range(len(outs)) {
            let key = ""
            for v in outs[i] {
                key = key + enc(v)
            }
            if key in seen { continue }
            seen.add(key)
            o2.append(outs[i])
            k2.append(kvs[i])
        }
        outs = o2
        kvs = k2
    }
    if len(q.keys) > 0 {
        let ids: [int] = []
        for i in range(len(outs)) {
            ids.append(i)
        }
        let order = msort(ids, kvs, q.kdesc)
        let o3: [[V]] = []
        for i in order {
            o3.append(outs[i])
        }
        outs = o3
    }
    let start = q.offset
    if start > len(outs) { start = len(outs) }
    let stop = len(outs)
    if q.limit >= 0 and start + q.limit < stop { stop = start + q.limit }
    return outs[start:stop]
}

fn run_query(q: Q, tabs: [Table], tmap: {str: int}) -> [str] {
    let out: [str] = []
    let err = analyze(q, tabs, tmap)
    if err != "" {
        out.append(err)
        return out
    }
    let rows = execute(q, tabs)
    let names: [str] = []
    if q.star {
        for i in range(len(q.srcs)) {
            for c in tabs[q.tidx[i]].cols {
                names.append(c)
            }
        }
    } else {
        for i in range(len(q.items)) {
            let nd = q.items[i]
            if q.aliases[i] != "" {
                names.append(q.aliases[i])
            } elif NODES[nd].kind == "col" {
                names.append(NODES[nd].t)
            } else {
                names.append("?")
            }
        }
    }
    out.append("|".join(names))
    for r in rows {
        let vals: [str] = []
        for v in r {
            vals.append(show(v))
        }
        out.append("|".join(vals))
    }
    out.append("(" + str(len(rows)) + " rows)")
    return out
}

fn main() {
    let lines = read_lines()
    let tabs: [Table] = []
    let tmap: {str: int} = {}
    let qs: [str] = []
    let n = len(lines)
    let i = 0
    while i < n {
        let hdr = lines[i].split()
        if len(hdr) > 0 and hdr[0] == "table" {
            let tn = hdr[1]
            let nrows = int(hdr[2])
            let cparts = lines[i + 1].split()
            let cols: [str] = []
            let types: [str] = []
            for cp in cparts {
                let nt = cp.split(":")
                cols.append(nt[0])
                types.append(nt[1])
            }
            let rows: [[V]] = []
            for j in range(nrows) {
                let vals = lines[i + 2 + j].split("|")
                let row: [V] = []
                for c in range(len(cols)) {
                    let sv = ""
                    if c < len(vals) { sv = vals[c] }
                    if sv == "" {
                        row.append(nul())
                    } elif types[c] == "int" {
                        row.append(V(1, int(sv), ""))
                    } else {
                        row.append(V(2, 0, sv))
                    }
                }
                rows.append(row)
            }
            tmap[tn] = len(tabs)
            tabs.append(Table(name=tn, cols=cols, types=types, rows=rows))
            i = i + 2 + nrows
        } elif len(hdr) > 0 {
            qs.append(lines[i].strip())
            i += 1
        } else {
            i += 1
        }
    }
    let qn = 0
    for ql in qs {
        qn += 1
        print("query " + str(qn))
        NODES.clear()
        COLREFS.clear()
        let p = P(toks=tokenize(ql), pos=0, onlim=-1)
        let q = parse_query(p)
        for o in run_query(q, tabs, tmap) {
            print(o)
        }
    }
}
```