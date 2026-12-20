```zepto
struct Term {
    atom: bool
    s: str = ""
    items: [Term] = []
}

struct Rule {
    num: int
    lhs: Term
    rhs: Term
}

struct Res {
    term: Term
    what: str
}

let RULES: [Rule] = []
let NEXT = 1

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " {
            if cur != "" { toks.append(cur) }
            cur = ""
        } elif c == "(" or c == ")" {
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

fn okname(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        let o = ord(c)
        let good = (o >= 97 and o <= 122) or (o >= 48 and o <= 57)
        if not good { return false }
    }
    return true
}

# 0 not a variable, 1 single, 2 sequence, 3 invalid
fn var_kind(a: str) -> int {
    if not a.startswith("?") { return 0 }
    if a.startswith("?*") {
        if okname(a[2:]) { return 2 }
        return 3
    }
    if okname(a[1:]) { return 1 }
    return 3
}

fn is_var(s: str) -> bool {
    return s.startswith("?")
}

fn is_seq(t: Term) -> bool {
    return t.atom and var_kind(t.s) == 2
}

fn parse_term(toks: [str], i: int) -> (Term, int) {
    if i >= len(toks) { fail("unexpected end") }
    let tok = toks[i]
    if tok == ")" { fail("unexpected )") }
    if tok != "(" { return (Term(atom=true, s=tok), i + 1) }
    let items: [Term] = []
    let j = i + 1
    while j < len(toks) and toks[j] != ")" {
        let sub, k = parse_term(toks, j)
        items.append(sub)
        j = k
    }
    if j >= len(toks) { fail("unexpected end") }
    return (Term(atom=false, items=items), j + 1)
}

fn show(t: Term) -> str {
    if t.atom { return t.s }
    let parts: [str] = []
    for e in t.items { parts.append(show(e)) }
    let sp = " "
    return "(" + sp.join(parts) + ")"
}

fn size(t: Term) -> int {
    if t.atom { return 1 }
    let n = 1
    for e in t.items { n += size(e) }
    return n
}

fn collect_vars(t: Term, out: [str]) {
    if t.atom {
        if is_var(t.s) { out.append(t.s) }
        return
    }
    for e in t.items { collect_vars(e, out) }
}

fn find_misplaced(t: Term, pat: bool) -> str {
    if t.atom {
        if var_kind(t.s) == 2 { return t.s }
        return ""
    }
    let n = len(t.items)
    for i in range(n) {
        let e = t.items[i]
        if e.atom {
            if pat and i < n - 1 and var_kind(e.s) == 2 { return e.s }
        } else {
            let r = find_misplaced(e, pat)
            if r != "" { return r }
        }
    }
    return ""
}

fn parse_num(s: str) -> int? {
    if s == "0" { return 0 }
    let n = len(s)
    let neg = false
    let st = 0
    if n > 0 and s[0] == "-" {
        neg = true
        st = 1
    }
    let d = n - st
    if d < 1 or d > 19 { return none }
    if s[st] == "0" { return none }
    for i in range(st, n) {
        let o = ord(s[i])
        if o < 48 or o > 57 { return none }
    }
    if d == 19 {
        let lim = "9223372036854775807"
        if neg { lim = "9223372036854775808" }
        if s[st:] > lim { return none }
    }
    let v = 0
    for i in range(st, n) {
        let dg = ord(s[i]) - 48
        if neg {
            v = v * 10 - dg
        } else {
            v = v * 10 + dg
        }
    }
    return v
}

fn term_eq(a: Term, b: Term) -> bool {
    if a.atom != b.atom { return false }
    if a.atom { return a.s == b.s }
    if len(a.items) != len(b.items) { return false }
    for i in range(len(a.items)) {
        if not term_eq(a.items[i], b.items[i]) { return false }
    }
    return true
}

fn seq_eq(xs: [Term], ys: [Term]) -> bool {
    if len(xs) != len(ys) { return false }
    for i in range(len(xs)) {
        if not term_eq(xs[i], ys[i]) { return false }
    }
    return true
}

fn match_t(p: Term, t: Term, sg: {str: Term}, sq: {str: [Term]}) -> bool {
    if p.atom {
        if var_kind(p.s) == 1 {
            if p.s in sg { return term_eq(sg[p.s], t) }
            sg[p.s] = t
            return true
        }
        if t.atom == false { return false }
        return t.s == p.s
    }
    if t.atom { return false }
    let pn = len(p.items)
    let tn = len(t.items)
    let has_seq = false
    if pn > 0 and is_seq(p.items[pn - 1]) { has_seq = true }
    let fixed = pn
    if has_seq {
        fixed = pn - 1
        if tn < fixed { return false }
    } else {
        if tn != pn { return false }
    }
    for i in range(fixed) {
        if not match_t(p.items[i], t.items[i], sg, sq) { return false }
    }
    if has_seq {
        let nm = p.items[pn - 1].s
        let rest = t.items[fixed:]
        if nm in sq {
            if not seq_eq(sq[nm], rest) { return false }
        } else {
            sq[nm] = rest
        }
    }
    return true
}

fn subst(t: Term, sg: {str: Term}, sq: {str: [Term]}) -> Term {
    if t.atom {
        if var_kind(t.s) == 1 { return sg[t.s] }
        return t
    }
    let out: [Term] = []
    for e in t.items {
        if e.atom and var_kind(e.s) == 2 {
            for x in sq[e.s] { out.append(x) }
        } else {
            out.append(subst(e, sg, sq))
        }
    }
    return Term(atom=false, items=out)
}

fn apply_rule(r: Rule, t: Term) -> Term? {
    let sg: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if match_t(r.lhs, t, sg, sq) {
        return subst(r.rhs, sg, sq)
    }
    return none
}

fn bi_reduce(t: Term) -> Res? {
    if t.atom or len(t.items) != 3 { return none }
    let op = t.items[0]
    let a = t.items[1]
    let b = t.items[2]
    if op.atom == false or a.atom == false or b.atom == false { return none }
    let x = parse_num(a.s)
    let y = parse_num(b.s)
    if x == none or y == none { return none }
    let xv = x!
    let yv = y!
    if op.s == "<" {
        let v = "false"
        if xv < yv { v = "true" }
        return Res(term=Term(atom=true, s=v), what="builtin")
    }
    if op.s != "+" and op.s != "-" and op.s != "*" { return none }
    let r = big(0)
    if op.s == "+" {
        r = big(xv) + big(yv)
    } elif op.s == "-" {
        r = big(xv) - big(yv)
    } else {
        r = big(xv) * big(yv)
    }
    let bmax = big(9223372036854775807)
    let bmin = big(-9223372036854775807) - big(1)
    if r < bmin or r > bmax { return none }
    return Res(term=Term(atom=true, s=str(int(r))), what="builtin")
}

fn try_node(t: Term) -> Res? {
    let b = bi_reduce(t)
    if b != none { return b }
    for r in RULES {
        let res = apply_rule(r, t)
        if res != none {
            return Res(term=res!, what="#" + str(r.num))
        }
    }
    return none
}

fn step_term(t: Term) -> Res? {
    let here = try_node(t)
    if here != none { return here }
    if t.atom { return none }
    for i in range(len(t.items)) {
        let sub = step_term(t.items[i])
        if sub != none {
            let sr = sub!
            let items = t.items.copy()
            items[i] = sr.term
            return Res(term=Term(atom=false, items=items), what=sr.what)
        }
    }
    return none
}

fn run_eval(t: Term, tr: bool) {
    let cur = t
    let n = 0
    while true {
        let r = step_term(cur)
        if r == none {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        let rr = r!
        n += 1
        cur = rr.term
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tr { print(rr.what + " " + show(cur)) }
    }
}

fn cmd_rule(args: [str]) {
    let lhs, j = parse_term(args, 0)
    if j >= len(args) or args[j] != "=>" { fail("expected =>") }
    let rhs, k = parse_term(args, j + 1)
    if k < len(args) { fail("trailing input") }
    if lhs.atom and is_var(lhs.s) { fail("bad left side") }
    let m1 = find_misplaced(lhs, true)
    if m1 != "" { fail("misplaced sequence variable " + m1) }
    let m2 = find_misplaced(rhs, false)
    if m2 != "" { fail("misplaced sequence variable " + m2) }
    let lv: [str] = []
    collect_vars(lhs, lv)
    let rv: [str] = []
    collect_vars(rhs, rv)
    for v in rv {
        if v not in lv { fail("unbound variable " + v) }
    }
    let num = NEXT
    NEXT = NEXT + 1
    RULES.append(Rule(num=num, lhs=lhs, rhs=rhs))
    print("rule " + str(num))
}

fn cmd_drop(args: [str]) {
    let n = int(args[0])
    let found = -1
    for i in range(len(RULES)) {
        if found < 0 and RULES[i].num == n { found = i }
    }
    if found < 0 {
        print("error: no rule " + str(n))
    } else {
        RULES.pop(found)
        print("dropped " + str(n))
    }
}

fn cmd_rules() {
    if len(RULES) == 0 {
        print("no rules")
        return
    }
    for r in RULES {
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    let p, j = parse_term(args, 0)
    let t, k = parse_term(args, j)
    if k < len(args) { fail("trailing input") }
    let m = find_misplaced(p, true)
    if m != "" { fail("misplaced sequence variable " + m) }
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    let sg: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if not match_t(p, t, sg, sq) {
        print("no match")
        return
    }
    let pv: [str] = []
    collect_vars(p, pv)
    let names: [str] = []
    for v in pv {
        if v not in names { names.append(v) }
    }
    let line = "match"
    for nm in sorted(names) {
        if nm.startswith("?*") {
            let parts: [str] = []
            for x in sq[nm] { parts.append(show(x)) }
            let sp = " "
            line += " " + nm + "=[" + sp.join(parts) + "]"
        } else {
            line += " " + nm + "=" + show(sg[nm])
        }
    }
    print(line)
}

fn cmd_eval(args: [str], tr: bool) {
    let t, k = parse_term(args, 0)
    if k < len(args) { fail("trailing input") }
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    run_eval(t, tr)
}

fn handle(toks: [str]) {
    let cmd = toks[0]
    let args = toks[1:]
    try {
        for a in args {
            if a.startswith("?") and var_kind(a) == 3 {
                fail("bad variable " + a)
            }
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
        let s = line.strip()
        if s == "" { continue }
        let toks = tokenize(s)
        handle(toks)
    }
}
```