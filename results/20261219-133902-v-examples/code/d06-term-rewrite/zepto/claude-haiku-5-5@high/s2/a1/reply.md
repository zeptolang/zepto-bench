```zepto
enum Term {
    Atom(s: str)
    Lst(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }
struct State { rules: [Rule], counter: int }
struct Bind { single: {str: Term}, seqs: {str: [Term]} }
struct Parser { toks: [str], pos: int }
struct Res { found: bool, term: Term, via: int }

let MAXI = 9223372036854775807
let MINI = -9223372036854775807 - 1

fn new_state() -> State {
    let rs: [Rule] = []
    return State(rs, 0)
}

fn new_bind() -> Bind {
    let s: {str: Term} = {}
    let q: {str: [Term]} = {}
    return Bind(s, q)
}

fn is_name_char(c: str) -> bool {
    let o = ord(c)
    return (o >= 97 and o <= 122) or (o >= 48 and o <= 57)
}

fn valid_var(s: str) -> bool {
    let rest = s[1:]
    if s.startswith("?*") { rest = s[2:] }
    if len(rest) == 0 { return false }
    for c in rest {
        if not is_name_char(c) { return false }
    }
    return true
}

fn is_var(s: str) -> bool {
    return s.startswith("?")
}

fn is_seq_var(s: str) -> bool {
    return s.startswith("?*")
}

fn is_int(s: str) -> bool {
    if s == "0" { return true }
    let neg = false
    let d = s
    if s.startswith("-") {
        neg = true
        d = s[1:]
    }
    if len(d) == 0 or len(d) > 19 { return false }
    let o0 = ord(d[0])
    if o0 < 49 or o0 > 57 { return false }
    for c in d {
        let o = ord(c)
        if o < 48 or o > 57 { return false }
    }
    if len(d) == 19 {
        let lim = "9223372036854775807"
        if neg { lim = "9223372036854775808" }
        for i in range(19) {
            let x = ord(d[i])
            let y = ord(lim[i])
            if x > y { return false }
            if x < y { return true }
        }
    }
    return true
}

fn int_val(s: str) -> int {
    let neg = s.startswith("-")
    let v = 0
    for c in s {
        if c != "-" {
            let dg = ord(c) - 48
            if neg {
                v = v * 10 - dg
            } else {
                v = v * 10 + dg
            }
        }
    }
    return v
}

fn add_ok(a: int, b: int) -> bool {
    if b > 0 and a > MAXI - b { return false }
    if b < 0 and a < MINI - b { return false }
    return true
}

fn sub_ok(a: int, b: int) -> bool {
    if b < 0 and a > MAXI + b { return false }
    if b > 0 and a < MINI + b { return false }
    return true
}

fn mul_ok(a: int, b: int) -> bool {
    if a == 0 or b == 0 { return true }
    if a > 0 and b > 0 { return a <= MAXI // b }
    if a > 0 and b < 0 { return b >= trunc_div(MINI, a) }
    if a < 0 and b > 0 { return a >= trunc_div(MINI, b) }
    return b >= trunc_div(MAXI, a)
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" or c == " " or c == "\r" {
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
    let t = p.toks[p.pos]
    p.pos += 1
    if t == ")" { fail("unexpected )") }
    if t == "(" {
        let items: [Term] = []
        while true {
            if p.pos >= len(p.toks) { fail("unexpected end") }
            if p.toks[p.pos] == ")" { break }
            items.append(parse_term(p))
        }
        p.pos += 1
        return Lst(items)
    }
    return Atom(t)
}

fn atom_name(t: Term) -> str {
    let s = ""
    match t {
        Atom(a) => { s = a }
        Lst(_) => {}
    }
    return s
}

fn term_str(t: Term) -> str {
    let s = ""
    match t {
        Atom(a) => { s = a }
        Lst(items) => {
            s = "("
            for i, x in enumerate(items) {
                if i > 0 { s = s + " " }
                s = s + term_str(x)
            }
            s = s + ")"
        }
    }
    return s
}

fn seq_str(items: [Term]) -> str {
    let s = "["
    for i, x in enumerate(items) {
        if i > 0 { s = s + " " }
        s = s + term_str(x)
    }
    return s + "]"
}

fn term_eq(a: Term, b: Term) -> bool {
    return term_str(a) == term_str(b)
}

fn seq_eq(a: [Term], b: [Term]) -> bool {
    return seq_str(a) == seq_str(b)
}

fn size(t: Term) -> int {
    let n = 1
    match t {
        Atom(_) => {}
        Lst(items) => {
            for x in items { n += size(x) }
        }
    }
    return n
}

fn collect_vars(t: Term, out: [str]) {
    match t {
        Atom(s) => {
            if is_var(s) { out.append(s) }
        }
        Lst(items) => {
            for x in items { collect_vars(x, out) }
        }
    }
}

# returns the first misplaced sequence variable, or ""
fn bad_seq_pattern(t: Term, ok: bool) -> str {
    let res = ""
    match t {
        Atom(s) => {
            if is_seq_var(s) and not ok { res = s }
        }
        Lst(items) => {
            for i, x in enumerate(items) {
                let is_last = i == len(items) - 1
                let r = bad_seq_pattern(x, is_last)
                if res == "" { res = r }
            }
        }
    }
    return res
}

fn match_list(pitems: [Term], titems: [Term], b: Bind) -> bool {
    let n = len(pitems)
    let sv = ""
    if n > 0 {
        sv = atom_name(pitems[n - 1])
        if not is_seq_var(sv) { sv = "" }
    }
    let fixed = n
    if sv != "" { fixed = n - 1 }
    if sv == "" {
        if len(titems) != n { return false }
    } else {
        if len(titems) < fixed { return false }
    }
    for i in range(fixed) {
        if not match_term(pitems[i], titems[i], b) { return false }
    }
    if sv != "" {
        let rest = titems[fixed:]
        if sv in b.seqs {
            if not seq_eq(b.seqs[sv], rest) { return false }
        } else {
            b.seqs[sv] = rest
        }
    }
    return true
}

fn match_term(p: Term, t: Term, b: Bind) -> bool {
    let ok = true
    match p {
        Atom(s) => {
            if is_var(s) {
                if s in b.single {
                    ok = term_eq(b.single[s], t)
                } else {
                    b.single[s] = t
                }
            } else {
                ok = atom_name(t) == s
            }
        }
        Lst(pitems) => {
            ok = false
            match t {
                Atom(_) => {}
                Lst(titems) => {
                    ok = match_list(pitems, titems, b)
                }
            }
        }
    }
    return ok
}

fn subst(t: Term, b: Bind) -> Term {
    let res = t
    match t {
        Atom(s) => {
            if s in b.single { res = b.single[s] }
        }
        Lst(items) => {
            let out: [Term] = []
            for x in items {
                let nm = atom_name(x)
                if is_seq_var(nm) and nm in b.seqs {
                    for y in b.seqs[nm] { out.append(y) }
                } else {
                    out.append(subst(x, b))
                }
            }
            res = Lst(out)
        }
    }
    return res
}

fn builtin(t: Term) -> Res {
    let items: [Term] = []
    match t {
        Atom(_) => {}
        Lst(xs) => { items = xs }
    }
    if len(items) != 3 { return Res(false, t, 0) }
    let head = atom_name(items[0])
    let sa = atom_name(items[1])
    let sb = atom_name(items[2])
    if not is_int(sa) or not is_int(sb) { return Res(false, t, 0) }
    let a = int_val(sa)
    let b = int_val(sb)
    if head == "+" and add_ok(a, b) { return Res(true, Atom(str(a + b)), 0) }
    if head == "-" and sub_ok(a, b) { return Res(true, Atom(str(a - b)), 0) }
    if head == "*" and mul_ok(a, b) { return Res(true, Atom(str(a * b)), 0) }
    if head == "<" {
        if a < b { return Res(true, Atom("true"), 0) }
        return Res(true, Atom("false"), 0)
    }
    return Res(false, t, 0)
}

fn apply_here(t: Term, st: State) -> Res {
    let bres = builtin(t)
    if bres.found { return bres }
    for r in st.rules {
        let bd = new_bind()
        if match_term(r.lhs, t, bd) {
            return Res(true, subst(r.rhs, bd), r.num)
        }
    }
    return Res(false, t, 0)
}

fn step_at(t: Term, st: State) -> Res {
    let here = apply_here(t, st)
    if here.found { return here }
    match t {
        Atom(_) => {}
        Lst(items) => {
            for i, x in enumerate(items) {
                let child = step_at(x, st)
                if child.found {
                    let out: [Term] = []
                    for j, y in enumerate(items) {
                        if j == i {
                            out.append(child.term)
                        } else {
                            out.append(y)
                        }
                    }
                    return Res(true, Lst(out), child.via)
                }
            }
        }
    }
    return Res(false, t, 0)
}

fn parse_fail_check_trailing(p: Parser) {
    if p.pos < len(p.toks) { fail("trailing input") }
}

fn cmd_rule(args: [str], st: State) {
    let p = Parser(args, 0)
    let l = parse_term(p)
    if p.pos >= len(p.toks) { fail("expected =>") }
    if p.toks[p.pos] != "=>" { fail("expected =>") }
    p.pos += 1
    let r = parse_term(p)
    parse_fail_check_trailing(p)
    if is_var(atom_name(l)) { fail("bad left side") }
    let lerr = bad_seq_pattern(l, false)
    if lerr != "" { fail("misplaced sequence variable " + lerr) }
    let rtop = atom_name(r)
    if is_seq_var(rtop) { fail("misplaced sequence variable " + rtop) }
    let lvars: [str] = []
    collect_vars(l, lvars)
    let rvars: [str] = []
    collect_vars(r, rvars)
    for v in rvars {
        if v not in lvars { fail("unbound variable " + v) }
    }
    st.counter += 1
    st.rules.append(Rule(st.counter, l, r))
    print("rule " + str(st.counter))
}

fn cmd_drop(args: [str], st: State) {
    let n = int(args[0])
    let found = false
    let kept: [Rule] = []
    for r in st.rules {
        if r.num == n {
            found = true
        } else {
            kept.append(r)
        }
    }
    if found {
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
        print(str(r.num) + ": " + term_str(r.lhs) + " => " + term_str(r.rhs))
    }
}

fn cmd_match(args: [str], st: State) {
    let p = Parser(args, 0)
    let pat = parse_term(p)
    let t = parse_term(p)
    parse_fail_check_trailing(p)
    let pe = bad_seq_pattern(pat, false)
    if pe != "" { fail("misplaced sequence variable " + pe) }
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    let bd = new_bind()
    if not match_term(pat, t, bd) {
        print("no match")
        return
    }
    let names: [str] = []
    for k, _ in bd.single.items() { names.append(k) }
    for k, _ in bd.seqs.items() { names.append(k) }
    let line = "match"
    for nm in sorted(names) {
        if nm in bd.single {
            line = line + " " + nm + "=" + term_str(bd.single[nm])
        } else {
            line = line + " " + nm + "=" + seq_str(bd.seqs[nm])
        }
    }
    print(line)
}

fn cmd_eval(args: [str], st: State, is_trace: bool) {
    let p = Parser(args, 0)
    let t = parse_term(p)
    parse_fail_check_trailing(p)
    let tv: [str] = []
    collect_vars(t, tv)
    if len(tv) > 0 { fail("variable in term " + tv[0]) }
    let cur = t
    let n = 0
    while true {
        let r = step_at(cur, st)
        if not r.found {
            print(str(n) + ": " + term_str(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        cur = r.term
        n += 1
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if is_trace {
            let what = "builtin"
            if r.via > 0 { what = "#" + str(r.via) }
            print(what + " " + term_str(cur))
        }
    }
}

fn run(cmd: str, args: [str], st: State) {
    for tok in args {
        if tok.startswith("?") and not valid_var(tok) {
            fail("bad variable " + tok)
        }
    }
    if cmd == "rule" {
        cmd_rule(args, st)
        return
    }
    if cmd == "drop" {
        cmd_drop(args, st)
        return
    }
    if cmd == "rules" {
        cmd_rules(st)
        return
    }
    if cmd == "match" {
        cmd_match(args, st)
        return
    }
    if cmd == "eval" {
        cmd_eval(args, st, false)
        return
    }
    if cmd == "trace" {
        cmd_eval(args, st, true)
        return
    }
}

fn main() {
    let st = new_state()
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            let cmd = toks[0]
            let args = toks[1:]
            try {
                run(cmd, args, st)
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```