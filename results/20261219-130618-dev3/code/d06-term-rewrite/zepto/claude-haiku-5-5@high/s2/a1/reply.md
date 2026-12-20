```zepto
struct Term { isatom: bool, s: str, items: [Term] }
struct Rule { num: int, lhs: Term, rhs: Term }
struct Step { ok: bool, res: Term, via: int }
struct Toks { items: [str], pos: int }
struct State { rules: [Rule], next_num: int }

fn mk_atom(s: str) -> Term {
    return Term(true, s, [])
}

fn mk_list(xs: [Term]) -> Term {
    return Term(false, "", xs)
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" or c.isspace() {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            if c == "(" or c == ")" {
                toks.append(c)
            }
        } else {
            cur += c
        }
    }
    if cur != "" {
        toks.append(cur)
    }
    return toks
}

fn int_val(s: str) -> int? {
    if s == "0" {
        return 0
    }
    let neg = s.startswith("-")
    let digits = s
    if neg {
        digits = s[1:]
    }
    if len(digits) == 0 or len(digits) > 19 {
        return none
    }
    let f = digits[0]
    if f < "1" or f > "9" {
        return none
    }
    for c in digits {
        if c < "0" or c > "9" {
            return none
        }
    }
    if len(digits) == 19 {
        let lim = "9223372036854775807"
        if neg {
            lim = "9223372036854775808"
        }
        if digits > lim {
            return none
        }
    }
    let v = 0
    for c in digits {
        let d = ord(c) - 48
        if neg {
            v = v * 10 - d
        } else {
            v = v * 10 + d
        }
    }
    return v
}

fn fits(r: big) -> bool {
    return r >= big(-9223372036854775807) - big(1) and r <= big(9223372036854775807)
}

fn is_var(s: str) -> bool {
    return s.startswith("?")
}

fn is_seqvar(s: str) -> bool {
    return s.startswith("?*")
}

fn valid_var(s: str) -> bool {
    let name = s[1:]
    if s.startswith("?*") {
        name = s[2:]
    }
    if len(name) == 0 {
        return false
    }
    for c in name {
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")) {
            return false
        }
    }
    return true
}

fn check_vars(args: [str]) {
    for tok in args {
        if tok.startswith("?") and not valid_var(tok) {
            fail("bad variable " + tok)
        }
    }
}

fn parse_term(p: Toks) -> Term {
    if p.pos >= len(p.items) {
        fail("unexpected end")
    }
    let tok = p.items[p.pos]
    if tok == ")" {
        fail("unexpected )")
    }
    p.pos = p.pos + 1
    if tok != "(" {
        return mk_atom(tok)
    }
    let xs: [Term] = []
    while p.pos < len(p.items) and p.items[p.pos] != ")" {
        xs.append(parse_term(p))
    }
    if p.pos >= len(p.items) {
        fail("unexpected end")
    }
    p.pos = p.pos + 1
    return mk_list(xs)
}

fn show(t: Term) -> str {
    if t.isatom {
        return t.s
    }
    let parts: [str] = []
    for x in t.items {
        parts.append(show(x))
    }
    return "(" + " ".join(parts) + ")"
}

fn term_eq(a: Term, b: Term) -> bool {
    if a.isatom != b.isatom {
        return false
    }
    if a.isatom {
        return a.s == b.s
    }
    if len(a.items) != len(b.items) {
        return false
    }
    for i in range(len(a.items)) {
        if not term_eq(a.items[i], b.items[i]) {
            return false
        }
    }
    return true
}

fn size(t: Term) -> int {
    if t.isatom {
        return 1
    }
    let total = 1
    for x in t.items {
        total = total + size(x)
    }
    return total
}

fn first_var(t: Term) -> str {
    if t.isatom {
        if is_var(t.s) {
            return t.s
        }
        return ""
    }
    for x in t.items {
        let v = first_var(x)
        if v != "" {
            return v
        }
    }
    return ""
}

fn first_misplaced(t: Term, ok: bool, is_pat: bool) -> str {
    if t.isatom {
        if is_seqvar(t.s) and not ok {
            return t.s
        }
        return ""
    }
    let n = len(t.items)
    for i in range(n) {
        let allowed = true
        if is_pat {
            allowed = (i == n - 1)
        }
        let v = first_misplaced(t.items[i], allowed, is_pat)
        if v != "" {
            return v
        }
    }
    return ""
}

fn collect_vars(t: Term, vs: {str}) {
    if t.isatom {
        if is_var(t.s) {
            vs.add(t.s)
        }
    } else {
        for x in t.items {
            collect_vars(x, vs)
        }
    }
}

fn first_unbound(t: Term, vs: {str}) -> str {
    if t.isatom {
        if is_var(t.s) and not (t.s in vs) {
            return t.s
        }
        return ""
    }
    for x in t.items {
        let v = first_unbound(x, vs)
        if v != "" {
            return v
        }
    }
    return ""
}

fn bind(name: str, t: Term, b: {str: Term}) -> bool {
    if name in b {
        return term_eq(b[name], t)
    }
    b[name] = t
    return true
}

fn match_pat(p: Term, t: Term, b: {str: Term}) -> bool {
    if p.isatom {
        if is_var(p.s) {
            return bind(p.s, t, b)
        }
        if t.isatom and t.s == p.s {
            return true
        }
        return false
    }
    let n = len(p.items)
    if n > 0 and p.items[n - 1].isatom and is_seqvar(p.items[n - 1].s) {
        let k = n - 1
        if t.isatom or len(t.items) < k {
            return false
        }
        for i in range(k) {
            if not match_pat(p.items[i], t.items[i], b) {
                return false
            }
        }
        return bind(p.items[k].s, mk_list(t.items[k:]), b)
    }
    if t.isatom or len(t.items) != n {
        return false
    }
    for i in range(n) {
        if not match_pat(p.items[i], t.items[i], b) {
            return false
        }
    }
    return true
}

fn instantiate(r: Term, b: {str: Term}) -> Term {
    if r.isatom {
        if is_var(r.s) {
            return b[r.s]
        }
        return r
    }
    let outs: [Term] = []
    for x in r.items {
        if x.isatom and is_seqvar(x.s) {
            let sq = b[x.s]
            for y in sq.items {
                outs.append(y)
            }
        } else {
            outs.append(instantiate(x, b))
        }
    }
    return mk_list(outs)
}

fn builtin(t: Term) -> Step {
    let no = Step(false, t, 0)
    if t.isatom or len(t.items) != 3 {
        return no
    }
    let xs = t.items
    if not xs[0].isatom or not xs[1].isatom or not xs[2].isatom {
        return no
    }
    let op = xs[0].s
    if op != "+" and op != "-" and op != "*" and op != "<" {
        return no
    }
    let a = int_val(xs[1].s)
    let b = int_val(xs[2].s)
    if a == none or b == none {
        return no
    }
    let x = a!
    let y = b!
    if op == "<" {
        if x < y {
            return Step(true, mk_atom("true"), 0)
        }
        return Step(true, mk_atom("false"), 0)
    }
    let bx = big(x)
    let by = big(y)
    let r = bx + by
    if op == "-" {
        r = bx - by
    }
    if op == "*" {
        r = bx * by
    }
    if not fits(r) {
        return no
    }
    return Step(true, mk_atom(str(int(r))), 0)
}

fn step_children(xs: [Term], rules: [Rule]) -> Step {
    for i in range(len(xs)) {
        let s = step_term(xs[i], rules)
        if s.ok {
            let ys = xs.copy()
            ys[i] = s.res
            return Step(true, mk_list(ys), s.via)
        }
    }
    return Step(false, mk_list(xs), 0)
}

fn step_term(t: Term, rules: [Rule]) -> Step {
    let bs = builtin(t)
    if bs.ok {
        return bs
    }
    for r in rules {
        let binds: {str: Term} = {}
        if match_pat(r.lhs, t, binds) {
            return Step(true, instantiate(r.rhs, binds), r.num)
        }
    }
    if t.isatom {
        return Step(false, t, 0)
    }
    return step_children(t.items, rules)
}

fn cmd_rule(st: State, args: [str]) {
    let p = Toks(args, 0)
    let l = parse_term(p)
    if p.pos >= len(p.items) or p.items[p.pos] != "=>" {
        fail("expected =>")
    }
    p.pos = p.pos + 1
    let r = parse_term(p)
    if p.pos < len(p.items) {
        fail("trailing input")
    }
    if l.isatom and is_var(l.s) {
        fail("bad left side")
    }
    let m = first_misplaced(l, false, true)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    m = first_misplaced(r, false, false)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let lv: {str} = set()
    collect_vars(l, lv)
    let u = first_unbound(r, lv)
    if u != "" {
        fail("unbound variable " + u)
    }
    st.rules.append(Rule(st.next_num, l, r))
    print("rule " + str(st.next_num))
    st.next_num = st.next_num + 1
}

fn cmd_drop(st: State, args: [str]) {
    let n = int(args[0])
    let found = -1
    for i in range(len(st.rules)) {
        if st.rules[i].num == n {
            found = i
        }
    }
    if found < 0 {
        print("error: no rule " + str(n))
    } else {
        st.rules.pop(found)
        print("dropped " + str(n))
    }
}

fn cmd_rules(st: State) {
    if len(st.rules) == 0 {
        print("no rules")
    }
    for r in st.rules {
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    let p = Toks(args, 0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(p.items) {
        fail("trailing input")
    }
    let m = first_misplaced(pat, false, true)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let v = first_var(t)
    if v != "" {
        fail("variable in term " + v)
    }
    let b: {str: Term} = {}
    if not match_pat(pat, t, b) {
        print("no match")
    } else {
        let line = "match"
        for k in sorted(b.keys()) {
            let val = b[k]
            if is_seqvar(k) {
                let parts: [str] = []
                for x in val.items {
                    parts.append(show(x))
                }
                line = line + " " + k + "=[" + " ".join(parts) + "]"
            } else {
                line = line + " " + k + "=" + show(val)
            }
        }
        print(line)
    }
}

fn cmd_rewrite(st: State, args: [str], is_trace: bool) {
    let p = Toks(args, 0)
    let t = parse_term(p)
    if p.pos < len(p.items) {
        fail("trailing input")
    }
    let v = first_var(t)
    if v != "" {
        fail("variable in term " + v)
    }
    let cur = t
    let n = 0
    while true {
        let s = step_term(cur, st.rules)
        if not s.ok {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        cur = s.res
        n = n + 1
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if is_trace {
            let how = "builtin"
            if s.via != 0 {
                how = "#" + str(s.via)
            }
            print(how + " " + show(cur))
        }
    }
}

fn dispatch(st: State, toks: [str]) {
    let name = toks[0]
    let args = toks[1:]
    check_vars(args)
    if name == "rule" {
        cmd_rule(st, args)
    } elif name == "drop" {
        cmd_drop(st, args)
    } elif name == "rules" {
        cmd_rules(st)
    } elif name == "match" {
        cmd_match(args)
    } elif name == "eval" {
        cmd_rewrite(st, args, false)
    } elif name == "trace" {
        cmd_rewrite(st, args, true)
    }
}

fn main() {
    let st = State([], 1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) == 0 {
            continue
        }
        try {
            dispatch(st, toks)
        } catch e {
            print("error: " + e)
        }
    }
}
```