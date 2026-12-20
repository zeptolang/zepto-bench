The change adds a truth-value kind to cells, formulas and values. The changes are in these places:

- **Cells:** `set` stores `true`/`false` (any case) as a truth value, and `get`, `show` and `formula` print them as `TRUE`/`FALSE`.
- **Tokens:** `TRUE`/`FALSE` are a new literal token, and `NOT(...)` is a new one-argument function.
- **Comparisons:** they return `TRUE`/`FALSE`, and two truth values compare with `FALSE < TRUE`. An empty operand counts as `FALSE` next to a truth value.
- **Arithmetic and `&`:** truth values count as 1/0 in `+ - * /` and unary `-`, and convert to `TRUE`/`FALSE` text in `&`.
- **Aggregates:** `SUM`, `MIN`, `MAX` and `COUNT` ignore truth values, as they ignore texts.

I have not compiled or run this; I checked the logic by hand against the example.

```zepto
struct Tok {
    kind: int = 0
    s: str = ""
    c1: int = 0
    r1: int = 0
    cd1: bool = false
    rd1: bool = false
    c2: int = 0
    r2: int = 0
    cd2: bool = false
    rd2: bool = false
}

struct Cell { kind: int = 0, num: int = 0, text: str = "", toks: [Tok] = [] }

struct Val { k: int = 0, n: int = 0, s: str = "" }

struct P { toks: [Tok], pos: int = 0, dry: bool = false }

struct Agg {
    err: str = ""
    total: int = 0
    cnt: int = 0
    mn: int = 0
    mx: int = 0
}

let grid: [Cell] = []
let tindex: [int] = []
let tlow: [int] = []
let onstk: [bool] = []
let cyc: [bool] = []
let mstamp: [int] = []
let mval: [Val] = []
let fcells: [int] = []
let stk: [int] = []
let counter = 0
let stamp = 0

fn letter_index(ch: str) -> int {
    let o = ord(ch)
    if o >= 65 and o <= 90 { return o - 65 }
    if o >= 97 and o <= 122 { return o - 97 }
    return -1
}

fn is_digit(ch: str) -> bool {
    let o = ord(ch)
    return o >= 48 and o <= 57
}

fn all_digits(w: str) -> bool {
    for ch in w {
        if not is_digit(ch) { return false }
    }
    return true
}

fn all_letters(w: str) -> bool {
    for ch in w {
        if letter_index(ch) < 0 { return false }
    }
    return true
}

fn is_word(ch: str) -> bool {
    return letter_index(ch) >= 0 or is_digit(ch) or ch == "$"
}

fn parse_ref(w: str) -> Tok {
    let n = len(w)
    let k = 0
    let cd = false
    let rd = false
    if w[0] == "$" {
        cd = true
        k = 1
    }
    if k >= n { fail("bad") }
    let c = letter_index(w[k])
    if c < 0 { fail("bad") }
    k += 1
    if k < n and w[k] == "$" {
        rd = true
        k += 1
    }
    let digits = w[k:]
    if len(digits) == 0 or len(digits) > 3 { fail("bad") }
    if not all_digits(digits) { fail("bad") }
    if digits[0] == "0" { fail("bad") }
    let r = int(digits)
    if r > 999 { fail("bad") }
    return Tok(kind=2, c1=c, r1=r, cd1=cd, rd1=rd)
}

fn word_tok(w: str) -> Tok {
    if all_digits(w) {
        if len(w) > 15 { fail("bad") }
        return Tok(kind=0, s=w)
    }
    if all_letters(w) {
        let u = w.upper()
        if u == "IF" or u == "SUM" or u == "MIN" or u == "MAX" or u == "COUNT" or u == "NOT" {
            return Tok(kind=6, s=u)
        }
        if u == "TRUE" or u == "FALSE" {
            return Tok(kind=7, s=u)
        }
        fail("bad")
    }
    return parse_ref(w)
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
            if j >= n { fail("bad") }
            out.append(Tok(kind=1, s=s[i:j + 1]))
            i = j + 1
        } elif ch == "#" {
            if i + 5 <= n and s[i:i + 5] == "#REF!" {
                out.append(Tok(kind=4, s="#REF!"))
                i += 5
            } else {
                fail("bad")
            }
        } elif is_word(ch) {
            let j = i
            while j < n and is_word(s[j]) {
                j += 1
            }
            out.append(word_tok(s[i:j]))
            i = j
        } else {
            let two = ""
            if i + 1 < n { two = s[i:i + 2] }
            if two == "<=" or two == ">=" or two == "<>" {
                out.append(Tok(kind=5, s=two))
                i += 2
            } elif ch in "+-*/&=<>(),:" {
                out.append(Tok(kind=5, s=ch))
                i += 1
            } else {
                fail("bad")
            }
        }
    }
    let res: [Tok] = []
    let k = 0
    let m = len(out)
    while k < m {
        if k + 2 < m and out[k].kind == 2 and out[k + 1].kind == 5 and out[k + 1].s == ":" and out[k + 2].kind == 2 {
            let a = out[k]
            let b = out[k + 2]
            res.append(Tok(kind=3, c1=a.c1, r1=a.r1, cd1=a.cd1, rd1=a.rd1, c2=b.c1, r2=b.r1, cd2=b.cd1, rd2=b.rd1))
            k += 3
        } else {
            res.append(out[k])
            k += 1
        }
    }
    return res
}

fn new_col(c: int, cd: bool, op: int, a: int) -> int {
    if op != 0 { return c }
    if cd { return c }
    let nc = c + a
    if nc < 0 or nc > 25 { return -1 }
    return nc
}

fn new_row(r: int, rd: bool, op: int, a: int, b: int, other: int) -> int {
    if op == 0 {
        if rd { return r }
        let nr = r + b
        if nr < 1 or nr > 999 { return -1 }
        return nr
    }
    if op == 1 {
        let nr = r
        if r >= a { nr = r + 1 }
        if nr > 999 { return -1 }
        return nr
    }
    if r < a { return r }
    if r > a { return r - 1 }
    if other == a { return -1 }
    if other > a { return a }
    return a - 1
}

fn adapt(toks: [Tok], op: int, a: int, b: int) -> [Tok] {
    let out: [Tok] = []
    for t in toks {
        if t.kind == 2 {
            let nc = new_col(t.c1, t.cd1, op, a)
            let nr = new_row(t.r1, t.rd1, op, a, b, t.r1)
            if nc < 0 or nr < 0 {
                out.append(Tok(kind=4, s="#REF!"))
            } else {
                out.append(Tok(kind=2, c1=nc, r1=nr, cd1=t.cd1, rd1=t.rd1))
            }
        } elif t.kind == 3 {
            let nc1 = new_col(t.c1, t.cd1, op, a)
            let nc2 = new_col(t.c2, t.cd2, op, a)
            let nr1 = new_row(t.r1, t.rd1, op, a, b, t.r2)
            let nr2 = new_row(t.r2, t.rd2, op, a, b, t.r1)
            if nc1 < 0 or nc2 < 0 or nr1 < 0 or nr2 < 0 {
                out.append(Tok(kind=4, s="#REF!"))
            } else {
                out.append(Tok(kind=3, c1=nc1, r1=nr1, cd1=t.cd1, rd1=t.rd1, c2=nc2, r2=nr2, cd2=t.cd2, rd2=t.rd2))
            }
        } else {
            out.append(t)
        }
    }
    return out
}

fn ref_str(c: int, r: int, cd: bool, rd: bool) -> str {
    let s = ""
    if cd { s = "$" }
    s += chr(65 + c)
    if rd { s += "$" }
    return s + str(r)
}

fn tok_str(t: Tok) -> str {
    if t.kind == 2 { return ref_str(t.c1, t.r1, t.cd1, t.rd1) }
    if t.kind == 3 {
        return ref_str(t.c1, t.r1, t.cd1, t.rd1) + ":" + ref_str(t.c2, t.r2, t.cd2, t.rd2)
    }
    return t.s
}

fn formula_str(toks: [Tok]) -> str {
    let s = ""
    for t in toks {
        s += tok_str(t)
    }
    return s
}

fn vempty() -> Val {
    return Val()
}

fn vnum(n: int) -> Val {
    return Val(k=1, n=n)
}

fn vtext(s: str) -> Val {
    return Val(k=2, s=s)
}

fn verr(s: str) -> Val {
    return Val(k=3, s=s)
}

fn vbool(b: bool) -> Val {
    if b { return Val(k=4, n=1) }
    return Val(k=4, n=0)
}

fn to_text(v: Val) -> str {
    if v.k == 1 { return str(v.n) }
    if v.k == 2 { return v.s }
    if v.k == 4 {
        if v.n == 1 { return "TRUE" }
        return "FALSE"
    }
    return ""
}

fn arith(op: str, a: Val, b: Val) -> Val {
    if a.k == 3 { return a }
    if b.k == 3 { return b }
    if a.k == 2 or b.k == 2 { return verr("#VALUE!") }
    let x = 0
    if a.k == 1 or a.k == 4 { x = a.n }
    let y = 0
    if b.k == 1 or b.k == 4 { y = b.n }
    if op == "+" { return vnum(x + y) }
    if op == "-" { return vnum(x - y) }
    if op == "*" { return vnum(x * y) }
    if y == 0 { return verr("#DIV/0!") }
    return vnum(trunc_div(x, y))
}

fn neg_op(a: Val) -> Val {
    if a.k == 3 { return a }
    if a.k == 2 { return verr("#VALUE!") }
    if a.k == 1 or a.k == 4 { return vnum(-a.n) }
    return vnum(0)
}

fn concat_op(a: Val, b: Val) -> Val {
    if a.k == 3 { return a }
    if b.k == 3 { return b }
    return vtext(to_text(a) + to_text(b))
}

fn norm_val(x: Val, other: Val) -> Val {
    if x.k != 0 { return x }
    if other.k == 2 { return vtext("") }
    if other.k == 4 { return vbool(false) }
    return vnum(0)
}

fn compare_op(op: str, a0: Val, b0: Val) -> Val {
    if a0.k == 3 { return a0 }
    if b0.k == 3 { return b0 }
    let a = norm_val(a0, b0)
    let b = norm_val(b0, a0)
    let c = 0
    if a.k == 1 and b.k == 1 {
        if a.n < b.n {
            c = -1
        } elif a.n > b.n {
            c = 1
        }
    } elif a.k == 2 and b.k == 2 {
        if a.s < b.s {
            c = -1
        } elif a.s > b.s {
            c = 1
        }
    } elif a.k == 4 and b.k == 4 {
        if a.n < b.n {
            c = -1
        } elif a.n > b.n {
            c = 1
        }
    } else {
        return verr("#VALUE!")
    }
    let r = false
    if op == "=" {
        r = c == 0
    } elif op == "<>" {
        r = c != 0
    } elif op == "<" {
        r = c < 0
    } elif op == "<=" {
        r = c <= 0
    } elif op == ">" {
        r = c > 0
    } else {
        r = c >= 0
    }
    return vbool(r)
}

fn if_val(c: Val, x: Val, y: Val) -> Val {
    if c.k == 3 { return c }
    if c.k == 2 { return verr("#VALUE!") }
    if c.k == 0 or c.n == 0 { return y }
    return x
}

fn acc(a: Agg, v: Val) {
    if v.k == 3 {
        if a.err == "" { a.err = v.s }
        return
    }
    if v.k == 1 {
        if a.cnt == 0 {
            a.mn = v.n
            a.mx = v.n
        } else {
            if v.n < a.mn { a.mn = v.n }
            if v.n > a.mx { a.mx = v.n }
        }
        a.total += v.n
        a.cnt += 1
    }
}

fn at_op(p: P, s: str) -> bool {
    if p.pos >= len(p.toks) { return false }
    let t = p.toks[p.pos]
    return t.kind == 5 and t.s == s
}

fn expect_op(p: P, s: str) {
    if not at_op(p, s) { fail("bad") }
    p.pos += 1
}

fn cell_val(i: int) -> Val {
    let c = grid[i]
    if c.kind == 0 { return vempty() }
    if c.kind == 1 { return vnum(c.num) }
    if c.kind == 2 { return vtext(c.text) }
    if c.kind == 4 { return Val(k=4, n=c.num) }
    if cyc[i] { return verr("#CYCLE!") }
    if mstamp[i] == stamp { return mval[i] }
    let v = eval_formula(P(toks=c.toks, pos=0, dry=false))
    if v.k == 0 { v = vnum(0) }
    mstamp[i] = stamp
    mval[i] = v
    return v
}

fn p_agg(p: P, name: str) -> Val {
    let a = Agg()
    let more = true
    while more {
        if p.pos >= len(p.toks) { fail("bad") }
        let t = p.toks[p.pos]
        if t.kind == 3 {
            p.pos += 1
            if not (at_op(p, ",") or at_op(p, ")")) { fail("bad") }
            if not p.dry {
                let clo = min(t.c1, t.c2)
                let chi = max(t.c1, t.c2)
                let rlo = min(t.r1, t.r2)
                let rhi = max(t.r1, t.r2)
                for r in range(rlo, rhi + 1) {
                    for c in range(clo, chi + 1) {
                        acc(a, cell_val(c * 1000 + r))
                    }
                }
            }
        } else {
            let v = p_comparison(p)
            acc(a, v)
        }
        if at_op(p, ",") {
            p.pos += 1
        } elif at_op(p, ")") {
            p.pos += 1
            more = false
        } else {
            fail("bad")
        }
    }
    if a.err != "" { return verr(a.err) }
    if name == "SUM" { return vnum(a.total) }
    if name == "COUNT" { return vnum(a.cnt) }
    if name == "MIN" {
        if a.cnt == 0 { return vnum(0) }
        return vnum(a.mn)
    }
    if a.cnt == 0 { return vnum(0) }
    return vnum(a.mx)
}

fn p_if(p: P) -> Val {
    let c = p_comparison(p)
    expect_op(p, ",")
    let x = p_comparison(p)
    expect_op(p, ",")
    let y = p_comparison(p)
    expect_op(p, ")")
    return if_val(c, x, y)
}

fn p_not(p: P) -> Val {
    let v = p_comparison(p)
    expect_op(p, ")")
    if v.k == 3 { return v }
    if v.k == 2 { return verr("#VALUE!") }
    if v.k == 0 { return vbool(true) }
    return vbool(v.n == 0)
}

fn p_primary(p: P) -> Val {
    if p.pos >= len(p.toks) { fail("bad") }
    let t = p.toks[p.pos]
    if t.kind == 0 {
        p.pos += 1
        return vnum(int(t.s))
    }
    if t.kind == 1 {
        p.pos += 1
        return vtext(t.s[1:len(t.s) - 1])
    }
    if t.kind == 2 {
        p.pos += 1
        if p.dry { return vempty() }
        return cell_val(t.c1 * 1000 + t.r1)
    }
    if t.kind == 4 {
        p.pos += 1
        return verr("#REF!")
    }
    if t.kind == 7 {
        p.pos += 1
        return vbool(t.s == "TRUE")
    }
    if t.kind == 5 and t.s == "(" {
        p.pos += 1
        let v = p_comparison(p)
        expect_op(p, ")")
        return v
    }
    if t.kind == 6 {
        p.pos += 1
        expect_op(p, "(")
        if t.s == "IF" { return p_if(p) }
        if t.s == "NOT" { return p_not(p) }
        return p_agg(p, t.s)
    }
    fail("bad")
    return vempty()
}

fn p_unary(p: P) -> Val {
    if at_op(p, "-") {
        p.pos += 1
        return neg_op(p_unary(p))
    }
    return p_primary(p)
}

fn p_product(p: P) -> Val {
    let a = p_unary(p)
    while at_op(p, "*") or at_op(p, "/") {
        let op = p.toks[p.pos].s
        p.pos += 1
        let b = p_unary(p)
        a = arith(op, a, b)
    }
    return a
}

fn p_sum(p: P) -> Val {
    let a = p_product(p)
    while at_op(p, "+") or at_op(p, "-") {
        let op = p.toks[p.pos].s
        p.pos += 1
        let b = p_product(p)
        a = arith(op, a, b)
    }
    return a
}

fn p_concat(p: P) -> Val {
    let a = p_sum(p)
    while at_op(p, "&") {
        p.pos += 1
        let b = p_sum(p)
        a = concat_op(a, b)
    }
    return a
}

fn p_comparison(p: P) -> Val {
    let a = p_concat(p)
    if p.pos < len(p.toks) and p.toks[p.pos].kind == 5 {
        let op = p.toks[p.pos].s
        if op == "=" or op == "<>" or op == "<" or op == "<=" or op == ">" or op == ">=" {
            p.pos += 1
            let b = p_concat(p)
            return compare_op(op, a, b)
        }
    }
    return a
}

fn eval_formula(p: P) -> Val {
    expect_op(p, "=")
    let v = p_comparison(p)
    if p.pos != len(p.toks) { fail("bad") }
    return v
}

fn compile(s: str) -> [Tok] {
    try {
        let toks = tokenize(s)
        eval_formula(P(toks=toks, pos=0, dry=true))
        return toks
    } catch e {
        return []
    }
}

fn deps(v: int) -> [int] {
    let out: [int] = []
    for t in grid[v].toks {
        if t.kind == 2 {
            let i = t.c1 * 1000 + t.r1
            if grid[i].kind == 3 { out.append(i) }
        } elif t.kind == 3 {
            let clo = min(t.c1, t.c2)
            let chi = max(t.c1, t.c2)
            let rlo = min(t.r1, t.r2)
            let rhi = max(t.r1, t.r2)
            for f in fcells {
                let fc = f // 1000
                let fr = f % 1000
                if fc >= clo and fc <= chi and fr >= rlo and fr <= rhi { out.append(f) }
            }
        }
    }
    return out
}

fn strong(v: int) {
    tindex[v] = counter
    tlow[v] = counter
    counter += 1
    stk.append(v)
    onstk[v] = true
    for w in deps(v) {
        if w == v { cyc[v] = true }
        if tindex[w] == -1 {
            strong(w)
            tlow[v] = min(tlow[v], tlow[w])
        } elif onstk[w] {
            tlow[v] = min(tlow[v], tindex[w])
        }
    }
    if tlow[v] == tindex[v] {
        let members: [int] = []
        while true {
            let w = stk.pop()
            onstk[w] = false
            members.append(w)
            if w == v { break }
        }
        if len(members) > 1 {
            for w in members {
                cyc[w] = true
            }
        }
    }
}

fn prepare() {
    fcells.clear()
    for i in range(26000) {
        if grid[i].kind == 3 { fcells.append(i) }
    }
    for f in fcells {
        tindex[f] = -1
        onstk[f] = false
        cyc[f] = false
    }
    counter = 0
    stamp += 1
    for f in fcells {
        if tindex[f] == -1 { strong(f) }
    }
}

fn is_number(s: str) -> bool {
    let n = len(s)
    let k = 0
    if n > 0 and s[0] == "-" { k = 1 }
    let d = n - k
    if d < 1 or d > 15 { return false }
    for j in range(k, n) {
        if not is_digit(s[j]) { return false }
    }
    return true
}

fn cell_idx(name: str) -> int {
    let c = letter_index(name[0])
    let r = int(name[1:])
    return c * 1000 + r
}

fn do_set(rest: str) {
    let sp = rest.find(" ")
    let i = cell_idx(rest[0:sp])
    let content = rest[sp + 1:]
    if content[0] == "=" {
        let toks = compile(content)
        if len(toks) == 0 {
            print("error: bad formula")
        } else {
            grid[i] = Cell(kind=3, toks=toks)
        }
    } elif content.lower() == "true" {
        grid[i] = Cell(kind=4, num=1)
    } elif content.lower() == "false" {
        grid[i] = Cell(kind=4, num=0)
    } elif is_number(content) {
        grid[i] = Cell(kind=1, num=int(content))
    } else {
        grid[i] = Cell(kind=2, text=content)
    }
}

fn do_copy(rest: str) {
    let parts = rest.split(" ")
    let src = cell_idx(parts[0])
    let dst = cell_idx(parts[1])
    let dc = dst // 1000 - src // 1000
    let dr = dst % 1000 - src % 1000
    let c = grid[src]
    if c.kind == 0 {
        grid[dst] = Cell()
    } elif c.kind == 3 {
        grid[dst] = Cell(kind=3, toks=adapt(c.toks, 0, dc, dr))
    } else {
        grid[dst] = Cell(kind=c.kind, num=c.num, text=c.text)
    }
}

fn do_insert(n: int) {
    for c in range(26) {
        if grid[c * 1000 + 999].kind != 0 {
            print("error: sheet full")
            return
        }
    }
    for c in range(26) {
        let base = c * 1000
        let r = 999
        while r > n {
            grid[base + r] = grid[base + r - 1]
            r -= 1
        }
        grid[base + n] = Cell()
    }
    for i in range(26000) {
        if grid[i].kind == 3 { grid[i] = Cell(kind=3, toks=adapt(grid[i].toks, 1, n, 0)) }
    }
}

fn do_delete(n: int) {
    for c in range(26) {
        let base = c * 1000
        for r in range(n, 999) {
            grid[base + r] = grid[base + r + 1]
        }
        grid[base + 999] = Cell()
    }
    for i in range(26000) {
        if grid[i].kind == 3 { grid[i] = Cell(kind=3, toks=adapt(grid[i].toks, 2, n, 0)) }
    }
}

fn val_str(v: Val) -> str {
    if v.k == 1 { return str(v.n) }
    if v.k == 2 or v.k == 3 { return v.s }
    if v.k == 4 {
        if v.n == 1 { return "TRUE" }
        return "FALSE"
    }
    return ""
}

fn do_get(i: int) {
    if grid[i].kind == 0 {
        print("(empty)")
        return
    }
    prepare()
    print(val_str(cell_val(i)))
}

fn do_formula(i: int) {
    let c = grid[i]
    if c.kind == 0 {
        print("(empty)")
    } elif c.kind == 1 {
        print(str(c.num))
    } elif c.kind == 2 {
        print(c.text)
    } elif c.kind == 4 {
        print(val_str(Val(k=4, n=c.num)))
    } else {
        print(formula_str(c.toks))
    }
}

fn do_show(rest: str) {
    let k = rest.find(":")
    let a = cell_idx(rest[0:k])
    let b = cell_idx(rest[k + 1:])
    let c1 = min(a // 1000, b // 1000)
    let c2 = max(a // 1000, b // 1000)
    let r1 = min(a % 1000, b % 1000)
    let r2 = max(a % 1000, b % 1000)
    prepare()
    for r in range(r1, r2 + 1) {
        let parts: [str] = []
        for c in range(c1, c2 + 1) {
            parts.append(val_str(cell_val(c * 1000 + r)))
        }
        print("|".join(parts))
    }
}

fn run(line: str) {
    let sp = line.find(" ")
    let cmd = line
    let rest = ""
    if sp >= 0 {
        cmd = line[0:sp]
        rest = line[sp + 1:]
    }
    if cmd == "set" {
        do_set(rest)
    } elif cmd == "clear" {
        grid[cell_idx(rest)] = Cell()
    } elif cmd == "get" {
        do_get(cell_idx(rest))
    } elif cmd == "formula" {
        do_formula(cell_idx(rest))
    } elif cmd == "show" {
        do_show(rest)
    } elif cmd == "copy" {
        do_copy(rest)
    } elif cmd == "insert" {
        do_insert(int(rest))
    } elif cmd == "delete" {
        do_delete(int(rest))
    }
}

fn main() {
    for i in range(26000) {
        grid.append(Cell())
        tindex.append(-1)
        tlow.append(0)
        onstk.append(false)
        cyc.append(false)
        mstamp.append(0)
        mval.append(vempty())
    }
    for line in read_lines() {
        if len(line) > 0 { run(line) }
    }
}
```