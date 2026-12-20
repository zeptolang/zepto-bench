The change adds a truth-value kind across input, comparisons, arithmetic, `&`, `IF`, the aggregates and the new `NOT` function. I haven't compiled or run it. I traced the change request's example by hand and the expected output matches.

```zepto
# Spreadsheet core: cells, formulas, references that follow inserts, deletes and copies.

let KNUM = 0
let KSTR = 1
let KREF = 2
let KREFERR = 3
let KFUNC = 4
let KOP = 5
let KLP = 6
let KRP = 7
let KCOMMA = 8
let KCOLON = 9
let KBOOL = 10
let KEOF = -1

let CEMPTY = 0
let CNUM = 1
let CTEXT = 2
let CFORM = 3
let CBOOL = 4

let VE = 0
let VN = 1
let VT = 2
let VX = 3
let VB = 4

struct Tok {
    kind: int = -1
    text: str = ""
    col: int = 0
    row: int = 0
    cabs: bool = false
    rabs: bool = false
}

struct Cell {
    kind: int = 0
    num: int = 0
    text: str = ""
    toks: [Tok] = []
    stamp: int = 0
    idx: int = 0
    low: int = 0
    onstack: bool = false
    cyc: bool = false
    done: bool = false
    vk: int = 0
    vn: int = 0
    vs: str = ""
}

struct V { k: int = 0, n: int = 0, s: str = "" }

struct Sheet {
    grid: [[Cell]] = []
    qid: int = 0
    counter: int = 0
    stk: [Cell] = []
}

struct Ps { sh: Sheet, toks: [Tok] = [], pos: int = 0, ev: bool = true }

struct Agg {
    err: str = ""
    cnt: int = 0
    tot: int = 0
    mn: int = 0
    mx: int = 0
}

fn make_row() -> [Cell] {
    let r: [Cell] = []
    for i in range(26) {
        r.append(Cell())
    }
    return r
}

fn make_grid() -> [[Cell]] {
    let g: [[Cell]] = []
    for i in range(999) {
        g.append(make_row())
    }
    return g
}

fn referr() -> Tok {
    return Tok(kind=KREFERR, text="#REF!")
}

fn is_digit(ch: str) -> bool {
    return ch >= "0" and ch <= "9"
}

fn is_letter(ch: str) -> bool {
    return (ch >= "A" and ch <= "Z") or (ch >= "a" and ch <= "z")
}

fn is_word(ch: str) -> bool {
    return is_digit(ch) or is_letter(ch) or ch == "$"
}

fn classify_ref(w: str) -> Tok {
    let n = len(w)
    let i = 0
    let cabs = false
    let rabs = false
    if i < n and w[i] == "$" {
        cabs = true
        i += 1
    }
    if i >= n or not is_letter(w[i]) { return Tok(kind=KEOF) }
    let col = ord(w[i].upper()) - 65
    i += 1
    if i < n and w[i] == "$" {
        rabs = true
        i += 1
    }
    let rs = w[i:]
    if len(rs) == 0 or len(rs) > 3 or rs[0] == "0" { return Tok(kind=KEOF) }
    for ch in rs {
        if not is_digit(ch) { return Tok(kind=KEOF) }
    }
    let row = int(rs)
    if row > 999 { return Tok(kind=KEOF) }
    return Tok(kind=KREF, col=col, row=row, cabs=cabs, rabs=rabs)
}

fn classify_word(w: str) -> Tok {
    if is_digit(w[0]) {
        for ch in w {
            if not is_digit(ch) { fail("bad number") }
        }
        if len(w) > 15 { fail("number too long") }
        return Tok(kind=KNUM, text=w)
    }
    let r = classify_ref(w)
    if r.kind == KREF { return r }
    let u = w.upper()
    if u == "TRUE" or u == "FALSE" {
        return Tok(kind=KBOOL, text=u)
    }
    if u == "SUM" or u == "MIN" or u == "MAX" or u == "COUNT" or u == "IF" or u == "NOT" {
        return Tok(kind=KFUNC, text=u)
    }
    fail("bad word")
    return Tok()
}

fn tokenize(s: str) -> [Tok] {
    let out: [Tok] = []
    let n = len(s)
    let i = 0
    while i < n {
        let ch = s[i]
        if ch == " " {
            i += 1
        } elif ch == "\"" {
            let j = i + 1
            while j < n and s[j] != "\"" {
                j += 1
            }
            if j >= n { fail("unterminated string") }
            out.append(Tok(kind=KSTR, text=s[i:j + 1]))
            i = j + 1
        } elif is_word(ch) {
            let j = i
            while j < n and is_word(s[j]) {
                j += 1
            }
            out.append(classify_word(s[i:j]))
            i = j
        } elif ch == "#" {
            if s[i:i + 5] == "#REF!" {
                out.append(referr())
                i += 5
            } else {
                fail("bad hash")
            }
        } else {
            let two = s[i:i + 2]
            if two == "<>" or two == "<=" or two == ">=" {
                out.append(Tok(kind=KOP, text=two))
                i += 2
            } elif ch == "+" or ch == "-" or ch == "*" or ch == "/" or ch == "&" or ch == "=" or ch == "<" or ch == ">" {
                out.append(Tok(kind=KOP, text=ch))
                i += 1
            } elif ch == "(" {
                out.append(Tok(kind=KLP, text="("))
                i += 1
            } elif ch == ")" {
                out.append(Tok(kind=KRP, text=")"))
                i += 1
            } elif ch == "," {
                out.append(Tok(kind=KCOMMA, text=","))
                i += 1
            } elif ch == ":" {
                out.append(Tok(kind=KCOLON, text=":"))
                i += 1
            } else {
                fail("bad character")
            }
        }
    }
    return out
}

fn vnum(n: int) -> V {
    return V(k=VN, n=n)
}

fn vtext(s: str) -> V {
    return V(k=VT, s=s)
}

fn verr(s: str) -> V {
    return V(k=VX, s=s)
}

fn vbool(b: bool) -> V {
    if b { return V(k=VB, n=1) }
    return V(k=VB, n=0)
}

fn kind_at(p: Ps) -> int {
    if p.pos < len(p.toks) { return p.toks[p.pos].kind }
    return KEOF
}

fn op_is(p: Ps, s: str) -> bool {
    if p.pos < len(p.toks) {
        let t = p.toks[p.pos]
        return t.kind == KOP and t.text == s
    }
    return false
}

fn expect_kind(p: Ps, k: int) {
    if kind_at(p) != k { fail("bad formula") }
    p.pos += 1
}

fn v_text(v: V) -> str {
    if v.k == VN { return str(v.n) }
    if v.k == VT { return v.s }
    if v.k == VB {
        if v.n == 1 { return "TRUE" }
        return "FALSE"
    }
    return ""
}

fn arith_v(op: str, a: V, b: V) -> V {
    if a.k == VX { return a }
    if b.k == VX { return b }
    if a.k == VT or b.k == VT { return verr("#VALUE!") }
    let x = 0
    if a.k == VN or a.k == VB { x = a.n }
    let y = 0
    if b.k == VN or b.k == VB { y = b.n }
    if op == "+" { return vnum(x + y) }
    if op == "-" { return vnum(x - y) }
    if op == "*" { return vnum(x * y) }
    if y == 0 { return verr("#DIV/0!") }
    return vnum(trunc_div(x, y))
}

fn neg_v(a: V) -> V {
    if a.k == VX { return a }
    if a.k == VT { return verr("#VALUE!") }
    if a.k == VE { return vnum(0) }
    return vnum(-a.n)
}

fn concat_v(a: V, b: V) -> V {
    if a.k == VX { return a }
    if b.k == VX { return b }
    return vtext(v_text(a) + v_text(b))
}

fn compare_op(op: str, a: V, b: V) -> V {
    if a.k == VX { return a }
    if b.k == VX { return b }
    let ak = a.k
    let bk = b.k
    if ak == VE and bk == VE {
        ak = VN
        bk = VN
    } elif ak == VE {
        ak = bk
    } elif bk == VE {
        bk = ak
    }
    if ak != bk { return verr("#VALUE!") }
    let eq = false
    let lt = false
    if ak == VT {
        eq = a.s == b.s
        lt = a.s < b.s
    } else {
        eq = a.n == b.n
        lt = a.n < b.n
    }
    let gt = not lt and not eq
    let r = false
    if op == "=" {
        r = eq
    } elif op == "<>" {
        r = not eq
    } elif op == "<" {
        r = lt
    } elif op == "<=" {
        r = lt or eq
    } elif op == ">" {
        r = gt
    } else {
        r = gt or eq
    }
    return vbool(r)
}

fn parse_comparison(p: Ps) -> V {
    let a = parse_concat(p)
    if kind_at(p) == KOP {
        let op = p.toks[p.pos].text
        if op == "=" or op == "<>" or op == "<" or op == "<=" or op == ">" or op == ">=" {
            p.pos += 1
            let b = parse_concat(p)
            return compare_op(op, a, b)
        }
    }
    return a
}

fn parse_concat(p: Ps) -> V {
    let a = parse_sum(p)
    while op_is(p, "&") {
        p.pos += 1
        let b = parse_sum(p)
        a = concat_v(a, b)
    }
    return a
}

fn parse_sum(p: Ps) -> V {
    let a = parse_product(p)
    while op_is(p, "+") or op_is(p, "-") {
        let op = p.toks[p.pos].text
        p.pos += 1
        let b = parse_product(p)
        a = arith_v(op, a, b)
    }
    return a
}

fn parse_product(p: Ps) -> V {
    let a = parse_unary(p)
    while op_is(p, "*") or op_is(p, "/") {
        let op = p.toks[p.pos].text
        p.pos += 1
        let b = parse_unary(p)
        a = arith_v(op, a, b)
    }
    return a
}

fn parse_unary(p: Ps) -> V {
    if op_is(p, "-") {
        p.pos += 1
        let v = parse_unary(p)
        return neg_v(v)
    }
    return parse_primary(p)
}

fn parse_if(p: Ps) -> V {
    let saved = p.ev
    let cv = parse_comparison(p)
    expect_kind(p, KCOMMA)
    let truthy = (cv.k == VN or cv.k == VB) and cv.n != 0
    p.ev = saved and truthy
    let xv = parse_comparison(p)
    expect_kind(p, KCOMMA)
    p.ev = saved and not truthy and (cv.k == VE or cv.k == VN or cv.k == VB)
    let yv = parse_comparison(p)
    expect_kind(p, KRP)
    p.ev = saved
    if cv.k == VX { return cv }
    if cv.k == VT { return verr("#VALUE!") }
    if truthy { return xv }
    return yv
}

fn parse_not(p: Ps) -> V {
    let v = parse_comparison(p)
    expect_kind(p, KRP)
    if v.k == VX { return v }
    if v.k == VT { return verr("#VALUE!") }
    if v.k == VE { return vbool(true) }
    return vbool(v.n == 0)
}

fn add_val(ag: Agg, v: V) {
    if v.k == VX {
        if ag.err == "" { ag.err = v.s }
        return
    }
    if v.k == VN {
        if ag.cnt == 0 {
            ag.mn = v.n
            ag.mx = v.n
        } else {
            if v.n < ag.mn { ag.mn = v.n }
            if v.n > ag.mx { ag.mx = v.n }
        }
        ag.cnt += 1
        ag.tot += v.n
    }
}

fn rect_of(a: Tok, b: Tok) -> [int] {
    let r1 = min(a.row, b.row) - 1
    let r2 = max(a.row, b.row) - 1
    let c1 = min(a.col, b.col)
    let c2 = max(a.col, b.col)
    return [r1, r2, c1, c2]
}

fn show_v(v: V) -> str {
    if v.k == VN { return str(v.n) }
    if v.k == VT or v.k == VX { return v.s }
    if v.k == VB { return v_text(v) }
    return ""
}

fn parse_arg(p: Ps, ag: Agg) {
    if kind_at(p) == KREF and p.pos + 2 < len(p.toks) and p.toks[p.pos + 1].kind == KCOLON and p.toks[p.pos + 2].kind == KREF {
        let a = p.toks[p.pos]
        let b = p.toks[p.pos + 2]
        p.pos += 3
        if p.ev {
            let rc = rect_of(a, b)
            for r in range(rc[0], rc[1] + 1) {
                for c in range(rc[2], rc[3] + 1) {
                    add_val(ag, cell_value(p.sh, p.sh.grid[r][c]))
                }
            }
        }
        return
    }
    let v = parse_comparison(p)
    add_val(ag, v)
}

fn parse_agg(p: Ps, name: str) -> V {
    let ag = Agg()
    parse_arg(p, ag)
    while kind_at(p) == KCOMMA {
        p.pos += 1
        parse_arg(p, ag)
    }
    expect_kind(p, KRP)
    if ag.err != "" { return verr(ag.err) }
    if name == "SUM" { return vnum(ag.tot) }
    if name == "COUNT" { return vnum(ag.cnt) }
    if name == "MIN" {
        if ag.cnt == 0 { return vnum(0) }
        return vnum(ag.mn)
    }
    if ag.cnt == 0 { return vnum(0) }
    return vnum(ag.mx)
}

fn parse_primary(p: Ps) -> V {
    let k = kind_at(p)
    if k == KNUM {
        let t = p.toks[p.pos]
        p.pos += 1
        return vnum(int(t.text))
    }
    if k == KSTR {
        let s = p.toks[p.pos].text
        p.pos += 1
        return vtext(s[1:len(s) - 1])
    }
    if k == KBOOL {
        let t = p.toks[p.pos]
        p.pos += 1
        return vbool(t.text == "TRUE")
    }
    if k == KREF {
        let t = p.toks[p.pos]
        p.pos += 1
        if p.ev { return cell_value(p.sh, p.sh.grid[t.row - 1][t.col]) }
        return V()
    }
    if k == KREFERR {
        p.pos += 1
        return verr("#REF!")
    }
    if k == KLP {
        p.pos += 1
        let v = parse_comparison(p)
        expect_kind(p, KRP)
        return v
    }
    if k == KFUNC {
        let name = p.toks[p.pos].text
        p.pos += 1
        expect_kind(p, KLP)
        if name == "IF" { return parse_if(p) }
        if name == "NOT" { return parse_not(p) }
        return parse_agg(p, name)
    }
    fail("bad formula")
    return V()
}

fn deps(sh: Sheet, c: Cell) -> [Cell] {
    let out: [Cell] = []
    let toks = c.toks
    let n = len(toks)
    let i = 0
    while i < n {
        let t = toks[i]
        if t.kind == KREF and i + 2 < n and toks[i + 1].kind == KCOLON and toks[i + 2].kind == KREF {
            let rc = rect_of(t, toks[i + 2])
            for r in range(rc[0], rc[1] + 1) {
                for cc in range(rc[2], rc[3] + 1) {
                    let d = sh.grid[r][cc]
                    if d.kind == CFORM { out.append(d) }
                }
            }
            i += 3
        } else {
            if t.kind == KREF {
                let d = sh.grid[t.row - 1][t.col]
                if d.kind == CFORM { out.append(d) }
            }
            i += 1
        }
    }
    return out
}

fn strong(sh: Sheet, c: Cell) {
    c.stamp = sh.qid
    c.idx = sh.counter
    c.low = sh.counter
    sh.counter += 1
    c.cyc = false
    c.done = false
    c.onstack = true
    sh.stk.append(c)
    let selfl = false
    let ds = deps(sh, c)
    for d in ds {
        if d == c { selfl = true }
        if d.stamp != sh.qid {
            strong(sh, d)
            if d.low < c.low { c.low = d.low }
        } elif d.onstack {
            if d.idx < c.low { c.low = d.idx }
        }
    }
    if c.low == c.idx {
        let members: [Cell] = []
        let going = true
        while going {
            let top = len(sh.stk) - 1
            let m = sh.stk[top]
            sh.stk.pop(top)
            m.onstack = false
            members.append(m)
            if m == c { going = false }
        }
        let cy = selfl or len(members) > 1
        for m in members {
            m.cyc = cy
        }
    }
}

fn cell_value(sh: Sheet, c: Cell) -> V {
    if c.kind == CEMPTY { return V() }
    if c.kind == CNUM { return vnum(c.num) }
    if c.kind == CTEXT { return vtext(c.text) }
    if c.kind == CBOOL { return vbool(c.num == 1) }
    if c.stamp != sh.qid { strong(sh, c) }
    if c.cyc { return verr("#CYCLE!") }
    if c.done { return V(k=c.vk, n=c.vn, s=c.vs) }
    let p = Ps(sh=sh, toks=c.toks, pos=0, ev=true)
    let v = parse_comparison(p)
    if v.k == VE { v = vnum(0) }
    c.done = true
    c.vk = v.k
    c.vn = v.n
    c.vs = v.s
    return v
}

fn tok_str(t: Tok) -> str {
    if t.kind == KREF {
        let s = ""
        if t.cabs { s += "$" }
        s += chr(65 + t.col)
        if t.rabs { s += "$" }
        s += str(t.row)
        return s
    }
    return t.text
}

fn normal_form(toks: [Tok]) -> str {
    let parts: [str] = []
    for t in toks {
        parts.append(tok_str(t))
    }
    return "=" + "".join(parts)
}

fn formula_ok(sh: Sheet, body: str) -> bool {
    let ok = true
    try {
        let toks = tokenize(body)
        let p = Ps(sh=sh, toks=toks, pos=0, ev=false)
        parse_comparison(p)
        if p.pos != len(toks) { fail("trailing tokens") }
    } catch e {
        ok = false
    }
    return ok
}

fn is_number(s: str) -> bool {
    let body = s
    if len(s) > 0 and s[0] == "-" { body = s[1:] }
    if len(body) == 0 or len(body) > 15 { return false }
    for ch in body {
        if not is_digit(ch) { return false }
    }
    return true
}

# ---- reference adjustment ----

fn del_row(r: int, other: int, n: int) -> int {
    if r > n { return r - 1 }
    if r == n {
        if other > n { return n }
        return n - 1
    }
    return r
}

fn adj_single(t: Tok, mode: int, a: int, b: int) -> Tok {
    if mode == 0 {
        let nc = t.col
        let nr = t.row
        if not t.cabs { nc = t.col + a }
        if not t.rabs { nr = t.row + b }
        if nc < 0 or nc > 25 or nr < 1 or nr > 999 { return referr() }
        return Tok(kind=KREF, col=nc, row=nr, cabs=t.cabs, rabs=t.rabs)
    }
    if mode == 1 {
        if t.row >= a {
            let nr = t.row + 1
            if nr == 1000 { return referr() }
            return Tok(kind=KREF, col=t.col, row=nr, cabs=t.cabs, rabs=t.rabs)
        }
        return t
    }
    if t.row == a { return referr() }
    if t.row > a { return Tok(kind=KREF, col=t.col, row=t.row - 1, cabs=t.cabs, rabs=t.rabs) }
    return t
}

fn adj_range(t1: Tok, t2: Tok, mode: int, a: int, b: int) -> [Tok] {
    let out: [Tok] = []
    if mode == 2 {
        if t1.row == a and t2.row == a {
            out.append(referr())
            return out
        }
        let n1 = Tok(kind=KREF, col=t1.col, row=del_row(t1.row, t2.row, a), cabs=t1.cabs, rabs=t1.rabs)
        let n2 = Tok(kind=KREF, col=t2.col, row=del_row(t2.row, t1.row, a), cabs=t2.cabs, rabs=t2.rabs)
        out.append(n1)
        out.append(Tok(kind=KCOLON, text=":"))
        out.append(n2)
        return out
    }
    let x = adj_single(t1, mode, a, b)
    let y = adj_single(t2, mode, a, b)
    if x.kind == KREFERR or y.kind == KREFERR {
        out.append(referr())
        return out
    }
    out.append(x)
    out.append(Tok(kind=KCOLON, text=":"))
    out.append(y)
    return out
}

fn adj_tokens(toks: [Tok], mode: int, a: int, b: int) -> [Tok] {
    let out: [Tok] = []
    let n = len(toks)
    let i = 0
    while i < n {
        let t = toks[i]
        if t.kind == KREF and i + 2 < n and toks[i + 1].kind == KCOLON and toks[i + 2].kind == KREF {
            for x in adj_range(t, toks[i + 2], mode, a, b) {
                out.append(x)
            }
            i += 3
        } elif t.kind == KREF {
            out.append(adj_single(t, mode, a, b))
            i += 1
        } else {
            out.append(t)
            i += 1
        }
    }
    return out
}

# ---- commands ----

fn do_set(sh: Sheet, parts: [str]) {
    let t = classify_ref(parts[1])
    let content = " ".join(parts[2:])
    let r = t.row - 1
    let c = t.col
    let low = content.lower()
    if content[0] == "=" {
        let body = content[1:]
        if not formula_ok(sh, body) {
            print("error: bad formula")
            return
        }
        sh.grid[r][c] = Cell(kind=CFORM, toks=tokenize(body))
    } elif is_number(content) {
        sh.grid[r][c] = Cell(kind=CNUM, num=int(content))
    } elif low == "true" {
        sh.grid[r][c] = Cell(kind=CBOOL, num=1)
    } elif low == "false" {
        sh.grid[r][c] = Cell(kind=CBOOL, num=0)
    } else {
        sh.grid[r][c] = Cell(kind=CTEXT, text=content)
    }
}

fn do_get(sh: Sheet, cs: str) {
    sh.qid += 1
    let t = classify_ref(cs)
    let c = sh.grid[t.row - 1][t.col]
    if c.kind == CEMPTY {
        print("(empty)")
        return
    }
    print(show_v(cell_value(sh, c)))
}

fn do_formula(sh: Sheet, cs: str) {
    let t = classify_ref(cs)
    let c = sh.grid[t.row - 1][t.col]
    if c.kind == CEMPTY {
        print("(empty)")
    } elif c.kind == CFORM {
        print(normal_form(c.toks))
    } elif c.kind == CNUM {
        print(str(c.num))
    } elif c.kind == CBOOL {
        if c.num == 1 {
            print("TRUE")
        } else {
            print("FALSE")
        }
    } else {
        print(c.text)
    }
}

fn do_show(sh: Sheet, rs: str) {
    sh.qid += 1
    let parts = rs.split(":")
    let ta = classify_ref(parts[0])
    let tb = classify_ref(parts[1])
    let rc = rect_of(ta, tb)
    for r in range(rc[0], rc[1] + 1) {
        let cells: [str] = []
        for c in range(rc[2], rc[3] + 1) {
            cells.append(show_v(cell_value(sh, sh.grid[r][c])))
        }
        print("|".join(cells))
    }
}

fn do_copy(sh: Sheet, s1: str, s2: str) {
    let ta = classify_ref(s1)
    let tb = classify_ref(s2)
    let src = sh.grid[ta.row - 1][ta.col]
    let dst = Cell()
    if src.kind == CFORM {
        dst = Cell(kind=CFORM, toks=adj_tokens(src.toks, 0, tb.col - ta.col, tb.row - ta.row))
    } elif src.kind == CNUM {
        dst = Cell(kind=CNUM, num=src.num)
    } elif src.kind == CTEXT {
        dst = Cell(kind=CTEXT, text=src.text)
    } elif src.kind == CBOOL {
        dst = Cell(kind=CBOOL, num=src.num)
    }
    sh.grid[tb.row - 1][tb.col] = dst
}

fn do_insert(sh: Sheet, n: int) {
    for c in range(26) {
        if sh.grid[998][c].kind != CEMPTY {
            print("error: sheet full")
            return
        }
    }
    for r in range(999) {
        for c in range(26) {
            let cell = sh.grid[r][c]
            if cell.kind == CFORM { cell.toks = adj_tokens(cell.toks, 1, n, 0) }
        }
    }
    sh.grid.insert(n - 1, make_row())
    sh.grid.pop(999)
}

fn do_delete(sh: Sheet, n: int) {
    for r in range(999) {
        for c in range(26) {
            let cell = sh.grid[r][c]
            if cell.kind == CFORM { cell.toks = adj_tokens(cell.toks, 2, n, 0) }
        }
    }
    sh.grid.pop(n - 1)
    sh.grid.append(make_row())
}

fn main() {
    let sh = Sheet(grid=make_grid())
    for line in read_lines() {
        let parts = line.split(" ")
        let cmd = parts[0]
        if cmd == "set" {
            do_set(sh, parts)
        } elif cmd == "clear" {
            let t = classify_ref(parts[1])
            sh.grid[t.row - 1][t.col] = Cell()
        } elif cmd == "get" {
            do_get(sh, parts[1])
        } elif cmd == "formula" {
            do_formula(sh, parts[1])
        } elif cmd == "show" {
            do_show(sh, parts[1])
        } elif cmd == "copy" {
            do_copy(sh, parts[1], parts[2])
        } elif cmd == "insert" {
            do_insert(sh, int(parts[1]))
        } elif cmd == "delete" {
            do_delete(sh, int(parts[1]))
        }
    }
}
```