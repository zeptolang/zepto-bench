```zepto
# Term rewriting: rules with single and sequence variables, eval and trace.

enum Term {
    Atom(s: str)
    Lst(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }

struct Res { found: bool, term: Term, how: int }

struct Toks { toks: [str], pos: int }

struct State { rules: [Rule], next_num: int }

let MAXV = 9223372036854775807
let MINV = -9223372036854775807 - 1

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " {
            if cur != "" { toks.append(cur) }
            cur = ""
        } else {
            if c == "(" or c == ")" {
                if cur != "" { toks.append(cur) }
                cur = ""
                toks.append(c)
            } else {
                cur = cur + c
            }
        }
    }
    if cur != "" { toks.append(cur) }
    return toks
}

fn is_var(s: str) -> bool {
    return len(s) > 0 and s[0] == "?"
}

fn is_seq(s: str) -> bool {
    return len(s) > 1 and s[0] == "?" and s[1] == "*"
}

fn valid_var(s: str) -> bool {
    if len(s) < 2 or s[0] != "?" { return false }
    let start = 1
    if s[1] == "*" { start = 2 }
    if start >= len(s) { return false }
    for j in range(start, len(s)) {
        let c = ord(s[j])
        if not ((c >= 97 and c <= 122) or (c >= 48 and c <= 57)) { return false }
    }
    return true
}

fn atom_text(t: Term) -> str {
    match t {
        Atom(s) => { return s }
        Lst(_) => { return "" }
    }
    return ""
}

fn items_of(t: Term) -> [Term] {
    match t {
        Atom(_) => { return [] }
        Lst(items) => { return items }
    }
    return []
}

fn seq_of(t: Term) -> str {
    let s = atom_text(t)
    if is_seq(s) { return s }
    return ""
}

fn show(t: Term) -> str {
    match t {
        Atom(s) => { return s }
        Lst(items) => {
            let parts: [str] = []
            for x in items { parts.append(show(x)) }
            return "(" + " ".join(parts) + ")"
        }
    }
    return ""
}

fn size(t: Term) -> int {
    match t {
        Atom(_) => { return 1 }
        Lst(items) => {
            let total = 1
            for x in items { total += size(x) }
            return total
        }
    }
    return 1
}

fn terms_eq(xs: [Term], ys: [Term]) -> bool {
    if len(xs) != len(ys) { return false }
    for i in range(len(xs)) {
        if not term_eq(xs[i], ys[i]) { return false }
    }
    return true
}

fn term_eq(a: Term, b: Term) -> bool {
    let x = atom_text(a)
    let y = atom_text(b)
    if x != "" or y != "" { return x == y }
    return terms_eq(items_of(a), items_of(b))
}

fn match_list(ps: [Term], ts: [Term], binds: {str: Term}) -> bool {
    let n = len(ps)
    let sname = ""
    if n > 0 { sname = seq_of(ps[n - 1]) }
    if sname == "" {
        if n != len(ts) { return false }
        for i in range(n) {
            if not match_term(ps[i], ts[i], binds) { return false }
        }
        return true
    }
    let k = n - 1
    if len(ts) < k { return false }
    for i in range(k) {
        if not match_term(ps[i], ts[i], binds) { return false }
    }
    let rest: [Term] = []
    for j in range(k, len(ts)) { rest.append(ts[j]) }
    let rv = Lst(rest)
    if sname in binds { return term_eq(binds[sname], rv) }
    binds[sname] = rv
    return true
}

fn match_term(p: Term, t: Term, binds: {str: Term}) -> bool {
    let s = atom_text(p)
    if s != "" {
        if is_seq(s) { return false }
        if is_var(s) {
            if s in binds { return term_eq(binds[s], t) }
            binds[s] = t
            return true
        }
        return s == atom_text(t)
    }
    if atom_text(t) != "" { return false }
    return match_list(items_of(p), items_of(t), binds)
}

fn instantiate(t: Term, binds: {str: Term}) -> Term {
    let s = atom_text(t)
    if s != "" {
        if is_var(s) { return binds[s] }
        return t
    }
    let out: [Term] = []
    for x in items_of(t) {
        let sn = seq_of(x)
        if sn != "" {
            for v in items_of(binds[sn]) { out.append(v) }
        } else {
            out.append(instantiate(x, binds))
        }
    }
    return Lst(out)
}

fn int_value(s: str) -> int? {
    let n = len(s)
    if n == 0 { return none }
    if s == "0" { return 0 }
    let i = 0
    let neg = false
    if s[0] == "-" {
        neg = true
        i = 1
    }
    if i >= n { return none }
    let v = 0
    for j in range(i, n) {
        let d = ord(s[j]) - 48
        if d < 0 or d > 9 { return none }
        if j == i and d == 0 { return none }
        if neg {
            if v < trunc_div(MINV + d, 10) { return none }
            v = v * 10 - d
        } else {
            if v > trunc_div(MAXV - d, 10) { return none }
            v = v * 10 + d
        }
    }
    return v
}

fn atom_int(t: Term) -> int? {
    return int_value(atom_text(t))
}

fn add_ok(a: int, b: int) -> bool {
    if b > 0 { return a <= MAXV - b }
    return a >= MINV - b
}

fn sub_ok(a: int, b: int) -> bool {
    if b > 0 { return a >= MINV + b }
    return a <= MAXV + b
}

fn mul_ok(a: int, b: int) -> bool {
    if a == 0 or b == 0 { return true }
    if a > 0 and b > 0 { return b <= trunc_div(MAXV, a) }
    if a > 0 { return b >= trunc_div(MINV, a) }
    if b > 0 { return a >= trunc_div(MINV, b) }
    if a == MINV or b == MINV { return false }
    return mul_ok(0 - a, 0 - b)
}

fn root(t: Term, rules: [Rule]) -> Res {
    let items = items_of(t)
    if len(items) == 3 {
        let op = atom_text(items[0])
        let a = atom_int(items[1])
        let b = atom_int(items[2])
        if op != "" and a != none and b != none {
            let x = a!
            let y = b!
            if op == "<" {
                if x < y { return Res(true, Atom("true"), 0) }
                return Res(true, Atom("false"), 0)
            }
            if op == "+" and add_ok(x, y) { return Res(true, Atom(str(x + y)), 0) }
            if op == "-" and sub_ok(x, y) { return Res(true, Atom(str(x - y)), 0) }
            if op == "*" and mul_ok(x, y) { return Res(true, Atom(str(x * y)), 0) }
        }
    }
    for r in rules {
        let binds: {str: Term} = {}
        if match_term(r.lhs, t, binds) {
            return Res(true, instantiate(r.rhs, binds), r.num)
        }
    }
    return Res(false, t, 0)
}

fn step(t: Term, rules: [Rule]) -> Res {
    let r = root(t, rules)
    if r.found { return r }
    let items = items_of(t)
    for i in range(len(items)) {
        let sub = step(items[i], rules)
        if sub.found {
            let out: [Term] = []
            for j in range(len(items)) {
                if j == i { out.append(sub.term) } else { out.append(items[j]) }
            }
            return Res(true, Lst(out), sub.how)
        }
    }
    return Res(false, t, 0)
}

fn run(start: Term, rules: [Rule], tracing: bool) {
    let cur = start
    let n = 0
    while true {
        let r = step(cur, rules)
        if not r.found {
            print(f"{n}: {show(cur)}")
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        n += 1
        if size(r.term) > 1000 {
            print(f"too large after {n} steps")
            return
        }
        cur = r.term
        if tracing {
            let what = "builtin"
            if r.how > 0 { what = "#" + str(r.how) }
            print(what + " " + show(cur))
        }
    }
}

fn parse_term(p: Toks) -> Term {
    if p.pos >= len(p.toks) { fail("unexpected end") }
    let t = p.toks[p.pos]
    if t == ")" { fail("unexpected )") }
    p.pos += 1
    if t != "(" { return Atom(t) }
    let items: [Term] = []
    while true {
        if p.pos >= len(p.toks) { fail("unexpected end") }
        if p.toks[p.pos] == ")" {
            p.pos += 1
            break
        }
        items.append(parse_term(p))
    }
    return Lst(items)
}

fn misplaced(t: Term, allowed: bool, is_pat: bool) -> str {
    let s = atom_text(t)
    if s != "" {
        if is_seq(s) and not allowed { return s }
        return ""
    }
    let items = items_of(t)
    let n = len(items)
    for i in range(n) {
        let ok = (not is_pat) or i == n - 1
        let r = misplaced(items[i], ok, is_pat)
        if r != "" { return r }
    }
    return ""
}

fn first_var(t: Term) -> str {
    let s = atom_text(t)
    if s != "" {
        if is_var(s) { return s }
        return ""
    }
    for x in items_of(t) {
        let v = first_var(x)
        if v != "" { return v }
    }
    return ""
}

fn collect_vars(t: Term, m: {str: bool}) {
    let s = atom_text(t)
    if s != "" {
        if is_var(s) { m[s] = true }
        return
    }
    for x in items_of(t) { collect_vars(x, m) }
}

fn first_unbound(t: Term, m: {str: bool}) -> str {
    let s = atom_text(t)
    if s != "" {
        if is_var(s) and not (s in m) { return s }
        return ""
    }
    for x in items_of(t) {
        let v = first_unbound(x, m)
        if v != "" { return v }
    }
    return ""
}

fn cmd_rule(args: [str], st: State) {
    let p = Toks(args, 0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" { fail("expected =>") }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    if is_var(atom_text(lhs)) { fail("bad left side") }
    let bad = misplaced(lhs, false, true)
    if bad == "" { bad = misplaced(rhs, false, false) }
    if bad != "" { fail("misplaced sequence variable " + bad) }
    let lv: {str: bool} = {}
    collect_vars(lhs, lv)
    let u = first_unbound(rhs, lv)
    if u != "" { fail("unbound variable " + u) }
    st.next_num += 1
    st.rules.append(Rule(st.next_num, lhs, rhs))
    print(f"rule {st.next_num}")
}

fn cmd_drop(args: [str], st: State) {
    if len(args) == 0 { fail("unexpected end") }
    let n = int(args[0])
    let idx = -1
    for i in range(len(st.rules)) {
        if st.rules[i].num == n { idx = i }
    }
    if idx < 0 { fail(f"no rule {n}") }
    let kept: [Rule] = []
    for i in range(len(st.rules)) {
        if i != idx { kept.append(st.rules[i]) }
    }
    st.rules = kept
    print(f"dropped {n}")
}

fn cmd_match(args: [str]) {
    let p = Toks(args, 0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let bad = misplaced(pat, false, true)
    if bad != "" { fail("misplaced sequence variable " + bad) }
    let v = first_var(t)
    if v != "" { fail("variable in term " + v) }
    let binds: {str: Term} = {}
    if not match_term(pat, t, binds) {
        print("no match")
        return
    }
    let keys: [str] = []
    for k, w in binds.items() { keys.append(k) }
    keys = sorted(keys)
    let out = "match"
    for k in keys {
        if is_seq(k) {
            let parts: [str] = []
            for x in items_of(binds[k]) { parts.append(show(x)) }
            out = out + " " + k + "=[" + " ".join(parts) + "]"
        } else {
            out = out + " " + k + "=" + show(binds[k])
        }
    }
    print(out)
}

fn handle(line: str, st: State) {
    let toks = tokenize(line)
    if len(toks) == 0 { return }
    let cmd = toks[0]
    let args: [str] = []
    for j in range(1, len(toks)) { args.append(toks[j]) }
    for a in args {
        if is_var(a) and not valid_var(a) { fail("bad variable " + a) }
    }
    if cmd == "rule" {
        cmd_rule(args, st)
        return
    }
    if cmd == "drop" {
        cmd_drop(args, st)
        return
    }
    if cmd == "rules" {
        if len(st.rules) == 0 { print("no rules") }
        for r in st.rules { print(f"{r.num}: {show(r.lhs)} => {show(r.rhs)}") }
        return
    }
    if cmd == "match" {
        cmd_match(args)
        return
    }
    if cmd == "eval" or cmd == "trace" {
        let p = Toks(args, 0)
        let t = parse_term(p)
        if p.pos < len(args) { fail("trailing input") }
        let v = first_var(t)
        if v != "" { fail("variable in term " + v) }
        run(t, st.rules, cmd == "trace")
        return
    }
}

fn main() {
    let rules: [Rule] = []
    let st = State(rules, 0)
    for line in read_lines() {
        try {
            handle(line, st)
        } catch e {
            print("error: " + e)
        }
    }
}
```