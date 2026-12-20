```zepto
enum Term {
    Sym(s: str)
    Lst(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }

struct Res { t: Term, label: str }

struct St { rules: [Rule], nextnum: int }

struct Cur { toks: [str], pos: int }

fn is_lst(t: Term) -> bool {
    return match t {
        Sym(_) => false
        Lst(_) => true
    }
}

fn children(t: Term) -> [Term] {
    return match t {
        Sym(_) => []
        Lst(items) => items
    }
}

fn sym_of(t: Term) -> str {
    return match t {
        Sym(s) => s
        Lst(_) => ""
    }
}

fn valid_name(s: str) -> bool {
    if len(s) == 0 { return false }
    for c in s {
        let ok = (c >= "a" and c <= "z") or (c >= "0" and c <= "9")
        if not ok { return false }
    }
    return true
}

# 0 = not a variable, 1 = single, 2 = sequence, -1 = invalid
fn var_kind(s: str) -> int {
    if not s.startswith("?") { return 0 }
    if s.startswith("?*") {
        if valid_name(s[2:]) { return 2 }
        return -1
    }
    if valid_name(s[1:]) { return 1 }
    return -1
}

fn is_seqvar(t: Term) -> bool {
    if is_lst(t) { return false }
    return var_kind(sym_of(t)) == 2
}

fn is_int(s: str) -> bool {
    if s == "0" { return true }
    let body = s
    if s.startswith("-") { body = s[1:] }
    let n = len(body)
    if n == 0 { return false }
    if not (body[0] >= "1" and body[0] <= "9") { return false }
    for c in body {
        if not (c >= "0" and c <= "9") { return false }
    }
    if n < 19 { return true }
    if n > 19 { return false }
    if s.startswith("-") { return body <= "9223372036854775808" }
    return body <= "9223372036854775807"
}

fn term_str(t: Term) -> str {
    if is_lst(t) {
        return "(" + " ".join([term_str(x) for x in children(t)]) + ")"
    }
    return sym_of(t)
}

fn term_strs(xs: [Term]) -> str {
    return " ".join([term_str(x) for x in xs])
}

fn tsize(t: Term) -> int {
    if is_lst(t) {
        let total = 1
        for x in children(t) {
            total += tsize(x)
        }
        return total
    }
    return 1
}

fn tokenize(line: str) -> [str] {
    let out: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\t" or c == "\r" {
            if cur != "" {
                out.append(cur)
                cur = ""
            }
        } elif c == "(" or c == ")" {
            if cur != "" {
                out.append(cur)
                cur = ""
            }
            out.append(c)
        } else {
            cur = cur + c
        }
    }
    if cur != "" { out.append(cur) }
    return out
}

fn parse_term(p: Cur) -> Term {
    if p.pos >= len(p.toks) { fail("unexpected end") }
    let t = p.toks[p.pos]
    if t == ")" { fail("unexpected )") }
    p.pos += 1
    if t != "(" { return Sym(t) }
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

fn check_bad_vars(args: [str]) {
    for tok in args {
        if tok.startswith("?") and var_kind(tok) == -1 {
            fail("bad variable " + tok)
        }
    }
}

# returns the first misplaced sequence variable name in a pattern, or ""
fn misplaced_in_pat(t: Term) -> str {
    if is_lst(t) {
        let items = children(t)
        let n = len(items)
        for i in range(n) {
            if i == n - 1 and is_seqvar(items[i]) { continue }
            let m = misplaced_in_pat(items[i])
            if m != "" { return m }
        }
        return ""
    }
    if var_kind(sym_of(t)) == 2 { return sym_of(t) }
    return ""
}

fn collect_vars(t: Term) -> [str] {
    let out: [str] = []
    if is_lst(t) {
        for it in children(t) {
            out.extend(collect_vars(it))
        }
        return out
    }
    let s = sym_of(t)
    if var_kind(s) != 0 { out.append(s) }
    return out
}

fn match_pat(p: Term, t: Term, sv: {str: Term}, qv: {str: [Term]}) -> bool {
    if is_lst(p) {
        if not is_lst(t) { return false }
        let pitems = children(p)
        let ti = children(t)
        let n = len(pitems)
        if n > 0 and is_seqvar(pitems[n - 1]) {
            if len(ti) < n - 1 { return false }
            for i in range(n - 1) {
                if not match_pat(pitems[i], ti[i], sv, qv) { return false }
            }
            let rest = ti[n - 1:]
            let name = sym_of(pitems[n - 1])
            if name in qv {
                return term_strs(qv[name]) == term_strs(rest)
            }
            qv[name] = rest
            return true
        }
        if len(ti) != n { return false }
        for i in range(n) {
            if not match_pat(pitems[i], ti[i], sv, qv) { return false }
        }
        return true
    }
    let s = sym_of(p)
    if var_kind(s) == 1 {
        if s in sv {
            return term_str(sv[s]) == term_str(t)
        }
        sv[s] = t
        return true
    }
    if is_lst(t) { return false }
    return sym_of(t) == s
}

fn inst(t: Term, sv: {str: Term}, qv: {str: [Term]}) -> Term {
    if is_lst(t) {
        let out: [Term] = []
        for it in children(t) {
            if is_seqvar(it) {
                out.extend(qv[sym_of(it)])
            } else {
                out.append(inst(it, sv, qv))
            }
        }
        return Lst(out)
    }
    let s = sym_of(t)
    if var_kind(s) == 1 { return sv[s] }
    return t
}

fn is_op_int_ok(a: str) -> bool {
    return is_int(a)
}

fn reduce_builtin(t: Term) -> str? {
    let items = children(t)
    if len(items) != 3 { return none }
    let op = sym_of(items[0])
    let a = sym_of(items[1])
    let b = sym_of(items[2])
    if op == "" or a == "" or b == "" { return none }
    if op != "+" and op != "-" and op != "*" and op != "<" { return none }
    if not is_int(a) or not is_int(b) { return none }
    let x = int(a)
    let y = int(b)
    if op == "<" {
        if x < y { return "true" }
        return "false"
    }
    let r = big(0)
    if op == "+" {
        r = big(x) + big(y)
    } elif op == "-" {
        r = big(x) - big(y)
    } else {
        r = big(x) * big(y)
    }
    let lo = big(-9223372036854775807) - 1
    let hi = big(9223372036854775807)
    if r < lo or r > hi { return none }
    return str(r)
}

fn step(t: Term, rules: [Rule]) -> Res? {
    let b = reduce_builtin(t)
    if b != none {
        let bs = b!
        return Res(Sym(bs), "builtin")
    }
    for r in rules {
        let sv: {str: Term} = {}
        let qv: {str: [Term]} = {}
        if match_pat(r.lhs, t, sv, qv) {
            return Res(inst(r.rhs, sv, qv), "#" + str(r.num))
        }
    }
    let items = children(t)
    for i in range(len(items)) {
        let sub = step(items[i], rules)
        if sub != none {
            let sr = sub!
            let ni = items.copy()
            ni[i] = sr.t
            return Res(Lst(ni), sr.label)
        }
    }
    return none
}

fn cmd_rule(st: St, args: [str]) {
    check_bad_vars(args)
    let p = Cur(args, 0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" { fail("expected =>") }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    if not is_lst(lhs) and var_kind(sym_of(lhs)) > 0 { fail("bad left side") }
    let m = misplaced_in_pat(lhs)
    if m != "" { fail("misplaced sequence variable " + m) }
    if is_seqvar(rhs) { fail("misplaced sequence variable " + sym_of(rhs)) }
    let lnames = collect_vars(lhs)
    for v in collect_vars(rhs) {
        if v not in lnames { fail("unbound variable " + v) }
    }
    st.rules.append(Rule(st.nextnum, lhs, rhs))
    print("rule " + str(st.nextnum))
    st.nextnum += 1
}

fn cmd_drop(st: St, args: [str]) {
    let n = int(args[0])
    let found = false
    for i in range(len(st.rules)) {
        if st.rules[i].num == n {
            st.rules.pop(i)
            found = true
            break
        }
    }
    if found {
        print("dropped " + str(n))
    } else {
        print("error: no rule " + str(n))
    }
}

fn cmd_rules(st: St) {
    if len(st.rules) == 0 {
        print("no rules")
        return
    }
    for r in st.rules {
        print(str(r.num) + ": " + term_str(r.lhs) + " => " + term_str(r.rhs))
    }
}

fn cmd_match(args: [str]) {
    check_bad_vars(args)
    let p = Cur(args, 0)
    let pat = parse_term(p)
    let tm = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let m = misplaced_in_pat(pat)
    if m != "" { fail("misplaced sequence variable " + m) }
    let vs = collect_vars(tm)
    if len(vs) > 0 { fail("variable in term " + vs[0]) }
    let sv: {str: Term} = {}
    let qv: {str: [Term]} = {}
    if not match_pat(pat, tm, sv, qv) {
        print("no match")
        return
    }
    let names: [str] = []
    for k in sv {
        names.append(k)
    }
    for k in qv {
        names.append(k)
    }
    names.sort()
    let out = "match"
    for nm in names {
        if var_kind(nm) == 2 {
            out = out + " " + nm + "=[" + term_strs(qv[nm]) + "]"
        } else {
            out = out + " " + nm + "=" + term_str(sv[nm])
        }
    }
    print(out)
}

fn cmd_eval(st: St, args: [str], tracing: bool) {
    check_bad_vars(args)
    let p = Cur(args, 0)
    let tm = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let vs = collect_vars(tm)
    if len(vs) > 0 { fail("variable in term " + vs[0]) }
    let cur = tm
    let steps = 0
    while true {
        let sub = step(cur, st.rules)
        if sub == none {
            print(str(steps) + ": " + term_str(cur))
            return
        }
        if steps == 300 {
            print("no normal form after 300 steps")
            return
        }
        let sr = sub!
        steps += 1
        if tsize(sr.t) > 1000 {
            print("too large after " + str(steps) + " steps")
            return
        }
        if tracing {
            print(sr.label + " " + term_str(sr.t))
        }
        cur = sr.t
    }
}

fn main() {
    let st = St([], 1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) == 0 { continue }
        let cmd = toks[0]
        let args = toks[1:]
        try {
            if cmd == "rule" {
                cmd_rule(st, args)
            } elif cmd == "drop" {
                cmd_drop(st, args)
            } elif cmd == "rules" {
                cmd_rules(st)
            } elif cmd == "match" {
                cmd_match(args)
            } elif cmd == "eval" {
                cmd_eval(st, args, false)
            } elif cmd == "trace" {
                cmd_eval(st, args, true)
            }
        } catch e {
            print("error: " + e)
        }
    }
}
```