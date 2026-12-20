## Approach

Each pattern is parsed with a recursive-descent parser into an arena of AST nodes. Any grammar or rule violation calls `fail`, which the driver catches and reports as `INVALID`.

The AST is then compiled into a Thompson-style NFA. Counted repetition is expanded by compiling the sub-pattern once per copy, using the rewriting rules from the statement. Each state is built from its continuation, so no dangling-output patching is needed.

Each subject is checked by simulating the NFA on its bytes, keeping the set of active states. Epsilon-closure uses generation marks to avoid revisiting states, so epsilon cycles from nullable loops such as `(a*)*` are harmless. A subject matches only if the accept state is active after the last byte. The simulation runs in time proportional to states times subject length, so exponential backtracking is avoided.

I have not compiled or run this program.

```zepto
struct P { s: str, pos: int, nk: [int], nc: [[int]], nlo: [int], nhi: [int], ncs: [[bool]] }
struct Nb { kind: [int], o1: [int], o2: [int], cs: [[bool]] }
struct Nfa { kind: [int], o1: [int], o2: [int], cs: [[bool]], start: int, acc: int }
struct Sim { mark: [int], gen: int, stack: [int] }

fn at_end(p: P) -> bool {
    return p.pos >= len(p.s)
}

fn peek(p: P) -> str {
    if p.pos >= len(p.s) {
        return ""
    }
    return p.s[p.pos]
}

fn is_q(c: str) -> bool {
    return c == "*" or c == "+" or c == "?" or c == "{"
}

fn is_esc(c: str) -> bool {
    return c in "\\.[]()|*+?{}^-"
}

fn is_digit(c: str) -> bool {
    let o = ord(c)
    return o >= 48 and o <= 57
}

fn single(code: int) -> [bool] {
    let cs = [false] * 128
    cs[code] = true
    return cs
}

fn all_set() -> [bool] {
    return [true] * 128
}

fn mk(p: P, k: int, ch: [int], lo: int, hi: int, cs: [bool]) -> int {
    p.nk.append(k)
    p.nc.append(ch)
    p.nlo.append(lo)
    p.nhi.append(hi)
    p.ncs.append(cs)
    return len(p.nk) - 1
}

# reads an escape at the current position (which holds a backslash)
fn read_escape(p: P) -> str {
    if p.pos + 1 >= len(p.s) {
        fail("trailing backslash")
    }
    let nxt = p.s[p.pos + 1]
    if not is_esc(nxt) {
        fail("bad escape")
    }
    p.pos += 2
    return nxt
}

# one class character; returns its code
fn class_char(p: P) -> int {
    let c = peek(p)
    if c == "\\" {
        let e = read_escape(p)
        return ord(e)
    }
    p.pos += 1
    return ord(c)
}

# returns -1 if there are no digits
fn read_num(p: P) -> int {
    if at_end(p) {
        return -1
    }
    if not is_digit(peek(p)) {
        return -1
    }
    let v = 0
    while not at_end(p) and is_digit(peek(p)) {
        v = v * 10 + ord(peek(p)) - 48
        if v > 100000 {
            v = 100000
        }
        p.pos += 1
    }
    return v
}

fn parse_bounds(p: P) -> (int, int) {
    p.pos += 1
    let m = read_num(p)
    if m < 0 {
        fail("bad bound")
    }
    let n = m
    if not at_end(p) and peek(p) == "," {
        p.pos += 1
        n = read_num(p)
    }
    if at_end(p) or peek(p) != "}" {
        fail("bad bound")
    }
    p.pos += 1
    if m > 100 {
        fail("bound too big")
    }
    if n > 100 {
        fail("bound too big")
    }
    if n >= 0 and m > n {
        fail("bad bound order")
    }
    return (m, n)
}

fn parse_class(p: P) -> int {
    p.pos += 1
    let neg = false
    if not at_end(p) and peek(p) == "^" {
        neg = true
        p.pos += 1
    }
    let cs = [false] * 128
    let count = 0
    let done = false
    while not done {
        if at_end(p) {
            fail("unterminated class")
        }
        let c = peek(p)
        if c == "]" {
            if count == 0 {
                fail("empty class")
            }
            p.pos += 1
            done = true
        } else {
            let x = class_char(p)
            count += 1
            if not at_end(p) and peek(p) == "-" and p.pos + 1 < len(p.s) and p.s[p.pos + 1] != "]" {
                p.pos += 1
                let y = class_char(p)
                if x > y {
                    fail("reversed range")
                }
                for k in range(x, y + 1) {
                    cs[k] = true
                }
            } else {
                cs[x] = true
            }
        }
    }
    if neg {
        for k in range(128) {
            cs[k] = not cs[k]
        }
    }
    return mk(p, 0, [], 0, 0, cs)
}

fn parse_atom(p: P) -> int {
    let c = peek(p)
    if c == "(" {
        p.pos += 1
        let r = parse_regex(p)
        if at_end(p) or peek(p) != ")" {
            fail("unbalanced")
        }
        p.pos += 1
        return r
    }
    if c == "." {
        p.pos += 1
        return mk(p, 0, [], 0, 0, all_set())
    }
    if c == "\\" {
        let e = read_escape(p)
        return mk(p, 0, [], 0, 0, single(ord(e)))
    }
    if c == "[" {
        return parse_class(p)
    }
    if c == "*" or c == "+" or c == "?" or c == "{" or c == "}" or c == "]" {
        fail("nothing to repeat or stray bracket")
    }
    p.pos += 1
    return mk(p, 0, [], 0, 0, single(ord(c)))
}

fn parse_piece(p: P) -> int {
    let node = parse_atom(p)
    while not at_end(p) and is_q(peek(p)) {
        let c = peek(p)
        if c == "*" {
            p.pos += 1
            node = mk(p, 3, [node], 0, -1, [])
        } elif c == "+" {
            p.pos += 1
            node = mk(p, 3, [node], 1, -1, [])
        } elif c == "?" {
            p.pos += 1
            node = mk(p, 3, [node], 0, 1, [])
        } else {
            let lo, hi = parse_bounds(p)
            node = mk(p, 3, [node], lo, hi, [])
        }
    }
    return node
}

fn parse_branch(p: P) -> int {
    let items: [int] = []
    while not at_end(p) and peek(p) != "|" and peek(p) != ")" {
        items.append(parse_piece(p))
    }
    if len(items) == 0 {
        return mk(p, 4, [], 0, 0, [])
    }
    if len(items) == 1 {
        return items[0]
    }
    return mk(p, 1, items, 0, 0, [])
}

fn parse_regex(p: P) -> int {
    let branches: [int] = [parse_branch(p)]
    while not at_end(p) and peek(p) == "|" {
        p.pos += 1
        branches.append(parse_branch(p))
    }
    if len(branches) == 1 {
        return branches[0]
    }
    return mk(p, 2, branches, 0, 0, [])
}

fn new_state(nb: Nb, k: int, a: int, b: int, cs: [bool]) -> int {
    nb.kind.append(k)
    nb.o1.append(a)
    nb.o2.append(b)
    nb.cs.append(cs)
    return len(nb.kind) - 1
}

# builds the automaton for node, continuing to state nxt; returns its start state
fn compile(p: P, nb: Nb, node: int, nxt: int) -> int {
    let k = p.nk[node]
    if k == 0 {
        return new_state(nb, 0, nxt, -1, p.ncs[node])
    }
    if k == 4 {
        return nxt
    }
    if k == 1 {
        let cur = nxt
        let ch = p.nc[node]
        let n = len(ch)
        for j in range(n) {
            let i = n - 1 - j
            cur = compile(p, nb, ch[i], cur)
        }
        return cur
    }
    if k == 2 {
        let starts: [int] = []
        for c in p.nc[node] {
            starts.append(compile(p, nb, c, nxt))
        }
        let m = len(starts)
        let s = starts[m - 1]
        for j in range(m - 1) {
            let i = m - 2 - j
            s = new_state(nb, 1, starts[i], s, [])
        }
        return s
    }
    # repetition
    let inner = p.nc[node][0]
    let lo = p.nlo[node]
    let hi = p.nhi[node]
    let cur = nxt
    if hi == -1 {
        let sp = new_state(nb, 1, -1, nxt, [])
        let body = compile(p, nb, inner, sp)
        nb.o1[sp] = body
        cur = sp
    } else {
        for t in range(hi - lo) {
            let body = compile(p, nb, inner, cur)
            cur = new_state(nb, 1, body, cur, [])
        }
    }
    for t in range(lo) {
        cur = compile(p, nb, inner, cur)
    }
    return cur
}

fn build(pat: str) -> Nfa {
    let p = P(pat, 0, [], [], [], [], [])
    let root = parse_regex(p)
    if not at_end(p) {
        fail("unbalanced")
    }
    let nb = Nb([], [], [], [])
    let acc = new_state(nb, 3, -1, -1, [])
    let start = compile(p, nb, root, acc)
    return Nfa(nb.kind, nb.o1, nb.o2, nb.cs, start, acc)
}

# adds the epsilon-closure of start to out (states marked with sim.gen)
fn closure(f: Nfa, sim: Sim, start: int, out: [int]) {
    sim.stack.append(start)
    while len(sim.stack) > 0 {
        let s = sim.stack.pop()
        if sim.mark[s] == sim.gen {
            continue
        }
        sim.mark[s] = sim.gen
        let k = f.kind[s]
        if k == 1 {
            sim.stack.append(f.o2[s])
            sim.stack.append(f.o1[s])
        } else {
            out.append(s)
        }
    }
}

fn accepts(f: Nfa, sim: Sim, s: str) -> bool {
    sim.gen += 1
    let cur: [int] = []
    closure(f, sim, f.start, cur)
    let bs = s.bytes()
    for c in bs {
        if len(cur) == 0 {
            return false
        }
        sim.gen += 1
        let nxt: [int] = []
        for st in cur {
            if f.kind[st] == 0 and f.cs[st][c] {
                closure(f, sim, f.o1[st], nxt)
            }
        }
        cur = nxt
    }
    for st in cur {
        if f.kind[st] == 3 {
            return true
        }
    }
    return false
}

fn main() {
    let lines = read_lines()
    let i = 0
    while i < len(lines) {
        let pat = lines[i]
        let k = int(lines[i + 1])
        let subs = lines[i + 2 : i + 2 + k]
        i += 2 + k
        let f = build("")
        let ok = true
        try {
            f = build(pat)
        } catch e {
            ok = false
        }
        if not ok {
            print("INVALID")
        } else {
            let sim = Sim([0] * len(f.kind), 0, [])
            for s in subs {
                if accepts(f, sim, s) {
                    print("YES")
                } else {
                    print("NO")
                }
            }
        }
    }
}
```