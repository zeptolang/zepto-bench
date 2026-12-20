```zepto
enum Term {
    Atom(s: str)
    Lst(xs: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }
struct Step { found: bool, term: Term, by: int }

let MAXI: int = 9223372036854775807
let MINI: int = -9223372036854775807 - 1

fn is_atom(t: Term) -> bool {
    return match t {
        Atom(s) => true
        Lst(xs) => false
    }
}

fn atom_str(t: Term) -> str {
    return match t {
        Atom(s) => s
        Lst(xs) => ""
    }
}

fn kids(t: Term) -> [Term] {
    let empty: [Term] = []
    return match t {
        Atom(s) => empty
        Lst(xs) => xs
    }
}

fn show_seq(xs: [Term]) -> str {
    let parts: [str] = []
    for x in xs {
        parts.append(show(x))
    }
    return " ".join(parts)
}

fn show(t: Term) -> str {
    return match t {
        Atom(s) => s
        Lst(xs) => "(" + show_seq(xs) + ")"
    }
}

fn size(t: Term) -> int {
    if is_atom(t) {
        return 1
    }
    let n = 1
    for x in kids(t) {
        n += size(x)
    }
    return n
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" or c == " " or c == "\r" {
            if cur != "" {
                toks.append(cur)
            }
            cur = ""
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
    let tok = toks[pos]
    if tok == ")" {
        fail("unexpected )")
    }
    if tok != "(" {
        return (Atom(tok), pos + 1)
    }
    let items: [Term] = []
    let p = pos + 1
    while p < len(toks) and toks[p] != ")" {
        let t, np = parse_term(toks, p)
        items.append(t)
        p = np
    }
    if p >= len(toks) {
        fail("unexpected end")
    }
    return (Lst(items), p + 1)
}

fn name_ok(n: str) -> bool {
    if n == "" {
        return false
    }
    for c in n {
        let ok = (c >= "a" and c <= "z") or (c >= "0" and c <= "9")
        if not ok {
            return false
        }
    }
    return true
}

fn var_ok(s: str) -> bool {
    if s.startswith("?*") {
        return name_ok(s[2:len(s)])
    }
    return name_ok(s[1:len(s)])
}

fn check_args(toks: [str]) {
    for i in range(1, len(toks)) {
        let tok = toks[i]
        if tok.startswith("?") and not var_ok(tok) {
            fail("bad variable " + tok)
        }
    }
}

fn misplaced(t: Term, pattern: bool, allowed: bool) -> str {
    if is_atom(t) {
        let s = atom_str(t)
        if s.startswith("?*") and not allowed {
            return s
        }
        return ""
    }
    let xs = kids(t)
    for i in range(len(xs)) {
        let ok = true
        if pattern {
            ok = i == len(xs) - 1
        }
        let r = misplaced(xs[i], pattern, ok)
        if r != "" {
            return r
        }
    }
    return ""
}

fn collect_vars(t: Term, out: [str]) {
    if is_atom(t) {
        let s = atom_str(t)
        if s.startswith("?") {
            out.append(s)
        }
        return
    }
    for x in kids(t) {
        collect_vars(x, out)
    }
}

fn first_var(t: Term) -> str {
    if is_atom(t) {
        let s = atom_str(t)
        if s.startswith("?") {
            return s
        }
        return ""
    }
    for x in kids(t) {
        let v = first_var(x)
        if v != "" {
            return v
        }
    }
    return ""
}

fn mat(p: Term, t: Term, single: {str: Term}, seqs: {str: [Term]}) -> bool {
    if is_atom(p) {
        let s = atom_str(p)
        if s.startswith("?") {
            if s in single {
                return show(single[s]) == show(t)
            }
            single[s] = t
            return true
        }
        return is_atom(t) and atom_str(t) == s
    }
    if is_atom(t) {
        return false
    }
    let pxs = kids(p)
    let txs = kids(t)
    let n = len(pxs)
    let seqmode = false
    if n > 0 and is_atom(pxs[n - 1]) and atom_str(pxs[n - 1]).startswith("?*") {
        seqmode = true
    }
    let fixed = n
    if seqmode {
        fixed = n - 1
        if len(txs) < fixed {
            return false
        }
    } else {
        if len(txs) != n {
            return false
        }
    }
    for i in range(fixed) {
        if not mat(pxs[i], txs[i], single, seqs) {
            return false
        }
    }
    if seqmode {
        let name = atom_str(pxs[n - 1])
        let rest = txs[fixed:len(txs)]
        if name in seqs {
            if show_seq(seqs[name]) != show_seq(rest) {
                return false
            }
        } else {
            seqs[name] = rest
        }
    }
    return true
}

fn inst(r: Term, single: {str: Term}, seqs: {str: [Term]}) -> Term {
    if is_atom(r) {
        let s = atom_str(r)
        if s.startswith("?") {
            return single[s]
        }
        return r
    }
    let out: [Term] = []
    for x in kids(r) {
        if is_atom(x) and atom_str(x).startswith("?*") {
            for y in seqs[atom_str(x)] {
                out.append(y)
            }
        } else {
            out.append(inst(x, single, seqs))
        }
    }
    return Lst(out)
}

fn is_int_atom(s: str) -> bool {
    if s == "0" {
        return true
    }
    let body = s
    let neg = false
    if s.startswith("-") {
        neg = true
        body = s[1:len(s)]
    }
    let n = len(body)
    if n == 0 {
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
    if n < 19 {
        return true
    }
    if n > 19 {
        return false
    }
    if neg {
        return body <= "9223372036854775808"
    }
    return body <= "9223372036854775807"
}

fn builtin_reduce(t: Term) -> Term? {
    if is_atom(t) {
        return none
    }
    let xs = kids(t)
    if len(xs) != 3 {
        return none
    }
    if not (is_atom(xs[0]) and is_atom(xs[1]) and is_atom(xs[2])) {
        return none
    }
    let op = atom_str(xs[0])
    let sa = atom_str(xs[1])
    let sb = atom_str(xs[2])
    if not (is_int_atom(sa) and is_int_atom(sb)) {
        return none
    }
    if op == "<" {
        if int(sa) < int(sb) {
            return Atom("true")
        }
        return Atom("false")
    }
    let a = big(int(sa))
    let b = big(int(sb))
    let r = big(0)
    if op == "+" {
        r = a + b
    } elif op == "-" {
        r = a - b
    } elif op == "*" {
        r = a * b
    } else {
        return none
    }
    if r < big(MINI) or r > big(MAXI) {
        return none
    }
    return Atom(str(int(r)))
}

fn step_term(t: Term, rules: [Rule]) -> Step {
    let b = builtin_reduce(t)
    if b != none {
        return Step(true, b!, 0)
    }
    for r in rules {
        let single: {str: Term} = {}
        let seqs: {str: [Term]} = {}
        if mat(r.lhs, t, single, seqs) {
            return Step(true, inst(r.rhs, single, seqs), r.num)
        }
    }
    if is_atom(t) {
        return Step(false, t, 0)
    }
    let xs = kids(t)
    for i in range(len(xs)) {
        let s = step_term(xs[i], rules)
        if s.found {
            let ys: [Term] = []
            for j in range(len(xs)) {
                if j == i {
                    ys.append(s.term)
                } else {
                    ys.append(xs[j])
                }
            }
            return Step(true, Lst(ys), s.by)
        }
    }
    return Step(false, t, 0)
}

fn run(t0: Term, rules: [Rule], tracing: bool) {
    let cur = t0
    let n = 0
    let done = false
    while not done {
        let s = step_term(cur, rules)
        if not s.found {
            print(str(n) + ": " + show(cur))
            done = true
        } elif n == 300 {
            print("no normal form after 300 steps")
            done = true
        } else {
            n += 1
            if size(s.term) > 1000 {
                print("too large after " + str(n) + " steps")
                done = true
            } else {
                cur = s.term
                if tracing {
                    let what = "builtin"
                    if s.by > 0 {
                        what = "#" + str(s.by)
                    }
                    print(what + " " + show(cur))
                }
            }
        }
    }
}

fn main() {
    let rules: [Rule] = []
    let next_num = 1
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            let cmd = toks[0]
            try {
                if cmd == "rule" {
                    check_args(toks)
                    let l, p = parse_term(toks, 1)
                    if p >= len(toks) or toks[p] != "=>" {
                        fail("expected =>")
                    }
                    let r, q = parse_term(toks, p + 1)
                    if q != len(toks) {
                        fail("trailing input")
                    }
                    if is_atom(l) and atom_str(l).startswith("?") {
                        fail("bad left side")
                    }
                    let bad = misplaced(l, true, false)
                    if bad != "" {
                        fail("misplaced sequence variable " + bad)
                    }
                    bad = misplaced(r, false, false)
                    if bad != "" {
                        fail("misplaced sequence variable " + bad)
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
                    print("rule " + str(next_num))
                    next_num += 1
                } elif cmd == "drop" {
                    check_args(toks)
                    let target = int(toks[1])
                    let idx = -1
                    for i in range(len(rules)) {
                        if rules[i].num == target {
                            idx = i
                        }
                    }
                    if idx >= 0 {
                        rules.pop(idx)
                        print("dropped " + str(target))
                    } else {
                        print("error: no rule " + str(target))
                    }
                } elif cmd == "rules" {
                    if len(rules) == 0 {
                        print("no rules")
                    }
                    for r in rules {
                        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
                    }
                } elif cmd == "match" {
                    check_args(toks)
                    let pat, q = parse_term(toks, 1)
                    let tm, q2 = parse_term(toks, q)
                    if q2 != len(toks) {
                        fail("trailing input")
                    }
                    let bad = misplaced(pat, true, false)
                    if bad != "" {
                        fail("misplaced sequence variable " + bad)
                    }
                    let fv = first_var(tm)
                    if fv != "" {
                        fail("variable in term " + fv)
                    }
                    let single: {str: Term} = {}
                    let seqs: {str: [Term]} = {}
                    if not mat(pat, tm, single, seqs) {
                        print("no match")
                    } else {
                        let pv: [str] = []
                        collect_vars(pat, pv)
                        let uniq: [str] = []
                        for v in pv {
                            if not (v in uniq) {
                                uniq.append(v)
                            }
                        }
                        let names = sorted(uniq)
                        let out = "match"
                        for nm in names {
                            if nm.startswith("?*") {
                                out += " " + nm + "=[" + show_seq(seqs[nm]) + "]"
                            } else {
                                out += " " + nm + "=" + show(single[nm])
                            }
                        }
                        print(out)
                    }
                } elif cmd == "eval" or cmd == "trace" {
                    check_args(toks)
                    let tm, q = parse_term(toks, 1)
                    if q != len(toks) {
                        fail("trailing input")
                    }
                    let fv = first_var(tm)
                    if fv != "" {
                        fail("variable in term " + fv)
                    }
                    run(tm, rules, cmd == "trace")
                }
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```