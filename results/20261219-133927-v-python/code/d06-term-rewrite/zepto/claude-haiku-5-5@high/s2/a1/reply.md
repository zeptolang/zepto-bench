```zepto
class Term:
    atom: bool
    text: str
    items: list[Term]

class Rule:
    num: int
    lhs: Term
    rhs: Term

class State:
    rules: list[Rule]
    next_num: int

class Parser:
    toks: list[str]
    pos: int

def is_var(text: str) -> bool:
    return len(text) > 0 and text[0] == "?"

def is_seq(text: str) -> bool:
    return len(text) >= 2 and text[0] == "?" and text[1] == "*"

def is_seq_term(t: Term) -> bool:
    return t.atom and is_seq(t.text)

def name_body_ok(s: str) -> bool:
    if len(s) == 0:
        return False
    for ch in s:
        c = ord(ch)
        if not ((c >= 97 and c <= 122) or (c >= 48 and c <= 57)):
            return False
    return True

def valid_var(text: str) -> bool:
    if len(text) >= 2 and text[1] == "*":
        return name_body_ok(text[2:])
    return name_body_ok(text[1:])

def check_bad_vars(args: list[str]):
    for tok in args:
        if is_var(tok) and not valid_var(tok):
            fail("bad variable " + tok)

def is_int(s: str) -> bool:
    if s == "0":
        return True
    i = 0
    if s[0] == "-":
        i = 1
    if i >= len(s):
        return False
    c = ord(s[i])
    if c < 49 or c > 57:
        return False
    for j in range(i, len(s)):
        d = ord(s[j])
        if d < 48 or d > 57:
            return False
    nd = len(s) - i
    if nd > 19:
        return False
    if nd == 19:
        lim = "9223372036854775807"
        if i == 1:
            lim = "9223372036854775808"
        if s[i:] > lim:
            return False
    return True

def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for ch in line:
        if ch == " " or ch == "\r" or ch == "\t":
            if cur != "":
                toks.append(cur)
                cur = ""
        elif ch == "(" or ch == ")":
            if cur != "":
                toks.append(cur)
                cur = ""
            toks.append(ch)
        else:
            cur += ch
    if cur != "":
        toks.append(cur)
    return toks

def parse_term(p: Parser) -> Term:
    if p.pos >= len(p.toks):
        fail("unexpected end")
    t = p.toks[p.pos]
    if t == ")":
        fail("unexpected )")
    p.pos += 1
    if t == "(":
        items: list[Term] = []
        while True:
            if p.pos >= len(p.toks):
                fail("unexpected end")
            if p.toks[p.pos] == ")":
                p.pos += 1
                break
            items.append(parse_term(p))
        return Term(atom=False, text="", items=items)
    return Term(atom=True, text=t, items=[])

def show(t: Term) -> str:
    if t.atom:
        return t.text
    s = "("
    for i in range(len(t.items)):
        if i > 0:
            s += " "
        s += show(t.items[i])
    return s + ")"

def join_terms(xs: list[Term]) -> str:
    s = ""
    for i in range(len(xs)):
        if i > 0:
            s += " "
        s += show(xs[i])
    return s

def size(t: Term) -> int:
    if t.atom:
        return 1
    n = 1
    for it in t.items:
        n += size(it)
    return n

def term_eq(a: Term, b: Term) -> bool:
    if a.atom != b.atom:
        return False
    if a.atom:
        return a.text == b.text
    if len(a.items) != len(b.items):
        return False
    for i in range(len(a.items)):
        if not term_eq(a.items[i], b.items[i]):
            return False
    return True

def seq_eq(a: list[Term], b: list[Term]) -> bool:
    if len(a) != len(b):
        return False
    for i in range(len(a)):
        if not term_eq(a[i], b[i]):
            return False
    return True

def match_pat(pat: Term, t: Term, sg: dict[str, Term], sq: dict[str, list[Term]]) -> bool:
    if pat.atom:
        if is_var(pat.text):
            if is_seq(pat.text):
                return False
            if pat.text in sg:
                return term_eq(sg[pat.text], t)
            sg[pat.text] = t
            return True
        return t.atom and t.text == pat.text
    if t.atom:
        return False
    n = len(pat.items)
    if n > 0 and is_seq_term(pat.items[n - 1]):
        k = n - 1
        if len(t.items) < k:
            return False
        for i in range(k):
            if not match_pat(pat.items[i], t.items[i], sg, sq):
                return False
        rest = t.items[k:]
        nm = pat.items[n - 1].text
        if nm in sq:
            return seq_eq(sq[nm], rest)
        sq[nm] = rest
        return True
    if len(t.items) != n:
        return False
    for i in range(n):
        if not match_pat(pat.items[i], t.items[i], sg, sq):
            return False
    return True

def build(r: Term, sg: dict[str, Term], sq: dict[str, list[Term]]) -> Term:
    if r.atom:
        if is_var(r.text):
            return sg[r.text]
        return r
    items: list[Term] = []
    for it in r.items:
        if is_seq_term(it):
            for x in sq[it.text]:
                items.append(x)
        else:
            items.append(build(it, sg, sq))
    return Term(atom=False, text="", items=items)

def fits_add(a: int, b: int) -> bool:
    if b >= 0:
        return a <= 9223372036854775807 - b
    if a >= 0:
        return True
    return b >= -9223372036854775807 - 1 - a

def fits_sub(a: int, b: int) -> bool:
    if b <= 0:
        return a <= 9223372036854775807 + b
    return a >= -9223372036854775807 - 1 + b

def fits_mul(a: int, b: int) -> bool:
    if a == 0 or b == 0:
        return True
    lo = -9223372036854775807 - 1
    if a == lo or b == lo:
        other = a
        if a == lo:
            other = b
        return other == 1
    x = a
    if x < 0:
        x = -x
    y = b
    if y < 0:
        y = -y
    negative = False
    if (a < 0) != (b < 0):
        negative = True
    q = 9223372036854775807 // y
    if not negative:
        return x <= q
    r = 9223372036854775807 % y
    if r + 1 == y:
        return x - 1 <= q
    return x <= q

def builtin(t: Term) -> Term | None:
    if t.atom:
        return None
    if len(t.items) != 3:
        return None
    h = t.items[0]
    a = t.items[1]
    b = t.items[2]
    if not h.atom or not a.atom or not b.atom:
        return None
    if not is_int(a.text) or not is_int(b.text):
        return None
    x = int(a.text)
    y = int(b.text)
    if h.text == "+":
        if fits_add(x, y):
            return Term(atom=True, text=str(x + y), items=[])
        return None
    if h.text == "-":
        if fits_sub(x, y):
            return Term(atom=True, text=str(x - y), items=[])
        return None
    if h.text == "*":
        if fits_mul(x, y):
            return Term(atom=True, text=str(x * y), items=[])
        return None
    if h.text == "<":
        word = "false"
        if x < y:
            word = "true"
        return Term(atom=True, text=word, items=[])
    return None

def step(t: Term, rules: list[Rule], lab: list[str]) -> Term | None:
    b = builtin(t)
    if b is not None:
        lab[0] = "builtin"
        return b
    for r in rules:
        sg: dict[str, Term] = {}
        sq: dict[str, list[Term]] = {}
        if match_pat(r.lhs, t, sg, sq):
            lab[0] = "#" + str(r.num)
            return build(r.rhs, sg, sq)
    if t.atom:
        return None
    for i in range(len(t.items)):
        s = step(t.items[i], rules, lab)
        if s is not None:
            items: list[Term] = []
            for j in range(len(t.items)):
                if j == i:
                    items.append(s)
                else:
                    items.append(t.items[j])
            return Term(atom=False, text="", items=items)
    return None

def run(t0: Term, rules: list[Rule], tracing: bool):
    cur = t0
    n = 0
    lab: list[str] = [""]
    while True:
        r = step(cur, rules, lab)
        if r is None:
            print(f"{n}: {show(cur)}")
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        n += 1
        if size(r) > 1000:
            print(f"too large after {n} steps")
            return
        if tracing:
            print(f"{lab[0]} {show(r)}")
        cur = r

def find_bad_seq(t: Term, anywhere: bool) -> str:
    if t.atom:
        if is_seq(t.text):
            return t.text
        return ""
    n = len(t.items)
    for i in range(n):
        it = t.items[i]
        if is_seq_term(it):
            if anywhere or i == n - 1:
                continue
            return it.text
        bad = find_bad_seq(it, anywhere)
        if bad != "":
            return bad
    return ""

def collect_vars(t: Term, names: list[str]):
    if t.atom:
        if is_var(t.text) and not (t.text in names):
            names.append(t.text)
        return
    for it in t.items:
        collect_vars(it, names)

def first_unbound(t: Term, names: list[str]) -> str:
    if t.atom:
        if is_var(t.text) and not (t.text in names):
            return t.text
        return ""
    for it in t.items:
        r = first_unbound(it, names)
        if r != "":
            return r
    return ""

def first_var(t: Term) -> str:
    if t.atom:
        if is_var(t.text):
            return t.text
        return ""
    for it in t.items:
        r = first_var(it)
        if r != "":
            return r
    return ""

def cmd_rule(args: list[str], st: State):
    check_bad_vars(args)
    p = Parser(toks=args, pos=0)
    lhs = parse_term(p)
    if p.pos >= len(p.toks) or p.toks[p.pos] != "=>":
        fail("expected =>")
    p.pos += 1
    rhs = parse_term(p)
    if p.pos < len(p.toks):
        fail("trailing input")
    if lhs.atom and is_var(lhs.text):
        fail("bad left side")
    bad = find_bad_seq(lhs, False)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    bad = find_bad_seq(rhs, True)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    names: list[str] = []
    collect_vars(lhs, names)
    ub = first_unbound(rhs, names)
    if ub != "":
        fail("unbound variable " + ub)
    st.rules.append(Rule(num=st.next_num, lhs=lhs, rhs=rhs))
    print(f"rule {st.next_num}")
    st.next_num += 1

def cmd_drop(args: list[str], st: State):
    n = int(args[0])
    idx = -1
    for i in range(len(st.rules)):
        if st.rules[i].num == n:
            idx = i
    if idx < 0:
        print(f"error: no rule {n}")
        return
    st.rules.pop(idx)
    print(f"dropped {n}")

def cmd_rules(st: State):
    if len(st.rules) == 0:
        print("no rules")
        return
    for r in st.rules:
        print(f"{r.num}: {show(r.lhs)} => {show(r.rhs)}")

def cmd_match(args: list[str]):
    check_bad_vars(args)
    p = Parser(toks=args, pos=0)
    pat = parse_term(p)
    t = parse_term(p)
    if p.pos < len(p.toks):
        fail("trailing input")
    bad = find_bad_seq(pat, False)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    v = first_var(t)
    if v != "":
        fail("variable in term " + v)
    sg: dict[str, Term] = {}
    sq: dict[str, list[Term]] = {}
    if not match_pat(pat, t, sg, sq):
        print("no match")
        return
    names: list[str] = []
    collect_vars(pat, names)
    names.sort()
    line = "match"
    for nm in names:
        if is_seq(nm):
            line += " " + nm + "=[" + join_terms(sq[nm]) + "]"
        else:
            line += " " + nm + "=" + show(sg[nm])
    print(line)

def cmd_eval(args: list[str], st: State, tracing: bool):
    check_bad_vars(args)
    p = Parser(toks=args, pos=0)
    t = parse_term(p)
    if p.pos < len(p.toks):
        fail("trailing input")
    v = first_var(t)
    if v != "":
        fail("variable in term " + v)
    run(t, st.rules, tracing)

def main():
    st = State(rules=[], next_num=1)
    for line in read_lines():
        toks = tokenize(line)
        if len(toks) > 0:
            cmd = toks[0]
            args = toks[1:]
            try:
                if cmd == "rule":
                    cmd_rule(args, st)
                elif cmd == "drop":
                    cmd_drop(args, st)
                elif cmd == "rules":
                    cmd_rules(st)
                elif cmd == "match":
                    cmd_match(args)
                elif cmd == "eval":
                    cmd_eval(args, st, False)
                elif cmd == "trace":
                    cmd_eval(args, st, True)
            except e:
                print(f"error: {e}")
```