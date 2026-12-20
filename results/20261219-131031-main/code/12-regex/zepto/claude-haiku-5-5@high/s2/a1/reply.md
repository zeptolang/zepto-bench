The matcher parses each pattern into a small syntax tree, compiles it to a Thompson NFA with counted repetitions expanded, and simulates the NFA over each subject. Invalid patterns are detected by `fail` during parsing and caught in `main`. I have not compiled or run this program, so treat it as untested.

```zepto
# Regular expression matcher: parse to a syntax tree, compile to an NFA,
# simulate the NFA on each subject.

# ---- syntax tree (global arrays, node ids are indices) ----
# kind 0: ATOM (na = char-set index)
# kind 1: CAT (na, nb)
# kind 2: ALT (na, nb)
# kind 3: REP (na = child, nm = min, nn = max, -1 = unbounded)
# kind 4: EMPTY
let nk: [int] = []
let na: [int] = []
let nb: [int] = []
let nm: [int] = []
let nn: [int] = []
let sets: [[bool]] = []

# ---- NFA (global arrays, state ids are indices) ----
# ty 0: CHAR (cs = set index, o1 = next), 1: SPLIT (o1, o2), 2: MATCH
let ty: [int] = []
let cs: [int] = []
let o1: [int] = []
let o2: [int] = []

fn new_node(k: int, a: int, b: int, m: int, n: int) -> int {
    nk.append(k)
    na.append(a)
    nb.append(b)
    nm.append(m)
    nn.append(n)
    return len(nk) - 1
}

# escapable: \ . [ ] ( ) | * + ? { } ^ -
fn is_escapable(c: int) -> bool {
    return c == 92 or c == 46 or c == 91 or c == 93 or c == 40 or c == 41 or c == 124 or c == 42 or c == 43 or c == 63 or c == 123 or c == 125 or c == 94 or c == 45
}

fn single_set(c: int) -> int {
    let s = [false] * 128
    s[c] = true
    sets.append(s)
    return len(sets) - 1
}

fn parse_num(p: [int], st: [int]) -> int {
    let v = 0
    let count = 0
    while st[0] < len(p) and p[st[0]] >= 48 and p[st[0]] <= 57 {
        if v <= 1000 {
            v = v * 10 + (p[st[0]] - 48)
        }
        st[0] += 1
        count += 1
    }
    if count == 0 {
        fail("bad number")
    }
    return v
}

fn class_char(p: [int], st: [int]) -> int {
    if p[st[0]] == 92 {
        if st[0] + 1 >= len(p) or not is_escapable(p[st[0] + 1]) {
            fail("bad escape")
        }
        let e = p[st[0] + 1]
        st[0] += 2
        return e
    }
    let c = p[st[0]]
    st[0] += 1
    return c
}

fn parse_class(p: [int], st: [int]) -> int {
    st[0] += 1
    let negate = false
    if st[0] < len(p) and p[st[0]] == 94 {
        negate = true
        st[0] += 1
    }
    let s = [false] * 128
    let count = 0
    while true {
        if st[0] >= len(p) {
            fail("unterminated class")
        }
        if p[st[0]] == 93 {
            if count == 0 {
                fail("empty class")
            }
            st[0] += 1
            break
        }
        let x = class_char(p, st)
        if st[0] + 1 < len(p) and p[st[0]] == 45 and p[st[0] + 1] != 93 {
            st[0] += 1
            if st[0] >= len(p) {
                fail("unterminated class")
            }
            let y = class_char(p, st)
            if y < x {
                fail("reversed range")
            }
            for v in range(x, y + 1) {
                s[v] = true
            }
        } else {
            s[x] = true
        }
        count += 1
    }
    if negate {
        for v in range(128) {
            s[v] = not s[v]
        }
    }
    sets.append(s)
    return new_node(0, len(sets) - 1, 0, 0, 0)
}

fn parse_atom(p: [int], st: [int]) -> int {
    let c = p[st[0]]
    if c == 40 {
        st[0] += 1
        let inner = parse_regex(p, st)
        if st[0] >= len(p) or p[st[0]] != 41 {
            fail("unbalanced parenthesis")
        }
        st[0] += 1
        return inner
    }
    if c == 46 {
        st[0] += 1
        let all = [true] * 128
        sets.append(all)
        return new_node(0, len(sets) - 1, 0, 0, 0)
    }
    if c == 92 {
        if st[0] + 1 >= len(p) or not is_escapable(p[st[0] + 1]) {
            fail("bad escape")
        }
        let e = p[st[0] + 1]
        st[0] += 2
        return new_node(0, single_set(e), 0, 0, 0)
    }
    if c == 91 {
        return parse_class(p, st)
    }
    # quantifier with nothing to repeat, or stray closing bracket / brace
    if c == 42 or c == 43 or c == 63 or c == 123 or c == 125 or c == 93 or c == 41 or c == 124 {
        fail("bad atom")
    }
    st[0] += 1
    return new_node(0, single_set(c), 0, 0, 0)
}

fn parse_piece(p: [int], st: [int]) -> int {
    let atom = parse_atom(p, st)
    while st[0] < len(p) {
        let c = p[st[0]]
        if c == 42 {
            st[0] += 1
            atom = new_node(3, atom, 0, 0, -1)
        } else if c == 43 {
            st[0] += 1
            atom = new_node(3, atom, 0, 1, -1)
        } else if c == 63 {
            st[0] += 1
            atom = new_node(3, atom, 0, 0, 1)
        } else if c == 123 {
            st[0] += 1
            let m = parse_num(p, st)
            let n = m
            if st[0] >= len(p) {
                fail("bad quantifier")
            }
            if p[st[0]] == 44 {
                st[0] += 1
                if st[0] < len(p) and p[st[0]] == 125 {
                    n = -1
                } else {
                    n = parse_num(p, st)
                }
            }
            if st[0] >= len(p) or p[st[0]] != 125 {
                fail("bad quantifier")
            }
            st[0] += 1
            if m > 100 {
                fail("bound too large")
            }
            if n != -1 and n > 100 {
                fail("bound too large")
            }
            if n != -1 and m > n {
                fail("bad bounds")
            }
            atom = new_node(3, atom, 0, m, n)
        } else {
            break
        }
    }
    return atom
}

fn parse_branch(p: [int], st: [int]) -> int {
    let result = -1
    while st[0] < len(p) and p[st[0]] != 124 and p[st[0]] != 41 {
        let piece = parse_piece(p, st)
        if result == -1 {
            result = piece
        } else {
            result = new_node(1, result, piece, 0, 0)
        }
    }
    if result == -1 {
        return new_node(4, 0, 0, 0, 0)
    }
    return result
}

fn parse_regex(p: [int], st: [int]) -> int {
    let left = parse_branch(p, st)
    while st[0] < len(p) and p[st[0]] == 124 {
        st[0] += 1
        let right = parse_branch(p, st)
        left = new_node(2, left, right, 0, 0)
    }
    return left
}

fn add_state(t: int, c: int, a: int, b: int) -> int {
    ty.append(t)
    cs.append(c)
    o1.append(a)
    o2.append(b)
    return len(ty) - 1
}

# Compile node i so that it continues to state nxt; returns the entry state.
fn compile(i: int, nxt: int) -> int {
    let k = nk[i]
    if k == 0 {
        return add_state(0, na[i], nxt, -1)
    }
    if k == 4 {
        return nxt
    }
    if k == 1 {
        let e = compile(nb[i], nxt)
        return compile(na[i], e)
    }
    if k == 2 {
        let ea = compile(na[i], nxt)
        let eb = compile(nb[i], nxt)
        return add_state(1, 0, ea, eb)
    }
    # repetition
    let x = na[i]
    let m = nm[i]
    let n = nn[i]
    let cur = nxt
    if n == -1 {
        let s = add_state(1, 0, -1, nxt)
        let body = compile(x, s)
        o1[s] = body
        cur = s
    } else {
        for _j in range(n - m) {
            let ex = compile(x, cur)
            cur = add_state(1, 0, ex, nxt)
        }
    }
    for _j in range(m) {
        cur = compile(x, cur)
    }
    return cur
}

# Parse and compile a pattern; returns the start state. Fails if invalid.
fn build(pat: str) -> int {
    nk.clear()
    na.clear()
    nb.clear()
    nm.clear()
    nn.clear()
    sets.clear()
    ty.clear()
    cs.clear()
    o1.clear()
    o2.clear()
    let p = pat.bytes()
    let st = [0]
    let root = parse_regex(p, st)
    if st[0] != len(p) {
        fail("unbalanced parenthesis")
    }
    add_state(2, 0, -1, -1)
    return compile(root, 0)
}

fn closure(lst: [int], mark: [int], gen: int, start: int) {
    let stack = [start]
    while len(stack) > 0 {
        let s = stack.pop()
        if mark[s] != gen {
            mark[s] = gen
            if ty[s] == 1 {
                stack.append(o2[s])
                stack.append(o1[s])
            } else {
                lst.append(s)
            }
        }
    }
}

fn matches(subj: [int], start: int) -> bool {
    let mark = [-1] * len(ty)
    let gen = 0
    let cur: [int] = []
    closure(cur, mark, gen, start)
    for c in subj {
        gen += 1
        let nxt: [int] = []
        for s in cur {
            if ty[s] == 0 and sets[cs[s]][c] {
                closure(nxt, mark, gen, o1[s])
            }
        }
        cur = nxt
        if len(cur) == 0 {
            return false
        }
    }
    for s in cur {
        if ty[s] == 2 {
            return true
        }
    }
    return false
}

fn main() {
    let lines = read_lines()
    let idx = 0
    while idx < len(lines) {
        let pat = lines[idx]
        let k = int(lines[idx + 1].strip())
        idx += 2
        let start = -1
        try {
            start = build(pat)
        } catch e {
            start = -1
        }
        if start < 0 {
            print("INVALID")
        } else {
            for j in range(k) {
                if matches(lines[idx + j].bytes(), start) {
                    print("YES")
                } else {
                    print("NO")
                }
            }
        }
        idx += k
    }
}
```