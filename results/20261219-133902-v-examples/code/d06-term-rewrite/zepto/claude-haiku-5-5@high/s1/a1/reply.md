```zepto
# Term rewriting: rules over nested terms, with matching, sequence variables,
# built-in integer reductions, and step-by-step evaluation.

struct Term {
    name: str
    is_list: bool = false
    items: [Term] = []
}

struct Rule {
    num: int
    lhs: Term
    rhs: Term
}

struct State {
    rules: [Rule]
    counter: int
}

struct Parser {
    toks: [str]
    pos: int
}

struct Step {
    t: Term
    how: str
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        let o = ord(c)
        if c == "(" or c == ")" or o == 32 or o == 13 or o == 9 {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            if c == "(" or c == ")" {
                toks.append(c)
            }
        } else {
            cur = cur + c
        }
    }
    if cur != "" { toks.append(cur) }
    return toks
}

fn valid_var(tok: str) -> bool {
    let start = 1
    if len(tok) >= 2 and tok[1] == "*" { start = 2 }
    if start >= len(tok) { return false }
    for i in range(start, len(tok)) {
        let o = ord(tok[i])
        let lower = o >= 97 and o <= 122
        let digit = o >= 48 and o <= 57
        if not (lower or digit) { return false }
    }
    return true
}

fn is_var(s: str) -> bool {
    return len(s) >= 1 and s[0] == "?"
}

fn is_seqname(s: str) -> bool {
    return len(s) >= 2 and s[0] == "?" and s[1] == "*"
}

fn is_seqvar(t: Term) -> bool {
    return not t.is_list and is_seqname(t.name)
}

fn atom_of(t: Term) -> str {
    if t.is_list { return "" }
    return t.name
}

fn show(t: Term) -> str {
    if not t.is_list { return t.name }
    let parts: [str] = []
    for x in t.items { parts.append(show(x)) }
    return "(" + " ".join(parts) + ")"
}

fn size(t: Term) -> int {
    if not t.is_list { return 1 }
    let n = 1
    for x in t.items { n += size(x) }
    return n
}

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) { fail("unexpected end") }
    let t = p.toks[p.pos]
    if t == ")" { fail("unexpected )") }
    p.pos += 1
    if t != "(" { return Term(name=t) }
    let items: [Term] = []
    while true {
        if p.pos >= len(p.toks) { fail("unexpected end") }
        if p.toks[p.pos] == ")" {
            p.pos += 1
            break
        }
        items.append(parse_term(p))
    }
    return Term(name="", is_list=true, items=items)
}

fn collect_vars(t: Term, out: [str]) {
    if t.is_list {
        for x in t.items { collect_vars(x, out) }
        return
    }
    if is_var(t.name) { out.append(t.name) }
}

fn contains(xs: [str], s: str) -> bool {
    for x in xs {
        if x == s { return true }
    }
    return false
}

# Returns the first misplaced sequence variable name, or "".
fn misplaced_in(t: Term, pattern: bool) -> str {
    if not t.is_list {
        if is_seqvar(t) { return t.name }
        return ""
    }
    let n = len(t.items)
    for i in range(n) {
        let x = t.items[i]
        if is_seqvar(x) {
            if pattern and i != n - 1 { return x.name }
        } else {
            let m = misplaced_in(x, pattern)
            if m != "" { return m }
        }
    }
    return ""
}

fn bind(name: str, t: Term, env: {str: Term}) -> bool {
    if name in env { return show(env[name]) == show(t) }
    env[name] = t
    return true
}

fn match_items(ps: [Term], ts: [Term], env: {str: Term}) -> bool {
    let n = len(ps)
    let has_seq = false
    if n > 0 {
        if is_seqvar(ps[n - 1]) { has_seq = true }
    }
    if has_seq {
        if len(ts) < n - 1 { return false }
        for i in range(n - 1) {
            if not match_term(ps[i], ts[i], env) { return false }
        }
        let rest: [Term] = []
        for j in range(n - 1, len(ts)) { rest.append(ts[j]) }
        return bind(ps[n - 1].name, Term(name="", is_list=true, items=rest), env)
    }
    if n != len(ts) { return false }
    for i in range(n) {
        if not match_term(ps[i], ts[i], env) { return false }
    }
    return true
}

fn match_term(p: Term, t: Term, env: {str: Term}) -> bool {
    if not p.is_list {
        if is_var(p.name) { return bind(p.name, t, env) }
        return (not t.is_list) and t.name == p.name
    }
    if not t.is_list { return false }
    return match_items(p.items, t.items, env)
}

fn instantiate(t: Term, env: {str: Term}) -> Term {
    if t.is_list {
        let out: [Term] = []
        for x in t.items {
            if is_seqvar(x) {
                let sv = env[x.name]
                for y in sv.items { out.append(y) }
            } else {
                out.append(instantiate(x, env))
            }
        }
        return Term(name="", is_list=true, items=out)
    }
    if is_var(t.name) { return env[t.name] }
    return t
}

fn is_int(s: str) -> bool {
    if s == "0" { return true }
    let neg = len(s) > 0 and s[0] == "-"
    let body = s
    if neg { body = s[1:len(s)] }
    let n = len(body)
    if n == 0 or n > 19 { return false }
    for i in range(n) {
        let o = ord(body[i])
        if o < 48 or o > 57 { return false }
    }
    if body[0] == "0" { return false }
    if n == 19 {
        let lim = "9223372036854775807"
        if neg { lim = "9223372036854775808" }
        if body > lim { return false }
    }
    return true
}

fn in_range(r: big) -> bool {
    let lo: big = -9223372036854775807 - 1
    let hi: big = 9223372036854775807
    return r >= lo and r <= hi
}

fn builtin(items: [Term]) -> Term? {
    if len(items) != 3 { return none }
    let op = atom_of(items[0])
    let a = atom_of(items[1])
    let b = atom_of(items[2])
    if a == "" or b == "" { return none }
    if not (is_int(a) and is_int(b)) { return none }
    let x = int(a)
    let y = int(b)
    if op == "<" {
        if x < y { return Term(name="true") }
        return Term(name="false")
    }
    let big_x: big = x
    let big_y: big = y
    if op == "+" {
        if not in_range(big_x + big_y) { return none }
        return Term(name=str(x + y))
    }
    if op == "-" {
        if not in_range(big_x - big_y) { return none }
        return Term(name=str(x - y))
    }
    if op == "*" {
        if not in_range(big_x * big_y) { return none }
        return Term(name=str(x * y))
    }
    return none
}

struct Dummy {
    k: int
}

fn rewrite(t: Term, rules: [Rule]) -> Step? {
    if t.is_list {
        let b = builtin(t.items)
        if b != none {
            let bt = b!
            return Step(t=bt, how="builtin")
        }
    }
    for r in rules {
        let env: {str: Term} = {}
        if match_term(r.lhs, t, env) {
            return Step(t=instantiate(r.rhs, env), how="#" + str(r.num))
        }
    }
    if t.is_list {
        let n = len(t.items)
        for i in range(n) {
            let sub = rewrite(t.items[i], rules)
            if sub != none {
                let s = sub!
                let out: [Term] = []
                for j in range(n) {
                    if j == i {
                        out.append(s.t)
                    } else {
                        out.append(t.items[j])
                    }
                }
                return Step(t=Term(name="", is_list=true, items=out), how=s.how)
            }
        }
    }
    return none
}

fn evaluate(t0: Term, rules: [Rule], tracing: bool) {
    let cur = t0
    let n = 0
    while true {
        let st = rewrite(cur, rules)
        if st == none {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        let s = st!
        n += 1
        cur = s.t
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tracing {
            print(s.how + " " + show(cur))
        }
    }
}

fn unique_sorted(xs: [str]) -> [str] {
    let seen: {str: bool} = {}
    let out: [str] = []
    for x in xs {
        if x not in seen {
            seen[x] = true
            out.append(x)
        }
    }
    return sorted(out)
}

fn run_command(toks: [str], st: State) {
    let i = 1
    while i < len(toks) {
        let tk = toks[i]
        if tk[0] == "?" and not valid_var(tk) { fail("bad variable " + tk) }
        i += 1
    }
    let cmd = toks[0]

    if cmd == "rule" {
        let p = Parser(toks=toks, pos=1)
        let lhs = parse_term(p)
        if p.pos >= len(toks) or toks[p.pos] != "=>" { fail("expected =>") }
        p.pos += 1
        let rhs = parse_term(p)
        if p.pos < len(toks) { fail("trailing input") }
        if not lhs.is_list and is_var(lhs.name) { fail("bad left side") }
        let m = misplaced_in(lhs, true)
        if m == "" { m = misplaced_in(rhs, false) }
        if m != "" { fail("misplaced sequence variable " + m) }
        let lv: [str] = []
        collect_vars(lhs, lv)
        let rv: [str] = []
        collect_vars(rhs, rv)
        for v in rv {
            if not contains(lv, v) { fail("unbound variable " + v) }
        }
        let num = st.counter
        st.counter = num + 1
        st.rules.append(Rule(num=num, lhs=lhs, rhs=rhs))
        print("rule " + str(num))
        return
    }

    if cmd == "drop" {
        let n = int(toks[1])
        let kept: [Rule] = []
        let found = false
        for r in st.rules {
            if r.num == n {
                found = true
            } else {
                kept.append(r)
            }
        }
        if not found { fail("no rule " + str(n)) }
        st.rules = kept
        print("dropped " + str(n))
        return
    }

    if cmd == "rules" {
        if len(st.rules) == 0 {
            print("no rules")
            return
        }
        for r in st.rules {
            print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
        }
        return
    }

    if cmd == "match" {
        let p = Parser(toks=toks, pos=1)
        let pat = parse_term(p)
        let tm = parse_term(p)
        if p.pos < len(toks) { fail("trailing input") }
        let m = misplaced_in(pat, true)
        if m != "" { fail("misplaced sequence variable " + m) }
        let tv: [str] = []
        collect_vars(tm, tv)
        if len(tv) > 0 { fail("variable in term " + tv[0]) }
        let env: {str: Term} = {}
        if not match_term(pat, tm, env) {
            print("no match")
            return
        }
        let pv: [str] = []
        collect_vars(pat, pv)
        let line = "match"
        for name in unique_sorted(pv) {
            let v = env[name]
            if is_seqname(name) {
                let parts: [str] = []
                for x in v.items { parts.append(show(x)) }
                line = line + " " + name + "=[" + " ".join(parts) + "]"
            } else {
                line = line + " " + name + "=" + show(v)
            }
        }
        print(line)
        return
    }

    if cmd == "eval" or cmd == "trace" {
        let p = Parser(toks=toks, pos=1)
        let t = parse_term(p)
        if p.pos < len(toks) { fail("trailing input") }
        let tv: [str] = []
        collect_vars(t, tv)
        if len(tv) > 0 { fail("variable in term " + tv[0]) }
        evaluate(t, st.rules, cmd == "trace")
        return
    }
}

fn main() {
    let empty: [Rule] = []
    let st = State(rules=empty, counter=1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            try {
                run_command(toks, st)
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```