```zepto
enum Term {
    Atm(a: str)
    Lst(xs: [Term])
}

struct Parser { toks: [str], pos: int }

struct Rule { num: int, lhs: Term, rhs: Term }

struct State { rules: [Rule], nxt: int }

struct Res { ok: bool, term: Term, how: str }

fn is_list(t: Term) -> bool {
    return match t {
        Lst(_) => true
        Atm(_) => false
    }
}

fn elems(t: Term) -> [Term] {
    return match t {
        Lst(xs) => xs
        Atm(_) => []
    }
}

fn atom_of(t: Term) -> str {
    return match t {
        Atm(a) => a
        Lst(_) => ""
    }
}

fn is_var(t: Term) -> bool {
    return not is_list(t) and atom_of(t).startswith("?")
}

fn is_seq(t: Term) -> bool {
    return not is_list(t) and atom_of(t).startswith("?*")
}

fn show(t: Term) -> str {
    if not is_list(t) {
        return atom_of(t)
    }
    let parts: [str] = []
    for x in elems(t) {
        parts.append(show(x))
    }
    return "(" + " ".join(parts) + ")"
}

fn size(t: Term) -> int {
    if not is_list(t) {
        return 1
    }
    let s = 1
    for x in elems(t) {
        s += size(x)
    }
    return s
}

fn list_eq(xs: [Term], ys: [Term]) -> bool {
    if len(xs) != len(ys) {
        return false
    }
    for i in range(len(xs)) {
        if not teq(xs[i], ys[i]) {
            return false
        }
    }
    return true
}

fn teq(a: Term, b: Term) -> bool {
    if is_list(a) != is_list(b) {
        return false
    }
    if not is_list(a) {
        return atom_of(a) == atom_of(b)
    }
    return list_eq(elems(a), elems(b))
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\t" or c == "\x0d" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
        } elif c == "(" or c == ")" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            toks.append(c)
        } else {
            cur = cur + c
        }
    }
    if cur != "" {
        toks.append(cur)
    }
    return toks
}

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) {
        fail("unexpected end")
    }
    let tok = p.toks[p.pos]
    if tok == ")" {
        fail("unexpected )")
    }
    p.pos += 1
    if tok == "(" {
        let xs: [Term] = []
        while true {
            if p.pos >= len(p.toks) {
                fail("unexpected end")
            }
            if p.toks[p.pos] == ")" {
                p.pos += 1
                break
            }
            xs.append(parse_term(p))
        }
        return Lst(xs)
    }
    return Atm(tok)
}

fn valid_var(tok: str) -> bool {
    let rest = ""
    if tok.startswith("?*") {
        rest = tok[2:]
    } else {
        rest = tok[1:]
    }
    if len(rest) == 0 {
        return false
    }
    for c in rest {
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

fn collect_vars(t: Term, out: [str]) {
    if is_list(t) {
        for x in elems(t) {
            collect_vars(x, out)
        }
    } else {
        let a = atom_of(t)
        if a.startswith("?") and a not in out {
            out.append(a)
        }
    }
}

fn first_unbound(t: Term, names: [str]) -> str {
    if is_list(t) {
        for x in elems(t) {
            let v = first_unbound(x, names)
            if v != "" {
                return v
            }
        }
        return ""
    }
    let a = atom_of(t)
    if a.startswith("?") and a not in names {
        return a
    }
    return ""
}

fn misplaced(t: Term) -> str {
    if not is_list(t) {
        if is_seq(t) {
            return atom_of(t)
        }
        return ""
    }
    let xs = elems(t)
    let n = len(xs)
    for i in range(n) {
        let x = xs[i]
        if not (i == n - 1 and is_seq(x)) {
            let m = misplaced(x)
            if m != "" {
                return m
            }
        }
    }
    return ""
}

fn mt_list(ps: [Term], t: Term, s: {str: Term}, q: {str: [Term]}) -> bool {
    if not is_list(t) {
        return false
    }
    let ts = elems(t)
    let n = len(ps)
    if n > 0 and is_seq(ps[n - 1]) {
        let k = n - 1
        if len(ts) < k {
            return false
        }
        for i in range(k) {
            if not mt(ps[i], ts[i], s, q) {
                return false
            }
        }
        let name = atom_of(ps[k])
        let rest = ts[k:]
        if name in q {
            return list_eq(q[name], rest)
        }
        q[name] = rest
        return true
    }
    if len(ts) != n {
        return false
    }
    for i in range(n) {
        if not mt(ps[i], ts[i], s, q) {
            return false
        }
    }
    return true
}

fn mt(p: Term, t: Term, s: {str: Term}, q: {str: [Term]}) -> bool {
    if is_list(p) {
        return mt_list(elems(p), t, s, q)
    }
    let a = atom_of(p)
    if a.startswith("?*") {
        return false
    }
    if a.startswith("?") {
        if a in s {
            return teq(s[a], t)
        }
        s[a] = t
        return true
    }
    return not is_list(t) and atom_of(t) == a
}

fn inst(r: Term, s: {str: Term}, q: {str: [Term]}) -> Term {
    if is_list(r) {
        let out: [Term] = []
        for x in elems(r) {
            if is_seq(x) {
                out.extend(q[atom_of(x)])
            } else {
                out.append(inst(x, s, q))
            }
        }
        return Lst(out)
    }
    let a = atom_of(r)
    if a.startswith("?") {
        return s[a]
    }
    return r
}

fn parse_intatom(a: str) -> int? {
    let neg = a.startswith("-")
    let digits = a
    if neg {
        digits = a[1:]
    }
    if len(digits) == 0 {
        return none
    }
    if digits == "0" {
        if neg {
            return none
        }
        return 0
    }
    if digits[0] == "0" {
        return none
    }
    for c in digits {
        if c < "0" or c > "9" {
            return none
        }
    }
    if len(digits) > 19 {
        return none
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

fn reduce_builtin(t: Term) -> Term? {
    let xs = elems(t)
    if len(xs) != 3 {
        return none
    }
    let op = atom_of(xs[0])
    let a = parse_intatom(atom_of(xs[1]))
    let b = parse_intatom(atom_of(xs[2]))
    if a == none {
        return none
    }
    if b == none {
        return none
    }
    let x = a!
    let y = b!
    if op == "<" {
        if x < y {
            return Atm("true")
        }
        return Atm("false")
    }
    let r = big(x)
    let s = big(y)
    let v = big(0)
    if op == "+" {
        v = r + s
    } elif op == "-" {
        v = r - s
    } elif op == "*" {
        v = r * s
    } else {
        return none
    }
    let lo = big(-9223372036854775807) - 1
    let hi = big(9223372036854775807)
    if v < lo or v > hi {
        return none
    }
    return Atm(str(int(v)))
}

fn step(t: Term, rules: [Rule]) -> Res {
    let bi = reduce_builtin(t)
    if bi != none {
        return Res(true, bi!, "builtin")
    }
    for r in rules {
        let s: {str: Term} = {}
        let q: {str: [Term]} = {}
        if mt(r.lhs, t, s, q) {
            return Res(true, inst(r.rhs, s, q), "#" + str(r.num))
        }
    }
    if is_list(t) {
        let xs = elems(t)
        for i in range(len(xs)) {
            let sub = step(xs[i], rules)
            if sub.ok {
                let ys = xs.copy()
                ys[i] = sub.term
                return Res(true, Lst(ys), sub.how)
            }
        }
    }
    return Res(false, t, "")
}

fn run(t0: Term, rules: [Rule], tracing: bool) {
    let cur = t0
    let n = 0
    while true {
        let res = step(cur, rules)
        if not res.ok {
            print(str(n) + ": " + show(cur))
            return
        }
        if n >= 300 {
            print("no normal form after 300 steps")
            return
        }
        cur = res.term
        n += 1
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tracing {
            print(res.how + " " + show(cur))
        }
    }
}

fn cmd_rule(args: [str], st: State) {
    check_vars(args)
    let p = Parser(toks=args, pos=0)
    let l = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" {
        fail("expected =>")
    }
    p.pos += 1
    let r = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    if is_var(l) {
        fail("bad left side")
    }
    let m = misplaced(l)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    if is_seq(r) {
        fail("misplaced sequence variable " + atom_of(r))
    }
    let lv: [str] = []
    collect_vars(l, lv)
    let u = first_unbound(r, lv)
    if u != "" {
        fail("unbound variable " + u)
    }
    st.rules.append(Rule(num=st.nxt, lhs=l, rhs=r))
    print("rule " + str(st.nxt))
    st.nxt += 1
}

fn cmd_drop(args: [str], st: State) {
    let n = int(args[0])
    let idx = -1
    for i in range(len(st.rules)) {
        if st.rules[i].num == n {
            idx = i
        }
    }
    if idx < 0 {
        print("error: no rule " + str(n))
    } else {
        st.rules.pop(idx)
        print("dropped " + str(n))
    }
}

fn cmd_rules(st: State) {
    if len(st.rules) == 0 {
        print("no rules")
        return
    }
    for r in st.rules {
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    check_vars(args)
    let p = Parser(toks=args, pos=0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let m = misplaced(pat)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let v = first_unbound(t, [])
    if v != "" {
        fail("variable in term " + v)
    }
    let s: {str: Term} = {}
    let q: {str: [Term]} = {}
    if not mt(pat, t, s, q) {
        print("no match")
        return
    }
    let names: [str] = []
    collect_vars(pat, names)
    let line = "match"
    for name in sorted(names) {
        if name.startswith("?*") {
            let parts = [show(x) for x in q[name]]
            line += " " + name + "=[" + " ".join(parts) + "]"
        } else {
            line += " " + name + "=" + show(s[name])
        }
    }
    print(line)
}

fn cmd_eval(args: [str], st: State, tracing: bool) {
    check_vars(args)
    let p = Parser(toks=args, pos=0)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let v = first_unbound(t, [])
    if v != "" {
        fail("variable in term " + v)
    }
    run(t, st.rules, tracing)
}

fn run_cmd(toks: [str], st: State) {
    let cmd = toks[0]
    let args = toks[1:]
    if cmd == "rule" {
        cmd_rule(args, st)
    } elif cmd == "drop" {
        cmd_drop(args, st)
    } elif cmd == "rules" {
        cmd_rules(st)
    } elif cmd == "match" {
        cmd_match(args)
    } elif cmd == "eval" {
        cmd_eval(args, st, false)
    } elif cmd == "trace" {
        cmd_eval(args, st, true)
    }
}

fn main() {
    let st = State(rules=[], nxt=1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            try {
                run_cmd(toks, st)
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```