```zepto
enum Term {
    Atom(s: str)
    Lst(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }

let toks: [str] = []
let pos = 0
let rules: [Rule] = []
let next_num = 1
let last_rule = 0

fn tokenize(line: str) -> [str] {
    let out: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\x0d" or c == "\t" {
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
            cur += c
        }
    }
    if cur != "" {
        out.append(cur)
    }
    return out
}

fn is_atom(t: Term) -> bool {
    return match t {
        Atom(_) => true
        Lst(_) => false
    }
}

fn atom_str(t: Term) -> str {
    return match t {
        Atom(s) => s
        Lst(_) => ""
    }
}

fn seq_items(t: Term) -> [Term] {
    let empty_items: [Term] = []
    return match t {
        Atom(_) => empty_items
        Lst(items) => items
    }
}

fn is_seq(t: Term) -> bool {
    return match t {
        Atom(s) => s.startswith("?*")
        Lst(_) => false
    }
}

fn var_ok(s: str) -> bool {
    let body = s[1:]
    if body.startswith("*") {
        body = s[2:]
    }
    if len(body) == 0 {
        return false
    }
    for c in body {
        let o = ord(c)
        let lower = o >= 97 and o <= 122
        let digit = o >= 48 and o <= 57
        if not (lower or digit) {
            return false
        }
    }
    return true
}

fn check_vars(args: [str]) {
    for a in args {
        if a.startswith("?") and not var_ok(a) {
            fail("bad variable " + a)
        }
    }
}

fn parse_term() -> Term {
    if pos >= len(toks) {
        fail("unexpected end")
    }
    let t = toks[pos]
    if t == ")" {
        fail("unexpected )")
    }
    pos += 1
    if t == "(" {
        let items: [Term] = []
        while true {
            if pos >= len(toks) {
                fail("unexpected end")
            }
            if toks[pos] == ")" {
                pos += 1
                break
            }
            items.append(parse_term())
        }
        return Lst(items)
    }
    return Atom(t)
}

fn int_val(s: str) -> int? {
    if s == "0" {
        return 0
    }
    let neg = s.startswith("-")
    let d = s
    if neg {
        d = s[1:]
    }
    let n = len(d)
    if n == 0 or n > 19 {
        return none
    }
    let c0 = ord(d[0])
    if c0 < 49 or c0 > 57 {
        return none
    }
    for c in d {
        let o = ord(c)
        if o < 48 or o > 57 {
            return none
        }
    }
    if n == 19 {
        if neg and d > "9223372036854775808" {
            return none
        }
        if not neg and d > "9223372036854775807" {
            return none
        }
        if neg and d == "9223372036854775808" {
            return -9223372036854775807 - 1
        }
    }
    if neg {
        return -int(d)
    }
    return int(d)
}

fn int_of(t: Term) -> int? {
    if is_atom(t) {
        return int_val(atom_str(t))
    }
    return none
}

fn builtin(t: Term) -> Term? {
    if is_atom(t) {
        return none
    }
    let items = seq_items(t)
    if len(items) != 3 {
        return none
    }
    let op = atom_str(items[0])
    if op != "+" and op != "-" and op != "*" and op != "<" {
        return none
    }
    let a = int_of(items[1])
    let b = int_of(items[2])
    if a == none or b == none {
        return none
    }
    let x = a!
    let y = b!
    if op == "<" {
        if x < y {
            return Atom("true")
        }
        return Atom("false")
    }
    let bx = big(x)
    let by = big(y)
    let r = bx * by
    if op == "+" {
        r = bx + by
    } elif op == "-" {
        r = bx - by
    }
    let hi = big(9223372036854775807)
    let lo = big(-9223372036854775807) - big(1)
    if r < lo or r > hi {
        return none
    }
    return Atom(str(int(r)))
}

fn match_atom(s: str, t: Term, b: {str: Term}) -> bool {
    if s.startswith("?") {
        if s in b {
            return b[s] == t
        }
        b[s] = t
        return true
    }
    return match t {
        Atom(u) => u == s
        Lst(_) => false
    }
}

fn bind_seq(name: str, rest: [Term], b: {str: Term}) -> bool {
    let v = Lst(rest)
    if name in b {
        return b[name] == v
    }
    b[name] = v
    return true
}

fn match_list(ps: [Term], t: Term, b: {str: Term}) -> bool {
    if is_atom(t) {
        return false
    }
    let ts = seq_items(t)
    let k = len(ps)
    if k > 0 and is_seq(ps[k - 1]) {
        let n = k - 1
        if len(ts) < n {
            return false
        }
        for i in range(n) {
            if not match_term(ps[i], ts[i], b) {
                return false
            }
        }
        return bind_seq(atom_str(ps[k - 1]), ts[n:], b)
    }
    if len(ts) != k {
        return false
    }
    for i in range(k) {
        if not match_term(ps[i], ts[i], b) {
            return false
        }
    }
    return true
}

fn match_term(p: Term, t: Term, b: {str: Term}) -> bool {
    if is_atom(p) {
        return match_atom(atom_str(p), t, b)
    }
    return match_list(seq_items(p), t, b)
}

fn inst(r: Term, b: {str: Term}) -> Term {
    if is_atom(r) {
        let s = atom_str(r)
        if s.startswith("?") {
            return b[s]
        }
        return r
    }
    let out: [Term] = []
    for x in seq_items(r) {
        if is_seq(x) {
            for y in seq_items(b[atom_str(x)]) {
                out.append(y)
            }
        } else {
            out.append(inst(x, b))
        }
    }
    return Lst(out)
}

fn apply_here(t: Term) -> Term? {
    let bi = builtin(t)
    if bi != none {
        last_rule = 0
        return bi
    }
    for rl in rules {
        let b: {str: Term} = {}
        if match_term(rl.lhs, t, b) {
            last_rule = rl.num
            return inst(rl.rhs, b)
        }
    }
    return none
}

fn step_at(t: Term) -> Term? {
    let here = apply_here(t)
    if here != none {
        return here
    }
    if is_atom(t) {
        return none
    }
    let items = seq_items(t)
    for i in range(len(items)) {
        let sub = step_at(items[i])
        if sub != none {
            let out = items.copy()
            out[i] = sub!
            return Lst(out)
        }
    }
    return none
}

fn size(t: Term) -> int {
    if is_atom(t) {
        return 1
    }
    let s = 1
    for x in seq_items(t) {
        s += size(x)
    }
    return s
}

fn term_str(t: Term) -> str {
    if is_atom(t) {
        return atom_str(t)
    }
    let parts: [str] = []
    for x in seq_items(t) {
        parts.append(term_str(x))
    }
    return "(" + " ".join(parts) + ")"
}

fn seq_str(v: Term) -> str {
    let parts: [str] = []
    for x in seq_items(v) {
        parts.append(term_str(x))
    }
    return "[" + " ".join(parts) + "]"
}

fn collect_vars(t: Term, out: [str]) {
    if is_atom(t) {
        let s = atom_str(t)
        if s.startswith("?") {
            out.append(s)
        }
        return
    }
    for x in seq_items(t) {
        collect_vars(x, out)
    }
}

fn misplaced(t: Term, pattern: bool, top: bool) -> str {
    if is_atom(t) {
        if top and is_seq(t) {
            return atom_str(t)
        }
        return ""
    }
    let items = seq_items(t)
    let n = len(items)
    for i in range(n) {
        let x = items[i]
        if is_atom(x) {
            if pattern and is_seq(x) and i != n - 1 {
                return atom_str(x)
            }
        } else {
            let r = misplaced(x, pattern, false)
            if r != "" {
                return r
            }
        }
    }
    return ""
}

fn rewrite(t: Term, tracing: bool) {
    let cur = t
    let n = 0
    while true {
        let r = step_at(cur)
        if r == none {
            print(f"{n}: {term_str(cur)}")
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        cur = r!
        n += 1
        if size(cur) > 1000 {
            print(f"too large after {n} steps")
            return
        }
        if tracing {
            let what = "builtin"
            if last_rule != 0 {
                what = f"#{last_rule}"
            }
            print(f"{what} {term_str(cur)}")
        }
    }
}

fn cmd_rule(args: [str]) {
    check_vars(args)
    toks = args
    pos = 0
    let l = parse_term()
    if pos >= len(toks) or toks[pos] != "=>" {
        fail("expected =>")
    }
    pos += 1
    let r = parse_term()
    if pos < len(toks) {
        fail("trailing input")
    }
    if is_atom(l) and atom_str(l).startswith("?") {
        fail("bad left side")
    }
    let m1 = misplaced(l, true, true)
    if m1 != "" {
        fail("misplaced sequence variable " + m1)
    }
    let m2 = misplaced(r, false, true)
    if m2 != "" {
        fail("misplaced sequence variable " + m2)
    }
    let lv: [str] = []
    collect_vars(l, lv)
    let rv: [str] = []
    collect_vars(r, rv)
    for v in rv {
        if not (v in lv) {
            fail("unbound variable " + v)
        }
    }
    rules.append(Rule(next_num, l, r))
    print(f"rule {next_num}")
    next_num += 1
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
    toks = args
    pos = 0
    let p = parse_term()
    let t = parse_term()
    if pos < len(toks) {
        fail("trailing input")
    }
    let m1 = misplaced(p, true, true)
    if m1 != "" {
        fail("misplaced sequence variable " + m1)
    }
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 {
        fail("variable in term " + tv[0])
    }
    let b: {str: Term} = {}
    if not match_term(p, t, b) {
        print("no match")
        return
    }
    let keys = b.keys()
    keys.sort()
    let line = "match"
    for k in keys {
        if k.startswith("?*") {
            line += " " + k + "=" + seq_str(b[k])
        } else {
            line += " " + k + "=" + term_str(b[k])
        }
    }
    print(line)
}

fn cmd_rewrite(args: [str], tracing: bool) {
    check_vars(args)
    toks = args
    pos = 0
    let t = parse_term()
    if pos < len(toks) {
        fail("trailing input")
    }
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 {
        fail("variable in term " + tv[0])
    }
    rewrite(t, tracing)
}

fn dispatch(ts: [str]) {
    let cmd = ts[0]
    let args = ts[1:]
    if cmd == "rule" {
        cmd_rule(args)
    } elif cmd == "drop" {
        cmd_drop(args)
    } elif cmd == "rules" {
        cmd_rules()
    } elif cmd == "match" {
        cmd_match(args)
    } elif cmd == "eval" {
        cmd_rewrite(args, false)
    } elif cmd == "trace" {
        cmd_rewrite(args, true)
    } else {
        fail("unknown command " + cmd)
    }
}

fn main() {
    for line in read_lines() {
        let ts = tokenize(line)
        if len(ts) == 0 {
            continue
        }
        try {
            dispatch(ts)
        } catch e {
            print(f"error: {e}")
        }
    }
}
```