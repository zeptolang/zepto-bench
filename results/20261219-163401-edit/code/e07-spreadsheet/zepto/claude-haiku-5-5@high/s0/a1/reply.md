The change adds a fourth value kind, truth values, with its own cell kind (4) and token kind (`TK_BOOL`). Comparisons now return `TRUE` or `FALSE`, `IF` and the arithmetic and `&` rules handle them, and `NOT` is a new function. I traced the example input by hand against the expected output, but I have not compiled or run the program.

```zepto
# Spreadsheet core: cells, formulas, copy/insert/delete with reference adaptation.

let TK_NUM = 0
let TK_STR = 1
let TK_REF = 2
let TK_REFERR = 3
let TK_FUNC = 4
let TK_OP = 5
let TK_RANGE = 6
let TK_BOOL = 7
let TK_BAD = -1

let VE = 0
let VN = 1
let VT = 2
let VX = 3
let VB = 4

let NCELL = 25974

struct Tok {
    k: int
    s: str = ""
    c: int = 0
    r: int = 0
    ca: bool = false
    ra: bool = false
    c2: int = 0
    r2: int = 0
    ca2: bool = false
    ra2: bool = false
}

struct Val { k: int, n: int = 0, s: str = "" }

struct Cell { k: int, n: int = 0, s: str = "", toks: [Tok] = [] }

struct Ctx { toks: [Tok], pos: int = 0, bad: bool = false, vals: [Val] }

struct Sheet { grid: [Cell], vals: [Val], dirty: bool }

struct Agg {
    has_err: bool = false
    err: str = ""
    cnt: int = 0
    total: int = 0
    mn: int = 0
    mx: int = 0
}

struct TS {
    idx: [int]
    low: [int]
    onst: [bool]
    selfl: [bool]
    stack: [int]
    counter: int = 0
}

fn is_digit_o(o: int) -> bool {
    return o >= 48 and o <= 57
}

fn is_letter_o(o: int) -> bool {
    return (o >= 65 and o <= 90) or (o >= 97 and o <= 122)
}

fn is_word_o(o: int) -> bool {
    return is_digit_o(o) or is_letter_o(o) or o == 36
}

fn all_digits(s: str) -> bool {
    if len(s) == 0 { return false }
    for i in range(len(s)) {
        if not is_digit_o(ord(s[i])) { return false }
    }
    return true
}

fn all_letters(s: str) -> bool {
    if len(s) == 0 { return false }
    for i in range(len(s)) {
        if not is_letter_o(ord(s[i])) { return false }
    }
    return true
}

fn imin(a: int, b: int) -> int {
    if a < b { return a }
    return b
}

fn imax(a: int, b: int) -> int {
    if a > b { return a }
    return b
}

fn find_char(s: str, ch: str) -> int {
    for i in range(len(s)) {
        if s[i] == ch { return i }
    }
    return -1
}

fn col_of(id: int) -> int {
    return id % 26
}

fn row_of(id: int) -> int {
    return id // 26 + 1
}

fn cell_id(s: str) -> int {
    let u = s.upper()
    let c = ord(u[0]) - 65
    let r = int(u[1:])
    return (r - 1) * 26 + c
}

fn is_num_text(s: str) -> bool {
    let body = s
    if len(s) > 0 and s[0] == "-" { body = s[1:] }
    return all_digits(body) and len(body) <= 15
}

fn classify_word(w: str) -> Tok {
    if all_digits(w) {
        if len(w) > 15 { return Tok(k=TK_BAD) }
        return Tok(k=TK_NUM, s=w)
    }
    if all_letters(w) {
        let up = w.upper()
        if up == "TRUE" or up == "FALSE" { return Tok(k=TK_BOOL, s=up) }
        if up in ["IF", "SUM", "MIN", "MAX", "COUNT", "NOT"] { return Tok(k=TK_FUNC, s=up) }
        return Tok(k=TK_BAD)
    }
    let j = 0
    let ca = false
    if w[0] == "$" {
        ca = true
        j = 1
    }
    if j >= len(w) or not is_letter_o(ord(w[j])) { return Tok(k=TK_BAD) }
    let o = ord(w[j])
    if o >= 97 { o = o - 32 }
    let col = o - 65
    j += 1
    let ra = false
    if j < len(w) and w[j] == "$" {
        ra = true
        j += 1
    }
    let digits = w[j:]
    if not all_digits(digits) { return Tok(k=TK_BAD) }
    if digits[0] == "0" or len(digits) > 3 { return Tok(k=TK_BAD) }
    let row = int(digits)
    if row > 999 { return Tok(k=TK_BAD) }
    return Tok(k=TK_REF, c=col, r=row, ca=ca, ra=ra)
}

fn tokenize(s: str) -> [Tok] {
    let raw: [Tok] = []
    let n = len(s)
    let i = 0
    while i < n {
        let ch = s[i]
        let o = ord(ch)
        if ch == " " {
            i += 1
        } elif ch == "\"" {
            let j = i + 1
            while j < n and s[j] != "\"" {
                j += 1
            }
            if j >= n { return [] }
            raw.append(Tok(k=TK_STR, s=s[i + 1:j]))
            i = j + 1
        } elif is_word_o(o) {
            let j = i
            while j < n and is_word_o(ord(s[j])) {
                j += 1
            }
            let t = classify_word(s[i:j])
            if t.k == TK_BAD { return [] }
            raw.append(t)
            i = j
        } elif ch == "#" {
            if n - i >= 5 and s[i:i + 5] == "#REF!" {
                raw.append(Tok(k=TK_REFERR))
                i += 5
            } else {
                return []
            }
        } else {
            let two = ""
            if i + 2 <= n { two = s[i:i + 2] }
            if two == "<>" or two == "<=" or two == ">=" {
                raw.append(Tok(k=TK_OP, s=two))
                i += 2
            } elif ch in ["+", "-", "*", "/", "&", "=", "<", ">", "(", ")", ",", ":"] {
                raw.append(Tok(k=TK_OP, s=ch))
                i += 1
            } else {
                return []
            }
        }
    }
    let out: [Tok] = []
    let i2 = 0
    let m = len(raw)
    while i2 < m {
        let t = raw[i2]
        if t.k == TK_REF and i2 + 2 < m and raw[i2 + 1].k == TK_OP and raw[i2 + 1].s == ":" and raw[i2 + 2].k == TK_REF {
            let u = raw[i2 + 2]
            out.append(Tok(k=TK_RANGE, c=t.c, r=t.r, ca=t.ca, ra=t.ra, c2=u.c, r2=u.r, ca2=u.ca, ra2=u.ra))
            i2 += 3
        } else {
            out.append(t)
            i2 += 1
        }
    }
    return out
}

fn ref_str(c: int, r: int, ca: bool, ra: bool) -> str {
    let s = ""
    if ca { s += "$" }
    s += chr(65 + c)
    if ra { s += "$" }
    s += str(r)
    return s
}

fn tok_str(t: Tok) -> str {
    if t.k == TK_STR { return "\"" + t.s + "\"" }
    if t.k == TK_REF { return ref_str(t.c, t.r, t.ca, t.ra) }
    if t.k == TK_RANGE {
        return ref_str(t.c, t.r, t.ca, t.ra) + ":" + ref_str(t.c2, t.r2, t.ca2, t.ra2)
    }
    if t.k == TK_REFERR { return "#REF!" }
    return t.s
}

fn toks_str(toks: [Tok]) -> str {
    let parts: [str] = []
    for t in toks {
        parts.append(tok_str(t))
    }
    return "".join(parts)
}

fn bool_str(n: int) -> str {
    if n != 0 { return "TRUE" }
    return "FALSE"
}

fn val_str(v: Val) -> str {
    if v.k == VN { return str(v.n) }
    if v.k == VB { return bool_str(v.n) }
    if v.k == VT or v.k == VX { return v.s }
    return ""
}

# ---------- formula evaluation (recursive descent, evaluating as it parses) ----------

fn vnum(n: int) -> Val {
    return Val(k=VN, n=n)
}

fn vbool(b: bool) -> Val {
    if b { return Val(k=VB, n=1) }
    return Val(k=VB, n=0)
}

fn verr(s: str) -> Val {
    return Val(k=VX, s=s)
}

fn cur(p: Ctx) -> Tok {
    if p.pos < len(p.toks) { return p.toks[p.pos] }
    return Tok(k=TK_BAD)
}

fn is_op(p: Ctx, s: str) -> bool {
    let t = cur(p)
    return t.k == TK_OP and t.s == s
}

fn expect_op(p: Ctx, s: str) {
    if is_op(p, s) {
        p.pos += 1
    } else {
        p.bad = true
    }
}

fn ev_num(v: Val) -> int {
    if v.k == VN or v.k == VB { return v.n }
    return 0
}

fn ev_text(v: Val) -> str {
    if v.k == VN { return str(v.n) }
    if v.k == VB { return bool_str(v.n) }
    if v.k == VT or v.k == VX { return v.s }
    return ""
}

fn ev_join(a: Val, b: Val) -> Val {
    if a.k == VX { return a }
    if b.k == VX { return b }
    return Val(k=VT, s=ev_text(a) + ev_text(b))
}

fn ev_arith(a: Val, b: Val, op: str) -> Val {
    if a.k == VX { return a }
    if b.k == VX { return b }
    if a.k == VT or b.k == VT { return verr("#VALUE!") }
    let x = ev_num(a)
    let y = ev_num(b)
    if op == "+" { return vnum(x + y) }
    if op == "-" { return vnum(x - y) }
    if op == "*" { return vnum(x * y) }
    if y == 0 { return verr("#DIV/0!") }
    return vnum(trunc_div(x, y))
}

fn ev_compare(a0: Val, b0: Val, op: str) -> Val {
    if a0.k == VX { return a0 }
    if b0.k == VX { return b0 }
    let a = a0
    let b = b0
    let c = 0
    if a.k == VE and b.k == VE {
        c = 0
    } else {
        if a.k == VE {
            if b.k == VN {
                a = vnum(0)
            } elif b.k == VB {
                a = vbool(false)
            } else {
                a = Val(k=VT, s="")
            }
        } elif b.k == VE {
            if a.k == VN {
                b = vnum(0)
            } elif a.k == VB {
                b = vbool(false)
            } else {
                b = Val(k=VT, s="")
            }
        }
        if a.k != b.k { return verr("#VALUE!") }
        if a.k == VN or a.k == VB {
            if a.n < b.n {
                c = -1
            } elif a.n > b.n {
                c = 1
            } else {
                c = 0
            }
        } else {
            if a.s < b.s {
                c = -1
            } elif a.s > b.s {
                c = 1
            } else {
                c = 0
            }
        }
    }
    let res = false
    if op == "=" {
        res = c == 0
    } elif op == "<>" {
        res = c != 0
    } elif op == "<" {
        res = c < 0
    } elif op == "<=" {
        res = c <= 0
    } elif op == ">" {
        res = c > 0
    } else {
        res = c >= 0
    }
    return vbool(res)
}

fn agg_add(st: Agg, v: Val) {
    if v.k == VX {
        if not st.has_err {
            st.has_err = true
            st.err = v.s
        }
    } elif v.k == VN {
        if st.cnt == 0 {
            st.mn = v.n
            st.mx = v.n
        } else {
            if v.n < st.mn { st.mn = v.n }
            if v.n > st.mx { st.mx = v.n }
        }
        st.cnt += 1
        st.total += v.n
    }
}

fn ev_primary(p: Ctx) -> Val {
    let t = cur(p)
    if t.k == TK_NUM {
        p.pos += 1
        return vnum(int(t.s))
    }
    if t.k == TK_STR {
        p.pos += 1
        return Val(k=VT, s=t.s)
    }
    if t.k == TK_BOOL {
        p.pos += 1
        return vbool(t.s == "TRUE")
    }
    if t.k == TK_REF {
        p.pos += 1
        return p.vals[(t.r - 1) * 26 + t.c]
    }
    if t.k == TK_REFERR {
        p.pos += 1
        return verr("#REF!")
    }
    if t.k == TK_OP and t.s == "(" {
        p.pos += 1
        let v = ev_comparison(p)
        expect_op(p, ")")
        return v
    }
    if t.k == TK_FUNC {
        p.pos += 1
        expect_op(p, "(")
        if t.s == "IF" { return ev_if(p) }
        if t.s == "NOT" { return ev_not(p) }
        return ev_agg(p, t.s)
    }
    p.bad = true
    return Val(k=VE)
}

fn ev_if(p: Ctx) -> Val {
    let c = ev_comparison(p)
    expect_op(p, ",")
    let x = ev_comparison(p)
    expect_op(p, ",")
    let y = ev_comparison(p)
    expect_op(p, ")")
    if c.k == VX { return c }
    if c.k == VT { return verr("#VALUE!") }
    if c.k == VE or (c.k == VN and c.n == 0) or (c.k == VB and c.n == 0) { return y }
    return x
}

fn ev_not(p: Ctx) -> Val {
    let a = ev_comparison(p)
    expect_op(p, ")")
    if a.k == VX { return a }
    if a.k == VT { return verr("#VALUE!") }
    if a.k == VE or ((a.k == VN or a.k == VB) and a.n == 0) { return vbool(true) }
    return vbool(false)
}

fn ev_agg(p: Ctx, name: str) -> Val {
    let st = Agg()
    let more = true
    while more {
        let t = cur(p)
        if t.k == TK_RANGE {
            p.pos += 1
            let c1 = imin(t.c, t.c2)
            let c2 = imax(t.c, t.c2)
            let r1 = imin(t.r, t.r2)
            let r2 = imax(t.r, t.r2)
            for r in range(r1, r2 + 1) {
                for c in range(c1, c2 + 1) {
                    agg_add(st, p.vals[(r - 1) * 26 + c])
                }
            }
        } else {
            let v = ev_comparison(p)
            agg_add(st, v)
        }
        if is_op(p, ",") {
            p.pos += 1
        } else {
            more = false
        }
    }
    expect_op(p, ")")
    if st.has_err { return verr(st.err) }
    if name == "SUM" { return vnum(st.total) }
    if name == "COUNT" { return vnum(st.cnt) }
    if st.cnt == 0 { return vnum(0) }
    if name == "MIN" { return vnum(st.mn) }
    return vnum(st.mx)
}

fn ev_unary(p: Ctx) -> Val {
    if is_op(p, "-") {
        p.pos += 1
        let v = ev_unary(p)
        if v.k == VX { return v }
        if v.k == VT { return verr("#VALUE!") }
        return vnum(0 - ev_num(v))
    }
    return ev_primary(p)
}

fn ev_product(p: Ctx) -> Val {
    let a = ev_unary(p)
    while is_op(p, "*") or is_op(p, "/") {
        let op = cur(p).s
        p.pos += 1
        let b = ev_unary(p)
        a = ev_arith(a, b, op)
    }
    return a
}

fn ev_sum(p: Ctx) -> Val {
    let a = ev_product(p)
    while is_op(p, "+") or is_op(p, "-") {
        let op = cur(p).s
        p.pos += 1
        let b = ev_product(p)
        a = ev_arith(a, b, op)
    }
    return a
}

fn ev_concat(p: Ctx) -> Val {
    let a = ev_sum(p)
    while is_op(p, "&") {
        p.pos += 1
        let b = ev_sum(p)
        a = ev_join(a, b)
    }
    return a
}

fn ev_comparison(p: Ctx) -> Val {
    let a = ev_concat(p)
    let t = cur(p)
    if t.k == TK_OP and t.s in ["=", "<>", "<", "<=", ">", ">="] {
        p.pos += 1
        let b = ev_concat(p)
        return ev_compare(a, b, t.s)
    }
    return a
}

fn check_formula(vals: [Val], toks: [Tok]) -> bool {
    let p = Ctx(toks=toks, pos=0, bad=false, vals=vals)
    ev_comparison(p)
    if p.bad { return false }
    return p.pos == len(toks)
}

fn eval_cell(sh: Sheet, id: int) -> Val {
    let toks = sh.grid[id].toks
    let p = Ctx(toks=toks, pos=0, bad=false, vals=sh.vals)
    let v = ev_comparison(p)
    if p.bad or p.pos != len(toks) { return verr("#VALUE!") }
    if v.k == VE { return vnum(0) }
    return v
}

# ---------- dependency graph (Tarjan) and recomputation ----------

fn tj_dep(t: TS, sh: Sheet, v: int, w: int) {
    if sh.grid[w].k != 3 { return }
    if w == v { t.selfl[v] = true }
    if t.idx[w] == -1 {
        tj_visit(t, sh, w)
        if t.low[w] < t.low[v] { t.low[v] = t.low[w] }
    } elif t.onst[w] {
        if t.idx[w] < t.low[v] { t.low[v] = t.idx[w] }
    }
}

fn tj_visit(t: TS, sh: Sheet, v: int) {
    t.idx[v] = t.counter
    t.low[v] = t.counter
    t.counter += 1
    t.stack.append(v)
    t.onst[v] = true
    let toks = sh.grid[v].toks
    for tok in toks {
        if tok.k == TK_REF {
            tj_dep(t, sh, v, (tok.r - 1) * 26 + tok.c)
        } elif tok.k == TK_RANGE {
            for r in range(imin(tok.r, tok.r2), imax(tok.r, tok.r2) + 1) {
                for c in range(imin(tok.c, tok.c2), imax(tok.c, tok.c2) + 1) {
                    tj_dep(t, sh, v, (r - 1) * 26 + c)
                }
            }
        }
    }
    if t.low[v] == t.idx[v] {
        let members: [int] = []
        let w = -1
        while w != v {
            w = t.stack.pop()
            t.onst[w] = false
            members.append(w)
        }
        if len(members) > 1 or t.selfl[v] {
            for m in members {
                sh.vals[m] = Val(k=VX, s="#CYCLE!")
            }
        } else {
            sh.vals[v] = eval_cell(sh, v)
        }
    }
}

fn recompute(sh: Sheet) {
    for i in range(NCELL) {
        let cl = sh.grid[i]
        if cl.k == 1 {
            sh.vals[i] = Val(k=VN, n=cl.n)
        } elif cl.k == 2 {
            sh.vals[i] = Val(k=VT, s=cl.s)
        } elif cl.k == 4 {
            sh.vals[i] = Val(k=VB, n=cl.n)
        } else {
            sh.vals[i] = Val(k=VE)
        }
    }
    let t = TS(idx=[-1] * NCELL, low=[0] * NCELL, onst=[false] * NCELL, selfl=[false] * NCELL, stack=[])
    for i in range(NCELL) {
        if sh.grid[i].k == 3 and t.idx[i] == -1 { tj_visit(t, sh, i) }
    }
    sh.dirty = false
}

fn refresh(sh: Sheet) {
    if sh.dirty { recompute(sh) }
}

# ---------- reference adaptation ----------

fn moved(c: int, r: int, ca: bool, ra: bool, dc: int, dr: int) -> Tok {
    let nc = c
    if not ca { nc = c + dc }
    let nr = r
    if not ra { nr = r + dr }
    if nc < 0 or nc > 25 or nr < 1 or nr > 999 { return Tok(k=TK_REFERR) }
    return Tok(k=TK_REF, c=nc, r=nr, ca=ca, ra=ra)
}

fn adapt_copy(toks: [Tok], dc: int, dr: int) -> [Tok] {
    let out: [Tok] = []
    for t in toks {
        if t.k == TK_REF {
            out.append(moved(t.c, t.r, t.ca, t.ra, dc, dr))
        } elif t.k == TK_RANGE {
            let a = moved(t.c, t.r, t.ca, t.ra, dc, dr)
            let b = moved(t.c2, t.r2, t.ca2, t.ra2, dc, dr)
            if a.k == TK_REFERR or b.k == TK_REFERR {
                out.append(Tok(k=TK_REFERR))
            } else {
                out.append(Tok(k=TK_RANGE, c=a.c, r=a.r, ca=a.ca, ra=a.ra, c2=b.c, r2=b.r, ca2=b.ca, ra2=b.ra))
            }
        } else {
            out.append(t)
        }
    }
    return out
}

fn ins_row(r: int, n: int) -> int {
    if r >= n { return r + 1 }
    return r
}

fn adapt_insert(toks: [Tok], n: int) -> [Tok] {
    let out: [Tok] = []
    for t in toks {
        if t.k == TK_REF {
            let nr = ins_row(t.r, n)
            if nr > 999 {
                out.append(Tok(k=TK_REFERR))
            } else {
                out.append(Tok(k=TK_REF, c=t.c, r=nr, ca=t.ca, ra=t.ra))
            }
        } elif t.k == TK_RANGE {
            let a = ins_row(t.r, n)
            let b = ins_row(t.r2, n)
            if a > 999 or b > 999 {
                out.append(Tok(k=TK_REFERR))
            } else {
                out.append(Tok(k=TK_RANGE, c=t.c, r=a, ca=t.ca, ra=t.ra, c2=t.c2, r2=b, ca2=t.ca2, ra2=t.ra2))
            }
        } else {
            out.append(t)
        }
    }
    return out
}

fn del_corner(x: int, other: int, n: int) -> int {
    if x > n { return x - 1 }
    if x < n { return x }
    if other > n { return n }
    return n - 1
}

fn adapt_delete(toks: [Tok], n: int) -> [Tok] {
    let out: [Tok] = []
    for t in toks {
        if t.k == TK_REF {
            if t.r == n {
                out.append(Tok(k=TK_REFERR))
            } elif t.r > n {
                out.append(Tok(k=TK_REF, c=t.c, r=t.r - 1, ca=t.ca, ra=t.ra))
            } else {
                out.append(t)
            }
        } elif t.k == TK_RANGE {
            if t.r == n and t.r2 == n {
                out.append(Tok(k=TK_REFERR))
            } else {
                let a = del_corner(t.r, t.r2, n)
                let b = del_corner(t.r2, t.r, n)
                out.append(Tok(k=TK_RANGE, c=t.c, r=a, ca=t.ca, ra=t.ra, c2=t.c2, r2=b, ca2=t.ca2, ra2=t.ra2))
            }
        } else {
            out.append(t)
        }
    }
    return out
}

# ---------- commands ----------

fn cmd_set(sh: Sheet, rest: str) {
    let sp = find_char(rest, " ")
    let cell = rest[:sp]
    let content = rest[sp + 1:]
    let id = cell_id(cell)
    if content[0] == "=" {
        let toks = tokenize(content[1:])
        if len(toks) == 0 or not check_formula(sh.vals, toks) {
            print("error: bad formula")
            return
        }
        sh.grid[id] = Cell(k=3, toks=toks)
    } elif content.lower() == "true" {
        sh.grid[id] = Cell(k=4, n=1)
    } elif content.lower() == "false" {
        sh.grid[id] = Cell(k=4, n=0)
    } elif is_num_text(content) {
        sh.grid[id] = Cell(k=1, n=int(content))
    } else {
        sh.grid[id] = Cell(k=2, s=content)
    }
    sh.dirty = true
}

fn cmd_formula(sh: Sheet, id: int) {
    let c = sh.grid[id]
    if c.k == 0 {
        print("(empty)")
    } elif c.k == 1 {
        print(str(c.n))
    } elif c.k == 2 {
        print(c.s)
    } elif c.k == 4 {
        print(bool_str(c.n))
    } else {
        print("=" + toks_str(c.toks))
    }
}

fn cmd_show(sh: Sheet, rest: str) {
    refresh(sh)
    let sp = find_char(rest, ":")
    let a = cell_id(rest[:sp])
    let b = cell_id(rest[sp + 1:])
    let c1 = imin(col_of(a), col_of(b))
    let c2 = imax(col_of(a), col_of(b))
    let r1 = imin(row_of(a), row_of(b))
    let r2 = imax(row_of(a), row_of(b))
    for r in range(r1, r2 + 1) {
        let parts: [str] = []
        for c in range(c1, c2 + 1) {
            let id = (r - 1) * 26 + c
            if sh.grid[id].k == 0 {
                parts.append("")
            } else {
                parts.append(val_str(sh.vals[id]))
            }
        }
        print("|".join(parts))
    }
}

fn cmd_copy(sh: Sheet, rest: str) {
    let sp = find_char(rest, " ")
    let a = cell_id(rest[:sp])
    let b = cell_id(rest[sp + 1:])
    let src = sh.grid[a]
    if src.k == 0 {
        sh.grid[b] = Cell(k=0)
    } elif src.k == 3 {
        let dc = col_of(b) - col_of(a)
        let dr = row_of(b) - row_of(a)
        sh.grid[b] = Cell(k=3, toks=adapt_copy(src.toks, dc, dr))
    } else {
        sh.grid[b] = Cell(k=src.k, n=src.n, s=src.s)
    }
    sh.dirty = true
}

fn cmd_insert(sh: Sheet, n: int) {
    for c in range(26) {
        if sh.grid[998 * 26 + c].k != 0 {
            print("error: sheet full")
            return
        }
    }
    let r = 999
    while r > n {
        for c in range(26) {
            sh.grid[(r - 1) * 26 + c] = sh.grid[(r - 2) * 26 + c]
        }
        r -= 1
    }
    for c in range(26) {
        sh.grid[(n - 1) * 26 + c] = Cell(k=0)
    }
    for i in range(NCELL) {
        if sh.grid[i].k == 3 {
            let nt = adapt_insert(sh.grid[i].toks, n)
            sh.grid[i] = Cell(k=3, toks=nt)
        }
    }
    sh.dirty = true
}

fn cmd_delete(sh: Sheet, n: int) {
    let r = n
    while r < 999 {
        for c in range(26) {
            sh.grid[(r - 1) * 26 + c] = sh.grid[r * 26 + c]
        }
        r += 1
    }
    for c in range(26) {
        sh.grid[998 * 26 + c] = Cell(k=0)
    }
    for i in range(NCELL) {
        if sh.grid[i].k == 3 {
            let nt = adapt_delete(sh.grid[i].toks, n)
            sh.grid[i] = Cell(k=3, toks=nt)
        }
    }
    sh.dirty = true
}

fn run_cmd(sh: Sheet, line: str) {
    if len(line) == 0 { return }
    let sp = find_char(line, " ")
    let cmd = line
    let rest = ""
    if sp >= 0 {
        cmd = line[:sp]
        rest = line[sp + 1:]
    }
    if cmd == "set" {
        cmd_set(sh, rest)
    } elif cmd == "clear" {
        sh.grid[cell_id(rest)] = Cell(k=0)
        sh.dirty = true
    } elif cmd == "get" {
        refresh(sh)
        let id = cell_id(rest)
        if sh.grid[id].k == 0 {
            print("(empty)")
        } else {
            print(val_str(sh.vals[id]))
        }
    } elif cmd == "formula" {
        cmd_formula(sh, cell_id(rest))
    } elif cmd == "show" {
        cmd_show(sh, rest)
    } elif cmd == "copy" {
        cmd_copy(sh, rest)
    } elif cmd == "insert" {
        cmd_insert(sh, int(rest))
    } elif cmd == "delete" {
        cmd_delete(sh, int(rest))
    }
}

fn main() {
    let sh = Sheet(grid=[Cell(k=0) for _ in range(NCELL)], vals=[Val(k=VE) for _ in range(NCELL)], dirty=true)
    for line in read_lines() {
        run_cmd(sh, line)
    }
}
```