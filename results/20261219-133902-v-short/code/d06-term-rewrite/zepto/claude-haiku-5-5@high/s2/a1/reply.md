```zepto
struct Term { atom: str, is_list: bool, items: [Term] }
struct Rule { num: int, lhs: Term, rhs: Term }
struct Binding { name: str, term: Term, vals: [Term], is_seq: bool }
struct Step { term: Term, rnum: int }
struct Parser { toks: [str], pos: int }
struct State { rules: [Rule], next_num: int }

fn mk_atom(s: str) -> Term {
    let empty: [Term] = []
    return Term(s, false, empty)
}

fn mk_list(items: [Term]) -> Term {
    return Term("", true, items)
}

fn starts_with(s: str, p: str) -> bool {
    if len(s) < len(p) {
        return false
    }
    return s[0:len(p)] == p
}

fn is_var(t: Term) -> bool {
    return (not t.is_list) and starts_with(t.atom, "?")
}

fn is_seqvar(t: Term) -> bool {
    return (not t.is_list) and starts_with(t.atom, "?*")
}

fn valid_var(tok: str) -> bool {
    let rest = tok[1:]
    if starts_with(tok, "?*") {
        rest = tok[2:]
    }
    if len(rest) == 0 {
        return false
    }
    for c in rest {
        let o = ord(c)
        if not ((o >= 97 and o <= 122) or (o >= 48 and o <= 57)) {
            return false
        }
    }
    return true
}

fn check_vars(args: [str]) {
    for tok in args {
        if starts_with(tok, "?") and not valid_var(tok) {
            fail("bad variable " + tok)
        }
    }
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" or c == " " {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            if c != " " {
                toks.append(c)
            }
        } else {
            cur = cur + c
        }
    }
    if cur != "" {
        toks.append(cur)
    }
    return toks
}

fn int_value(s: str) -> int? {
    if s == "0" {
        return 0
    }
    let neg = starts_with(s, "-")
    let d = s
    if neg {
        d = s[1:]
    }
    if len(d) == 0 {
        return none
    }
    let c0 = ord(d[0:1])
    if c0 < 49 or c0 > 57 {
        return none
    }
    for c in d {
        let o = ord(c)
        if o < 48 or o > 57 {
            return none
        }
    }
    if neg and d == "9223372036854775808" {
        return -9223372036854775807 - 1
    }
    let v = 0
    for c in d {
        let k = ord(c) - 48
        if v > (9223372036854775807 - k) // 10 {
            return none
        }
        v = v * 10 + k
    }
    if neg {
        return -v
    }
    return v
}

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) {
        fail("unexpected end")
    }
    let t = p.toks[p.pos]
    p.pos += 1
    if t == ")" {
        fail("unexpected )")
    }
    if t != "(" {
        return mk_atom(t)
    }
    let items: [Term] = []
    while p.pos < len(p.toks) and p.toks[p.pos] != ")" {
        items.append(parse_term(p))
    }
    if p.pos >= len(p.toks) {
        fail("unexpected end")
    }
    p.pos += 1
    return mk_list(items)
}

fn show_items(xs: [Term]) -> str {
    let s = ""
    let first = true
    for c in xs {
        if not first {
            s = s + " "
        }
        first = false
        s = s + show(c)
    }
    return s
}

fn show(t: Term) -> str {
    if not t.is_list {
        return t.atom
    }
    return "(" + show_items(t.items) + ")"
}

fn size(t: Term) -> int {
    if not t.is_list {
        return 1
    }
    let total = 1
    for c in t.items {
        total += size(c)
    }
    return total
}

fn collect_vars(t: Term, out: [str]) {
    if not t.is_list {
        if is_var(t) {
            out.append(t.atom)
        }
        return
    }
    for c in t.items {
        collect_vars(c, out)
    }
}

fn contains_str(xs: [str], s: str) -> bool {
    for x in xs {
        if x == s {
            return true
        }
    }
    return false
}

fn find_misplaced(t: Term, ok: bool, strict: bool) -> str {
    if not t.is_list {
        if is_seqvar(t) and not ok {
            return t.atom
        }
        return ""
    }
    let n = len(t.items)
    let i = 0
    while i < n {
        let child_ok = true
        if strict {
            child_ok = (i == n - 1)
        }
        let r = find_misplaced(t.items[i], child_ok, strict)
        if r != "" {
            return r
        }
        i += 1
    }
    return ""
}

fn term_eq(a: Term, b: Term) -> bool {
    if a.is_list != b.is_list {
        return false
    }
    if not a.is_list {
        return a.atom == b.atom
    }
    if len(a.items) != len(b.items) {
        return false
    }
    let i = 0
    while i < len(a.items) {
        if not term_eq(a.items[i], b.items[i]) {
            return false
        }
        i += 1
    }
    return true
}

fn seq_eq(xs: [Term], ys: [Term]) -> bool {
    if len(xs) != len(ys) {
        return false
    }
    let i = 0
    while i < len(xs) {
        if not term_eq(xs[i], ys[i]) {
            return false
        }
        i += 1
    }
    return true
}

fn find_bind(env: [Binding], name: str) -> Binding? {
    for b in env {
        if b.name == name {
            return b
        }
    }
    return none
}

fn match_term(p: Term, t: Term, env: [Binding]) -> bool {
    if not p.is_list {
        if not is_var(p) {
            return (not t.is_list) and t.atom == p.atom
        }
        let b = find_bind(env, p.atom)
        if b != none {
            let bb = b!
            return term_eq(bb.term, t)
        }
        let nv: [Term] = []
        env.append(Binding(p.atom, t, nv, false))
        return true
    }
    let n = len(p.items)
    if n > 0 and is_seqvar(p.items[n - 1]) {
        let k = n - 1
        if not t.is_list or len(t.items) < k {
            return false
        }
        let i = 0
        while i < k {
            if not match_term(p.items[i], t.items[i], env) {
                return false
            }
            i += 1
        }
        let rest: [Term] = t.items[k:]
        let sv = p.items[k]
        let b = find_bind(env, sv.atom)
        if b != none {
            let bb = b!
            return seq_eq(bb.vals, rest)
        }
        env.append(Binding(sv.atom, mk_atom(""), rest, true))
        return true
    }
    if not t.is_list or len(t.items) != n {
        return false
    }
    let i = 0
    while i < n {
        if not match_term(p.items[i], t.items[i], env) {
            return false
        }
        i += 1
    }
    return true
}

fn subst(t: Term, env: [Binding]) -> Term {
    if not t.is_list {
        if is_var(t) {
            let b = find_bind(env, t.atom)!
            return b.term
        }
        return t
    }
    let items: [Term] = []
    for c in t.items {
        if is_seqvar(c) {
            let b = find_bind(env, c.atom)!
            for x in b.vals {
                items.append(x)
            }
        } else {
            items.append(subst(c, env))
        }
    }
    return mk_list(items)
}

fn builtin_step(t: Term) -> Step? {
    if not t.is_list or len(t.items) != 3 {
        return none
    }
    let h = t.items[0]
    if h.is_list {
        return none
    }
    let op = h.atom
    if op != "+" and op != "-" and op != "*" and op != "<" {
        return none
    }
    let a = t.items[1]
    let b = t.items[2]
    if a.is_list or b.is_list {
        return none
    }
    let xo = int_value(a.atom)
    let yo = int_value(b.atom)
    if xo == none or yo == none {
        return none
    }
    let x = xo!
    let y = yo!
    if op == "<" {
        if x < y {
            return Step(mk_atom("true"), 0)
        }
        return Step(mk_atom("false"), 0)
    }
    let r = big(0)
    if op == "+" {
        r = big(x) + big(y)
    }
    if op == "-" {
        r = big(x) - big(y)
    }
    if op == "*" {
        r = big(x) * big(y)
    }
    if r > big(9223372036854775807) or r < big(-9223372036854775807) - big(1) {
        return none
    }
    let v = int(r)
    return Step(mk_atom(f"{v}"), 0)
}

fn apply_rules(t: Term, rules: [Rule]) -> Step? {
    for r in rules {
        let env: [Binding] = []
        if match_term(r.lhs, t, env) {
            return Step(subst(r.rhs, env), r.num)
        }
    }
    return none
}

fn apply_root(t: Term, rules: [Rule]) -> Step? {
    let b = builtin_step(t)
    if b != none {
        return b
    }
    return apply_rules(t, rules)
}

fn step_in(t: Term, rules: [Rule]) -> Step? {
    let r = apply_root(t, rules)
    if r != none {
        return r
    }
    if t.is_list {
        let i = 0
        while i < len(t.items) {
            let s = step_in(t.items[i], rules)
            if s != none {
                let sv = s!
                let items: [Term] = []
                let j = 0
                while j < len(t.items) {
                    if j == i {
                        items.append(sv.term)
                    } else {
                        items.append(t.items[j])
                    }
                    j += 1
                }
                return Step(mk_list(items), sv.rnum)
            }
            i += 1
        }
    }
    return none
}

fn run_steps(rules: [Rule], t: Term, tracing: bool) {
    let cur = t
    let n = 0
    while true {
        let s = step_in(cur, rules)
        if s == none {
            print(f"{n}: {show(cur)}")
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        let st2 = s!
        cur = st2.term
        n += 1
        if size(cur) > 1000 {
            print(f"too large after {n} steps")
            return
        }
        if tracing {
            let label = "builtin"
            if st2.rnum != 0 {
                label = f"#{st2.rnum}"
            }
            print(f"{label} {show(cur)}")
        }
    }
}

fn cmd_rule(st: State, args: [str]) {
    check_vars(args)
    let p = Parser(args, 0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" {
        fail("expected =>")
    }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    if is_var(lhs) {
        fail("bad left side")
    }
    let m = find_misplaced(lhs, false, true)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    m = find_misplaced(rhs, false, false)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let lv: [str] = []
    collect_vars(lhs, lv)
    let rv: [str] = []
    collect_vars(rhs, rv)
    for v in rv {
        if not contains_str(lv, v) {
            fail("unbound variable " + v)
        }
    }
    let num = st.next_num
    st.next_num = num + 1
    st.rules.append(Rule(num, lhs, rhs))
    print(f"rule {num}")
}

fn cmd_drop(st: State, args: [str]) {
    let nn = int_value(args[0]) ?? 0
    let found = false
    let kept: [Rule] = []
    for r in st.rules {
        if r.num == nn {
            found = true
        } else {
            kept.append(r)
        }
    }
    if not found {
        print(f"error: no rule {nn}")
        return
    }
    st.rules = kept
    print(f"dropped {nn}")
}

fn cmd_rules(st: State) {
    if len(st.rules) == 0 {
        print("no rules")
        return
    }
    for r in st.rules {
        print(f"{r.num}: {show(r.lhs)} => {show(r.rhs)}")
    }
}

fn cmd_match(args: [str]) {
    check_vars(args)
    let p = Parser(args, 0)
    let pat = parse_term(p)
    let subj = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let m = find_misplaced(pat, false, true)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let vs: [str] = []
    collect_vars(subj, vs)
    if len(vs) > 0 {
        fail("variable in term " + vs[0])
    }
    let env: [Binding] = []
    if not match_term(pat, subj, env) {
        print("no match")
        return
    }
    env.sort(key=b => b.name)
    let out = "match"
    for b in env {
        if b.is_seq {
            out = out + " " + b.name + "=[" + show_items(b.vals) + "]"
        } else {
            out = out + " " + b.name + "=" + show(b.term)
        }
    }
    print(out)
}

fn parse_whole(args: [str]) -> Term {
    check_vars(args)
    let p = Parser(args, 0)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let vs: [str] = []
    collect_vars(t, vs)
    if len(vs) > 0 {
        fail("variable in term " + vs[0])
    }
    return t
}

fn dispatch(st: State, toks: [str]) {
    let cmd = toks[0]
    let args = toks[1:]
    if cmd == "rule" {
        cmd_rule(st, args)
        return
    }
    if cmd == "drop" {
        cmd_drop(st, args)
        return
    }
    if cmd == "rules" {
        cmd_rules(st)
        return
    }
    if cmd == "match" {
        cmd_match(args)
        return
    }
    if cmd == "eval" {
        run_steps(st.rules, parse_whole(args), false)
        return
    }
    if cmd == "trace" {
        run_steps(st.rules, parse_whole(args), true)
        return
    }
}

fn handle(st: State, toks: [str]) {
    try {
        dispatch(st, toks)
    } catch e {
        print("error: " + e)
    }
}

fn main() {
    let rs: [Rule] = []
    let st = State(rs, 1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            handle(st, toks)
        }
    }
}
```