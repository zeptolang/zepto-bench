The bug is in `run_steps`. When `trace` reaches a normal form, it should also print the final `N: TERM` line, as the expected output shows (`5: 2`). I had suppressed that line for trace. The fix is to always print it when the normal form is reached.

```zepto
struct Term { name: str, items: [Term], is_list: bool }
struct Res { term: Term, how: int }
struct Rule { num: int, lhs: Term, rhs: Term }
struct Parser { toks: [str], pos: int }

let rules: [Rule] = []
let next_num = 1

fn mk_atom(s: str) -> Term {
    return Term(name=s, items=[], is_list=false)
}

fn mk_list(xs: [Term]) -> Term {
    return Term(name="", items=xs, is_list=true)
}

fn show(t: Term) -> str {
    if not t.is_list { return t.name }
    let parts: [str] = []
    for x in t.items { parts.append(show(x)) }
    return "(" + " ".join(parts) + ")"
}

fn size_of(t: Term) -> int {
    if not t.is_list { return 1 }
    let s = 1
    for x in t.items { s = s + size_of(x) }
    return s
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "(" or c == ")" or c == "\x0d" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            if c == "(" or c == ")" { toks.append(c) }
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
    p.pos = p.pos + 1
    if tok != "(" { return mk_atom(tok) }
    let items: [Term] = []
    while true {
        if p.pos >= len(p.toks) { fail("unexpected end") }
        if p.toks[p.pos] == ")" {
            p.pos = p.pos + 1
            break
        }
        items.append(parse_term(p))
    }
    return mk_list(items)
}

fn name_ok(r: str) -> bool {
    if len(r) == 0 { return false }
    for c in r {
        let o = ord(c)
        let ok = (o >= 97 and o <= 122) or (o >= 48 and o <= 57)
        if not ok { return false }
    }
    return true
}

fn valid_var(s: str) -> bool {
    if s.startswith("?*") { return name_ok(s[2:len(s)]) }
    return name_ok(s[1:len(s)])
}

fn is_seq(t: Term) -> bool {
    return not t.is_list and t.name.startswith("?*")
}

fn big_lo() -> big {
    return big(-9223372036854775807) - big(1)
}

fn big_hi() -> big {
    return big(9223372036854775807)
}

fn int_of(t: Term) -> big? {
    if t.is_list { return none }
    let s = t.name
    if s == "0" { return big(0) }
    let neg = s.startswith("-")
    let body = s
    if neg { body = s[1:len(s)] }
    if len(body) == 0 { return none }
    let c0 = ord(body[0])
    if c0 < 49 or c0 > 57 { return none }
    let v = big(0)
    for c in body {
        let o = ord(c)
        if o < 48 or o > 57 { return none }
        v = v * big(10) + big(o - 48)
    }
    if neg { v = big(0) - v }
    if v < big_lo() or v > big_hi() { return none }
    return v
}

fn builtin_step(t: Term) -> Term? {
    if not t.is_list { return none }
    if len(t.items) != 3 { return none }
    let h = t.items[0]
    if h.is_list { return none }
    let op = h.name
    if op != "+" and op != "-" and op != "*" and op != "<" { return none }
    let a = int_of(t.items[1])
    let b = int_of(t.items[2])
    if a == none or b == none { return none }
    let x = a!
    let y = b!
    if op == "<" {
        if x < y { return mk_atom("true") }
        return mk_atom("false")
    }
    let r = big(0)
    if op == "+" {
        r = x + y
    } elif op == "-" {
        r = x - y
    } else {
        r = x * y
    }
    if r < big_lo() or r > big_hi() { return none }
    return mk_atom(str(int(r)))
}

fn mt(p: Term, t: Term, sg: {str: Term}, sq: {str: [Term]}) -> bool {
    if not p.is_list {
        if p.name.startswith("?") {
            if p.name in sg { return show(sg[p.name]) == show(t) }
            sg[p.name] = t
            return true
        }
        return (not t.is_list) and t.name == p.name
    }
    if not t.is_list { return false }
    let n = len(p.items)
    if n > 0 and is_seq(p.items[n - 1]) {
        let k = n - 1
        if len(t.items) < k { return false }
        for i in range(k) {
            if not mt(p.items[i], t.items[i], sg, sq) { return false }
        }
        let rest = t.items[k:len(t.items)]
        let nm = p.items[k].name
        if nm in sq { return show(mk_list(sq[nm])) == show(mk_list(rest)) }
        sq[nm] = rest
        return true
    }
    if n != len(t.items) { return false }
    for i in range(n) {
        if not mt(p.items[i], t.items[i], sg, sq) { return false }
    }
    return true
}

fn inst(t: Term, sg: {str: Term}, sq: {str: [Term]}) -> Term {
    if not t.is_list {
        if t.name.startswith("?") { return sg[t.name] }
        return t
    }
    let out: [Term] = []
    for x in t.items {
        if is_seq(x) {
            for y in sq[x.name] { out.append(y) }
        } else {
            out.append(inst(x, sg, sq))
        }
    }
    return mk_list(out)
}

fn try_rule(lhs: Term, rhs: Term, t: Term) -> Term? {
    let sg: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if not mt(lhs, t, sg, sq) { return none }
    return inst(rhs, sg, sq)
}

fn apply_here(t: Term) -> Res? {
    let b = builtin_step(t)
    if b != none {
        let bb = b!
        return Res(term=bb, how=0)
    }
    for r in rules {
        let x = try_rule(r.lhs, r.rhs, t)
        if x != none {
            let xx = x!
            return Res(term=xx, how=r.num)
        }
    }
    return none
}

fn step_node(t: Term) -> Res? {
    let here = apply_here(t)
    if here != none { return here }
    if t.is_list {
        for i in range(len(t.items)) {
            let sub = step_node(t.items[i])
            if sub != none {
                let sb = sub!
                let ni = t.items.copy()
                ni[i] = sb.term
                return Res(term=mk_list(ni), how=sb.how)
            }
        }
    }
    return none
}

fn bad_seq(t: Term, is_pat: bool) -> str {
    if not t.is_list {
        if is_seq(t) { return t.name }
        return ""
    }
    let n = len(t.items)
    for i in range(n) {
        let x = t.items[i]
        if is_seq(x) {
            if is_pat and i != n - 1 { return x.name }
        } else {
            let r = bad_seq(x, is_pat)
            if r != "" { return r }
        }
    }
    return ""
}

fn add_vars(t: Term, s: {str: bool}) {
    if not t.is_list {
        if t.name.startswith("?") { s[t.name] = true }
        return
    }
    for x in t.items { add_vars(x, s) }
}

fn find_var(t: Term, bound: {str: bool}) -> str {
    if not t.is_list {
        if t.name.startswith("?") and (not (t.name in bound)) { return t.name }
        return ""
    }
    for x in t.items {
        let r = find_var(x, bound)
        if r != "" { return r }
    }
    return ""
}

fn run_steps(t: Term, tracing: bool) {
    let cur = t
    let n = 0
    while true {
        let r = step_node(cur)
        if r == none {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        let rr = r!
        cur = rr.term
        n = n + 1
        if size_of(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tracing {
            let what = "builtin"
            if rr.how > 0 { what = "#" + str(rr.how) }
            print(what + " " + show(cur))
        }
    }
}

fn cmd_rule(args: [str]) {
    let p = Parser(toks=args, pos=0)
    let l = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" { fail("expected =>") }
    p.pos = p.pos + 1
    let r = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    if not l.is_list and l.name.startswith("?") { fail("bad left side") }
    let m1 = bad_seq(l, true)
    if m1 != "" { fail("misplaced sequence variable " + m1) }
    let m2 = bad_seq(r, false)
    if m2 != "" { fail("misplaced sequence variable " + m2) }
    let lv: {str: bool} = {}
    add_vars(l, lv)
    let u = find_var(r, lv)
    if u != "" { fail("unbound variable " + u) }
    rules.append(Rule(num=next_num, lhs=l, rhs=r))
    print("rule " + str(next_num))
    next_num = next_num + 1
}

fn cmd_drop(args: [str]) {
    let n = int(args[0])
    let idx = -1
    for i in range(len(rules)) {
        if rules[i].num == n {
            idx = i
            break
        }
    }
    if idx < 0 {
        print("error: no rule " + str(n))
        return
    }
    rules.pop(idx)
    print("dropped " + str(n))
}

fn cmd_rules() {
    if len(rules) == 0 {
        print("no rules")
        return
    }
    for r in rules {
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    let p = Parser(toks=args, pos=0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let m = bad_seq(pat, true)
    if m != "" { fail("misplaced sequence variable " + m) }
    let nb: {str: bool} = {}
    let v = find_var(t, nb)
    if v != "" { fail("variable in term " + v) }
    let sg: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if not mt(pat, t, sg, sq) {
        print("no match")
        return
    }
    let vs: {str: bool} = {}
    add_vars(pat, vs)
    let names = sorted(vs.keys())
    let out = "match"
    for nm in names {
        if nm.startswith("?*") {
            let parts: [str] = []
            for x in sq[nm] { parts.append(show(x)) }
            out = out + " " + nm + "=[" + " ".join(parts) + "]"
        } else {
            out = out + " " + nm + "=" + show(sg[nm])
        }
    }
    print(out)
}

fn cmd_eval(args: [str], tracing: bool) {
    let p = Parser(toks=args, pos=0)
    let t = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let nb: {str: bool} = {}
    let v = find_var(t, nb)
    if v != "" { fail("variable in term " + v) }
    run_steps(t, tracing)
}

fn run_cmd(toks: [str]) {
    let cmd = toks[0]
    let args = toks[1:len(toks)]
    try {
        for a in args {
            if a.startswith("?") and not valid_var(a) { fail("bad variable " + a) }
        }
        if cmd == "rule" {
            cmd_rule(args)
        } elif cmd == "drop" {
            cmd_drop(args)
        } elif cmd == "rules" {
            cmd_rules()
        } elif cmd == "match" {
            cmd_match(args)
        } elif cmd == "eval" {
            cmd_eval(args, false)
        } elif cmd == "trace" {
            cmd_eval(args, true)
        }
    } catch e {
        print("error: " + e)
    }
}

fn main() {
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 { run_cmd(toks) }
    }
}
```