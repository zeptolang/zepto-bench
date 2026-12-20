```zepto
struct Term { kind: int, text: str, kids: [Term] }

struct Rule { num: int, lhs: Term, rhs: Term }

struct State { rules: [Rule], counter: int }

struct Parser { toks: [str], pos: int }

struct Step { res: Term, label: str }

fn atom(s: str) -> Term {
    return Term(kind=0, text=s, kids=[])
}

fn make_atom(t: str) -> Term {
    if t.startswith("?*") {
        return Term(kind=3, text=t, kids=[])
    }
    if t.startswith("?") {
        return Term(kind=2, text=t, kids=[])
    }
    return atom(t)
}

fn tokenize(line: str) -> [str] {
    let toks: [str] = []
    let cur = ""
    for c in line {
        if c == "(" or c == ")" or c == " " or c == "\t" or c == "\r" {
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

fn parse_term(p: Parser) -> Term {
    if p.pos >= len(p.toks) {
        fail("unexpected end")
    }
    let t = p.toks[p.pos]
    if t == ")" {
        fail("unexpected )")
    }
    p.pos += 1
    if t == "(" {
        let kids: [Term] = []
        while true {
            if p.pos >= len(p.toks) {
                fail("unexpected end")
            }
            if p.toks[p.pos] == ")" {
                p.pos += 1
                break
            }
            kids.append(parse_term(p))
        }
        return Term(kind=1, text="", kids=kids)
    }
    return make_atom(t)
}

fn valid_name(s: str) -> bool {
    if len(s) == 0 {
        return false
    }
    for c in s {
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")) {
            return false
        }
    }
    return true
}

fn valid_var(t: str) -> bool {
    if t.startswith("?*") {
        return valid_name(t[2:])
    }
    return valid_name(t[1:])
}

fn is_int_atom(t: str) -> bool {
    if t == "0" {
        return true
    }
    let neg = t.startswith("-")
    let s = t
    if neg {
        s = t[1:]
    }
    if len(s) == 0 or len(s) > 19 {
        return false
    }
    if s[0] < "1" or s[0] > "9" {
        return false
    }
    for c in s {
        if c < "0" or c > "9" {
            return false
        }
    }
    if len(s) == 19 {
        let lim = "9223372036854775807"
        if neg {
            lim = "9223372036854775808"
        }
        if s > lim {
            return false
        }
    }
    return true
}

fn int_val(t: str) -> int {
    let neg = t.startswith("-")
    let v = 0
    for c in t {
        if c != "-" {
            let d = ord(c) - 48
            if neg {
                v = v * 10 - d
            } else {
                v = v * 10 + d
            }
        }
    }
    return v
}

fn show(t: Term) -> str {
    if t.kind == 1 {
        let parts: [str] = []
        for k in t.kids {
            parts.append(show(k))
        }
        return "(" + " ".join(parts) + ")"
    }
    return t.text
}

fn same(a: Term, b: Term) -> bool {
    if a.kind != b.kind {
        return false
    }
    if a.kind == 1 {
        return same_list(a.kids, b.kids)
    }
    return a.text == b.text
}

fn same_list(a: [Term], b: [Term]) -> bool {
    if len(a) != len(b) {
        return false
    }
    for i in range(len(a)) {
        if not same(a[i], b[i]) {
            return false
        }
    }
    return true
}

fn size(t: Term) -> int {
    if t.kind != 1 {
        return 1
    }
    let s = 1
    for k in t.kids {
        s += size(k)
    }
    return s
}

fn all_vars(t: Term, out: [str]) {
    if t.kind == 2 or t.kind == 3 {
        out.append(t.text)
    } elif t.kind == 1 {
        for k in t.kids {
            all_vars(k, out)
        }
    }
}

fn misplaced_in_pattern(t: Term) -> str? {
    if t.kind == 3 {
        return t.text
    }
    if t.kind == 1 {
        let n = len(t.kids)
        for i in range(n) {
            let k = t.kids[i]
            if k.kind == 3 and i == n - 1 {
                continue
            }
            let r = misplaced_in_pattern(k)
            if r != none {
                return r
            }
        }
    }
    return none
}

fn match_pat(p: Term, t: Term, singles: {str: Term}, seqs: {str: [Term]}) -> bool {
    if p.kind == 2 {
        if p.text in singles {
            return same(singles[p.text], t)
        }
        singles[p.text] = t
        return true
    }
    if p.kind == 0 {
        return t.kind == 0 and t.text == p.text
    }
    if p.kind == 3 {
        return false
    }
    if t.kind != 1 {
        return false
    }
    let n = len(p.kids)
    if n > 0 and p.kids[n - 1].kind == 3 {
        let k = n - 1
        if len(t.kids) < k {
            return false
        }
        for i in range(k) {
            if not match_pat(p.kids[i], t.kids[i], singles, seqs) {
                return false
            }
        }
        let rest = t.kids[k:]
        let sv = p.kids[k].text
        if sv in seqs {
            return same_list(seqs[sv], rest)
        }
        seqs[sv] = rest
        return true
    }
    if len(t.kids) != n {
        return false
    }
    for i in range(n) {
        if not match_pat(p.kids[i], t.kids[i], singles, seqs) {
            return false
        }
    }
    return true
}

fn subst(r: Term, singles: {str: Term}, seqs: {str: [Term]}) -> Term {
    if r.kind == 2 {
        return singles[r.text]
    }
    if r.kind != 1 {
        return r
    }
    let kids: [Term] = []
    for k in r.kids {
        if k.kind == 3 {
            for x in seqs[k.text] {
                kids.append(x)
            }
        } else {
            kids.append(subst(k, singles, seqs))
        }
    }
    return Term(kind=1, text="", kids=kids)
}

fn builtin(t: Term) -> Term? {
    if t.kind != 1 or len(t.kids) != 3 {
        return none
    }
    let op = t.kids[0]
    let a = t.kids[1]
    let b = t.kids[2]
    if op.kind != 0 or a.kind != 0 or b.kind != 0 {
        return none
    }
    if not (is_int_atom(a.text) and is_int_atom(b.text)) {
        return none
    }
    let x = int_val(a.text)
    let y = int_val(b.text)
    if op.text == "<" {
        if x < y {
            return atom("true")
        }
        return atom("false")
    }
    let r = big(0)
    if op.text == "+" {
        r = big(x) + big(y)
    } elif op.text == "-" {
        r = big(x) - big(y)
    } elif op.text == "*" {
        r = big(x) * big(y)
    } else {
        return none
    }
    let lo = big(-9223372036854775807) - big(1)
    let hi = big(9223372036854775807)
    if r < lo or r > hi {
        return none
    }
    return atom(str(int(r)))
}

fn try_root(t: Term, rules: [Rule]) -> Step? {
    let b = builtin(t)
    if b != none {
        return Step(res=b!, label="builtin")
    }
    for r in rules {
        let singles: {str: Term} = {}
        let seqs: {str: [Term]} = {}
        if match_pat(r.lhs, t, singles, seqs) {
            return Step(res=subst(r.rhs, singles, seqs), label="#" + str(r.num))
        }
    }
    return none
}

fn step_term(t: Term, rules: [Rule]) -> Step? {
    let s = try_root(t, rules)
    if s != none {
        return s
    }
    if t.kind == 1 {
        for i in range(len(t.kids)) {
            let s2 = step_term(t.kids[i], rules)
            if s2 != none {
                let found = s2!
                let kids: [Term] = []
                for j in range(len(t.kids)) {
                    if j == i {
                        kids.append(found.res)
                    } else {
                        kids.append(t.kids[j])
                    }
                }
                return Step(res=Term(kind=1, text="", kids=kids), label=found.label)
            }
        }
    }
    return none
}

fn cmd_rule(args: [str], st: State) {
    let p = Parser(toks=args, pos=0)
    let lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>" {
        fail("expected =>")
    }
    p.pos += 1
    let rhs = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    if lhs.kind == 2 or lhs.kind == 3 {
        fail("bad left side")
    }
    let m = misplaced_in_pattern(lhs)
    if m != none {
        fail("misplaced sequence variable " + m!)
    }
    if rhs.kind == 3 {
        fail("misplaced sequence variable " + rhs.text)
    }
    let lv: [str] = []
    all_vars(lhs, lv)
    let rv: [str] = []
    all_vars(rhs, rv)
    for v in rv {
        if not (v in lv) {
            fail("unbound variable " + v)
        }
    }
    let num = st.counter
    st.rules.append(Rule(num=num, lhs=lhs, rhs=rhs))
    st.counter = num + 1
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
    if not found {
        print("error: no rule " + str(n))
        return
    }
    st.rules = [r for r in st.rules if r.num != n]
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
    let p = Parser(toks=args, pos=0)
    let pat = parse_term(p)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let m = misplaced_in_pattern(pat)
    if m != none {
        fail("misplaced sequence variable " + m!)
    }
    let tv: [str] = []
    all_vars(t, tv)
    if len(tv) > 0 {
        fail("variable in term " + tv[0])
    }
    let singles: {str: Term} = {}
    let seqs: {str: [Term]} = {}
    if not match_pat(pat, t, singles, seqs) {
        print("no match")
        return
    }
    let vs: [str] = []
    all_vars(pat, vs)
    let names: [str] = []
    for v in vs {
        if not (v in names) {
            names.append(v)
        }
    }
    let out = "match"
    for v in sorted(names) {
        if v.startswith("?*") {
            let parts: [str] = []
            for x in seqs[v] {
                parts.append(show(x))
            }
            out += " " + v + "=[" + " ".join(parts) + "]"
        } else {
            out += " " + v + "=" + show(singles[v])
        }
    }
    print(out)
}

fn cmd_eval(args: [str], st: State, tracing: bool) {
    let p = Parser(toks=args, pos=0)
    let t = parse_term(p)
    if p.pos < len(args) {
        fail("trailing input")
    }
    let tv: [str] = []
    all_vars(t, tv)
    if len(tv) > 0 {
        fail("variable in term " + tv[0])
    }
    let cur = t
    let n = 0
    while true {
        let s = step_term(cur, st.rules)
        if s == none {
            print(str(n) + ": " + show(cur))
            return
        }
        if n == 300 {
            print("no normal form after 300 steps")
            return
        }
        let nxt = s!
        cur = nxt.res
        n += 1
        if size(cur) > 1000 {
            print("too large after " + str(n) + " steps")
            return
        }
        if tracing {
            print(nxt.label + " " + show(cur))
        }
    }
}

fn run_command(toks: [str], st: State) {
    let cmd = toks[0]
    let args = toks[1:]
    for a in args {
        if a.startswith("?") and not valid_var(a) {
            fail("bad variable " + a)
        }
    }
    if cmd == "rule" {
        cmd_rule(args, st)
    } elif cmd == "drop" {
        cmd_drop(args, st)
    } elif cmd == "rules" {
        cmd_rules(st)
    } elif cmd == "match" {
        cmd_match(args)
    } elif cmd == "eval" {
        cmd_eval(args, st, false)
    } elif cmd == "trace" {
        cmd_eval(args, st, true)
    }
}

fn main() {
    let st = State(rules=[], counter=1)
    for line in read_lines() {
        let toks = tokenize(line)
        if len(toks) == 0 {
            continue
        }
        try {
            run_command(toks, st)
        } catch e {
            print("error: " + e)
        }
    }
}
```