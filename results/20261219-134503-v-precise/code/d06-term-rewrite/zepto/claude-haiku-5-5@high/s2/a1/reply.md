```zepto
# Term rewriting system.

enum Term {
    Atm(s: str)
    Lst(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }
struct Res { term: Term, rule: int }
struct Pz { toks: [str], pos: int }

let rules: [Rule] = []
let next_id = 1

fn is_var(s: str) -> bool {
    return len(s) > 0 and s[0] == "?"
}

fn is_seqvar(s: str) -> bool {
    return len(s) > 1 and s[0] == "?" and s[1] == "*"
}

fn name_ok(r: str) -> bool {
    if len(r) == 0 { return false }
    for c in r {
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")) { return false }
    }
    return true
}

fn valid_var(tok: str) -> bool {
    if is_seqvar(tok) { return name_ok(tok[2:]) }
    return name_ok(tok[1:])
}

fn check_vars(args: [str]) {
    for tok in args {
        if is_var(tok) and not valid_var(tok) { fail("bad variable " + tok) }
    }
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\r" or c == "\t" {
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
            cur += c
        }
    }
    if cur != "" { toks.append(cur) }
    return toks
}

fn term_str(t: Term) -> str {
    match t {
        Atm(s) => { return s }
        Lst(items) => {
            let parts: [str] = []
            for it in items { parts.append(term_str(it)) }
            return "(" + " ".join(parts) + ")"
        }
    }
    return ""
}

fn seq_items(v: Term) -> [Term] {
    match v {
        Atm(_) => { return [] }
        Lst(items) => { return items }
    }
    return []
}

fn seq_str(v: Term) -> str {
    let items = seq_items(v)
    let parts: [str] = []
    for it in items { parts.append(term_str(it)) }
    return "[" + " ".join(parts) + "]"
}

fn size_of(t: Term) -> int {
    match t {
        Atm(_) => { return 1 }
        Lst(items) => {
            let total = 1
            for it in items { total += size_of(it) }
            return total
        }
    }
    return 1
}

fn term_eq(a: Term, b: Term) -> bool {
    match a {
        Atm(s) => {
            match b {
                Atm(u) => { return s == u }
                Lst(_) => { return false }
            }
        }
        Lst(xs) => {
            match b {
                Atm(_) => { return false }
                Lst(ys) => {
                    if len(xs) != len(ys) { return false }
                    for i in range(len(xs)) {
                        if not term_eq(xs[i], ys[i]) { return false }
                    }
                    return true
                }
            }
        }
    }
    return false
}

fn atom_text(t: Term) -> str? {
    match t {
        Atm(s) => { return s }
        Lst(_) => { return none }
    }
    return none
}

fn top_is_var(t: Term) -> bool {
    match t {
        Atm(s) => { return is_var(s) }
        Lst(_) => { return false }
    }
    return false
}

fn is_seq_term(t: Term) -> bool {
    match t {
        Atm(s) => { return is_seqvar(s) }
        Lst(_) => { return false }
    }
    return false
}

fn seq_name(t: Term) -> str {
    match t {
        Atm(s) => { return s }
        Lst(_) => { return "" }
    }
    return ""
}

fn has_var(t: Term, name: str) -> bool {
    match t {
        Atm(s) => { return s == name }
        Lst(items) => {
            for it in items {
                if has_var(it, name) { return true }
            }
            return false
        }
    }
    return false
}

fn vars_in(t: Term, acc: [str]) {
    match t {
        Atm(s) => {
            if is_var(s) { acc.append(s) }
        }
        Lst(items) => {
            for it in items { vars_in(it, acc) }
        }
    }
}

# First misplaced sequence variable, or none.
fn misplaced(t: Term, rhs: bool) -> str? {
    match t {
        Atm(s) => {
            if is_seqvar(s) { return s }
            return none
        }
        Lst(items) => {
            let n = len(items)
            for i in range(n) {
                let it = items[i]
                if is_seq_term(it) {
                    if not rhs and i != n - 1 { return seq_name(it) }
                } else {
                    let sub = misplaced(it, rhs)
                    if sub != none { return sub }
                }
            }
            return none
        }
    }
    return none
}

fn parse_term(p: Pz) -> Term {
    if p.pos >= len(p.toks) { fail("unexpected end") }
    let t = p.toks[p.pos]
    if t == ")" { fail("unexpected )") }
    p.pos += 1
    if t != "(" { return Atm(t) }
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

fn parse_intatom(s: str) -> int? {
    if s == "0" { return 0 }
    let n = len(s)
    let start = 0
    if n > 0 and s[0] == "-" { start = 1 }
    let nd = n - start
    if nd < 1 or nd > 19 { return none }
    if s[start] < "1" or s[start] > "9" { return none }
    for i in range(start + 1, n) {
        if s[i] < "0" or s[i] > "9" { return none }
    }
    if nd == 19 {
        let lim = "9223372036854775808"
        if start == 0 { lim = "9223372036854775807" }
        if s[start:] > lim { return none }
    }
    return int(s)
}

fn int_val(t: Term) -> int? {
    match t {
        Atm(s) => { return parse_intatom(s) }
        Lst(_) => { return none }
    }
    return none
}

fn builtin(t: Term) -> Term? {
    match t {
        Atm(_) => { return none }
        Lst(items) => {
            if len(items) != 3 { return none }
            let op = atom_text(items[0]) ?? ""
            let x = int_val(items[1])
            let y = int_val(items[2])
            if x == none or y == none { return none }
            let a = x!
            let b = y!
            if op == "<" {
                if a < b { return Atm("true") }
                return Atm("false")
            }
            let r = big(0)
            if op == "+" {
                r = big(a) + big(b)
            } elif op == "-" {
                r = big(a) - big(b)
            } elif op == "*" {
                r = big(a) * big(b)
            } else {
                return none
            }
            if r < big(-9223372036854775807) - big(1) or r > big(9223372036854775807) {
                return none
            }
            return Atm(str(int(r)))
        }
    }
    return none
}

fn bind(name: str, t: Term, env: {str: Term}) -> bool {
    if name in env {
        return term_eq(env[name], t)
    }
    env[name] = t
    return true
}

fn match_items(ps: [Term], ts: [Term], env: {str: Term}) -> bool {
    let n = len(ps)
    if n > 0 and is_seq_term(ps[n - 1]) {
        let k = n - 1
        if len(ts) < k { return false }
        for i in range(k) {
            if not mt(ps[i], ts[i], env) { return false }
        }
        return bind(seq_name(ps[n - 1]), Lst(ts[k:]), env)
    }
    if len(ts) != n { return false }
    for i in range(n) {
        if not mt(ps[i], ts[i], env) { return false }
    }
    return true
}

fn mt(p: Term, t: Term, env: {str: Term}) -> bool {
    match p {
        Atm(s) => {
            if is_var(s) {
                return bind(s, t, env)
            }
            match t {
                Atm(u) => { return s == u }
                Lst(_) => { return false }
            }
        }
        Lst(ps) => {
            match t {
                Atm(_) => { return false }
                Lst(ts) => { return match_items(ps, ts, env) }
            }
        }
    }
    return false
}

fn subst(r: Term, env: {str: Term}) -> Term {
    match r {
        Atm(s) => {
            if is_var(s) { return env[s] }
            return r
        }
        Lst(items) => {
            let out: [Term] = []
            for it in items {
                if is_seq_term(it) {
                    out.extend(seq_items(env[seq_name(it)]))
                } else {
                    out.append(subst(it, env))
                }
            }
            return Lst(out)
        }
    }
    return r
}

fn apply_here(t: Term) -> Res? {
    let b = builtin(t)
    if b != none { return Res(b!, 0) }
    for r in rules {
        let env: {str: Term} = {}
        if mt(r.lhs, t, env) {
            return Res(subst(r.rhs, env), r.num)
        }
    }
    return none
}

fn step(t: Term) -> Res? {
    let here = apply_here(t)
    if here != none { return here }
    match t {
        Atm(_) => { return none }
        Lst(items) => {
            for i in range(len(items)) {
                let sub = step(items[i])
                if sub != none {
                    let s2 = sub!
                    let out = items.copy()
                    out[i] = s2.term
                    return Res(Lst(out), s2.rule)
                }
            }
            return none
        }
    }
    return none
}

fn run_eval(t: Term, tracing: bool) {
    let cur = t
    let n = 0
    while true {
        let r = step(cur)
        if r == none {
            print(f"{n}: {term_str(cur)}")
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        let nx = r!
        n += 1
        if size_of(nx.term) > 1000 {
            print(f"too large after {n} steps")
            return
        }
        if tracing {
            let label = "builtin" if nx.rule == 0 else "#" + str(nx.rule)
            print(f"{label} {term_str(nx.term)}")
        }
        cur = nx.term
    }
}

fn cmd_rule(args: [str]) {
    check_vars(args)
    let p = Pz(args, 0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" { fail("expected =>") }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    if top_is_var(lhs) { fail("bad left side") }
    let m1 = misplaced(lhs, false)
    if m1 != none { fail("misplaced sequence variable " + m1!) }
    let m2 = misplaced(rhs, true)
    if m2 != none { fail("misplaced sequence variable " + m2!) }
    let rv: [str] = []
    vars_in(rhs, rv)
    for v in rv {
        if not has_var(lhs, v) { fail("unbound variable " + v) }
    }
    let num = next_id
    next_id += 1
    rules.append(Rule(num, lhs, rhs))
    print(f"rule {num}")
}

fn cmd_drop(args: [str]) {
    let n = int(args[0])
    let idx = -1
    for i in range(len(rules)) {
        if rules[i].num == n { idx = i }
    }
    if idx < 0 {
        print(f"error: no rule {n}")
        return
    }
    rules.pop(idx)
    print(f"dropped {n}")
}

fn cmd_rules() {
    if len(rules) == 0 {
        print("no rules")
        return
    }
    for r in rules {
        print(f"{r.num}: {term_str(r.lhs)} => {term_str(r.rhs)}")
    }
}

fn cmd_match(args: [str]) {
    check_vars(args)
    let p = Pz(args, 0)
    let pat = parse_term(p)
    let target = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let m = misplaced(pat, false)
    if m != none { fail("misplaced sequence variable " + m!) }
    let tv: [str] = []
    vars_in(target, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    let env: {str: Term} = {}
    if not mt(pat, target, env) {
        print("no match")
        return
    }
    let pv: [str] = []
    vars_in(pat, pv)
    let uniq: [str] = []
    for v in pv {
        if v not in uniq { uniq.append(v) }
    }
    uniq.sort()
    let line = "match"
    for name in uniq {
        if is_seqvar(name) {
            line += " " + name + "=" + seq_str(env[name])
        } else {
            line += " " + name + "=" + term_str(env[name])
        }
    }
    print(line)
}

fn cmd_eval(args: [str], tracing: bool) {
    check_vars(args)
    let p = Pz(args, 0)
    let t = parse_term(p)
    if p.pos < len(args) { fail("trailing input") }
    let tv: [str] = []
    vars_in(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    run_eval(t, tracing)
}

fn dispatch(toks: [str]) {
    let cmd = toks[0]
    let args = toks[1:]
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
}

fn main() {
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) == 0 { continue }
        try {
            dispatch(toks)
        } catch e {
            print(f"error: {e}")
        }
    }
}
```