```zepto
# Regular expression matcher: parse each pattern into a flat AST,
# compile it to a Thompson NFA (counted repeats are expanded), and
# simulate the NFA over each subject.

struct Parser { s: str, pos: int, nkind: [int], na: [int], nb: [int], nlo: [int], nhi: [int], nset: [[bool]] }

struct Nfa { kind: [int], o1: [int], o2: [int], sets: [[bool]], mark: [int], gen: int, stk: [int] }

# AST node kinds: 0 = char set, 1 = concat(a, b), 2 = alt(a, b), 3 = empty,
# 4 = repeat(a, lo, hi) with hi = -1 meaning unbounded.

fn new_node(p: Parser, kind: int, a: int, b: int, lo: int, hi: int, cs: [bool]) -> int {
    p.nkind.append(kind)
    p.na.append(a)
    p.nb.append(b)
    p.nlo.append(lo)
    p.nhi.append(hi)
    p.nset.append(cs)
    return len(p.nkind) - 1
}

fn ns(nf: Nfa, kind: int, o1: int, o2: int, cs: [bool]) -> int {
    nf.kind.append(kind)
    nf.o1.append(o1)
    nf.o2.append(o2)
    nf.sets.append(cs)
    nf.mark.append(0)
    return len(nf.kind) - 1
}

fn all_true() -> [bool] {
    let cs = [false] * 128
    for i in range(128) {
        cs[i] = true
    }
    return cs
}

fn char_node(p: Parser, code: int) -> int {
    let cs = [false] * 128
    cs[code] = true
    return new_node(p, 0, 0, 0, 0, 0, cs)
}

fn peek(p: Parser) -> str {
    if p.pos < len(p.s) {
        return p.s[p.pos]
    }
    return ""
}

fn read_num(p: Parser) -> int {
    let v = 0
    let cnt = 0
    while p.pos < len(p.s) {
        let d = ord(p.s[p.pos]) - 48
        if d < 0 or d > 9 {
            break
        }
        if v <= 1000 {
            v = v * 10 + d
        }
        cnt += 1
        p.pos = p.pos + 1
    }
    if cnt == 0 {
        return -1
    }
    return v
}

fn parse_brace(p: Parser) -> (int, int) {
    let m = read_num(p)
    if m < 0 {
        fail("bad quantifier")
    }
    if m > 100 {
        fail("bound too large")
    }
    if peek(p) == "}" {
        p.pos = p.pos + 1
        return (m, m)
    }
    if peek(p) != "," {
        fail("bad quantifier")
    }
    p.pos = p.pos + 1
    if peek(p) == "}" {
        p.pos = p.pos + 1
        return (m, -1)
    }
    let n = read_num(p)
    if n < 0 {
        fail("bad quantifier")
    }
    if n > 100 {
        fail("bound too large")
    }
    if m > n {
        fail("reversed bounds")
    }
    if peek(p) != "}" {
        fail("bad quantifier")
    }
    p.pos = p.pos + 1
    return (m, n)
}

fn class_char(p: Parser) -> int {
    let c = p.s[p.pos]
    if c == "\\" {
        if p.pos + 1 >= len(p.s) {
            fail("bad escape")
        }
        let e = p.s[p.pos + 1]
        if e not in "\\.[]()|*+?{}^-" {
            fail("bad escape")
        }
        p.pos = p.pos + 2
        return ord(e)
    }
    p.pos = p.pos + 1
    return ord(c)
}

fn parse_class(p: Parser) -> int {
    p.pos = p.pos + 1
    let neg = false
    if peek(p) == "^" {
        neg = true
        p.pos = p.pos + 1
    }
    let cs = [false] * 128
    let cnt = 0
    while true {
        if p.pos >= len(p.s) {
            fail("unterminated class")
        }
        if p.s[p.pos] == "]" {
            if cnt == 0 {
                fail("empty class")
            }
            p.pos = p.pos + 1
            break
        }
        let x = class_char(p)
        if p.pos + 1 < len(p.s) and p.s[p.pos] == "-" and p.s[p.pos + 1] != "]" {
            p.pos = p.pos + 1
            let y = class_char(p)
            if x > y {
                fail("reversed range")
            }
            for i in range(x, y + 1) {
                cs[i] = true
            }
        } else {
            cs[x] = true
        }
        cnt += 1
    }
    if neg {
        for i in range(128) {
            cs[i] = not cs[i]
        }
    }
    return new_node(p, 0, 0, 0, 0, 0, cs)
}

fn parse_atom(p: Parser) -> int {
    let c = p.s[p.pos]
    if c == "(" {
        p.pos = p.pos + 1
        let inner = parse_alt(p)
        if peek(p) != ")" {
            fail("unbalanced (")
        }
        p.pos = p.pos + 1
        return inner
    }
    if c == "[" {
        return parse_class(p)
    }
    if c == "." {
        p.pos = p.pos + 1
        return new_node(p, 0, 0, 0, 0, 0, all_true())
    }
    if c == "\\" {
        if p.pos + 1 >= len(p.s) {
            fail("bad escape")
        }
        let e = p.s[p.pos + 1]
        if e not in "\\.[]()|*+?{}^-" {
            fail("bad escape")
        }
        p.pos = p.pos + 2
        return char_node(p, ord(e))
    }
    if c in ")]}*+?{|" {
        fail("nothing to repeat or bad character")
    }
    p.pos = p.pos + 1
    return char_node(p, ord(c))
}

fn parse_piece(p: Parser) -> int {
    let node = parse_atom(p)
    while p.pos < len(p.s) {
        let c = p.s[p.pos]
        if c == "*" {
            p.pos = p.pos + 1
            node = new_node(p, 4, node, 0, 0, -1, [])
        } elif c == "+" {
            p.pos = p.pos + 1
            node = new_node(p, 4, node, 0, 1, -1, [])
        } elif c == "?" {
            p.pos = p.pos + 1
            node = new_node(p, 4, node, 0, 0, 1, [])
        } elif c == "{" {
            p.pos = p.pos + 1
            let lo, hi = parse_brace(p)
            node = new_node(p, 4, node, 0, lo, hi, [])
        } else {
            break
        }
    }
    return node
}

fn parse_concat(p: Parser) -> int {
    let result = -1
    while p.pos < len(p.s) {
        let c = p.s[p.pos]
        if c == "|" or c == ")" {
            break
        }
        let piece = parse_piece(p)
        if result < 0 {
            result = piece
        } else {
            result = new_node(p, 1, result, piece, 0, 0, [])
        }
    }
    if result < 0 {
        return new_node(p, 3, 0, 0, 0, 0, [])
    }
    return result
}

fn parse_alt(p: Parser) -> int {
    let left = parse_concat(p)
    while peek(p) == "|" {
        p.pos = p.pos + 1
        let right = parse_concat(p)
        left = new_node(p, 2, left, right, 0, 0, [])
    }
    return left
}

fn parse_top(p: Parser) -> int {
    let root = parse_alt(p)
    if p.pos < len(p.s) {
        fail("unbalanced )")
    }
    return root
}

# Thompson construction, backwards: compile(node, nxt) returns the start state
# of a fragment for node that continues at state nxt.
fn compile(p: Parser, nf: Nfa, node: int, nxt: int) -> int {
    let k = p.nkind[node]
    if k == 0 {
        return ns(nf, 0, nxt, -1, p.nset[node])
    }
    if k == 3 {
        return nxt
    }
    if k == 1 {
        let sb = compile(p, nf, p.nb[node], nxt)
        return compile(p, nf, p.na[node], sb)
    }
    if k == 2 {
        let sa = compile(p, nf, p.na[node], nxt)
        let sb = compile(p, nf, p.nb[node], nxt)
        return ns(nf, 1, sa, sb, [])
    }
    let a = p.na[node]
    let lo = p.nlo[node]
    let hi = p.nhi[node]
    let cur = nxt
    if hi < 0 {
        let sp = ns(nf, 1, -1, nxt, [])
        let body = compile(p, nf, a, sp)
        nf.o1[sp] = body
        cur = sp
    } else {
        for _ in range(hi - lo) {
            let body = compile(p, nf, a, cur)
            cur = ns(nf, 1, body, nxt, [])
        }
    }
    for _ in range(lo) {
        cur = compile(p, nf, a, cur)
    }
    return cur
}

fn addclosure(nf: Nfa, st: int, out: [int]) {
    let g = nf.gen
    nf.stk.clear()
    nf.stk.append(st)
    while len(nf.stk) > 0 {
        let x = nf.stk.pop()
        if nf.mark[x] != g {
            nf.mark[x] = g
            if nf.kind[x] == 1 {
                nf.stk.append(nf.o2[x])
                nf.stk.append(nf.o1[x])
            } else {
                out.append(x)
            }
        }
    }
}

fn run(nf: Nfa, start: int, subj: str) -> bool {
    let cur: [int] = []
    let nxt: [int] = []
    nf.gen = nf.gen + 1
    addclosure(nf, start, cur)
    for c in subj.bytes() {
        nf.gen = nf.gen + 1
        nxt.clear()
        for st in cur {
            if nf.kind[st] == 0 and nf.sets[st][c] {
                addclosure(nf, nf.o1[st], nxt)
            }
        }
        cur, nxt = nxt, cur
        if len(cur) == 0 {
            return false
        }
    }
    for st in cur {
        if nf.kind[st] == 2 {
            return true
        }
    }
    return false
}

fn main() {
    let lines = read_lines()
    let total = len(lines)
    let idx = 0
    while idx < total {
        let pat = lines[idx]
        let k = int(lines[idx + 1].strip())
        idx = idx + 2
        let p = Parser(pat, 0, [], [], [], [], [], [])
        let root = 0
        let valid = true
        try {
            root = parse_top(p)
        } catch e {
            valid = false
        }
        if valid {
            let nf = Nfa([], [], [], [], [], 0, [])
            let final_state = ns(nf, 2, -1, -1, [])
            let start = compile(p, nf, root, final_state)
            for j in range(k) {
                if run(nf, start, lines[idx + j]) {
                    print("YES")
                } else {
                    print("NO")
                }
            }
        } else {
            print("INVALID")
        }
        idx = idx + k
    }
}
```