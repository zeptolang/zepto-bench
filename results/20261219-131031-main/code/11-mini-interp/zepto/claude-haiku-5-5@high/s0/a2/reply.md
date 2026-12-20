```zepto
# Mini interpreter

enum Val {
    I(n: int)
    A(a: Arr)
}

struct Arr {
    items: [Val]
}

struct Node {
    kind: str,
    line: int,
    name: str,
    num: int,
    kids: [Node],
    body: [Node],
    alt: [Node]
}

struct Func {
    name: str,
    params: [str],
    body: [Node]
}

struct Tok {
    kind: str,
    text: str,
    num: int,
    line: int
}

let MAXI = 9223372036854775807
let MINI = -9223372036854775807 - 1
let KEYWORDS = ["fn", "let", "if", "else", "while", "break", "continue", "return", "print", "array", "len"]
let ONE_OPS = ["+", "-", "*", "/", "%", "<", ">", "=", "!", "(", ")", "[", "]", "{", "}", ",", ";"]
let TWO_OPS = ["==", "!=", "<=", ">=", "&&", "||"]

let toks: [Tok] = []
let pos = 0
let syn_line = 0
let loop_depth = 0
let in_func = false
let scopes: [[str]] = []
let funcs: {str: Func} = {}
let toplevel: [Node] = []

let vnames: [str] = []
let vvals: [Val] = []
let frame_base = 0
let depth = 0
let ret_val: Val = I(0)
let rt_line = 0
let rt_kind = ""

fn is_kw(s: str) -> bool {
    return s in KEYWORDS
}

fn is_digit(c: str) -> bool {
    return c >= "0" and c <= "9"
}

fn is_alpha(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"
}

fn lex(src: str) -> [Tok] {
    let res: [Tok] = []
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
            let v = 0
            let bad = false
            while i < n and is_digit(src[i]) {
                let d = ord(src[i]) - 48
                if not bad {
                    if v > (MAXI - d) // 10 {
                        bad = true
                    } else {
                        v = v * 10 + d
                    }
                }
                i += 1
            }
            if bad {
                res.append(Tok("BAD", "", 0, line))
            } else {
                res.append(Tok("INT", "", v, line))
            }
        } elif is_alpha(c) {
            let start = i
            while i < n and (is_alpha(src[i]) or is_digit(src[i])) {
                i += 1
            }
            let word = src[start:i]
            if is_kw(word) {
                res.append(Tok(word, word, 0, line))
            } else {
                res.append(Tok("ID", word, 0, line))
            }
        } else {
            let two = ""
            if i + 1 < n {
                two = src[i:i + 2]
            }
            if two in TWO_OPS {
                res.append(Tok(two, two, 0, line))
                i += 2
            } elif c in ONE_OPS {
                res.append(Tok(c, c, 0, line))
                i += 1
            } else {
                res.append(Tok("BAD", c, 0, line))
                i += 1
            }
        }
    }
    let last = 1
    if len(res) > 0 {
        last = res[len(res) - 1].line
    }
    res.append(Tok("EOF", "", 0, last))
    return res
}

fn syn() {
    syn_line = toks[pos].line
    fail("syntax error")
}

fn static_err(line: int) {
    syn_line = line
    fail("syntax error")
}

fn expect(k: str) {
    if toks[pos].kind != k {
        syn()
    }
    pos += 1
}

fn dummy() -> Node {
    return Node("expr", 0, "", 0, [], [], [])
}

fn mkbin(op: str, line: int, l: Node, r: Node) -> Node {
    return Node("bin", line, op, 0, [l, r], [], [])
}

fn declare(name: str, line: int) {
    let cur = scopes[len(scopes) - 1]
    if name in cur {
        static_err(line)
    }
    cur.append(name)
}

fn parse_expr() -> Node {
    let l = parse_and()
    while toks[pos].kind == "||" {
        let t = toks[pos]
        pos += 1
        let r = parse_and()
        l = mkbin("||", t.line, l, r)
    }
    return l
}

fn parse_and() -> Node {
    let l = parse_equality()
    while toks[pos].kind == "&&" {
        let t = toks[pos]
        pos += 1
        let r = parse_equality()
        l = mkbin("&&", t.line, l, r)
    }
    return l
}

fn parse_equality() -> Node {
    let l = parse_relation()
    let k = toks[pos].kind
    if k == "==" or k == "!=" {
        let t = toks[pos]
        pos += 1
        let r = parse_relation()
        return mkbin(t.kind, t.line, l, r)
    }
    return l
}

fn parse_relation() -> Node {
    let l = parse_sum()
    let k = toks[pos].kind
    if k == "<" or k == "<=" or k == ">" or k == ">=" {
        let t = toks[pos]
        pos += 1
        let r = parse_sum()
        return mkbin(t.kind, t.line, l, r)
    }
    return l
}

fn parse_sum() -> Node {
    let l = parse_product()
    while toks[pos].kind == "+" or toks[pos].kind == "-" {
        let t = toks[pos]
        pos += 1
        let r = parse_product()
        l = mkbin(t.kind, t.line, l, r)
    }
    return l
}

fn parse_product() -> Node {
    let l = parse_unary()
    while toks[pos].kind == "*" or toks[pos].kind == "/" or toks[pos].kind == "%" {
        let t = toks[pos]
        pos += 1
        let r = parse_unary()
        l = mkbin(t.kind, t.line, l, r)
    }
    return l
}

fn parse_unary() -> Node {
    let t = toks[pos]
    if t.kind == "-" or t.kind == "!" {
        pos += 1
        let e = parse_unary()
        let k = "neg"
        if t.kind == "!" {
            k = "not"
        }
        return Node(k, t.line, "", 0, [e], [], [])
    }
    return parse_postfix()
}

fn parse_postfix() -> Node {
    let e = parse_primary()
    while toks[pos].kind == "[" {
        let t = toks[pos]
        pos += 1
        let ix = parse_expr()
        expect("]")
        e = Node("idx", t.line, "", 0, [e, ix], [], [])
    }
    return e
}

fn parse_args(close: str) -> [Node] {
    let res: [Node] = []
    if toks[pos].kind == close {
        pos += 1
        return res
    }
    res.append(parse_expr())
    while toks[pos].kind == "," {
        pos += 1
        res.append(parse_expr())
    }
    expect(close)
    return res
}

fn parse_primary() -> Node {
    let t = toks[pos]
    if t.kind == "INT" {
        pos += 1
        return Node("num", t.line, "", t.num, [], [], [])
    }
    if t.kind == "ID" {
        pos += 1
        if toks[pos].kind == "(" {
            pos += 1
            let args = parse_args(")")
            return Node("call", t.line, t.text, 0, args, [], [])
        }
        return Node("var", t.line, t.text, 0, [], [], [])
    }
    if t.kind == "array" or t.kind == "len" {
        pos += 1
        expect("(")
        let e = parse_expr()
        expect(")")
        return Node(t.kind, t.line, "", 0, [e], [], [])
    }
    if t.kind == "(" {
        pos += 1
        let e = parse_expr()
        expect(")")
        return e
    }
    if t.kind == "[" {
        pos += 1
        let items = parse_args("]")
        return Node("arr", t.line, "", 0, items, [], [])
    }
    syn()
    return dummy()
}

fn target_ok(e: Node) -> bool {
    if e.kind == "var" {
        return true
    }
    if e.kind == "idx" {
        return target_ok(e.kids[0])
    }
    return false
}

fn starts_expr(k: str) -> bool {
    return k == "ID" or k == "INT" or k == "(" or k == "[" or k == "-" or k == "!" or k == "array" or k == "len"
}

fn parse_block() -> [Node] {
    expect("{")
    let sc: [str] = []
    scopes.append(sc)
    let res = parse_stmts()
    scopes.pop()
    return res
}

fn parse_stmts() -> [Node] {
    let res: [Node] = []
    while toks[pos].kind != "}" {
        res.append(parse_stmt())
    }
    expect("}")
    return res
}

fn parse_stmt() -> Node {
    let t = toks[pos]
    if t.kind == "let" {
        pos += 1
        let id = toks[pos]
        if id.kind != "ID" {
            syn()
        }
        pos += 1
        declare(id.text, id.line)
        expect("=")
        let e = parse_expr()
        expect(";")
        return Node("let", id.line, id.text, 0, [e], [], [])
    }
    if t.kind == "if" {
        pos += 1
        expect("(")
        let c = parse_expr()
        expect(")")
        let body = parse_block()
        let alt: [Node] = []
        if toks[pos].kind == "else" {
            pos += 1
            if toks[pos].kind == "if" {
                alt = [parse_stmt()]
            } else {
                alt = parse_block()
            }
        }
        return Node("if", t.line, "", 0, [c], body, alt)
    }
    if t.kind == "while" {
        pos += 1
        expect("(")
        let c = parse_expr()
        expect(")")
        loop_depth += 1
        let body = parse_block()
        loop_depth -= 1
        return Node("while", t.line, "", 0, [c], body, [])
    }
    if t.kind == "break" or t.kind == "continue" {
        if loop_depth == 0 {
            static_err(t.line)
        }
        pos += 1
        expect(";")
        return Node(t.kind, t.line, "", 0, [], [], [])
    }
    if t.kind == "return" {
        if not in_func {
            static_err(t.line)
        }
        pos += 1
        let kids: [Node] = []
        if toks[pos].kind != ";" {
            kids.append(parse_expr())
        }
        expect(";")
        return Node("return", t.line, "", 0, kids, [], [])
    }
    if t.kind == "print" {
        pos += 1
        let e = parse_expr()
        expect(";")
        return Node("print", t.line, "", 0, [e], [], [])
    }
    if t.kind == "{" {
        let body = parse_block()
        return Node("block", t.line, "", 0, [], body, [])
    }
    if starts_expr(t.kind) {
        let e = parse_expr()
        if toks[pos].kind == "=" {
            if t.kind != "ID" or not target_ok(e) {
                syn()
            }
            pos += 1
            let value = parse_expr()
            expect(";")
            let idxs: [Node] = []
            let root = e
            while root.kind == "idx" {
                idxs.append(Node("ix", root.line, "", 0, [root.kids[1]], [], []))
                root = root.kids[0]
            }
            let last_line = 0
            if len(idxs) > 0 {
                last_line = idxs[0].line
            }
            idxs.reverse()
            return Node("assign", root.line, root.name, last_line, idxs, [value], [])
        }
        expect(";")
        return Node("expr", t.line, "", 0, [e], [], [])
    }
    syn()
    return dummy()
}

fn parse_funcdef() {
    pos += 1
    let id = toks[pos]
    if id.kind != "ID" {
        syn()
    }
    pos += 1
    if id.text in funcs {
        static_err(id.line)
    }
    expect("(")
    let fscope: [str] = []
    scopes.append(fscope)
    let params: [str] = []
    if toks[pos].kind != ")" {
        let more = true
        while more {
            let p = toks[pos]
            if p.kind != "ID" {
                syn()
            }
            pos += 1
            if p.text in fscope {
                static_err(p.line)
            }
            fscope.append(p.text)
            params.append(p.text)
            if toks[pos].kind == "," {
                pos += 1
            } else {
                more = false
            }
        }
    }
    expect(")")
    expect("{")
    in_func = true
    let body = parse_stmts()
    in_func = false
    scopes.pop()
    funcs[id.text] = Func(id.text, params, body)
}

fn parse_program() {
    let ts: [str] = []
    scopes = [ts]
    while toks[pos].kind != "EOF" {
        if toks[pos].kind == "fn" {
            parse_funcdef()
        } else {
            toplevel.append(parse_stmt())
        }
    }
}

fn rt(line: int, kind: str) {
    rt_line = line
    rt_kind = kind
    fail("runtime error")
}

fn bool_int(b: bool) -> int {
    if b {
        return 1
    }
    return 0
}

fn is_arr(v: Val) -> bool {
    match v {
        A(x) => {
            return true
        }
        I(n) => {
            return false
        }
    }
    return false
}

fn as_int(v: Val, line: int) -> int {
    match v {
        I(n) => {
            return n
        }
        A(x) => {
            rt(line, "type error")
        }
    }
    return 0
}

fn get_arr(v: Val, line: int) -> Arr {
    match v {
        A(x) => {
            return x
        }
        I(n) => {
            rt(line, "type error")
        }
    }
    return Arr([])
}

fn add_chk(x: int, y: int, line: int) -> int {
    if (y > 0 and x > MAXI - y) or (y < 0 and x < MINI - y) {
        rt(line, "overflow")
    }
    return x + y
}

fn sub_chk(x: int, y: int, line: int) -> int {
    if (y < 0 and x > MAXI + y) or (y > 0 and x < MINI + y) {
        rt(line, "overflow")
    }
    return x - y
}

fn mul_chk(x: int, y: int, line: int) -> int {
    let r = big(x) * big(y)
    if r > big(MAXI) or r < big(MINI) {
        rt(line, "overflow")
    }
    return int(r)
}

fn binop(op: str, a: Val, b: Val, line: int) -> Val {
    if op == "==" or op == "!=" {
        let r = false
        if is_arr(a) or is_arr(b) {
            let pa = get_arr(a, line)
            let pb = get_arr(b, line)
            r = pa == pb
        } else {
            r = as_int(a, line) == as_int(b, line)
        }
        if op == "!=" {
            r = not r
        }
        return I(bool_int(r))
    }
    let x = as_int(a, line)
    let y = as_int(b, line)
    if op == "+" {
        return I(add_chk(x, y, line))
    }
    if op == "-" {
        return I(sub_chk(x, y, line))
    }
    if op == "*" {
        return I(mul_chk(x, y, line))
    }
    if op == "/" or op == "%" {
        if y == 0 {
            rt(line, "division by zero")
        }
        if x == MINI and y == -1 {
            if op == "/" {
                rt(line, "overflow")
            }
            return I(0)
        }
        if op == "/" {
            return I(trunc_div(x, y))
        }
        return I(trunc_mod(x, y))
    }
    if op == "<" {
        return I(bool_int(x < y))
    }
    if op == "<=" {
        return I(bool_int(x <= y))
    }
    if op == ">" {
        return I(bool_int(x > y))
    }
    if op == ">=" {
        return I(bool_int(x >= y))
    }
    return I(0)
}

fn index_get(a: Val, iv: Val, line: int) -> Val {
    let arr = get_arr(a, line)
    let i = as_int(iv, line)
    if i < 0 or i >= len(arr.items) {
        rt(line, "index out of range")
    }
    return arr.items[i]
}

fn lookup(name: str) -> int {
    let i = len(vnames) - 1
    while i >= frame_base {
        if vnames[i] == name {
            return i
        }
        i -= 1
    }
    return -1
}

fn truncate_to(n: int) {
    while len(vnames) > n {
        vnames.pop()
        vvals.pop()
    }
}

fn call_func(f: Func, vals: [Val]) -> Val {
    let saved_base = frame_base
    let saved_len = len(vnames)
    frame_base = saved_len
    for i in range(len(f.params)) {
        vnames.append(f.params[i])
        vvals.append(vals[i])
    }
    depth += 1
    ret_val = I(0)
    let st = run_list(f.body)
    depth -= 1
    let result: Val = I(0)
    if st == 3 {
        result = ret_val
    }
    truncate_to(saved_len)
    frame_base = saved_base
    return result
}

fn ev(e: Node) -> Val {
    let k = e.kind
    if k == "num" {
        return I(e.num)
    }
    if k == "var" {
        let i = lookup(e.name)
        if i < 0 {
            rt(e.line, "undefined variable")
        }
        return vvals[i]
    }
    if k == "bin" {
        let op = e.name
        if op == "&&" {
            let av = as_int(ev(e.kids[0]), e.line)
            if av == 0 {
                return I(0)
            }
            let bv = as_int(ev(e.kids[1]), e.line)
            return I(bool_int(bv != 0))
        }
        if op == "||" {
            let av = as_int(ev(e.kids[0]), e.line)
            if av != 0 {
                return I(1)
            }
            let bv = as_int(ev(e.kids[1]), e.line)
            return I(bool_int(bv != 0))
        }
        let a = ev(e.kids[0])
        let b = ev(e.kids[1])
        return binop(op, a, b, e.line)
    }
    if k == "neg" {
        let x = as_int(ev(e.kids[0]), e.line)
        if x == MINI {
            rt(e.line, "overflow")
        }
        return I(-x)
    }
    if k == "not" {
        let x = as_int(ev(e.kids[0]), e.line)
        return I(bool_int(x == 0))
    }
    if k == "idx" {
        let a = ev(e.kids[0])
        let iv = ev(e.kids[1])
        return index_get(a, iv, e.line)
    }
    if k == "call" {
        if not (e.name in funcs) {
            rt(e.line, "undefined function")
        }
        let f = funcs[e.name]
        if len(e.kids) != len(f.params) {
            rt(e.line, "wrong argument count")
        }
        let vals: [Val] = []
        for arg in e.kids {
            vals.append(ev(arg))
        }
        if depth >= 1000 {
            rt(e.line, "stack overflow")
        }
        return call_func(f, vals)
    }
    if k == "arr" {
        let items: [Val] = []
        for it in e.kids {
            items.append(ev(it))
        }
        return A(Arr(items))
    }
    if k == "array" {
        let n = as_int(ev(e.kids[0]), e.line)
        if n < 0 {
            rt(e.line, "negative size")
        }
        let items: [Val] = []
        for _ in range(n) {
            items.append(I(0))
        }
        return A(Arr(items))
    }
    if k == "len" {
        let arr = get_arr(ev(e.kids[0]), e.line)
        return I(len(arr.items))
    }
    return I(0)
}

fn run_assign(s: Node) -> int {
    let i = lookup(s.name)
    if i < 0 {
        rt(s.line, "undefined variable")
    }
    let k = len(s.kids)
    if k == 0 {
        let v = ev(s.body[0])
        vvals[i] = v
        return 0
    }
    let cur = vvals[i]
    let j = 0
    while j < k - 1 {
        let ix = s.kids[j]
        let iv = ev(ix.kids[0])
        cur = index_get(cur, iv, ix.line)
        j += 1
    }
    let last = s.kids[k - 1]
    let fi = ev(last.kids[0])
    let v = ev(s.body[0])
    let arr = get_arr(cur, s.num)
    let idx = as_int(fi, s.num)
    if idx < 0 or idx >= len(arr.items) {
        rt(s.num, "index out of range")
    }
    let items = arr.items
    items[idx] = v
    return 0
}

fn run_list(stmts: [Node]) -> int {
    let mark = len(vnames)
    let st = 0
    for s in stmts {
        st = run(s)
        if st != 0 {
            break
        }
    }
    truncate_to(mark)
    return st
}

fn run(s: Node) -> int {
    let k = s.kind
    if k == "let" {
        let v = ev(s.kids[0])
        vnames.append(s.name)
        vvals.append(v)
        return 0
    }
    if k == "assign" {
        return run_assign(s)
    }
    if k == "expr" {
        ev(s.kids[0])
        return 0
    }
    if k == "print" {
        let v = ev(s.kids[0])
        print(val_str(v))
        return 0
    }
    if k == "if" {
        let c = as_int(ev(s.kids[0]), s.line)
        if c != 0 {
            return run_list(s.body)
        }
        return run_list(s.alt)
    }
    if k == "while" {
        let go = true
        while go {
            let c = as_int(ev(s.kids[0]), s.line)
            if c == 0 {
                go = false
            } else {
                let st = run_list(s.body)
                if st == 3 {
                    return 3
                }
                if st == 1 {
                    go = false
                }
            }
        }
        return 0
    }
    if k == "break" {
        return 1
    }
    if k == "continue" {
        return 2
    }
    if k == "return" {
        if len(s.kids) == 0 {
            ret_val = I(0)
        } else {
            ret_val = ev(s.kids[0])
        }
        return 3
    }
    if k == "block" {
        return run_list(s.body)
    }
    return 0
}

fn in_stack(a: Arr, stack: [Arr]) -> bool {
    for x in stack {
        if x == a {
            return true
        }
    }
    return false
}

fn fmt_val(v: Val, stack: [Arr], parts: [str]) {
    if is_arr(v) {
        let a = get_arr(v, 0)
        if in_stack(a, stack) {
            parts.append("[...]")
        } else {
            stack.append(a)
            parts.append("[")
            let first = true
            for x in a.items {
                if not first {
                    parts.append(", ")
                }
                first = false
                fmt_val(x, stack, parts)
            }
            parts.append("]")
            stack.pop()
        }
    } else {
        parts.append(str(as_int(v, 0)))
    }
}

fn val_str(v: Val) -> str {
    let parts: [str] = []
    let stack: [Arr] = []
    fmt_val(v, stack, parts)
    let sep = ""
    return sep.join(parts)
}

fn main() {
    let src = read_all()
    toks = lex(src)
    let ok = true
    try {
        parse_program()
    } catch e {
        ok = false
    }
    if not ok {
        print(f"SYNTAX ERROR line {syn_line}")
        return
    }
    try {
        run_list(toplevel)
    } catch e {
        print(f"RUNTIME ERROR line {rt_line}: {rt_kind}")
    }
}
```