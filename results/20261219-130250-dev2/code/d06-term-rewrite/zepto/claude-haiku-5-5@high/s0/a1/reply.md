```zepto
struct Parser { toks: [str], pos: int }

enum Term {
    TAtom(s: str)
    TList(items: [Term])
}

struct Rule { num: int, lhs: Term, rhs: Term }

struct Res { ok: bool, term: Term, label: str }

struct State { rules: [Rule], next: int }

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" {
            if cur != "" {
                toks.append(cur)
                cur = ""
            }
            toks.append(c)
        } elif c == " " or c == "\t" or c == "\r" {
            if cur != "" {
                toks.append(cur)
                cur = ""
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

fn valid_var(a: str) -> bool {
    let name = a[1:]
    if a.startswith("?*") {
        name = a[2:]
    }
    if len(name) == 0 {
        return false
    }
    for c in name {
        if not (c in "abcdefghijklmnopqrstuvwxyz0123456789") {
            return false
        }
    }
    return true
}

fn check_vars(args: [str]) {
    for a in args {
        if a.startswith("?") and not valid_var(a) {
            fail("bad variable " + a)
        }
    }
}

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) {
        fail("unexpected end")
    }
    let t = p.toks[p.pos]
    if t == ")" {
        fail("unexpected )")
    }
    p.pos = p.pos + 1
    if t != "(" {
        return TAtom(t)
    }
    let items: [Term] = []
    while true {
        if p.pos >= len(p.toks) {
            fail("unexpected end")
        }
        if p.toks[p.pos] == ")" {
            p.pos = p.pos + 1
            break
        }
        items.append(parse_term(p))
    }
    return TList(items)
}

fn items_of(t: Term) -> [Term] {
    let out: [Term] = []
    match t {
        TAtom(_) => { out = [] }
        TList(items) => { out = items }
    }
    return out
}

fn atom_text(t: Term) -> str {
    return match t {
        TAtom(s) => s
        TList(_) => ""
    }
}

fn show_items(items: [Term]) -> str {
    let parts: [str] = []
    for it in items {
        parts.append(show(it))
    }
    return " ".join(parts)
}

fn show(t: Term) -> str {
    return match t {
        TAtom(s) => s
        TList(items) => "(" + show_items(items) + ")"
    }
}

fn size(t: Term) -> int {
    let n = 1
    for it in items_of(t) {
        n = n + size(it)
    }
    return n
}

fn is_var_atom(t: Term) -> bool {
    let s = atom_text(t)
    return s.startswith("?")
}

fn find_var(t: Term) -> str {
    let s = atom_text(t)
    if s.startswith("?") {
        return s
    }
    for it in items_of(t) {
        let v = find_var(it)
        if v != "" {
            return v
        }
    }
    return ""
}

fn collect_vars(t: Term, vs: {str}) {
    let s = atom_text(t)
    if s.startswith("?") {
        vs.add(s)
    }
    for it in items_of(t) {
        collect_vars(it, vs)
    }
}

fn first_unbound(t: Term, lv: {str}) -> str {
    let s = atom_text(t)
    if s.startswith("?") and not (s in lv) {
        return s
    }
    for it in items_of(t) {
        let u = first_unbound(it, lv)
        if u != "" {
            return u
        }
    }
    return ""
}

fn find_misplaced(t: Term, ok: bool, rhs: bool) -> str {
    let s = atom_text(t)
    if s.startswith("?*") and not ok {
        return s
    }
    let items = items_of(t)
    let n = len(items)
    for i in range(n) {
        let m = find_misplaced(items[i], rhs or i == n - 1, rhs)
        if m != "" {
            return m
        }
    }
    return ""
}

fn valid_int(s: str) -> bool {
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
    if not (body[0] in "123456789") {
        return false
    }
    for c in body {
        if not (c in "0123456789") {
            return false
        }
    }
    if len(body) < 19 {
        return true
    }
    if len(body) > 19 {
        return false
    }
    if neg {
        return body <= "9223372036854775808"
    }
    return body <= "9223372036854775807"
}

fn match_atom(s: str, t: Term, sv: {str: Term}) -> bool {
    if s.startswith("?") {
        if s in sv {
            return show(sv[s]) == show(t)
        }
        sv[s] = t
        return true
    }
    return match t {
        TAtom(u) => s == u
        TList(_) => false
    }
}

fn seq_name(ps: [Term]) -> str {
    if len(ps) == 0 {
        return ""
    }
    let s = atom_text(ps[len(ps) - 1])
    if s.startswith("?*") {
        return s
    }
    return ""
}

fn match_seq(ps: [Term], ts: [Term], sv: {str: Term}, qv: {str: [Term]}) -> bool {
    let sname = seq_name(ps)
    if sname != "" {
        let k = len(ps) - 1
        if len(ts) < k {
            return false
        }
        for i in range(k) {
            if not match_pat(ps[i], ts[i], sv, qv) {
                return false
            }
        }
        let rest: [Term] = []
        for i in range(k, len(ts)) {
            rest.append(ts[i])
        }
        if sname in qv {
            return show_items(qv[sname]) == show_items(rest)
        }
        qv[sname] = rest
        return true
    }
    if len(ps) != len(ts) {
        return false
    }
    for i in range(len(ps)) {
        if not match_pat(ps[i], ts[i], sv, qv) {
            return false
        }
    }
    return true
}

fn match_list_term(ps: [Term], t: Term, sv: {str: Term}, qv: {str: [Term]}) -> bool {
    return match t {
        TAtom(_) => false
        TList(ts) => match_seq(ps, ts, sv, qv)
    }
}

fn match_pat(p: Term, t: Term, sv: {str: Term}, qv: {str: [Term]}) -> bool {
    return match p {
        TAtom(s) => match_atom(s, t, sv)
        TList(ps) => match_list_term(ps, t, sv, qv)
    }
}

fn inst_atom(s: str, sv: {str: Term}) -> Term {
    if s.startswith("?") {
        return sv[s]
    }
    return TAtom(s)
}

fn inst_items(items: [Term], sv: {str: Term}, qv: {str: [Term]}) -> [Term] {
    let out: [Term] = []
    for it in items {
        let s = atom_text(it)
        if s.startswith("?*") {
            for x in qv[s] {
                out.append(x)
            }
        } elif s.startswith("?") {
            out.append(sv[s])
        } else {
            out.append(inst(it, sv, qv))
        }
    }
    return out
}

fn inst(r: Term, sv: {str: Term}, qv: {str: [Term]}) -> Term {
    return match r {
        TAtom(s) => inst_atom(s, sv)
        TList(items) => TList(inst_items(items, sv, qv))
    }
}

fn builtin(t: Term) -> Res {
    let items = items_of(t)
    if len(items) != 3 {
        return Res(false, t, "")
    }
    let op = atom_text(items[0])
    let a = atom_text(items[1])
    let b = atom_text(items[2])
    if not (valid_int(a) and valid_int(b)) {
        return Res(false, t, "")
    }
    if op == "<" {
        if int(a) < int(b) {
            return Res(true, TAtom("true"), "builtin")
        }
        return Res(true, TAtom("false"), "builtin")
    }
    if op == "+" or op == "-" or op == "*" {
        let x = big(int(a))
        let y = big(int(b))
        let r = big(0)
        if op == "+" {
            r = x + y
        } elif op == "-" {
            r = x - y
        } else {
            r = x * y
        }
        let lo = big(-9223372036854775807) - 1
        let hi = big(9223372036854775807)
        if r >= lo and r <= hi {
            return Res(true, TAtom(str(r)), "builtin")
        }
    }
    return Res(false, t, "")
}

fn apply_here(t: Term, rules: [Rule]) -> Res {
    let b = builtin(t)
    if b.ok {
        return b
    }
    for r in rules {
        let sv: {str: Term} = {}
        let qv: {str: [Term]} = {}
        if match_pat(r.lhs, t, sv, qv) {
            return Res(true, inst(r.rhs, sv, qv), "#" + str(r.num))
        }
    }
    return Res(false, t, "")
}

fn step_term(t: Term, rules: [Rule]) -> Res {
    let r = apply_here(t, rules)
    if r.ok {
        return r
    }
    let items = items_of(t)
    for i in range(len(items)) {
        let sub = step_term(items[i], rules)
        if sub.ok {
            let ni: [Term] = []
            for j in range(len(items)) {
                if j == i {
                    ni.append(sub.term)
                } else {
                    ni.append(items[j])
                }
            }
            return Res(true, TList(ni), sub.label)
        }
    }
    return Res(false, t, "")
}

fn run_steps(t: Term, rules: [Rule], tr: bool) {
    let cur = t
    let n = 0
    while true {
        let r = step_term(cur, rules)
        if not r.ok {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        cur = r.term
        n = n + 1
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tr {
            print(r.label + " " + show(cur))
        }
    }
}

fn cmd_rule(args: [str], st: State) {
    let p = Parser(args, 0)
    let l = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" {
        fail("expected =>")
    }
    p.pos = p.pos + 1
    let r = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    if is_var_atom(l) {
        fail("bad left side")
    }
    let m = find_misplaced(l, false, false)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    m = find_misplaced(r, false, true)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let lv: {str} = set()
    collect_vars(l, lv)
    let u = first_unbound(r, lv)
    if u != "" {
        fail("unbound variable " + u)
    }
    st.rules.append(Rule(st.next, l, r))
    print("rule " + str(st.next))
    st.next = st.next + 1
}

fn cmd_drop(args: [str], st: State) {
    let n = int(args[0])
    let idx = -1
    for i in range(len(st.rules)) {
        if st.rules[i].num == n {
            idx = i
        }
    }
    if idx < 0 {
        print("error: no rule " + str(n))
        return
    }
    st.rules.pop(idx)
    print("dropped " + str(n))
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

fn cmd_match(args: [str]) {
    let p = Parser(args, 0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let m = find_misplaced(pat, false, false)
    if m != "" {
        fail("misplaced sequence variable " + m)
    }
    let v = find_var(t)
    if v != "" {
        fail("variable in term " + v)
    }
    let sv: {str: Term} = {}
    let qv: {str: [Term]} = {}
    if not match_pat(pat, t, sv, qv) {
        print("no match")
        return
    }
    let names: [str] = []
    for k in sv.keys() {
        names.append(k)
    }
    for k in qv.keys() {
        names.append(k)
    }
    names.sort()
    let line = "match"
    for nm in names {
        if nm.startswith("?*") {
            line = line + " " + nm + "=[" + show_items(qv[nm]) + "]"
        } else {
            line = line + " " + nm + "=" + show(sv[nm])
        }
    }
    print(line)
}

fn cmd_eval(args: [str], rules: [Rule], tr: bool) {
    let p = Parser(args, 0)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let v = find_var(t)
    if v != "" {
        fail("variable in term " + v)
    }
    run_steps(t, rules, tr)
}

fn dispatch(toks: [str], st: State) {
    let cmd = toks[0]
    let args: [str] = []
    for i in range(1, len(toks)) {
        args.append(toks[i])
    }
    check_vars(args)
    if cmd == "rule" {
        cmd_rule(args, st)
    } elif cmd == "drop" {
        cmd_drop(args, st)
    } elif cmd == "rules" {
        cmd_rules(st)
    } elif cmd == "match" {
        cmd_match(args)
    } elif cmd == "eval" {
        cmd_eval(args, st.rules, false)
    } elif cmd == "trace" {
        cmd_eval(args, st.rules, true)
    }
}

fn main() {
    let rs: [Rule] = []
    let st = State(rs, 1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) > 0 {
            try {
                dispatch(toks, st)
            } catch e {
                print("error: " + e)
            }
        }
    }
}
```