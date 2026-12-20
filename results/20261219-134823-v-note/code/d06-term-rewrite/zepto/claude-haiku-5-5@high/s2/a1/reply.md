```zepto
struct Term { atom: str, is_list: bool, kids: [Term] }
struct Rule { num: int, lhs: Term, rhs: Term }
struct Step { term: Term, what: str }
struct Parser { toks: [str], pos: int }
struct St { rules: [Rule], counter: int }

let ST: St = St([], 0)

fn mk_atom(s: str) -> Term {
    return Term(s, false, [])
}

fn mk_list(xs: [Term]) -> Term {
    return Term("", true, xs)
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\t" or c == "\r" {
            if cur != "" { toks.append(cur) }
            cur = ""
        } else if c == "(" or c == ")" {
            if cur != "" { toks.append(cur) }
            cur = ""
            toks.append(c)
        } else {
            cur = cur + c
        }
    }
    if cur != "" { toks.append(cur) }
    return toks
}

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) { fail("unexpected end") }
    let tok = p.toks[p.pos]
    if tok == ")" { fail("unexpected )") }
    p.pos += 1
    if tok != "(" { return mk_atom(tok) }
    let kids: [Term] = []
    while p.pos < len(p.toks) and p.toks[p.pos] != ")" {
        kids.append(parse_term(p))
    }
    if p.pos >= len(p.toks) { fail("unexpected end") }
    p.pos += 1
    return mk_list(kids)
}

fn parse_single(args: [str]) -> Term {
    let p = Parser(args, 0)
    let t = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    return t
}

fn name_ok(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")) { return false }
    }
    return true
}

fn valid_var(s: str) -> bool {
    if s.startswith("?*") { return name_ok(s[2:len(s)]) }
    return name_ok(s[1:len(s)])
}

fn check_bad_vars(args: [str]) {
    for a in args {
        if a.startswith("?") and not valid_var(a) {
            fail("bad variable " + a)
        }
    }
}

fn is_var(t: Term) -> bool {
    return not t.is_list and t.atom.startswith("?")
}

fn is_seq(t: Term) -> bool {
    return not t.is_list and t.atom.startswith("?*")
}

fn check_pat(t: Term, top: bool) {
    if not t.is_list {
        if top and is_seq(t) { fail("misplaced sequence variable " + t.atom) }
        return
    }
    let n = len(t.kids)
    for i in range(n) {
        let k = t.kids[i]
        if is_seq(k) and i != n - 1 { fail("misplaced sequence variable " + k.atom) }
        check_pat(k, false)
    }
}

fn collect_vars(t: Term, out: [str]) {
    if not t.is_list {
        if t.atom.startswith("?") { out.append(t.atom) }
        return
    }
    for k in t.kids { collect_vars(k, out) }
}

fn term_eq(a: Term, b: Term) -> bool {
    if a.is_list != b.is_list { return false }
    if not a.is_list { return a.atom == b.atom }
    if len(a.kids) != len(b.kids) { return false }
    for i in range(len(a.kids)) {
        if not term_eq(a.kids[i], b.kids[i]) { return false }
    }
    return true
}

fn size(t: Term) -> int {
    if not t.is_list { return 1 }
    let s = 1
    for k in t.kids { s += size(k) }
    return s
}

fn show(t: Term) -> str {
    if not t.is_list { return t.atom }
    let parts: [str] = []
    for k in t.kids { parts.append(show(k)) }
    return "(" + " ".join(parts) + ")"
}

fn match_term(p: Term, t: Term, env: {str: Term}) -> bool {
    if not p.is_list {
        if not p.atom.startswith("?") {
            return not t.is_list and t.atom == p.atom
        }
        if p.atom.startswith("?*") { return false }
        let prev = env.get(p.atom)
        if prev != none {
            let pv = prev!
            return term_eq(pv, t)
        }
        env[p.atom] = t
        return true
    }
    if not t.is_list { return false }
    let n = len(p.kids)
    let fixed = n
    let has_seq = false
    if n > 0 and is_seq(p.kids[n - 1]) {
        has_seq = true
        fixed = n - 1
    }
    if has_seq {
        if len(t.kids) < fixed { return false }
    } else {
        if len(t.kids) != n { return false }
    }
    for i in range(fixed) {
        if not match_term(p.kids[i], t.kids[i], env) { return false }
    }
    if has_seq {
        let key = p.kids[n - 1].atom
        let rest = mk_list(t.kids[fixed:len(t.kids)])
        let prev = env.get(key)
        if prev != none {
            let pv = prev!
            return term_eq(pv, rest)
        }
        env[key] = rest
    }
    return true
}

fn subst(r: Term, env: {str: Term}) -> Term {
    if not r.is_list {
        if r.atom.startswith("?") {
            return env[r.atom]
        }
        return r
    }
    let nk: [Term] = []
    for k in r.kids {
        if is_seq(k) {
            for x in env[k.atom].kids { nk.append(x) }
        } else {
            nk.append(subst(k, env))
        }
    }
    return mk_list(nk)
}

fn int_val(t: Term) -> int? {
    if t.is_list { return none }
    let s = t.atom
    if s == "0" { return 0 }
    let neg = false
    let body = s
    if s.startswith("-") {
        neg = true
        body = s[1:len(s)]
    }
    let n = len(body)
    if n == 0 or n > 19 { return none }
    let c0 = body[0:1]
    if c0 < "1" or c0 > "9" { return none }
    for c in body {
        if c < "0" or c > "9" { return none }
    }
    if n == 19 {
        let limit = "9223372036854775807"
        if neg { limit = "9223372036854775808" }
        if body > limit { return none }
        if neg and body == "9223372036854775808" {
            return -9223372036854775807 - 1
        }
    }
    let v = int(body)
    if neg { return -v }
    return v
}

fn fit(r: big) -> Term? {
    if r < -9223372036854775808 or r > 9223372036854775807 { return none }
    return mk_atom(str(int(r)))
}

fn builtin_red(t: Term) -> Term? {
    if len(t.kids) != 3 { return none }
    let h = t.kids[0]
    if h.is_list { return none }
    let a = int_val(t.kids[1])
    let b = int_val(t.kids[2])
    if a == none or b == none { return none }
    let x = a!
    let y = b!
    if h.atom == "+" { return fit(big(x) + big(y)) }
    if h.atom == "-" { return fit(big(x) - big(y)) }
    if h.atom == "*" { return fit(big(x) * big(y)) }
    if h.atom == "<" {
        if x < y { return mk_atom("true") }
        return mk_atom("false")
    }
    return none
}

fn apply_node(t: Term) -> Step? {
    let b = builtin_red(t)
    if b != none {
        let bb = b!
        return Step(bb, "builtin")
    }
    for r in ST.rules {
        let env: {str: Term} = {}
        if match_term(r.lhs, t, env) {
            return Step(subst(r.rhs, env), "#" + str(r.num))
        }
    }
    return none
}

fn step(t: Term) -> Step? {
    let a = apply_node(t)
    if a != none { return a }
    if t.is_list {
        for i in range(len(t.kids)) {
            let r = step(t.kids[i])
            if r != none {
                let rr = r!
                let nk: [Term] = []
                for j in range(len(t.kids)) {
                    if j == i {
                        nk.append(rr.term)
                    } else {
                        nk.append(t.kids[j])
                    }
                }
                return Step(mk_list(nk), rr.what)
            }
        }
    }
    return none
}

fn run(t: Term, tracing: bool) {
    let cur = t
    let steps = 0
    while true {
        let r = step(cur)
        if r == none {
            print(str(steps) + ": " + show(cur))
            return
        }
        if steps == 300 {
            print("no normal form after 300 steps")
            return
        }
        let rr = r!
        cur = rr.term
        steps += 1
        if size(cur) > 1000 {
            print("too large after " + str(steps) + " steps")
            return
        }
        if tracing {
            print(rr.what + " " + show(cur))
        }
    }
}

fn cmd_rule(args: [str]) {
    let p = Parser(args, 0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" { fail("expected =>") }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    if is_var(lhs) { fail("bad left side") }
    check_pat(lhs, true)
    if is_seq(rhs) { fail("misplaced sequence variable " + rhs.atom) }
    let lv: [str] = []
    collect_vars(lhs, lv)
    let rv: [str] = []
    collect_vars(rhs, rv)
    for v in rv {
        if v not in lv { fail("unbound variable " + v) }
    }
    ST.counter += 1
    ST.rules.append(Rule(ST.counter, lhs, rhs))
    print("rule " + str(ST.counter))
}

fn cmd_drop(args: [str]) {
    let n = int(args[0])
    let idx = -1
    for i in range(len(ST.rules)) {
        if ST.rules[i].num == n { idx = i }
    }
    if idx < 0 {
        print("error: no rule " + str(n))
        return
    }
    ST.rules.pop(idx)
    print("dropped " + str(n))
}

fn cmd_rules() {
    if len(ST.rules) == 0 {
        print("no rules")
        return
    }
    for r in ST.rules {
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    let p = Parser(args, 0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    check_pat(pat, true)
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    let env: {str: Term} = {}
    if match_term(pat, t, env) {
        let line = "match"
        let ks = sorted(env.keys())
        for k in ks {
            let v = env[k]
            if k.startswith("?*") {
                let parts: [str] = []
                for x in v.kids { parts.append(show(x)) }
                line += " " + k + "=[" + " ".join(parts) + "]"
            } else {
                line += " " + k + "=" + show(v)
            }
        }
        print(line)
    } else {
        print("no match")
    }
}

fn main() {
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            let cmd = toks[0]
            let args = toks[1:len(toks)]
            try {
                check_bad_vars(args)
                if cmd == "rule" {
                    cmd_rule(args)
                } elif cmd == "drop" {
                    cmd_drop(args)
                } elif cmd == "rules" {
                    cmd_rules()
                } elif cmd == "match" {
                    cmd_match(args)
                } elif cmd == "eval" {
                    run(parse_single(args), false)
                } elif cmd == "trace" {
                    run(parse_single(args), true)
                }
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```