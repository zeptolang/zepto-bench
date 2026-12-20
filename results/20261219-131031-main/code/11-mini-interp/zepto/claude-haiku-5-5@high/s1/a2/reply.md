```zepto
# Mini interpreter: reads one Mini program, checks it, then runs it.

struct Tok { kind: str, text: str, num: int, line: int }

struct Func { name: str, params: [str], body: [Stmt] }

struct Prog { funcs: [Func], stmts: [Stmt] }

struct Val { is_arr: bool, n: int, id: int, items: [Val] }

type Scope = {str: Val}

struct Parser { toks: [Tok], pos: int, loop_depth: int, in_func: bool, scopes: [[str]], fnames: [str], funcs: [Func] }

struct Interp { funcs: {str: Func}, scopes: [Scope], depth: int, next_id: int, retval: Val }

enum Expr {
    Lit(line: int, v: int)
    Var(line: int, name: str)
    Idx(line: int, base: Expr, index: Expr)
    Call(line: int, name: str, args: [Expr])
    ArrLit(line: int, items: [Expr])
    ArrNew(line: int, size: Expr)
    Len(line: int, arg: Expr)
    Un(line: int, op: str, a: Expr)
    Bin(line: int, op: str, a: Expr, b: Expr)
}

enum Stmt {
    Let(line: int, name: str, e: Expr)
    Assign(line: int, name: str, idxs: [Expr], ilines: [int], e: Expr)
    ExprS(line: int, e: Expr)
    Print(line: int, e: Expr)
    If(line: int, c: Expr, a: [Stmt], b: [Stmt])
    While(line: int, c: Expr, body: [Stmt])
    Break(line: int)
    Continue(line: int)
    Return(line: int, has: bool, e: Expr)
    Block(line: int, body: [Stmt])
}

# ---------- lexer ----------

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn is_alpha(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
}

fn is_kw(s: str) -> bool {
    return s in ["fn", "let", "if", "else", "while", "break", "continue", "return", "print", "array", "len"]
}

fn strip_zeros(s: str) -> str {
    let k = 0
    while k < len(s) - 1 and s[k] == "0" {
        k += 1
    }
    return s[k:]
}

fn valid_int(t: str) -> bool {
    if len(t) < 19 {
        return true
    }
    if len(t) > 19 {
        return false
    }
    return t <= "9223372036854775807"
}

fn tokenize(src: str) -> [Tok] {
    let toks: [Tok] = []
    let n = len(src)
    let i = 0
    let line = 1
    while i < n {
        let c = src[i]
        if c == "\n" {
            line += 1
            i += 1
        } elif c == " " or c == "\t" or c == "\r" {
            i += 1
        } elif c == "#" {
            while i < n and src[i] != "\n" {
                i += 1
            }
        } elif is_digit(c) {
            let j = i
            while j < n and is_digit(src[j]) {
                j += 1
            }
            let t = strip_zeros(src[i:j])
            i = j
            if valid_int(t) {
                toks.append(Tok("int", t, int(t), line))
            } else {
                toks.append(Tok("bad", "", 0, line))
            }
        } elif is_alpha(c) {
            let j = i
            while j < n and (is_alpha(src[j]) or is_digit(src[j])) {
                j += 1
            }
            let s = src[i:j]
            i = j
            if is_kw(s) {
                toks.append(Tok("kw", s, 0, line))
            } else {
                toks.append(Tok("id", s, 0, line))
            }
        } else {
            let two = ""
            if i + 1 < n {
                two = src[i:i + 2]
            }
            if two in ["==", "!=", "<=", ">=", "&&", "||"] {
                toks.append(Tok("op", two, 0, line))
                i += 2
            } elif c in ["+", "-", "*", "/", "%", "<", ">", "!", "=", "(", ")", "[", "]", "{", "}", ",", ";"] {
                toks.append(Tok("op", c, 0, line))
                i += 1
            } else {
                toks.append(Tok("bad", "", 0, line))
                i += 1
            }
        }
    }
    toks.append(Tok("eof", "", 0, line))
    return toks
}

# ---------- parser ----------

fn p_cur(p: Parser) -> Tok {
    return p.toks[p.pos]
}

fn p_at(p: Parser, s: str) -> bool {
    return p.toks[p.pos].text == s
}

fn p_fail(p: Parser) {
    let t = p.toks[p.pos]
    let line = t.line
    if t.kind == "eof" {
        line = p.toks[len(p.toks) - 2].line
    }
    fail(f"SYNTAX ERROR line {line}")
}

fn p_expect(p: Parser, s: str) {
    if not p_at(p, s) {
        p_fail(p)
    }
    p.pos += 1
}

fn p_parse_program(p: Parser) -> Prog {
    let stmts: [Stmt] = []
    while p.toks[p.pos].kind != "eof" {
        if p_at(p, "fn") {
            p_parse_fn(p)
        } else {
            stmts.append(p_parse_stmt(p))
        }
    }
    return Prog(p.funcs, stmts)
}

fn p_parse_fn(p: Parser) {
    p.pos += 1
    let t = p_cur(p)
    if t.kind != "id" or t.text in p.fnames {
        p_fail(p)
    }
    p.fnames.append(t.text)
    p.pos += 1
    p_expect(p, "(")
    let params: [str] = []
    if not p_at(p, ")") {
        while true {
            let q = p_cur(p)
            if q.kind != "id" or q.text in params {
                p_fail(p)
            }
            params.append(q.text)
            p.pos += 1
            if p_at(p, ",") {
                p.pos += 1
            } else {
                break
            }
        }
    }
    p_expect(p, ")")
    let saved_loop = p.loop_depth
    let saved_fn = p.in_func
    p.loop_depth = 0
    p.in_func = true
    let body = p_parse_block(p, params.copy())
    p.loop_depth = saved_loop
    p.in_func = saved_fn
    p.funcs.append(Func(t.text, params, body))
}

fn p_parse_block(p: Parser, extra: [str]) -> [Stmt] {
    p_expect(p, "{")
    p.scopes.append(extra)
    let stmts: [Stmt] = []
    while not p_at(p, "}") {
        stmts.append(p_parse_stmt(p))
    }
    p.pos += 1
    p.scopes.pop()
    return stmts
}

fn p_skip_br(p: Parser, k: int) -> int {
    let depth = 0
    let j = k
    while j < len(p.toks) {
        let t = p.toks[j]
        if t.kind == "eof" or t.kind == "bad" {
            return -1
        }
        if t.kind == "op" and t.text == "[" {
            depth += 1
        } elif t.kind == "op" and t.text == "]" {
            depth -= 1
            if depth == 0 {
                return j + 1
            }
        }
        j += 1
    }
    return -1
}

fn p_is_assign(p: Parser) -> bool {
    let k = p.pos + 1
    while p.toks[k].kind == "op" and p.toks[k].text == "[" {
        let j = p_skip_br(p, k)
        if j < 0 {
            return false
        }
        k = j
    }
    return p.toks[k].kind == "op" and p.toks[k].text == "="
}

fn p_parse_stmt(p: Parser) -> Stmt {
    let t = p_cur(p)
    if t.kind == "kw" {
        if t.text == "let" {
            p.pos += 1
            let nt = p_cur(p)
            if nt.kind != "id" {
                p_fail(p)
            }
            let top = p.scopes[len(p.scopes) - 1]
            if nt.text in top {
                p_fail(p)
            }
            top.append(nt.text)
            p.pos += 1
            p_expect(p, "=")
            let e = p_parse_expr(p)
            p_expect(p, ";")
            return Let(nt.line, nt.text, e)
        }
        if t.text == "print" {
            p.pos += 1
            let e = p_parse_expr(p)
            p_expect(p, ";")
            return Print(t.line, e)
        }
        if t.text == "if" {
            return p_parse_if(p)
        }
        if t.text == "while" {
            p.pos += 1
            p_expect(p, "(")
            let c = p_parse_expr(p)
            p_expect(p, ")")
            p.loop_depth += 1
            let body = p_parse_block(p, [])
            p.loop_depth -= 1
            return While(t.line, c, body)
        }
        if t.text == "break" or t.text == "continue" {
            if p.loop_depth == 0 {
                p_fail(p)
            }
            p.pos += 1
            p_expect(p, ";")
            if t.text == "break" {
                return Break(t.line)
            }
            return Continue(t.line)
        }
        if t.text == "return" {
            if not p.in_func {
                p_fail(p)
            }
            p.pos += 1
            if p_at(p, ";") {
                p.pos += 1
                return Return(t.line, false, Lit(t.line, 0))
            }
            let e = p_parse_expr(p)
            p_expect(p, ";")
            return Return(t.line, true, e)
        }
    }
    if t.kind == "op" and t.text == "{" {
        let body = p_parse_block(p, [])
        return Block(t.line, body)
    }
    if t.kind == "id" and p_is_assign(p) {
        p.pos += 1
        let idxs: [Expr] = []
        let ilines: [int] = []
        while p_at(p, "[") {
            let bt = p_cur(p)
            p.pos += 1
            idxs.append(p_parse_expr(p))
            p_expect(p, "]")
            ilines.append(bt.line)
        }
        p_expect(p, "=")
        let e = p_parse_expr(p)
        p_expect(p, ";")
        return Assign(t.line, t.text, idxs, ilines, e)
    }
    let e = p_parse_expr(p)
    p_expect(p, ";")
    return ExprS(t.line, e)
}

fn p_parse_if(p: Parser) -> Stmt {
    let t = p_cur(p)
    p.pos += 1
    p_expect(p, "(")
    let c = p_parse_expr(p)
    p_expect(p, ")")
    let a = p_parse_block(p, [])
    let b: [Stmt] = []
    if p_at(p, "else") {
        p.pos += 1
        if p_at(p, "if") {
            b.append(p_parse_if(p))
        } elif p_at(p, "{") {
            b = p_parse_block(p, [])
        } else {
            p_fail(p)
        }
    }
    return If(t.line, c, a, b)
}

fn p_parse_expr(p: Parser) -> Expr {
    let e = p_parse_and(p)
    while p_at(p, "||") {
        let t = p_cur(p)
        p.pos += 1
        let r = p_parse_and(p)
        e = Bin(t.line, "||", e, r)
    }
    return e
}

fn p_parse_and(p: Parser) -> Expr {
    let e = p_parse_eq(p)
    while p_at(p, "&&") {
        let t = p_cur(p)
        p.pos += 1
        let r = p_parse_eq(p)
        e = Bin(t.line, "&&", e, r)
    }
    return e
}

fn p_parse_eq(p: Parser) -> Expr {
    let e = p_parse_rel(p)
    if p_at(p, "==") or p_at(p, "!=") {
        let t = p_cur(p)
        p.pos += 1
        let r = p_parse_rel(p)
        return Bin(t.line, t.text, e, r)
    }
    return e
}

fn p_parse_rel(p: Parser) -> Expr {
    let e = p_parse_sum(p)
    if p_at(p, "<") or p_at(p, "<=") or p_at(p, ">") or p_at(p, ">=") {
        let t = p_cur(p)
        p.pos += 1
        let r = p_parse_sum(p)
        return Bin(t.line, t.text, e, r)
    }
    return e
}

fn p_parse_sum(p: Parser) -> Expr {
    let e = p_parse_prod(p)
    while p_at(p, "+") or p_at(p, "-") {
        let t = p_cur(p)
        p.pos += 1
        let r = p_parse_prod(p)
        e = Bin(t.line, t.text, e, r)
    }
    return e
}

fn p_parse_prod(p: Parser) -> Expr {
    let e = p_parse_unary(p)
    while p_at(p, "*") or p_at(p, "/") or p_at(p, "%") {
        let t = p_cur(p)
        p.pos += 1
        let r = p_parse_unary(p)
        e = Bin(t.line, t.text, e, r)
    }
    return e
}

fn p_parse_unary(p: Parser) -> Expr {
    if p_at(p, "-") or p_at(p, "!") {
        let t = p_cur(p)
        p.pos += 1
        let a = p_parse_unary(p)
        return Un(t.line, t.text, a)
    }
    return p_parse_postfix(p)
}

fn p_parse_postfix(p: Parser) -> Expr {
    let e = p_parse_primary(p)
    while p_at(p, "[") {
        let t = p_cur(p)
        p.pos += 1
        let i = p_parse_expr(p)
        p_expect(p, "]")
        e = Idx(t.line, e, i)
    }
    return e
}

fn p_parse_args(p: Parser, close: str) -> [Expr] {
    let args: [Expr] = []
    if p_at(p, close) {
        p.pos += 1
        return args
    }
    while true {
        args.append(p_parse_expr(p))
        if p_at(p, ",") {
            p.pos += 1
        } else {
            p_expect(p, close)
            break
        }
    }
    return args
}

fn p_parse_primary(p: Parser) -> Expr {
    let t = p_cur(p)
    if t.kind == "int" {
        p.pos += 1
        return Lit(t.line, t.num)
    }
    if t.kind == "id" {
        p.pos += 1
        if p_at(p, "(") {
            p.pos += 1
            let args = p_parse_args(p, ")")
            return Call(t.line, t.text, args)
        }
        return Var(t.line, t.text)
    }
    if t.kind == "kw" and t.text == "array" {
        p.pos += 1
        p_expect(p, "(")
        let e = p_parse_expr(p)
        p_expect(p, ")")
        return ArrNew(t.line, e)
    }
    if t.kind == "kw" and t.text == "len" {
        p.pos += 1
        p_expect(p, "(")
        let e = p_parse_expr(p)
        p_expect(p, ")")
        return Len(t.line, e)
    }
    if t.kind == "op" and t.text == "(" {
        p.pos += 1
        let e = p_parse_expr(p)
        p_expect(p, ")")
        return e
    }
    if t.kind == "op" and t.text == "[" {
        p.pos += 1
        let items = p_parse_args(p, "]")
        return ArrLit(t.line, items)
    }
    p_fail(p)
    return Lit(0, 0)
}

# ---------- runtime helpers ----------

fn rterr(line: int, kind: str) {
    fail(f"RUNTIME ERROR line {line}: {kind}")
}

fn mkint(n: int) -> Val {
    return Val(false, n, 0, [])
}

fn fit(line: int, r: big) -> Val {
    if r > big(9223372036854775807) or r < big(-9223372036854775807 - 1) {
        rterr(line, "overflow")
    }
    return mkint(int(r))
}

fn index_val(base: Val, idx: Val, line: int) -> Val {
    if (not base.is_arr) or idx.is_arr {
        rterr(line, "type error")
    }
    if idx.n < 0 or idx.n >= len(base.items) {
        rterr(line, "index out of range")
    }
    return base.items[idx.n]
}

fn same(line: int, x: Val, y: Val) -> bool {
    if x.is_arr != y.is_arr {
        rterr(line, "type error")
    }
    if x.is_arr {
        return x.id == y.id
    }
    return x.n == y.n
}

fn binop(line: int, op: str, x: Val, y: Val) -> Val {
    if op == "==" {
        return mkint(1 if same(line, x, y) else 0)
    }
    if op == "!=" {
        return mkint(0 if same(line, x, y) else 1)
    }
    if x.is_arr or y.is_arr {
        rterr(line, "type error")
    }
    let a = x.n
    let b = y.n
    if op == "+" {
        return fit(line, big(a) + big(b))
    }
    if op == "-" {
        return fit(line, big(a) - big(b))
    }
    if op == "*" {
        return fit(line, big(a) * big(b))
    }
    if op == "/" {
        if b == 0 {
            rterr(line, "division by zero")
        }
        if b == -1 {
            return fit(line, -big(a))
        }
        return mkint(trunc_div(a, b))
    }
    if op == "%" {
        if b == 0 {
            rterr(line, "division by zero")
        }
        if b == -1 {
            return mkint(0)
        }
        return mkint(trunc_mod(a, b))
    }
    if op == "<" {
        return mkint(1 if a < b else 0)
    }
    if op == "<=" {
        return mkint(1 if a <= b else 0)
    }
    if op == ">" {
        return mkint(1 if a > b else 0)
    }
    return mkint(1 if a >= b else 0)
}

fn fmt(v: Val, stack: [int]) -> str {
    if not v.is_arr {
        return str(v.n)
    }
    if v.id in stack {
        return "[...]"
    }
    let ns = stack + [v.id]
    let parts: [str] = []
    for x in v.items {
        parts.append(fmt(x, ns))
    }
    return "[" + ", ".join(parts) + "]"
}

# ---------- interpreter ----------

fn lookup(it: Interp, name: str, line: int) -> Val {
    let i = len(it.scopes) - 1
    while i >= 0 {
        let sc = it.scopes[i]
        if name in sc {
            return sc[name]
        }
        i -= 1
    }
    rterr(line, "undefined variable")
    return mkint(0)
}

fn find_scope(it: Interp, name: str) -> int {
    let i = len(it.scopes) - 1
    while i >= 0 {
        if name in it.scopes[i] {
            return i
        }
        i -= 1
    }
    return -1
}

fn new_arr(it: Interp, items: [Val]) -> Val {
    it.next_id += 1
    return Val(true, 0, it.next_id, items)
}

fn ev(it: Interp, e: Expr) -> Val {
    return match e {
        Lit(_, v) => mkint(v)
        Var(line, name) => lookup(it, name, line)
        Idx(line, b, i) => ev_idx(it, line, b, i)
        Call(line, name, args) => call_fn(it, line, name, args)
        ArrLit(_, items) => ev_arrlit(it, items)
        ArrNew(line, size) => ev_arrnew(it, line, size)
        Len(line, arg) => ev_len(it, line, arg)
        Un(line, op, a) => ev_un(it, line, op, a)
        Bin(line, op, a, b) => ev_bin(it, line, op, a, b)
    }
}

fn ev_idx(it: Interp, line: int, b: Expr, i: Expr) -> Val {
    let base = ev(it, b)
    let idx = ev(it, i)
    return index_val(base, idx, line)
}

fn ev_arrlit(it: Interp, items: [Expr]) -> Val {
    let vals: [Val] = []
    for x in items {
        vals.append(ev(it, x))
    }
    return new_arr(it, vals)
}

fn ev_arrnew(it: Interp, line: int, size: Expr) -> Val {
    let v = ev(it, size)
    if v.is_arr {
        rterr(line, "type error")
    }
    if v.n < 0 {
        rterr(line, "negative size")
    }
    let items: [Val] = []
    let k = 0
    while k < v.n {
        items.append(mkint(0))
        k += 1
    }
    return new_arr(it, items)
}

fn ev_len(it: Interp, line: int, arg: Expr) -> Val {
    let v = ev(it, arg)
    if not v.is_arr {
        rterr(line, "type error")
    }
    return mkint(len(v.items))
}

fn ev_un(it: Interp, line: int, op: str, a: Expr) -> Val {
    let v = ev(it, a)
    if v.is_arr {
        rterr(line, "type error")
    }
    if op == "-" {
        return fit(line, -big(v.n))
    }
    return mkint(1 if v.n == 0 else 0)
}

fn ev_bin(it: Interp, line: int, op: str, a: Expr, b: Expr) -> Val {
    if op == "&&" or op == "||" {
        let x = ev(it, a)
        if x.is_arr {
            rterr(line, "type error")
        }
        if op == "&&" and x.n == 0 {
            return mkint(0)
        }
        if op == "||" and x.n != 0 {
            return mkint(1)
        }
        let y = ev(it, b)
        if y.is_arr {
            rterr(line, "type error")
        }
        return mkint(1 if y.n != 0 else 0)
    }
    let x = ev(it, a)
    let y = ev(it, b)
    return binop(line, op, x, y)
}

fn call_fn(it: Interp, line: int, name: str, args: [Expr]) -> Val {
    if not (name in it.funcs) {
        rterr(line, "undefined function")
    }
    let f = it.funcs[name]
    if len(args) != len(f.params) {
        rterr(line, "wrong argument count")
    }
    let vals: [Val] = []
    for a in args {
        vals.append(ev(it, a))
    }
    if it.depth >= 1000 {
        rterr(line, "stack overflow")
    }
    let sc: Scope = {}
    let i = 0
    while i < len(vals) {
        sc[f.params[i]] = vals[i]
        i += 1
    }
    let saved = it.scopes
    it.scopes = [sc]
    it.depth += 1
    let st = exec_list(it, f.body)
    it.depth -= 1
    it.scopes = saved
    if st == 3 {
        return it.retval
    }
    return mkint(0)
}

fn exec_list(it: Interp, stmts: [Stmt]) -> int {
    for s in stmts {
        let st = exec_stmt(it, s)
        if st != 0 {
            return st
        }
    }
    return 0
}

fn exec_block(it: Interp, stmts: [Stmt]) -> int {
    let sc: Scope = {}
    it.scopes.append(sc)
    let st = exec_list(it, stmts)
    it.scopes.pop()
    return st
}

fn exec_stmt(it: Interp, s: Stmt) -> int {
    return match s {
        Let(_, name, e) => do_let(it, name, e)
        Assign(line, name, idxs, ilines, e) => do_assign(it, line, name, idxs, ilines, e)
        ExprS(_, e) => do_expr(it, e)
        Print(_, e) => do_print(it, e)
        If(line, c, a, b) => do_if(it, line, c, a, b)
        While(line, c, body) => do_while(it, line, c, body)
        Break(_) => 1
        Continue(_) => 2
        Return(_, has, e) => do_return(it, has, e)
        Block(_, body) => exec_block(it, body)
    }
}

fn do_let(it: Interp, name: str, e: Expr) -> int {
    let v = ev(it, e)
    let top = it.scopes[len(it.scopes) - 1]
    top[name] = v
    return 0
}

fn do_assign(it: Interp, line: int, name: str, idxs: [Expr], ilines: [int], e: Expr) -> int {
    let vi = find_scope(it, name)
    if vi < 0 {
        rterr(line, "undefined variable")
    }
    let sc = it.scopes[vi]
    if len(idxs) == 0 {
        let v = ev(it, e)
        sc[name] = v
        return 0
    }
    let cur = sc[name]
    let k = len(idxs)
    let j = 0
    while j < k - 1 {
        let iv = ev(it, idxs[j])
        cur = index_val(cur, iv, ilines[j])
        j += 1
    }
    let last = ev(it, idxs[k - 1])
    let v = ev(it, e)
    let bl = ilines[k - 1]
    if not cur.is_arr {
        rterr(bl, "type error")
    }
    if last.is_arr {
        rterr(bl, "type error")
    }
    if last.n < 0 or last.n >= len(cur.items) {
        rterr(bl, "index out of range")
    }
    let items = cur.items
    items[last.n] = v
    return 0
}

fn do_expr(it: Interp, e: Expr) -> int {
    ev(it, e)
    return 0
}

fn do_print(it: Interp, e: Expr) -> int {
    let v = ev(it, e)
    print(fmt(v, []))
    return 0
}

fn do_if(it: Interp, line: int, c: Expr, a: [Stmt], b: [Stmt]) -> int {
    let v = ev(it, c)
    if v.is_arr {
        rterr(line, "type error")
    }
    if v.n != 0 {
        return exec_block(it, a)
    }
    return exec_block(it, b)
}

fn do_while(it: Interp, line: int, c: Expr, body: [Stmt]) -> int {
    while true {
        let v = ev(it, c)
        if v.is_arr {
            rterr(line, "type error")
        }
        if v.n == 0 {
            break
        }
        let st = exec_block(it, body)
        if st == 1 {
            break
        }
        if st == 3 {
            return 3
        }
    }
    return 0
}

fn do_return(it: Interp, has: bool, e: Expr) -> int {
    if has {
        it.retval = ev(it, e)
    } else {
        it.retval = mkint(0)
    }
    return 3
}

# ---------- main ----------

fn main() {
    let src = read_all()
    try {
        let toks = tokenize(src)
        let top0: [str] = []
        let fn0: [str] = []
        let fs0: [Func] = []
        let p = Parser(toks, 0, 0, false, [top0], fn0, fs0)
        let prog = p_parse_program(p)
        let funcs: {str: Func} = {}
        for f in prog.funcs {
            funcs[f.name] = f
        }
        let top: Scope = {}
        let it = Interp(funcs, [top], 0, 0, mkint(0))
        exec_list(it, prog.stmts)
    } catch e {
        print(e)
    }
}
```