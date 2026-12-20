```zepto
enum Term {
    Atom(s: str)
    Lst(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }
struct State { rules: [Rule], nextnum: int }
struct Parser { toks: [str], pos: int }
struct Step { t: Term, label: str }

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == " " or c == "\t" or c == "(" or c == ")" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            if c == "(" or c == ")" {
                toks.append(c)
            }
        } else {
            cur = cur + c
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

fn is_seqvar(s: str) -> bool {
    return s.startswith("?*")
}

fn is_var_char(c: str) -> bool {
    return (c >= "a" and c <= "z") or (c >= "0" and c <= "9")
}

fn valid_var(s: str) -> bool {
    let body = s[1:]
    if s.startswith("?*") {
        body = s[2:]
    }
    if len(body) == 0 {
        return false
    }
    for c in body {
        if not is_var_char(c) {
            return false
        }
    }
    return true
}

fn atom_str(t: Term) -> str {
    return match t {
        Atom(s) => s
        Lst(_) => ""
    }
}

fn is_lst(t: Term) -> bool {
    return match t {
        Atom(_) => false
        Lst(_) => true
    }
}

fn items_of(t: Term) -> [Term] {
    let none_items: [Term] = []
    return match t {
        Atom(_) => none_items
        Lst(items) => items
    }
}

fn is_seq_term(t: Term) -> bool {
    return is_seqvar(atom_str(t))
}

fn is_var_term(t: Term) -> bool {
    return is_var(atom_str(t))
}

fn show(t: Term) -> str {
    return match t {
        Atom(s) => s
        Lst(items) => "(" + show_list(items) + ")"
    }
}

fn show_list(items: [Term]) -> str {
    let parts: [str] = []
    for it in items {
        parts.append(show(it))
    }
    return " ".join(parts)
}

fn size(t: Term) -> int {
    return match t {
        Atom(_) => 1
        Lst(items) => 1 + size_list(items)
    }
}

fn size_list(items: [Term]) -> int {
    let n = 0
    for it in items {
        n += size(it)
    }
    return n
}

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) {
        fail("unexpected end")
    }
    let t = p.toks[p.pos]
    if t == ")" {
        fail("unexpected )")
    }
    p.pos += 1
    if t != "(" {
        return Atom(t)
    }
    let items: [Term] = []
    let done = false
    while not done {
        if p.pos >= len(p.toks) {
            fail("unexpected end")
        }
        if p.toks[p.pos] == ")" {
            p.pos += 1
            done = true
        } else {
            items.append(parse_term(p))
        }
    }
    return Lst(items)
}

fn collect_vars(t: Term, out: [str]) {
    let s = atom_str(t)
    if is_var(s) {
        out.append(s)
    }
    for it in items_of(t) {
        collect_vars(it, out)
    }
}

fn bad_in_list(items: [Term], pat: bool) -> str {
    let n = len(items)
    for i in range(n) {
        let it = items[i]
        if is_seq_term(it) {
            if pat and i != n - 1 {
                return atom_str(it)
            }
        } else {
            let inner = bad_in_term(it, pat)
            if inner != "" {
                return inner
            }
        }
    }
    return ""
}

fn bad_in_term(t: Term, pat: bool) -> str {
    return match t {
        Atom(_) => ""
        Lst(items) => bad_in_list(items, pat)
    }
}

fn first_misplaced(t: Term, pat: bool) -> str {
    if is_seq_term(t) {
        return atom_str(t)
    }
    return bad_in_term(t, pat)
}

fn is_int_atom(s: str) -> bool {
    if s == "0" {
        return true
    }
    let neg = s.startswith("-")
    let body = s
    if neg {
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
    let nd = len(body)
    if nd < 19 {
        return true
    }
    if nd > 19 {
        return false
    }
    if neg {
        return body <= "9223372036854775808"
    }
    return body <= "9223372036854775807"
}

fn builtin(t: Term) -> Term? {
    let items = items_of(t)
    if len(items) != 3 {
        return none
    }
    let op = atom_str(items[0])
    if op != "+" and op != "-" and op != "*" and op != "<" {
        return none
    }
    let a = atom_str(items[1])
    let b = atom_str(items[2])
    if not is_int_atom(a) or not is_int_atom(b) {
        return none
    }
    let x = int(a)
    let y = int(b)
    if op == "<" {
        if x < y {
            return Atom("true")
        }
        return Atom("false")
    }
    let bx = big(x)
    let by = big(y)
    let r = bx + by
    if op == "-" {
        r = bx - by
    }
    if op == "*" {
        r = bx * by
    }
    let lo = big(-9223372036854775807) - big(1)
    let hi = big(9223372036854775807)
    if r < lo or r > hi {
        return none
    }
    return Atom(str(r))
}

fn inst_atom(s: str, t: Term, sg: {str: Term}) -> Term {
    if is_var(s) {
        return sg[s]
    }
    return t
}

fn inst_items(items: [Term], sg: {str: Term}, sq: {str: [Term]}) -> [Term] {
    let out: [Term] = []
    for it in items {
        if is_seq_term(it) {
            out.extend(sq[atom_str(it)])
        } else {
            out.append(inst(it, sg, sq))
        }
    }
    return out
}

fn inst(t: Term, sg: {str: Term}, sq: {str: [Term]}) -> Term {
    return match t {
        Atom(s) => inst_atom(s, t, sg)
        Lst(items) => Lst(inst_items(items, sg, sq))
    }
}

fn match_atom(s: str, t: Term, sg: {str: Term}) -> bool {
    if is_var(s) {
        if s in sg {
            return show(sg[s]) == show(t)
        }
        sg[s] = t
        return true
    }
    return match t {
        Atom(x) => x == s
        Lst(_) => false
    }
}

fn match_list(pitems: [Term], t: Term, sg: {str: Term}, sq: {str: [Term]}) -> bool {
    if not is_lst(t) {
        return false
    }
    let titems = items_of(t)
    let n = len(pitems)
    if n > 0 {
        if is_seq_term(pitems[n - 1]) {
            let k = n - 1
            if len(titems) < k {
                return false
            }
            for i in range(k) {
                if not match_pat(pitems[i], titems[i], sg, sq) {
                    return false
                }
            }
            let name = atom_str(pitems[n - 1])
            let rest = titems[k:]
            if name in sq {
                return show_list(sq[name]) == show_list(rest)
            }
            sq[name] = rest
            return true
        }
    }
    if n != len(titems) {
        return false
    }
    for i in range(n) {
        if not match_pat(pitems[i], titems[i], sg, sq) {
            return false
        }
    }
    return true
}

fn match_pat(pat: Term, t: Term, sg: {str: Term}, sq: {str: [Term]}) -> bool {
    return match pat {
        Atom(s) => match_atom(s, t, sg)
        Lst(pitems) => match_list(pitems, t, sg, sq)
    }
}

fn try_rule(r: Rule, t: Term) -> Term? {
    let sg: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if match_pat(r.lhs, t, sg, sq) {
        return inst(r.rhs, sg, sq)
    }
    return none
}

fn step(t: Term, rules: [Rule]) -> Step? {
    let b = builtin(t)
    if b != none {
        return Step(b!, "builtin")
    }
    for r in rules {
        let res = try_rule(r, t)
        if res != none {
            return Step(res!, "#" + str(r.num))
        }
    }
    let items = items_of(t)
    for i in range(len(items)) {
        let s = step(items[i], rules)
        if s != none {
            let sv = s!
            let ni = items.copy()
            ni[i] = sv.t
            return Step(Lst(ni), sv.label)
        }
    }
    return none
}

fn run_eval(t: Term, rules: [Rule], tracing: bool) {
    let cur = t
    let n = 0
    let fin = false
    while not fin {
        let s = step(cur, rules)
        if s == none {
            print(str(n) + ": " + show(cur))
            fin = true
        } else if n == 300 {
            print("no normal form after 300 steps")
            fin = true
        } else {
            let sv = s!
            n += 1
            if size(sv.t) > 1000 {
                print("too large after " + str(n) + " steps")
                fin = true
            } else {
                if tracing {
                    let shown = show(sv.t)
                    print(sv.label + " " + shown)
                }
                cur = sv.t
            }
        }
    }
}

fn cmd_rule(args: [str], st: State) {
    let p = Parser(args, 0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" {
        fail("expected =>")
    }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    if is_var_term(lhs) {
        fail("bad left side")
    }
    let bad = first_misplaced(lhs, true)
    if bad != "" {
        fail("misplaced sequence variable " + bad)
    }
    let badr = first_misplaced(rhs, false)
    if badr != "" {
        fail("misplaced sequence variable " + badr)
    }
    let lv: [str] = []
    collect_vars(lhs, lv)
    let rv: [str] = []
    collect_vars(rhs, rv)
    for x in rv {
        if x not in lv {
            fail("unbound variable " + x)
        }
    }
    let num = st.nextnum
    st.rules.append(Rule(num, lhs, rhs))
    st.nextnum += 1
    print("rule " + str(num))
}

fn cmd_drop(args: [str], st: State) {
    let n = int(args[0])
    let found = false
    for r in st.rules {
        if r.num == n {
            found = true
        }
    }
    if found {
        let kept: [Rule] = []
        for r in st.rules {
            if r.num != n {
                kept.append(r)
            }
        }
        st.rules = kept
        print("dropped " + str(n))
    } else {
        print("error: no rule " + str(n))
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

fn cmd_match(args: [str], st: State) {
    let p = Parser(args, 0)
    let pat = parse_term(p)
    let tt = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let bad = first_misplaced(pat, true)
    if bad != "" {
        fail("misplaced sequence variable " + bad)
    }
    let vs: [str] = []
    collect_vars(tt, vs)
    if len(vs) > 0 {
        fail("variable in term " + vs[0])
    }
    let sg: {str: Term} = {}
    let sq: {str: [Term]} = {}
    if not match_pat(pat, tt, sg, sq) {
        print("no match")
        return
    }
    let names: [str] = []
    for k in sg.keys() {
        names.append(k)
    }
    for k in sq.keys() {
        names.append(k)
    }
    names.sort()
    let line = "match"
    for nm in names {
        if is_seqvar(nm) {
            let v = show_list(sq[nm])
            line += " " + nm + "=[" + v + "]"
        } else {
            let v = show(sg[nm])
            line += " " + nm + "=" + v
        }
    }
    print(line)
}

fn cmd_eval(args: [str], st: State, tracing: bool) {
    let p = Parser(args, 0)
    let tt = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let vs: [str] = []
    collect_vars(tt, vs)
    if len(vs) > 0 {
        fail("variable in term " + vs[0])
    }
    run_eval(tt, st.rules, tracing)
}

fn run_cmd(toks: [str], st: State) {
    for a in toks[1:] {
        if a.startswith("?") and not valid_var(a) {
            fail("bad variable " + a)
        }
    }
    let cmd = toks[0]
    let args = toks[1:]
    if cmd == "rule" {
        cmd_rule(args, st)
    } else if cmd == "drop" {
        cmd_drop(args, st)
    } else if cmd == "rules" {
        cmd_rules(st)
    } else if cmd == "match" {
        cmd_match(args, st)
    } else if cmd == "eval" {
        cmd_eval(args, st, false)
    } else if cmd == "trace" {
        cmd_eval(args, st, true)
    }
}

fn main() {
    let st = State([], 1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) == 0 {
            continue
        }
        try {
            run_cmd(toks, st)
        } catch e {
            print("error: " + e)
        }
    }
}
```