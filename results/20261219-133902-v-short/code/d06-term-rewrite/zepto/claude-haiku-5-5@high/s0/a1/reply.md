```zepto
struct Term { isl: bool, s: str, items: [Term] }
struct Rule { num: int, lhs: Term, rhs: Term }
struct Res { ok: bool, t: Term, tag: int }
struct State { rules: [Rule], nextnum: int }

fn atom(s: str) -> Term {
    return Term(false, s, [])
}

fn mklist(items: [Term]) -> Term {
    return Term(true, "", items)
}

fn is_var(s: str) -> bool {
    return len(s) >= 1 and s[0:1] == "?"
}

fn is_seqvar(s: str) -> bool {
    return len(s) >= 2 and s[0:2] == "?*"
}

fn valid_var(s: str) -> bool {
    if not is_var(s) {
        return false
    }
    let body = s[1:len(s)]
    if is_seqvar(s) {
        body = s[2:len(s)]
    }
    if len(body) == 0 {
        return false
    }
    for c in body {
        let o = ord(c)
        if not ((o >= 97 and o <= 122) or (o >= 48 and o <= 57)) {
            return false
        }
    }
    return true
}

fn big_of(s: str) -> big {
    let v: big = 0
    let neg = len(s) > 0 and s[0:1] == "-"
    let body = s
    if neg {
        body = s[1:len(s)]
    }
    for c in body {
        v = v * 10 + (ord(c) - 48)
    }
    if neg {
        return -v
    }
    return v
}

fn in_range(r: big) -> bool {
    let hi: big = 9223372036854775807
    let lo: big = -9223372036854775807 - 1
    return r >= lo and r <= hi
}

fn is_int_atom(s: str) -> bool {
    if s == "0" {
        return true
    }
    let body = s
    if len(s) > 0 and s[0:1] == "-" {
        body = s[1:len(s)]
    }
    if len(body) == 0 {
        return false
    }
    let i = 0
    for c in body {
        let o = ord(c)
        if o < 48 or o > 57 {
            return false
        }
        if i == 0 and o == 48 {
            return false
        }
        i += 1
    }
    return in_range(big_of(s))
}

fn try_builtin(t: Term) -> Res {
    if len(t.items) != 3 {
        return Res(false, t, 0)
    }
    let a = t.items[0]
    let x = t.items[1]
    let y = t.items[2]
    if a.isl or x.isl or y.isl {
        return Res(false, t, 0)
    }
    let op = a.s
    if not (op == "+" or op == "-" or op == "*" or op == "<") {
        return Res(false, t, 0)
    }
    if not (is_int_atom(x.s) and is_int_atom(y.s)) {
        return Res(false, t, 0)
    }
    let u = big_of(x.s)
    let w = big_of(y.s)
    if op == "<" {
        if u < w {
            return Res(true, atom("true"), 0)
        }
        return Res(true, atom("false"), 0)
    }
    let r: big = 0
    if op == "+" {
        r = u + w
    } else {
        if op == "-" {
            r = u - w
        } else {
            r = u * w
        }
    }
    if in_range(r) {
        return Res(true, atom(f"{r}"), 0)
    }
    return Res(false, t, 0)
}

fn term_eq(a: Term, b: Term) -> bool {
    if a.isl != b.isl {
        return false
    }
    if not a.isl {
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

fn seq_eq(a: [Term], b: [Term]) -> bool {
    if len(a) != len(b) {
        return false
    }
    for i in range(len(a)) {
        if not term_eq(a[i], b[i]) {
            return false
        }
    }
    return true
}

fn match_pat(p: Term, t: Term, sv: {str: Term}, sq: {str: [Term]}) -> bool {
    if not p.isl {
        if is_var(p.s) and not is_seqvar(p.s) {
            if p.s in sv {
                return term_eq(sv[p.s], t)
            }
            sv[p.s] = t
            return true
        }
        return (not t.isl) and t.s == p.s
    }
    if not t.isl {
        return false
    }
    let n = len(p.items)
    let sname = ""
    if n > 0 {
        let last = p.items[n - 1]
        if not last.isl and is_seqvar(last.s) {
            sname = last.s
        }
    }
    let fixed = n
    if sname != "" {
        fixed = n - 1
        if len(t.items) < fixed {
            return false
        }
    } else {
        if len(t.items) != n {
            return false
        }
    }
    for i in range(fixed) {
        if not match_pat(p.items[i], t.items[i], sv, sq) {
            return false
        }
    }
    if sname == "" {
        return true
    }
    let rest: [Term] = []
    for j in range(fixed, len(t.items)) {
        rest.append(t.items[j])
    }
    if sname in sq {
        return seq_eq(sq[sname], rest)
    }
    sq[sname] = rest
    return true
}

fn subst(t: Term, sv: {str: Term}, sq: {str: [Term]}) -> Term {
    if not t.isl {
        if is_var(t.s) {
            return sv[t.s]
        }
        return t
    }
    let items: [Term] = []
    for it in t.items {
        if not it.isl and is_seqvar(it.s) {
            for x in sq[it.s] {
                items.append(x)
            }
        } else {
            items.append(subst(it, sv, sq))
        }
    }
    return mklist(items)
}

fn try_at(t: Term, rules: [Rule]) -> Res {
    if t.isl {
        let b = try_builtin(t)
        if b.ok {
            return b
        }
    }
    for r in rules {
        let sv: {str: Term} = {}
        let sq: {str: [Term]} = {}
        if match_pat(r.lhs, t, sv, sq) {
            return Res(true, subst(r.rhs, sv, sq), r.num)
        }
    }
    return Res(false, t, 0)
}

fn rewrite_step(t: Term, rules: [Rule]) -> Res {
    let r = try_at(t, rules)
    if r.ok {
        return r
    }
    if t.isl {
        for i in range(len(t.items)) {
            let c = rewrite_step(t.items[i], rules)
            if c.ok {
                let items: [Term] = []
                for j in range(len(t.items)) {
                    if j == i {
                        items.append(c.t)
                    } else {
                        items.append(t.items[j])
                    }
                }
                return Res(true, mklist(items), c.tag)
            }
        }
    }
    return Res(false, t, 0)
}

fn term_size(t: Term) -> int {
    if not t.isl {
        return 1
    }
    let n = 1
    for it in t.items {
        n += term_size(it)
    }
    return n
}

fn show_term(t: Term) -> str {
    if not t.isl {
        return t.s
    }
    let out = "("
    for i, it in enumerate(t.items) {
        if i > 0 {
            out += " "
        }
        out += show_term(it)
    }
    return out + ")"
}

fn join_terms(xs: [Term]) -> str {
    let out = ""
    for i, x in enumerate(xs) {
        if i > 0 {
            out += " "
        }
        out += show_term(x)
    }
    return out
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\r" or c == "(" or c == ")" {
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

fn parse_term(toks: [str], pos: int) -> (Term, int) {
    if pos >= len(toks) {
        fail("unexpected end")
    }
    let tk = toks[pos]
    if tk == ")" {
        fail("unexpected )")
    }
    if tk != "(" {
        return (atom(tk), pos + 1)
    }
    let items: [Term] = []
    let p = pos + 1
    let closed = false
    while not closed {
        if p >= len(toks) {
            fail("unexpected end")
        }
        if toks[p] == ")" {
            closed = true
            p += 1
        } else {
            let sub, np = parse_term(toks, p)
            items.append(sub)
            p = np
        }
    }
    return (mklist(items), p)
}

fn check_vars(args: [str]) {
    for a in args {
        if is_var(a) and not valid_var(a) {
            fail("bad variable " + a)
        }
    }
}

fn first_misplaced(t: Term) -> str {
    if not t.isl {
        if is_seqvar(t.s) {
            return t.s
        }
        return ""
    }
    let n = len(t.items)
    for i, it in enumerate(t.items) {
        if it.isl {
            let r = first_misplaced(it)
            if r != "" {
                return r
            }
        } else {
            if is_seqvar(it.s) and i != n - 1 {
                return it.s
            }
        }
    }
    return ""
}

fn first_var(t: Term) -> str {
    if not t.isl {
        if is_var(t.s) {
            return t.s
        }
        return ""
    }
    for it in t.items {
        let r = first_var(it)
        if r != "" {
            return r
        }
    }
    return ""
}

fn first_unbound(t: Term, vars: {str: bool}) -> str {
    if not t.isl {
        if is_var(t.s) and not (t.s in vars) {
            return t.s
        }
        return ""
    }
    for it in t.items {
        let r = first_unbound(it, vars)
        if r != "" {
            return r
        }
    }
    return ""
}

fn collect_vars(t: Term, m: {str: bool}) {
    if not t.isl {
        if is_var(t.s) {
            m[t.s] = true
        }
        return
    }
    for it in t.items {
        collect_vars(it, m)
    }
}

fn collect_names(t: Term, seen: {str: bool}, names: [str]) {
    if not t.isl {
        if is_var(t.s) and not (t.s in seen) {
            seen[t.s] = true
            names.append(t.s)
        }
        return
    }
    for it in t.items {
        collect_names(it, seen, names)
    }
}

fn cmd_rule(args: [str], st: State) {
    check_vars(args)
    let lhs, p = parse_term(args, 0)
    if p >= len(args) or args[p] != "=>" {
        fail("expected =>")
    }
    let rhs, q = parse_term(args, p + 1)
    if q != len(args) {
        fail("trailing input")
    }
    if not lhs.isl and is_var(lhs.s) {
        fail("bad left side")
    }
    let m = first_misplaced(lhs)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    if not rhs.isl and is_seqvar(rhs.s) {
        fail("misplaced sequence variable " + rhs.s)
    }
    let lvars: {str: bool} = {}
    collect_vars(lhs, lvars)
    let u = first_unbound(rhs, lvars)
    if u != "" {
        fail("unbound variable " + u)
    }
    let num = st.nextnum
    st.nextnum = num + 1
    st.rules.append(Rule(num, lhs, rhs))
    print(f"rule {num}")
}

fn cmd_drop(args: [str], st: State) {
    let n = int(args[0])
    let found = false
    let kept: [Rule] = []
    for r in st.rules {
        if r.num == n {
            found = true
        } else {
            kept.append(r)
        }
    }
    if found {
        st.rules = kept
        print(f"dropped {n}")
    } else {
        print(f"error: no rule {n}")
    }
}

fn cmd_rules(st: State) {
    if len(st.rules) == 0 {
        print("no rules")
    }
    for r in st.rules {
        print(f"{r.num}: " + show_term(r.lhs) + " => " + show_term(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    check_vars(args)
    let p, q = parse_term(args, 0)
    let t, r = parse_term(args, q)
    if r != len(args) {
        fail("trailing input")
    }
    let m = first_misplaced(p)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let v = first_var(t)
    if v != "" {
        fail("variable in term " + v)
    }
    let sv: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if not match_pat(p, t, sv, sq) {
        print("no match")
        return
    }
    let seen: {str: bool} = {}
    let names: [str] = []
    collect_names(p, seen, names)
    names.sort()
    let line = "match"
    for nm in names {
        if is_seqvar(nm) {
            line += " " + nm + "=[" + join_terms(sq[nm]) + "]"
        } else {
            line += " " + nm + "=" + show_term(sv[nm])
        }
    }
    print(line)
}

fn run_eval(t: Term, rules: [Rule], verbose: bool) {
    let cur = t
    let n = 0
    let done = false
    while not done {
        let r = rewrite_step(cur, rules)
        if not r.ok {
            print(f"{n}: " + show_term(cur))
            done = true
        } else {
            if n == 300 {
                print("no normal form after 300 steps")
                done = true
            } else {
                cur = r.t
                n += 1
                if term_size(cur) > 1000 {
                    print(f"too large after {n} steps")
                    done = true
                } else {
                    if verbose {
                        let what = "builtin"
                        if r.tag != 0 {
                            what = "#" + f"{r.tag}"
                        }
                        print(what + " " + show_term(cur))
                    }
                }
            }
        }
    }
}

fn cmd_eval(args: [str], rules: [Rule], verbose: bool) {
    check_vars(args)
    let t, r = parse_term(args, 0)
    if r != len(args) {
        fail("trailing input")
    }
    let v = first_var(t)
    if v != "" {
        fail("variable in term " + v)
    }
    run_eval(t, rules, verbose)
}

fn dispatch(toks: [str], st: State) {
    let cmd = toks[0]
    let args = toks[1:len(toks)]
    if cmd == "rule" {
        cmd_rule(args, st)
    }
    if cmd == "drop" {
        cmd_drop(args, st)
    }
    if cmd == "rules" {
        cmd_rules(st)
    }
    if cmd == "match" {
        cmd_match(args)
    }
    if cmd == "eval" {
        cmd_eval(args, st.rules, false)
    }
    if cmd == "trace" {
        cmd_eval(args, st.rules, true)
    }
}

fn main() {
    let st = State([], 1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            try {
                dispatch(toks, st)
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```