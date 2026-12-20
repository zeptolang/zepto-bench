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
    while c