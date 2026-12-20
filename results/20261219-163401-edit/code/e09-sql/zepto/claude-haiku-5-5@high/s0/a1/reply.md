This change adds `CASE` expressions and `DISTINCT` inside `COUNT`, `SUM`, `MIN` and `MAX`. `CASE` is parsed into a chain of `K_CASE` nodes, each holding one `WHEN`, and the `ELSE` branch is stored in its `c` field (`-1` means NULL). Aggregates get a `dist` flag, and evaluation skips repeated non-NULL values using the existing `keyof` encoding. I have not compiled or run this.

```zepto
# Query engine: tables from stdin, then one SQL-like query per line.

enum Val { VNull, VInt(n: int), VText(s: str) }

struct Table { name: str, cols: [str], isint: [bool], rows: [[Val]] }

struct Tok { kind: int, text: str, up: str = "" }

struct Node {
    kind: int
    op: str = ""
    a: int = -1
    b: int = -1
    c: int = -1
    num: int = 0
    txt: str = ""
    chk: bool = false
    dist: bool = false
}

struct Src {
    tname: str
    alias: str
    isleft: bool = false
    onn: int = -1
    tab: int = -1
}

struct Item { node: int = -1, alias: str = "", star: bool = false }

struct Key { node: int, isdesc: bool = false }

struct Out { node: int, name: str }

struct ORow { vals: [Val], keyv: [Val] }

struct P {
    toks: [Tok]
    tabs: [Table]
    pos: int = 0
    nodes: [Node] = []
    srcs: [Src] = []
    its: [Item] = []
    dist: bool = false
    wh: int = -1
    gcols: [int] = []
    hv: int = -1
    okeys: [Key] = []
    lim: int = -1
    off: int = 0
    scope: int = -1
    chk_on: bool = false
    aggdepth: int = 0
    hasagg: bool = false
}

let KWS: {str} = {"SELECT", "DISTINCT", "FROM", "JOIN", "LEFT", "ON", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "LIMIT", "OFFSET", "AS", "ASC", "DESC", "AND", "OR", "NOT", "IS", "NULL", "IN", "BETWEEN", "LIKE", "COUNT", "SUM", "MIN", "MAX", "CASE", "WHEN", "THEN", "ELSE", "END"}
let CMPOPS: {str} = {"=", "<>", "<", "<=", ">", ">="}

let K_LIT_NULL = 0
let K_LIT_INT = 1
let K_LIT_STR = 2
let K_COL = 3
let K_NEG = 4
let K_ARITH = 5
let K_CMP = 6
let K_AND = 7
let K_OR = 8
let K_NOT = 9
let K_ISNULL = 10
let K_LIKE = 11
let K_AGG = 12
let K_CASE = 13

fn tokenize(src: str) -> [Tok] {
    let toks: [Tok] = []
    let i = 0
    let n = len(src)
    while i < n {
        let c = src[i]
        if c == " " or c == "\t" or c == "\r" {
            i += 1
        } elif c.isalpha() or c == "_" {
            let j = i
            while j < n and (src[j].isalnum() or src[j] == "_") {
                j += 1
            }
            let w = src[i:j]
            toks.append(Tok(kind=0, text=w, up=w.upper()))
            i = j
        } elif c.isdigit() {
            let j = i
            while j < n and src[j].isdigit() {
                j += 1
            }
            toks.append(Tok(kind=1, text=src[i:j]))
            i = j
        } elif c == "'" {
            let buf = ""
            let j = i + 1
            let done = false
            while not done {
                if src[j] == "'" {
                    if j + 1 < n and src[j + 1] == "'" {
                        buf += "'"
                        j += 2
                    } else {
                        j += 1
                        done = true
                    }
                } else {
                    buf += src[j]
                    j += 1
                }
            }
            toks.append(Tok(kind=2, text=buf))
            i = j
        } else {
            let two = ""
            if i + 1 < n { two = src[i:i + 2] }
            if two == "<=" or two == ">=" or two == "<>" {
                toks.append(Tok(kind=3, text=two))
                i += 2
            } else {
                toks.append(Tok(kind=3, text=c))
                i += 1
            }
        }
    }
    toks.append(Tok(kind=4, text=""))
    return toks
}

fn is_kw(t: Tok, w: str) -> bool {
    return t.kind == 0 and t.up == w
}

fn is_p(t: Tok, sym: str) -> bool {
    return t.kind == 3 and t.text == sym
}

fn is_name(t: Tok) -> bool {
    return t.kind == 0 and not (t.up in KWS)
}

fn cur(p: P) -> Tok {
    return p.toks[p.pos]
}

fn ahead(p: P, k: int) -> Tok {
    let j = p.pos + k
    if j >= len(p.toks) { return p.toks[len(p.toks) - 1] }
    return p.toks[j]
}

fn addnode(p: P, nd: Node) -> int {
    p.nodes.append(nd)
    return len(p.nodes) - 1
}

fn wrap_neg(p: P, x: int, neg: bool) -> int {
    if neg { return addnode(p, Node(kind=K_NOT, a=x)) }
    return x
}

fn parse_expr(p: P) -> int {
    let l = parse_conj(p)
    while is_kw(cur(p), "OR") {
        p.pos += 1
        let r = parse_conj(p)
        l = addnode(p, Node(kind=K_OR, a=l, b=r))
    }
    return l
}

fn parse_conj(p: P) -> int {
    let l = parse_neg(p)
    while is_kw(cur(p), "AND") {
        p.pos += 1
        let r = parse_neg(p)
        l = addnode(p, Node(kind=K_AND, a=l, b=r))
    }
    return l
}

fn parse_neg(p: P) -> int {
    if is_kw(cur(p), "NOT") {
        p.pos += 1
        let a = parse_neg(p)
        return addnode(p, Node(kind=K_NOT, a=a))
    }
    return parse_pred(p)
}

fn parse_pred(p: P) -> int {
    let l = parse_sum(p)
    let t = cur(p)
    if t.kind == 3 and (t.text in CMPOPS) {
        p.pos += 1
        let r = parse_sum(p)
        return addnode(p, Node(kind=K_CMP, op=t.text, a=l, b=r))
    }
    if is_kw(t, "IS") {
        p.pos += 1
        let op = "isnull"
        if is_kw(cur(p), "NOT") {
            p.pos += 1
            op = "notnull"
        }
        p.pos += 1
        return addnode(p, Node(kind=K_ISNULL, op=op, a=l))
    }
    let neg = false
    let t2 = t
    if is_kw(t, "NOT") {
        neg = true
        p.pos += 1
        t2 = cur(p)
    }
    if is_kw(t2, "IN") {
        p.pos += 1
        p.pos += 1
        let first = parse_sum(p)
        let res = addnode(p, Node(kind=K_CMP, op="=", a=l, b=first))
        while is_p(cur(p), ",") {
            p.pos += 1
            let x = parse_sum(p)
            let cm = addnode(p, Node(kind=K_CMP, op="=", a=l, b=x))
            res = addnode(p, Node(kind=K_OR, a=res, b=cm))
        }
        p.pos += 1
        return wrap_neg(p, res, neg)
    }
    if is_kw(t2, "BETWEEN") {
        p.pos += 1
        let lo = parse_sum(p)
        p.pos += 1
        let hi = parse_sum(p)
        let g1 = addnode(p, Node(kind=K_CMP, op=">=", a=l, b=lo))
        let g2 = addnode(p, Node(kind=K_CMP, op="<=", a=l, b=hi))
        let res2 = addnode(p, Node(kind=K_AND, a=g1, b=g2))
        return wrap_neg(p, res2, neg)
    }
    if is_kw(t2, "LIKE") {
        p.pos += 1
        let pat = parse_sum(p)
        let res3 = addnode(p, Node(kind=K_LIKE, a=l, b=pat))
        return wrap_neg(p, res3, neg)
    }
    return l
}

fn parse_sum(p: P) -> int {
    let l = parse_product(p)
    while is_p(cur(p), "+") or is_p(cur(p), "-") {
        let op = cur(p).text
        p.pos += 1
        let r = parse_product(p)
        l = addnode(p, Node(kind=K_ARITH, op=op, a=l, b=r))
    }
    return l
}

fn parse_product(p: P) -> int {
    let l = parse_factor(p)
    while is_p(cur(p), "*") {
        p.pos += 1
        let r = parse_factor(p)
        l = addnode(p, Node(kind=K_ARITH, op="*", a=l, b=r))
    }
    return l
}

fn parse_case(p: P) -> int {
    p.pos += 1
    let conds: [int] = []
    let vals: [int] = []
    while is_kw(cur(p), "WHEN") {
        p.pos += 1
        let c = parse_expr(p)
        p.pos += 1
        let v = parse_sum(p)
        conds.append(c)
        vals.append(v)
    }
    let els = -1
    if is_kw(cur(p), "ELSE") {
        p.pos += 1
        els = parse_sum(p)
    }
    p.pos += 1
    let i = len(conds) - 1
    while i >= 0 {
        els = addnode(p, Node(kind=K_CASE, a=conds[i], b=vals[i], c=els))
        i -= 1
    }
    return els
}

fn parse_factor(p: P) -> int {
    let t = cur(p)
    if is_p(t, "-") {
        p.pos += 1
        let a = parse_factor(p)
        return addnode(p, Node(kind=K_NEG, a=a))
    }
    if t.kind == 1 {
        p.pos += 1
        return addnode(p, Node(kind=K_LIT_INT, num=int(t.text)))
    }
    if t.kind == 2 {
        p.pos += 1
        return addnode(p, Node(kind=K_LIT_STR, txt=t.text))
    }
    if is_kw(t, "NULL") {
        p.pos += 1
        return addnode(p, Node(kind=K_LIT_NULL))
    }
    if is_p(t, "(") {
        p.pos += 1
        let e = parse_expr(p)
        p.pos += 1
        return e
    }
    if is_kw(t, "CASE") {
        return parse_case(p)
    }
    if t.kind == 0 and (t.up == "COUNT" or t.up == "SUM" or t.up == "MIN" or t.up == "MAX") {
        return parse_agg(p)
    }
    return parse_colref(p)
}

fn parse_agg(p: P) -> int {
    let name = cur(p).up
    p.pos += 2
    p.hasagg = true
    if name == "COUNT" and is_p(cur(p), "*") {
        p.pos += 2
        return addnode(p, Node(kind=K_AGG, op="count*"))
    }
    let isd = false
    if is_kw(cur(p), "DISTINCT") {
        isd = true
        p.pos += 1
    }
    p.aggdepth += 1
    let a = parse_expr(p)
    p.aggdepth -= 1
    p.pos += 1
    let op = "count"
    if name == "SUM" {
        op = "sum"
    } elif name == "MIN" {
        op = "min"
    } elif name == "MAX" {
        op = "max"
    }
    return addnode(p, Node(kind=K_AGG, op=op, a=a, dist=isd))
}

fn parse_colref(p: P) -> int {
    let t = cur(p)
    p.pos += 1
    let qual = ""
    let name = t.text
    if is_p(cur(p), ".") {
        p.pos += 1
        qual = name
        name = cur(p).text
        p.pos += 1
    }
    let ok = (p.chk_on and p.aggdepth == 0)
    return addnode(p, Node(kind=K_COL, op=qual, txt=name, c=p.scope, chk=ok))
}

fn parse_source(p: P) {
    let name = cur(p).text
    p.pos += 1
    let al = name
    if is_kw(cur(p), "AS") {
        p.pos += 1
        al = cur(p).text
        p.pos += 1
    } elif is_name(cur(p)) {
        al = cur(p).text
        p.pos += 1
    }
    p.srcs.append(Src(tname=name, alias=al))
}

fn find_alias(p: P, nm: str) -> int {
    for i in range(len(p.its)) {
        if p.its[i].alias == nm and nm != "" { return i }
    }
    return -1
}

fn parse_query(p: P) {
    p.pos += 1
    if is_kw(cur(p), "DISTINCT") {
        p.dist = true
        p.pos += 1
    }
    if is_p(cur(p), "*") {
        p.pos += 1
        p.its.append(Item(star=true))
    } else {
        p.chk_on = true
        let more = true
        while more {
            let e = parse_expr(p)
            let al = ""
            if is_kw(cur(p), "AS") {
                p.pos += 1
                al = cur(p).text
                p.pos += 1
            }
            p.its.append(Item(node=e, alias=al))
            if is_p(cur(p), ",") {
                p.pos += 1
            } else {
                more = false
            }
        }
        p.chk_on = false
    }
    p.pos += 1
    parse_source(p)
    while is_kw(cur(p), "JOIN") or is_kw(cur(p), "LEFT") {
        let isl = false
        if is_kw(cur(p), "LEFT") {
            isl = true
            p.pos += 1
        }
        p.pos += 1
        parse_source(p)
        let k = len(p.srcs) - 1
        p.pos += 1
        p.scope = k
        let onx = parse_expr(p)
        p.scope = -1
        let sr = p.srcs[k]
        sr.isleft = isl
        sr.onn = onx
    }
    if is_kw(cur(p), "WHERE") {
        p.pos += 1
        p.wh = parse_expr(p)
    }
    if is_kw(cur(p), "GROUP") {
        p.pos += 2
        let more = true
        while more {
            let g = parse_colref(p)
            p.gcols.append(g)
            if is_p(cur(p), ",") {
                p.pos += 1
            } else {
                more = false
            }
        }
    }
    if is_kw(cur(p), "HAVING") {
        p.pos += 1
        p.chk_on = true
        p.hv = parse_expr(p)
        p.chk_on = false
    }
    if is_kw(cur(p), "ORDER") {
        p.pos += 2
        p.chk_on = true
        let more = true
        while more {
            let t = cur(p)
            let nx = ahead(p, 1)
            let ai = find_alias(p, t.text)
            let nd = -1
            if is_name(t) and ai >= 0 and (is_kw(nx, "ASC") or is_kw(nx, "DESC") or is_p(nx, ",") or is_kw(nx, "LIMIT") or nx.kind == 4) {
                p.pos += 1
                nd = p.its[ai].node
            } else {
                nd = parse_expr(p)
            }
            let isd = false
            if is_kw(cur(p), "DESC") {
                isd = true
                p.pos += 1
            } elif is_kw(cur(p), "ASC") {
                p.pos += 1
            }
            p.okeys.append(Key(node=nd, isdesc=isd))
            if is_p(cur(p), ",") {
                p.pos += 1
            } else {
                more = false
            }
        }
        p.chk_on = false
    }
    if is_kw(cur(p), "LIMIT") {
        p.pos += 1
        p.lim = int(cur(p).text)
        p.pos += 1
        if is_kw(cur(p), "OFFSET") {
            p.pos += 1
            p.off = int(cur(p).text)
            p.pos += 1
        }
    }
}

fn find_table(tabs: [Table], nm: str) -> int {
    for i in range(len(tabs)) {
        if tabs[i].name == nm { return i }
    }
    return -1
}

fn colindex(p: P, s: int, nm: str) -> int {
    let t = p.tabs[p.srcs[s].tab]
    for c in range(len(t.cols)) {
        if t.cols[c] == nm { return c }
    }
    return -1
}

fn colname(nd: Node) -> str {
    if nd.op != "" { return nd.op + "." + nd.txt }
    return nd.txt
}

fn resolve(p: P, idx: int) -> str {
    let nd = p.nodes[idx]
    let kn = len(p.srcs)
    if nd.c >= 0 { kn = nd.c + 1 }
    let xname = colname(nd)
    if nd.op != "" {
        for s in range(kn) {
            if p.srcs[s].alias == nd.op {
                let c = colindex(p, s, nd.txt)
                if c < 0 { return "error: unknown column " + xname }
                nd.a = s
                nd.b = c
                return ""
            }
        }
        return "error: unknown column " + xname
    }
    let cnt = 0
    let fs = -1
    let fc = -1
    for s in range(kn) {
        let c = colindex(p, s, nd.txt)
        if c >= 0 {
            cnt += 1
            fs = s
            fc = c
        }
    }
    if cnt == 0 { return "error: unknown column " + xname }
    if cnt > 1 { return "error: ambiguous column " + xname }
    nd.a = fs
    nd.b = fc
    return ""
}

fn keyof(v: Val) -> str {
    return match v {
        VNull => "N"
        VInt(n) => "I" + str(n) + ";"
        VText(s) => "T" + str(len(s)) + ":" + s
    }
}

fn vstr(v: Val) -> str {
    return match v {
        VNull => "NULL"
        VInt(n) => str(n)
        VText(s) => s
    }
}

fn isnull(v: Val) -> bool {
    return match v {
        VNull => true
        _ => false
    }
}

fn ival(v: Val) -> int {
    return match v {
        VInt(n) => n
        _ => 0
    }
}

fn stext(v: Val) -> str {
    return match v {
        VText(s) => s
        _ => ""
    }
}

fn rank_of(v: Val) -> int {
    return match v {
        VNull => 0
        VInt(n) => 1
        VText(s) => 2
    }
}

fn cmp_val(a: Val, b: Val) -> int {
    let ra = rank_of(a)
    let rb = rank_of(b)
    if ra < rb { return -1 }
    if ra > rb { return 1 }
    if ra == 1 {
        let x = ival(a)
        let y = ival(b)
        if x < y { return -1 }
        if x > y { return 1 }
        return 0
    }
    if ra == 2 {
        let x2 = stext(a)
        let y2 = stext(b)
        if x2 < y2 { return -1 }
        if x2 > y2 { return 1 }
    }
    return 0
}

fn tv(v: Val) -> int {
    if isnull(v) { return 2 }
    if ival(v) != 0 { return 1 }
    return 0
}

fn bv(b: bool) -> Val {
    if b { return VInt(1) }
    return VInt(0)
}

fn like_match(s: str, pat: str) -> bool {
    let i = 0
    let j = 0
    let star = -1
    let mark = 0
    let ns = len(s)
    let np = len(pat)
    while i < ns {
        if j < np and pat[j] == "%" {
            star = j
            mark = i
            j += 1
        } elif j < np and (pat[j] == "_" or pat[j] == s[i]) {
            i += 1
            j += 1
        } elif star >= 0 {
            j = star + 1
            mark += 1
            i = mark
        } else {
            return false
        }
    }
    while j < np and pat[j] == "%" {
        j += 1
    }
    return j == np
}

fn ev(p: P, n: int, combo: [int], grp: [[int]]) -> Val {
    let nd = p.nodes[n]
    let k = nd.kind
    if k == K_LIT_NULL { return VNull }
    if k == K_LIT_INT { return VInt(nd.num) }
    if k == K_LIT_STR { return VText(nd.txt) }
    if k == K_COL {
        let r = combo[nd.a]
        if r < 0 { return VNull }
        return p.tabs[p.srcs[nd.a].tab].rows[r][nd.b]
    }
    if k == K_NEG {
        let v = ev(p, nd.a, combo, grp)
        return match v {
            VInt(x) => VInt(-x)
            _ => VNull
        }
    }
    if k == K_ARITH {
        let x = ev(p, nd.a, combo, grp)
        let y = ev(p, nd.b, combo, grp)
        if isnull(x) or isnull(y) { return VNull }
        let i1 = ival(x)
        let j1 = ival(y)
        if nd.op == "+" { return VInt(i1 + j1) }
        if nd.op == "-" { return VInt(i1 - j1) }
        return VInt(i1 * j1)
    }
    if k == K_CMP {
        let x = ev(p, nd.a, combo, grp)
        let y = ev(p, nd.b, combo, grp)
        if isnull(x) or isnull(y) { return VNull }
        let c = cmp_val(x, y)
        let r = false
        if nd.op == "=" {
            r = (c == 0)
        } elif nd.op == "<>" {
            r = (c != 0)
        } elif nd.op == "<" {
            r = (c < 0)
        } elif nd.op == "<=" {
            r = (c <= 0)
        } elif nd.op == ">" {
            r = (c > 0)
        } else {
            r = (c >= 0)
        }
        return bv(r)
    }
    if k == K_AND {
        let x = tv(ev(p, nd.a, combo, grp))
        let y = tv(ev(p, nd.b, combo, grp))
        if x == 0 or y == 0 { return VInt(0) }
        if x == 2 or y == 2 { return VNull }
        return VInt(1)
    }
    if k == K_OR {
        let x = tv(ev(p, nd.a, combo, grp))
        let y = tv(ev(p, nd.b, combo, grp))
        if x == 1 or y == 1 { return VInt(1) }
        if x == 2 or y == 2 { return VNull }
        return VInt(0)
    }
    if k == K_NOT {
        let x = tv(ev(p, nd.a, combo, grp))
        if x == 2 { return VNull }
        if x == 1 { return VInt(0) }
        return VInt(1)
    }
    if k == K_ISNULL {
        let z = isnull(ev(p, nd.a, combo, grp))
        if nd.op == "notnull" { z = not z }
        return bv(z)
    }
    if k == K_LIKE {
        let x = ev(p, nd.a, combo, grp)
        let y = ev(p, nd.b, combo, grp)
        if isnull(x) or isnull(y) { return VNull }
        return bv(like_match(stext(x), stext(y)))
    }
    if k == K_CASE {
        let cv = tv(ev(p, nd.a, combo, grp))
        if cv == 1 { return ev(p, nd.b, combo, grp) }
        if nd.c < 0 { return VNull }
        return ev(p, nd.c, combo, grp)
    }
    if k == K_AGG {
        if nd.op == "count*" { return VInt(len(grp)) }
        let cnt = 0
        let total = 0
        let best = VNull
        let seen: {str: bool} = {}
        for g in grp {
            let v = ev(p, nd.a, g, [])
            if isnull(v) { continue }
            if nd.dist {
                let kk = keyof(v)
                if kk in seen { continue }
                seen[kk] = true
            }
            cnt += 1
            if nd.op == "sum" {
                total += ival(v)
            } elif nd.op == "min" {
                if cnt == 1 or cmp_val(v, best) < 0 { best = v }
            } elif nd.op == "max" {
                if cnt == 1 or cmp_val(v, best) > 0 { best = v }
            }
        }
        if nd.op == "count" { return VInt(cnt) }
        if nd.op == "sum" {
            if cnt == 0 { return VNull }
            return VInt(total)
        }
        return best
    }
    return VNull
}

fn cmp_rows(a: ORow, b: ORow, descs: [bool]) -> int {
    for i in range(len(descs)) {
        let c = cmp_val(a.keyv[i], b.keyv[i])
        if c != 0 {
            if descs[i] { return -c }
            return c
        }
    }
    return 0
}

fn merge_sort(xs: [ORow], descs: [bool]) -> [ORow] {
    if len(xs) <= 1 { return xs }
    let mid = len(xs) // 2
    let left = merge_sort(xs[0:mid], descs)
    let right = merge_sort(xs[mid:], descs)
    let out: [ORow] = []
    let i = 0
    let j = 0
    while i < len(left) and j < len(right) {
        if cmp_rows(right[j], left[i], descs) < 0 {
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

fn run_query(tabs: [Table], text: str, qn: int) {
    print(f"query {qn}")
    let p = P(toks=tokenize(text), tabs=tabs)
    parse_query(p)
    for s in range(len(p.srcs)) {
        let sr = p.srcs[s]
        let ti = find_table(tabs, sr.tname)
        if ti < 0 {
            print("error: unknown table " + sr.tname)
            return
        }
        sr.tab = ti
    }
    for i in range(len(p.nodes)) {
        if p.nodes[i].kind == K_COL {
            let e = resolve(p, i)
            if e != "" {
                print(e)
                return
            }
        }
    }
    let grouped = len(p.gcols) > 0 or p.hv >= 0 or p.hasagg
    if grouped {
        for i in range(len(p.nodes)) {
            let nd = p.nodes[i]
            if nd.kind == K_COL and nd.chk {
                let ing = false
                for g in p.gcols {
                    let gn = p.nodes[g]
                    if gn.a == nd.a and gn.b == nd.b { ing = true }
                }
                if not ing {
                    print("error: column " + colname(nd) + " is not grouped")
                    return
                }
            }
        }
    }
    let outs: [Out] = []
    for item in p.its {
        if item.star {
            for s in range(len(p.srcs)) {
                let t = p.tabs[p.srcs[s].tab]
                for c in range(len(t.cols)) {
                    let ni = addnode(p, Node(kind=K_COL, txt=t.cols[c], a=s, b=c))
                    outs.append(Out(node=ni, name=t.cols[c]))
                }
            }
        } else {
            let nd = p.nodes[item.node]
            let nm = "?"
            if item.alias != "" {
                nm = item.alias
            } elif nd.kind == K_COL {
                nm = nd.txt
            }
            outs.append(Out(node=item.node, name=nm))
        }
    }
    let nsrc = len(p.srcs)
    let nullc: [int] = []
    for s in range(nsrc) {
        nullc.append(-1)
    }
    let combos: [[int]] = []
    let t0 = p.tabs[p.srcs[0].tab]
    for r in range(len(t0.rows)) {
        combos.append([r])
    }
    for k in range(1, nsrc) {
        let sr = p.srcs[k]
        let tk = p.tabs[sr.tab]
        let nc: [[int]] = []
        for cb in combos {
            let matched = false
            for r in range(len(tk.rows)) {
                let c2 = cb + [r]
                if tv(ev(p, sr.onn, c2, [])) == 1 {
                    nc.append(c2)
                    matched = true
                }
            }
            if sr.isleft and not matched { nc.append(cb + [-1]) }
        }
        combos = nc
    }
    if p.wh >= 0 {
        let fl: [[int]] = []
        for cb in combos {
            if tv(ev(p, p.wh, cb, [])) == 1 { fl.append(cb) }
        }
        combos = fl
    }
    let rep_list: [[int]] = []
    let grp_list: [[[int]]] = []
    if grouped {
        let gi: {str: int} = {}
        let groups: [[[int]]] = []
        if len(p.gcols) == 0 {
            groups.append(combos)
        } else {
            for cb in combos {
                let key = ""
                for g in p.gcols {
                    key += keyof(ev(p, g, cb, []))
                }
                if key in gi {
                    groups[gi[key]].append(cb)
                } else {
                    gi[key] = len(groups)
                    groups.append([cb])
                }
            }
        }
        for g in groups {
            let rep = nullc
            if len(g) > 0 { rep = g[0] }
            if p.hv >= 0 and tv(ev(p, p.hv, rep, g)) != 1 { continue }
            rep_list.append(rep)
            grp_list.append(g)
        }
    } else {
        for cb in combos {
            rep_list.append(cb)
            grp_list.append([])
        }
    }
    let orows: [ORow] = []
    for i in range(len(rep_list)) {
        let rep = rep_list[i]
        let g = grp_list[i]
        let vals: [Val] = []
        for o in outs {
            vals.append(ev(p, o.node, rep, g))
        }
        let kv: [Val] = []
        for kk in p.okeys {
            kv.append(ev(p, kk.node, rep, g))
        }
        orows.append(ORow(vals=vals, keyv=kv))
    }
    if p.dist {
        let seen: {str: bool} = {}
        let uniq: [ORow] = []
        for r in orows {
            let kstr = ""
            for v in r.vals {
                kstr += keyof(v)
            }
            if kstr in seen { continue }
            seen[kstr] = true
            uniq.append(r)
        }
        orows = uniq
    }
    if len(p.okeys) > 0 {
        let descs: [bool] = []
        for kk in p.okeys {
            descs.append(kk.isdesc)
        }
        orows = merge_sort(orows, descs)
    }
    let res: [ORow] = []
    let idx = 0
    for r in orows {
        if idx >= p.off {
            if p.lim < 0 or len(res) < p.lim { res.append(r) }
        }
        idx += 1
    }
    let names: [str] = []
    for o in outs {
        names.append(o.name)
    }
    print("|".join(names))
    for r in res {
        let parts: [str] = []
        for v in r.vals {
            parts.append(vstr(v))
        }
        print("|".join(parts))
    }
    print(f"({len(res)} rows)")
}

fn main() {
    let lines = read_lines()
    let tabs: [Table] = []
    let i = 0
    let qn = 0
    while i < len(lines) {
        let ln = lines[i]
        if ln.startswith("table ") {
            let hd = ln.split()
            let nrows = int(hd[2])
            let cols: [str] = []
            let isint: [bool] = []
            for cd in lines[i + 1].split() {
                let pr = cd.split(":")
                cols.append(pr[0])
                isint.append(pr[1] == "int")
            }
            let rows: [[Val]] = []
            for j in range(nrows) {
                let fields = lines[i + 2 + j].split("|")
                let row: [Val] = []
                for c in range(len(cols)) {
                    let fv = fields[c]
                    if fv == "" {
                        row.append(VNull)
                    } elif isint[c] {
                        row.append(VInt(int(fv)))
                    } else {
                        row.append(VText(fv))
                    }
                }
                rows.append(row)
            }
            tabs.append(Table(name=hd[1], cols=cols, isint=isint, rows=rows))
            i = i + 2 + nrows
        } else {
            if ln.strip() != "" {
                qn += 1
                run_query(tabs, ln, qn)
            }
            i += 1
        }
    }
}
```