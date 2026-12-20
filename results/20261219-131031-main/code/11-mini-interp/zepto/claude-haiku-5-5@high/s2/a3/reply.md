The bug was aliasing in the parser. `parse_block_init` pushed the parameter list itself onto the scope stack, so a later `let` in the body appended to that same list. `fill` then looked like it had three parameters, which produced the spurious "wrong argument count". The fix is to push a copy.

```zepto
# Mini interpreter

struct Tok { kind: str, text: str, line: int, val: int }

struct Arr { id: int, items: [Val] }

struct Func { name: str, params: [str], body: [Stmt], line: int }

enum Val {
    VInt(n: int)
    VArr(a: Arr)
}

enum Expr {
    Num(v: int, line: int)
    Var(name: str, line: int)
    Index(base: Expr, idx: Expr, line: int)
    Bin(op: str, a: Expr, b: Expr, line: int)
    Un(op: str, a: Expr, line: int)
    Call(name: str, args: [Expr], line: int)
    ArrNew(a: Expr, line: int)
    LenE(a: Expr, line: int)
    ArrLit(items: [Expr], line: int)
}

enum Stmt {
    Let(name: str, e: Expr)
    Assign(name: str, nline: int, idxs: [Expr], ilines: [int], e: Expr)
    ExprS(e: Expr)
    Print(e: Expr)
    If(c: Expr, line: int, thenb: [Stmt], elseb: [Stmt])
    While(c: Expr, line: int, body: [Stmt])
    Break
    Continue
    Return(e: Expr)
    Block(body: [Stmt])
}

let keywords = ["fn", "let", "if", "else", "while", "break", "continue", "return", "print", "array", "len"]
let toks: [Tok] = []
let pos = 0
let scopes: [[str]] = []
let fnnames: [str] = []
let funcs: [Func] = []
let tops: [Stmt] = []
let in_fn = false
let loop_depth = 0
let vnames: [str] = []
let vvals: [Val] = []
let fbase = 0
let depth = 0
let retval: Val = VInt(0)
let arrcount = 0

fn maxv() -> int {
    return 9223372036854775807
}

fn minv() -> int {
    return -9223372036854775807 - 1
}

fn synerr(line: int) {
    fail(str(line))
}

fn rt(line: int, kind: str) {
    fail(str(line) + "|" + kind)
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn is_alpha(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
}

fn lex(src: str) -> [Tok] {
    let out: [Tok] = []
    let n = len(src)
    let i = 0
    let line = 1
    let ops2 = ["==", "!=", "<=", ">=", "&&", "||"]
    let ops1 = "+-*/%<>!=()[]{},;"
    while i < n {
        let c = src[i]
        if c == "\n" {
            line += 1
            i += 1
        } elif c == " " or c == "\t" or c == "\x0d" {
            i += 1
        } elif c == "#" {
            while i < n and src[i] != "\n" {
                i += 1
            }
        } elif is_alpha(c) {
            let j = i
            while j < n and (is_alpha(src[j]) or is_digit(src[j])) {
                j += 1
            }
            let w = src[i:j]
            if w in keywords {
                out.append(Tok("KW", w, line, 0))
            } else {
                out.append(Tok("ID", w, line, 0))
            }
            i = j
        } elif is_digit(c) {
            let j = i
            let v = 0
            let bad = false
            while j < n and is_digit(src[j]) {
                let d = ord(src[j]) - 48
                if not bad {
                    if v > (maxv() - d) // 10 {
                        bad = true
                    } else {
                        v = v * 10 + d
                    }
                }
                j += 1
            }
            if bad {
                out.append(Tok("BAD", "<bad>", line, 0))
            } else {
                out.append(Tok("INT", src[i:j], line, v))
            }
            i = j
        } else {
            let done = false
            if i + 1 < n {
                let two = src[i:i + 2]
                if two in ops2 {
                    out.append(Tok("OP", two, line, 0))
                    i += 2
                    done = true
                }
            }
            if not done {
                if ops1.find(c) >= 0 {
                    out.append(Tok("OP", c, line, 0))
                } else {
                    out.append(Tok("BAD", "<bad>", line, 0))
                }
                i += 1
            }
        }
    }
    let lastline = 1
    if len(out) > 0 {
        lastline = out[len(out) - 1].line
    }
    out.append(Tok("EOF", "", lastline, 0))
    return out
}

fn cur() -> Tok {
    return toks[pos]
}

fn expect(s: str) {
    let t = cur()
    if t.text != s {
        synerr(t.line)
    }
    pos += 1
}

fn is_assign_ahead() -> bool {
    let i = pos + 1
    while toks[i].text == "[" {
        let dep = 0
        while true {
            let tk = toks[i]
            if tk.kind == "EOF" {
                return false
            }
            if tk.text == "[" {
                dep += 1
            }
            if tk.text == "]" {
                dep -= 1
            }
            i += 1
            if dep == 0 {
                break
            }
        }
    }
    return toks[i].text == "="
}

fn parse_expr() -> Expr {
    return parse_or()
}

fn parse_or() -> Expr {
    let e = parse_and()
    while cur().text == "||" {
        let t = cur()
        pos += 1
        let r = parse_and()
        e = Bin("||", e, r, t.line)
    }
    return e
}

fn parse_and() -> Expr {
    let e = parse_eq()
    while cur().text == "&&" {
        let t = cur()
        pos += 1
        let r = parse_eq()
        e = Bin("&&", e, r, t.line)
    }
    return e
}

fn parse_eq() -> Expr {
    let e = parse_rel()
    let op = cur().text
    if op == "==" or op == "!=" {
        let t = cur()
        pos += 1
        let r = parse_rel()
        e = Bin(t.text, e, r, t.line)
    }
    return e
}

fn parse_rel() -> Expr {
    let e = parse_sum()
    let op = cur().text
    if op == "<" or op == "<=" or op == ">" or op == ">=" {
        let t = cur()
        pos += 1
        let r = parse_sum()
        e = Bin(t.text, e, r, t.line)
    }
    return e
}

fn parse_sum() -> Expr {
    let e = parse_prod()
    while cur().text == "+" or cur().text == "-" {
        let t = cur()
        pos += 1
        let r = parse_prod()
        e = Bin(t.text, e, r, t.line)
    }
    return e
}

fn parse_prod() -> Expr {
    let e = parse_unary()
    while cur().text == "*" or cur().text == "/" or cur().text == "%" {
        let t = cur()
        pos += 1
        let r = parse_unary()
        e = Bin(t.text, e, r, t.line)
    }
    return e
}

fn parse_unary() -> Expr {
    let t = cur()
    if t.text == "-" or t.text == "!" {
        pos += 1
        let a = parse_unary()
        return Un(t.text, a, t.line)
    }
    return parse_postfix()
}

fn parse_postfix() -> Expr {
    let e = parse_primary()
    while cur().text == "[" {
        let t = cur()
        pos += 1
        let ix = parse_expr()
        expect("]")
        e = Index(e, ix, t.line)
    }
    return e
}

fn parse_args(close: str) -> [Expr] {
    let out: [Expr] = []
    if cur().text == close {
        pos += 1
        return out
    }
    while true {
        out.append(parse_expr())
        if cur().text == "," {
            pos += 1
        } else {
            break
        }
    }
    expect(close)
    return out
}

fn parse_primary() -> Expr {
    let t = cur()
    if t.kind == "INT" {
        pos += 1
        return Num(t.val, t.line)
    }
    if t.kind == "ID" {
        pos += 1
        if cur().text == "(" {
            pos += 1
            let args = parse_args(")")
            return Call(t.text, args, t.line)
        }
        return Var(t.text, t.line)
    }
    if t.text == "array" or t.text == "len" {
        pos += 1
        expect("(")
        let inner = parse_expr()
        expect(")")
        if t.text == "array" {
            return ArrNew(inner, t.line)
        }
        return LenE(inner, t.line)
    }
    if t.text == "(" {
        pos += 1
        let pe = parse_expr()
        expect(")")
        return pe
    }
    if t.text == "[" {
        pos += 1
        let items = parse_args("]")
        return ArrLit(items, t.line)
    }
    synerr(t.line)
    return Num(0, 0)
}

fn parse_block() -> [Stmt] {
    let empty: [str] = []
    return parse_block_init(empty)
}

fn parse_block_init(init: [str]) -> [Stmt] {
    expect("{")
    scopes.append(init.copy())
    let out: [Stmt] = []
    while cur().text != "}" {
        out.append(parse_stmt())
    }
    pos += 1
    scopes.pop()
    return out
}

fn parse_if() -> Stmt {
    let t = cur()
    pos += 1
    expect("(")
    let c = parse_expr()
    expect(")")
    let thenb = parse_block()
    let elseb: [Stmt] = []
    if cur().text == "else" {
        pos += 1
        if cur().text == "if" {
            let inner = parse_if()
            elseb.append(inner)
        } else {
            elseb = parse_block()
        }
    }
    return If(c, t.line, thenb, elseb)
}

fn parse_stmt() -> Stmt {
    let t = cur()
    if t.text == "let" {
        pos += 1
        let nm = cur()
        if nm.kind != "ID" {
            synerr(nm.line)
        }
        if nm.text in scopes[len(scopes) - 1] {
            synerr(nm.line)
        }
        pos += 1
        expect("=")
        let le = parse_expr()
        expect(";")
        scopes[len(scopes) - 1].append(nm.text)
        return Let(nm.text, le)
    }
    if t.text == "print" {
        pos += 1
        let pe = parse_expr()
        expect(";")
        return Print(pe)
    }
    if t.text == "if" {
        return parse_if()
    }
    if t.text == "while" {
        pos += 1
        expect("(")
        let wc = parse_expr()
        expect(")")
        loop_depth += 1
        let body = parse_block()
        loop_depth -= 1
        return While(wc, t.line, body)
    }
    if t.text == "break" {
        if loop_depth == 0 {
            synerr(t.line)
        }
        pos += 1
        expect(";")
        return Break
    }
    if t.text == "continue" {
        if loop_depth == 0 {
            synerr(t.line)
        }
        pos += 1
        expect(";")
        return Continue
    }
    if t.text == "return" {
        if not in_fn {
            synerr(t.line)
        }
        pos += 1
        let re: Expr = Num(0, t.line)
        if cur().text != ";" {
            re = parse_expr()
        }
        expect(";")
        return Return(re)
    }
    if t.text == "{" {
        let blk = parse_block()
        return Block(blk)
    }
    if t.kind == "ID" and is_assign_ahead() {
        pos += 1
        let idxs: [Expr] = []
        let ilines: [int] = []
        while cur().text == "[" {
            let lt = cur()
            pos += 1
            let ie = parse_expr()
            expect("]")
            idxs.append(ie)
            ilines.append(lt.line)
        }
        expect("=")
        let rhs = parse_expr()
        expect(";")
        return Assign(t.text, t.line, idxs, ilines, rhs)
    }
    let es = parse_expr()
    expect(";")
    return ExprS(es)
}

fn parse_fn() {
    pos += 1
    let nm = cur()
    if nm.kind != "ID" {
        synerr(nm.line)
    }
    if nm.text in fnnames {
        synerr(nm.line)
    }
    fnnames.append(nm.text)
    pos += 1
    expect("(")
    let params: [str] = []
    if cur().text != ")" {
        while true {
            let p = cur()
            if p.kind != "ID" {
                synerr(p.line)
            }
            if p.text in params {
                synerr(p.line)
            }
            params.append(p.text)
            pos += 1
            if cur().text == "," {
                pos += 1
            } else {
                break
            }
        }
    }
    expect(")")
    in_fn = true
    let body = parse_block_init(params)
    in_fn = false
    funcs.append(Func(nm.text, params, body, nm.line))
}

fn parse_program() {
    let top: [str] = []
    scopes.append(top)
    while cur().kind != "EOF" {
        if cur().text == "fn" {
            parse_fn()
        } else {
            tops.append(parse_stmt())
        }
    }
}

fn b2i(c: bool) -> int {
    if c {
        return 1
    }
    return 0
}

fn is_arr(v: Val) -> bool {
    match v {
        VArr(a) => { return true }
        VInt(n) => { return false }
    }
    return false
}

fn ival(v: Val) -> int {
    match v {
        VInt(n) => { return n }
        VArr(a) => { return 0 }
    }
    return 0
}

fn aid(v: Val) -> int {
    match v {
        VArr(a) => { return a.id }
        VInt(n) => { return -1 }
    }
    return -1
}

fn toint(v: Val, line: int) -> int {
    match v {
        VInt(n) => { return n }
        VArr(a) => { rt(line, "type error") }
    }
    return 0
}

fn arr_items(v: Val, line: int) -> [Val] {
    match v {
        VArr(a) => { return a.items }
        VInt(n) => { rt(line, "type error") }
    }
    let none_items: [Val] = []
    return none_items
}

fn index_val(base: Val, iv: Val, line: int) -> Val {
    let items = arr_items(base, line)
    let ix = toint(iv, line)
    if ix < 0 or ix >= len(items) {
        rt(line, "index out of range")
    }
    return items[ix]
}

fn new_arr(items: [Val]) -> Val {
    arrcount += 1
    return VArr(Arr(arrcount, items))
}

fn binop(op: str, x: Val, y: Val, line: int) -> Val {
    if op == "==" or op == "!=" {
        if is_arr(x) != is_arr(y) {
            rt(line, "type error")
        }
        let same = false
        if is_arr(x) {
            same = aid(x) == aid(y)
        } else {
            same = ival(x) == ival(y)
        }
        if op == "==" {
            return VInt(b2i(same))
        }
        return VInt(b2i(not same))
    }
    let a = toint(x, line)
    let b = toint(y, line)
    if op == "+" {
        if b > 0 and a > maxv() - b {
            rt(line, "overflow")
        }
        if b < 0 and a < minv() - b {
            rt(line, "overflow")
        }
        return VInt(a + b)
    }
    if op == "-" {
        if b < 0 and a > maxv() + b {
            rt(line, "overflow")
        }
        if b > 0 and a < minv() + b {
            rt(line, "overflow")
        }
        return VInt(a - b)
    }
    if op == "*" {
        let p = big(a) * big(b)
        if p > big(maxv()) or p < big(minv()) {
            rt(line, "overflow")
        }
        return VInt(a * b)
    }
    if op == "/" {
        if b == 0 {
            rt(line, "division by zero")
        }
        if a == minv() and b == -1 {
            rt(line, "overflow")
        }
        return VInt(trunc_div(a, b))
    }
    if op == "%" {
        if b == 0 {
            rt(line, "division by zero")
        }
        if a == minv() and b == -1 {
            return VInt(0)
        }
        return VInt(trunc_mod(a, b))
    }
    if op == "<" {
        return VInt(b2i(a < b))
    }
    if op == "<=" {
        return VInt(b2i(a <= b))
    }
    if op == ">" {
        return VInt(b2i(a > b))
    }
    return VInt(b2i(a >= b))
}

fn lookup(name: str, line: int) -> int {
    let i = len(vnames) - 1
    while i >= fbase {
        if vnames[i] == name {
            return i
        }
        i -= 1
    }
    rt(line, "undefined variable")
    return 0
}

fn cut_vars(n: int) {
    while len(vnames) > n {
        vnames.pop()
        vvals.pop()
    }
}

fn ev_bin(op: str, a: Expr, b: Expr, line: int) -> Val {
    if op == "&&" {
        let x1 = toint(ev(a), line)
        if x1 == 0 {
            return VInt(0)
        }
        let y1 = toint(ev(b), line)
        return VInt(b2i(y1 != 0))
    }
    if op == "||" {
        let x2 = toint(ev(a), line)
        if x2 != 0 {
            return VInt(1)
        }
        let y2 = toint(ev(b), line)
        return VInt(b2i(y2 != 0))
    }
    let xv = ev(a)
    let yv = ev(b)
    return binop(op, xv, yv, line)
}

fn ev(e: Expr) -> Val {
    match e {
        Num(v, line) => { return VInt(v) }
        Var(name, line) => { return vvals[lookup(name, line)] }
        Index(bx, ix, line) => {
            let bv = ev(bx)
            let iv = ev(ix)
            return index_val(bv, iv, line)
        }
        Bin(op, a, b, line) => { return ev_bin(op, a, b, line) }
        Un(op, a, line) => {
            let uv = toint(ev(a), line)
            if op == "!" {
                return VInt(b2i(uv == 0))
            }
            if uv == minv() {
                rt(line, "overflow")
            }
            return VInt(-uv)
        }
        Call(name, args, line) => { return call_fn(name, args, line) }
        ArrNew(a, line) => {
            let n = toint(ev(a), line)
            if n < 0 {
                rt(line, "negative size")
            }
            let items: [Val] = []
            for k in range(n) {
                items.append(VInt(0))
            }
            return new_arr(items)
        }
        LenE(a, line) => {
            let litems = arr_items(ev(a), line)
            return VInt(len(litems))
        }
        ArrLit(elems, line) => {
            let vals: [Val] = []
            for x in elems {
                vals.append(ev(x))
            }
            return new_arr(vals)
        }
    }
    return VInt(0)
}

fn call_fn(name: str, args: [Expr], line: int) -> Val {
    let fi = -1
    let fk = 0
    while fk < len(funcs) {
        if funcs[fk].name == name {
            fi = fk
            break
        }
        fk += 1
    }
    if fi < 0 {
        rt(line, "undefined function")
    }
    let f = funcs[fi]
    if len(args) != len(f.params) {
        rt(line, "wrong argument count")
    }
    let vals: [Val] = []
    for a in args {
        vals.append(ev(a))
    }
    if depth >= 1000 {
        rt(line, "stack overflow")
    }
    let saved_base = fbase
    let saved_len = len(vnames)
    fbase = saved_len
    for k in range(len(f.params)) {
        vnames.append(f.params[k])
        vvals.append(vals[k])
    }
    depth += 1
    let st = run_block(f.body)
    depth -= 1
    cut_vars(saved_len)
    fbase = saved_base
    if st == 3 {
        return retval
    }
    return VInt(0)
}

fn run_block(stmts: [Stmt]) -> int {
    let mark = len(vnames)
    for s in stmts {
        let r = run_stmt(s)
        if r != 0 {
            cut_vars(mark)
            return r
        }
    }
    cut_vars(mark)
    return 0
}

fn fmt(v: Val, stk: [int]) -> str {
    match v {
        VInt(n) => { return str(n) }
        VArr(a) => {
            if a.id in stk {
                return "[...]"
            }
            stk.append(a.id)
            let parts: [str] = []
            for x in a.items {
                parts.append(fmt(x, stk))
            }
            stk.pop()
            return "[" + ", ".join(parts) + "]"
        }
    }
    return ""
}

fn run_stmt(s: Stmt) -> int {
    match s {
        Let(name, e) => {
            let lv = ev(e)
            vnames.append(name)
            vvals.append(lv)
            return 0
        }
        Assign(name, nline, idxs, ilines, e) => {
            let slot = lookup(name, nline)
            let k = len(idxs)
            if k == 0 {
                let av = ev(e)
                vvals[slot] = av
                return 0
            }
            let base = vvals[slot]
            for j in range(k - 1) {
                let ij = ev(idxs[j])
                base = index_val(base, ij, ilines[j])
            }
            let ik = ev(idxs[k - 1])
            let rv = ev(e)
            let ln = ilines[k - 1]
            let items = arr_items(base, ln)
            let ii = toint(ik, ln)
            if ii < 0 or ii >= len(items) {
                rt(ln, "index out of range")
            }
            items[ii] = rv
            return 0
        }
        ExprS(e) => {
            ev(e)
            return 0
        }
        Print(e) => {
            let pv = ev(e)
            let stk: [int] = []
            print(fmt(pv, stk))
            return 0
        }
        If(c, line, thenb, elseb) => {
            let cv = toint(ev(c), line)
            if cv != 0 {
                return run_block(thenb)
            }
            return run_block(elseb)
        }
        While(c, line, body) => {
            while true {
                let wv = toint(ev(c), line)
                if wv == 0 {
                    break
                }
                let st = run_block(body)
                if st == 1 {
                    break
                }
                if st == 3 {
                    return 3
                }
            }
            return 0
        }
        Break => { return 1 }
        Continue => { return 2 }
        Return(e) => {
            retval = ev(e)
            return 3
        }
        Block(body) => { return run_block(body) }
    }
    return 0
}

fn run_all() {
    for s in tops {
        run_stmt(s)
    }
}

fn main() {
    let src = read_all()
    toks = lex(src)
    try {
        parse_program()
    } catch e {
        print(f"SYNTAX ERROR line {e}")
        return
    }
    try {
        run_all()
    } catch e {
        let k = e.find("|")
        let ln = e[0:k]
        let kind = e[k + 1:len(e)]
        print(f"RUNTIME ERROR line {ln}: {kind}")
    }
}
```