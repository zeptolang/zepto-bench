```zepto
struct Term { s: str, items: [Term], lst: bool }
struct Rule { num: int, lhs: Term, rhs: Term }
struct Res { ok: bool, rule: int, term: Term }
struct Cursor { toks: [str], pos: int }

let rules: [Rule] = []
let counter = 0

fn mk_atom(s: str) -> Term {
    return Term(s, [], false)
}

fn mk_list(items: [Term]) -> Term {
    return Term("", items, true)
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" or c == " " or c == "\r" or c == "\t" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            if c != " " and c != "\r" and c != "\t" {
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

fn is_var(s: str) -> bool {
    return s.startswith("?")
}

fn is_seq(s: str) -> bool {
    return s.startswith("?*")
}

fn is_seq_term(t: Term) -> bool {
    return not t.lst and is_seq(t.s)
}

fn valid_var(s: str) -> bool {
    let rest = s[1:]
    if is_seq(s) {
        rest = s[2:]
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

fn is_int_atom(s: str) -> bool {
    if s == "0" {
        return true
    }
    let body = s
    if s.startswith("-") {
        body = s[1:]
    }
    if len(body) == 0 {
        return false
    }
    if body[0] < "1" or body[0] > "9" {
        return false
    }
    for c in body {
        if c < "0" or c > "9" {
            return false
        }
    }
    return true
}

fn big_of(s: str) -> big {
    let neg = s.startswith("-")
    let body = s
    if neg {
        body = s[1:]
    }
    let acc = big(0)
    for c in body {
        acc = acc * 10 + (ord(c) - 48)
    }
    if neg {
        acc = big(0) - acc
    }
    return acc
}

fn in_range(v: big) -> bool {
    return v >= big(-9223372036854775807) - big(1) and v <= big(9223372036854775807)
}

fn builtin_at(t: Term) -> Res {
    let no = Res(false, 0, t)
    if not t.lst or len(t.items) != 3 {
        return no
    }
    let op = t.items[0]
    let x = t.items[1]
    let y = t.items[2]
    if op.lst or x.lst or y.lst {
        return no
    }
    if not (is_int_atom(x.s) and is_int_atom(y.s)) {
        return no
    }
    let a = big_of(x.s)
    let b = big_of(y.s)
    if not (in_range(a) and in_range(b)) {
        return no
    }
    if op.s == "<" {
        if a < b {
            return Res(true, 0, mk_atom("true"))
        }
        return Res(true, 0, mk_atom("false"))
    }
    let v = big(0)
    if op.s == "+" {
        v = a + b
    } elif op.s == "-" {
        v = a - b
    } elif op.s == "*" {
        v = a * b
    } else {
        return no
    }
    if not in_range(v) {
        return no
    }
    return Res(true, 0, mk_atom(str(int(v))))
}

fn term_eq(a: Term, b: Term) -> bool {
    if a.lst != b.lst {
        return false
    }
    if not a.lst {
        return a.s == b.s
    }
    return seq_eq(a.items, b.items)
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

fn match_term(p: Term, t: Term, singles: {str: Term}, seqs: {str: [Term]}) -> bool {
    if p.lst {
        if not t.lst {
            return false
        }
        return match_list(p.items, t.items, singles, seqs)
    }
    if is_var(p.s) {
        if p.s in singles {
            return term_eq(singles[p.s], t)
        }
        singles[p.s] = t
        return true
    }
    return not t.lst and t.s == p.s
}

fn match_list(ps: [Term], ts: [Term], singles: {str: Term}, seqs: {str: [Term]}) -> bool {
    let n = len(ps)
    if n > 0 and is_seq_term(ps[n - 1]) {
        let k = n - 1
        if len(ts) < k {
            return false
        }
        for i in range(k) {
            if not match_term(ps[i], ts[i], singles, seqs) {
                return false
            }
        }
        let rest = ts[k:]
        let key = ps[k].s
        if key in seqs {
            return seq_eq(seqs[key], rest)
        }
        seqs[key] = rest
        return true
    }
    if len(ts) != n {
        return false
    }
    for i in range(n) {
        if not match_term(ps[i], ts[i], singles, seqs) {
            return false
        }
    }
    return true
}

fn subst(t: Term, singles: {str: Term}, seqs: {str: [Term]}) -> Term {
    if not t.lst {
        if is_var(t.s) {
            return singles[t.s]
        }
        return t
    }
    let items: [Term] = []
    for x in t.items {
        if is_seq_term(x) {
            for y in seqs[x.s] {
                items.append(y)
            }
        } else {
            items.append(subst(x, singles, seqs))
        }
    }
    return mk_list(items)
}

fn apply_rules(t: Term) -> Res {
    for r in rules {
        let singles: {str: Term} = {}
        let seqs: {str: [Term]} = {}
        if match_term(r.lhs, t, singles, seqs) {
            return Res(true, r.num, subst(r.rhs, singles, seqs))
        }
    }
    return Res(false, 0, t)
}

fn rewrite_once(t: Term) -> Res {
    let b = builtin_at(t)
    if b.ok {
        return b
    }
    let r = apply_rules(t)
    if r.ok {
        return r
    }
    if t.lst {
        for i in range(len(t.items)) {
            let sub = rewrite_once(t.items[i])
            if sub.ok {
                let items = t.items.copy()
                items[i] = sub.term
                return Res(true, sub.rule, mk_list(items))
            }
        }
    }
    return Res(false, 0, t)
}

fn show(t: Term) -> str {
    if not t.lst {
        return t.s
    }
    let parts: [str] = []
    for x in t.items {
        parts.append(show(x))
    }
    return "(" + " ".join(parts) + ")"
}

fn show_seq(items: [Term]) -> str {
    let parts: [str] = []
    for x in items {
        parts.append(show(x))
    }
    return "[" + " ".join(parts) + "]"
}

fn size(t: Term) -> int {
    if not t.lst {
        return 1
    }
    let n = 1
    for x in t.items {
        n += size(x)
    }
    return n
}

fn find_bad(t: Term, pat: bool, allowed: bool) -> str {
    if not t.lst {
        if is_seq(t.s) and not allowed {
            return t.s
        }
        return ""
    }
    let n = len(t.items)
    for i in range(n) {
        let ok = (not pat) or i == n - 1
        let r = find_bad(t.items[i], pat, ok)
        if r != "" {
            return r
        }
    }
    return ""
}

fn first_unbound(t: Term, bound: {str}) -> str {
    if not t.lst {
        if is_var(t.s) and not (t.s in bound) {
            return t.s
        }
        return ""
    }
    for x in t.items {
        let r = first_unbound(x, bound)
        if r != "" {
            return r
        }
    }
    return ""
}

fn collect_vars(t: Term, out: {str}) {
    if not t.lst {
        if is_var(t.s) {
            out.add(t.s)
        }
        return
    }
    for x in t.items {
        collect_vars(x, out)
    }
}

fn parse_term(c: Cursor) -> Term {
    if c.pos >= len(c.toks) {
        fail("unexpected end")
    }
    let t = c.toks[c.pos]
    if t == ")" {
        fail("unexpected )")
    }
    c.pos += 1
    if t != "(" {
        return mk_atom(t)
    }
    let items: [Term] = []
    while true {
        if c.pos >= len(c.toks) {
            fail("unexpected end")
        }
        if c.toks[c.pos] == ")" {
            c.pos += 1
            break
        }
        items.append(parse_term(c))
    }
    return mk_list(items)
}

fn do_rule(args: [str]) {
    let c = Cursor(args, 0)
    let lhs = parse_term(c)
    if c.pos >= len(args) or args[c.pos] != "=>" {
        fail("expected =>")
    }
    c.pos += 1
    let rhs = parse_term(c)
    if c.pos < len(args) {
        fail("trailing input")
    }
    if not lhs.lst and is_var(lhs.s) {
        fail("bad left side")
    }
    let m = find_bad(lhs, true, false)
    if m == "" {
        m = find_bad(rhs, false, false)
    }
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let lvars: {str} = set()
    collect_vars(lhs, lvars)
    let u = first_unbound(rhs, lvars)
    if u != "" {
        fail("unbound variable " + u)
    }
    counter += 1
    rules.append(Rule(counter, lhs, rhs))
    print("rule " + str(counter))
}

fn do_drop(args: [str]) {
    if len(args) == 0 {
        fail("unexpected end")
    }
    if len(args) > 1 {
        fail("trailing input")
    }
    let n = int(args[0])
    let idx = -1
    for i in range(len(rules)) {
        if rules[i].num == n {
            idx = i
        }
    }
    if idx < 0 {
        fail("no rule " + str(n))
    }
    rules.pop(idx)
    print("dropped " + str(n))
}

fn do_rules() {
    if len(rules) == 0 {
        print("no rules")
        return
    }
    for r in rules {
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    }
}

fn do_match(args: [str]) {
    let c = Cursor(args, 0)
    let p = parse_term(c)
    let t = parse_term(c)
    if c.pos < len(args) {
        fail("trailing input")
    }
    let m = find_bad(p, true, false)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let nb: {str} = set()
    let bad = first_unbound(t, nb)
    if bad != "" {
        fail("variable in term " + bad)
    }
    let singles: {str: Term} = {}
    let seqs: {str: [Term]} = {}
    if not match_term(p, t, singles, seqs) {
        print("no match")
        return
    }
    let keys: [str] = []
    for k in singles.keys() {
        keys.append(k)
    }
    for k in seqs.keys() {
        keys.append(k)
    }
    keys.sort()
    let out = "match"
    for k in keys {
        if k in singles {
            out += " " + k + "=" + show(singles[k])
        } else {
            out += " " + k + "=" + show_seq(seqs[k])
        }
    }
    print(out)
}

fn do_eval(args: [str], tr: bool) {
    let c = Cursor(args, 0)
    let t = parse_term(c)
    if c.pos < len(args) {
        fail("trailing input")
    }
    let nb: {str} = set()
    let bad = first_unbound(t, nb)
    if bad != "" {
        fail("variable in term " + bad)
    }
    let n = 0
    let cur = t
    while true {
        let r = rewrite_once(cur)
        if not r.ok {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        n += 1
        cur = r.term
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tr {
            let what = "#" + str(r.rule)
            if r.rule == 0 {
                what = "builtin"
            }
            print(what + " " + show(cur))
        }
    }
}

fn run_command(line: str) {
    let toks = tokenize(line)
    if len(toks) == 0 {
        return
    }
    let cmd = toks[0]
    let args = toks[1:]
    try {
        for a in args {
            if a.startswith("?") and not valid_var(a) {
                fail("bad variable " + a)
            }
        }
        if cmd == "rule" {
            do_rule(args)
        } elif cmd == "drop" {
            do_drop(args)
        } elif cmd == "rules" {
            do_rules()
        } elif cmd == "match" {
            do_match(args)
        } elif cmd == "eval" {
            do_eval(args, false)
        } elif cmd == "trace" {
            do_eval(args, true)
        }
    } catch e {
        print("error: " + e)
    }
}

fn main() {
    for line in read_lines() {
        run_command(line)
    }
}
```