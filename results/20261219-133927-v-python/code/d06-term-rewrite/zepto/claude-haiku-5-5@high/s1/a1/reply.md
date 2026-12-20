```zepto
MAX = 9223372036854775807
MIN = -9223372036854775807 - 1


class Term:
    kind: int
    text: str
    items: list[Term]


class Rule:
    num: int
    lhs: Term
    rhs: Term


class State:
    rules: list[Rule]
    next_num: int


class Step:
    term: Term
    what: str


class Parser:
    toks: list[str]
    pos: int


def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for c in line:
        if c == " " or c == "\r" or c == "\t":
            if cur != "":
                toks.append(cur)
                cur = ""
        elif c == "(" or c == ")":
            if cur != "":
                toks.append(cur)
                cur = ""
            toks.append(c)
        else:
            cur = cur + c
    if cur != "":
        toks.append(cur)
    return toks


def parse_term(p: Parser) -> Term:
    if p.pos >= len(p.toks):
        fail("unexpected end")
    tok = p.toks[p.pos]
    if tok == ")":
        fail("unexpected )")
    p.pos += 1
    if tok != "(":
        return Term(0, tok, [])
    items: list[Term] = []
    while p.pos < len(p.toks) and p.toks[p.pos] != ")":
        items.append(parse_term(p))
    if p.pos >= len(p.toks):
        fail("unexpected end")
    p.pos += 1
    return Term(1, "", items)


def show(t: Term) -> str:
    if t.kind == 0:
        return t.text
    parts: list[str] = []
    for x in t.items:
        parts.append(show(x))
    return "(" + " ".join(parts) + ")"


def size(t: Term) -> int:
    if t.kind == 0:
        return 1
    s = 1
    for x in t.items:
        s += size(x)
    return s


def is_var(s: str) -> bool:
    return s[0] == "?"


def is_seq(s: str) -> bool:
    return len(s) >= 2 and s[0] == "?" and s[1] == "*"


def is_var_term(t: Term) -> bool:
    return t.kind == 0 and is_var(t.text)


def is_seq_term(t: Term) -> bool:
    return t.kind == 0 and is_seq(t.text)


def valid_var(s: str) -> bool:
    if len(s) >= 2 and s[1] == "*":
        body = s[2:]
    else:
        body = s[1:]
    if len(body) == 0:
        return False
    for c in body:
        o = ord(c)
        if not ((o >= 97 and o <= 122) or (o >= 48 and o <= 57)):
            return False
    return True


def check_vars(args: list[str]):
    for tok in args:
        if tok[0] == "?" and not valid_var(tok):
            fail("bad variable " + tok)


def collect_vars(t: Term, out: list[str]):
    if t.kind == 0:
        if is_var(t.text):
            out.append(t.text)
    else:
        for x in t.items:
            collect_vars(x, out)


def first_bad_seq(t: Term, is_r: bool) -> str:
    if t.kind == 0:
        return ""
    n = len(t.items)
    for i in range(n):
        x = t.items[i]
        if is_seq_term(x):
            if not is_r and i != n - 1:
                return x.text
        else:
            bad = first_bad_seq(x, is_r)
            if bad != "":
                return bad
    return ""


def term_eq(a: Term, b: Term) -> bool:
    if a.kind != b.kind:
        return False
    if a.kind == 0:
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


def match_pat(p: Term, t: Term, sg: dict[str, Term], sq: dict[str, list[Term]]) -> bool:
    if p.kind == 0:
        if is_var(p.text):
            if p.text in sg:
                return term_eq(sg[p.text], t)
            sg[p.text] = t
            return True
        return t.kind == 0 and t.text == p.text
    if t.kind == 0:
        return False
    n = len(p.items)
    if n > 0 and is_seq_term(p.items[n - 1]):
        k = n - 1
        if len(t.items) < k:
            return False
        for i in range(k):
            if not match_pat(p.items[i], t.items[i], sg, sq):
                return False
        rest: list[Term] = []
        for j in range(k, len(t.items)):
            rest.append(t.items[j])
        name = p.items[n - 1].text
        if name in sq:
            return seq_eq(sq[name], rest)
        sq[name] = rest
        return True
    if n != len(t.items):
        return False
    for i in range(n):
        if not match_pat(p.items[i], t.items[i], sg, sq):
            return False
    return True


def inst(p: Term, sg: dict[str, Term], sq: dict[str, list[Term]]) -> Term:
    if p.kind == 0:
        if is_var(p.text):
            return sg[p.text]
        return p
    items: list[Term] = []
    for x in p.items:
        if is_seq_term(x):
            for y in sq[x.text]:
                items.append(y)
        else:
            items.append(inst(x, sg, sq))
    return Term(1, "", items)


def atom_int(s: str) -> int | None:
    if s == "0":
        return 0
    neg = False
    d = s
    if s[0] == "-":
        neg = True
        d = s[1:]
    n = len(d)
    if n == 0 or n > 19:
        return None
    o0 = ord(d[0])
    if o0 < 49 or o0 > 57:
        return None
    for c in d:
        o = ord(c)
        if o < 48 or o > 57:
            return None
    if n == 19:
        if neg:
            if d > "9223372036854775808":
                return None
        else:
            if d > "9223372036854775807":
                return None
    v = 0
    for c in d:
        v = v * 10 - (ord(c) - 48)
    if neg:
        return v
    return -v


def as_int(t: Term) -> int | None:
    if t.kind != 0:
        return None
    return atom_int(t.text)


def add_ok(a: int, b: int) -> bool:
    if b > 0:
        return a <= MAX - b
    return a >= MIN - b


def sub_ok(a: int, b: int) -> bool:
    if b >= 0:
        return a >= MIN + b
    return a <= MAX + b


def mul_ok(a: int, b: int) -> bool:
    if a == 0 or b == 0:
        return True
    if a == MIN:
        return b == 1
    if b == MIN:
        return a == 1
    ma = a
    if ma < 0:
        ma = -ma
    mb = b
    if mb < 0:
        mb = -mb
    neg = (a < 0) != (b < 0)
    q = MAX // mb
    if ma <= q:
        return True
    if neg and ma == q + 1 and MAX % mb == mb - 1:
        return True
    return False


def builtin(items: list[Term]) -> Term | None:
    if len(items) != 3:
        return None
    op = items[0]
    if op.kind != 0:
        return None
    a = as_int(items[1])
    if a is None:
        return None
    b = as_int(items[2])
    if b is None:
        return None
    if op.text == "+":
        if add_ok(a, b):
            return Term(0, f"{a + b}", [])
        return None
    if op.text == "-":
        if sub_ok(a, b):
            return Term(0, f"{a - b}", [])
        return None
    if op.text == "*":
        if mul_ok(a, b):
            return Term(0, f"{a * b}", [])
        return None
    if op.text == "<":
        if a < b:
            return Term(0, "true", [])
        return Term(0, "false", [])
    return None


def apply_here(t: Term, rules: list[Rule]) -> Step | None:
    if t.kind == 1:
        b = builtin(t.items)
        if b is not None:
            return Step(b, "builtin")
    for r in rules:
        sg: dict[str, Term] = {}
        sq: dict[str, list[Term]] = {}
        if match_pat(r.lhs, t, sg, sq):
            return Step(inst(r.rhs, sg, sq), f"#{r.num}")
    return None


def step_term(t: Term, rules: list[Rule]) -> Step | None:
    here = apply_here(t, rules)
    if here is not None:
        return here
    if t.kind == 1:
        n = len(t.items)
        for i in range(n):
            sub = step_term(t.items[i], rules)
            if sub is not None:
                nitems: list[Term] = []
                for j in range(n):
                    if j == i:
                        nitems.append(sub.term)
                    else:
                        nitems.append(t.items[j])
                return Step(Term(1, "", nitems), sub.what)
    return None


def run_eval(st: State, t0: Term, trace_on: bool):
    cur = t0
    n = 0
    while True:
        r = step_term(cur, st.rules)
        if r is None:
            print(f"{n}: {show(cur)}")
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        n += 1
        if size(r.term) > 1000:
            print(f"too large after {n} steps")
            return
        if trace_on:
            print(f"{r.what} {show(r.term)}")
        cur = r.term


def do_rule(st: State, args: list[str]):
    p = Parser(args, 0)
    lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>":
        fail("expected =>")
    p.pos += 1
    rhs = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    if is_var_term(lhs):
        fail("bad left side")
    bad = first_bad_seq(lhs, False)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    if is_seq_term(rhs):
        fail("misplaced sequence variable " + rhs.text)
    bad = first_bad_seq(rhs, True)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    lv: list[str] = []
    collect_vars(lhs, lv)
    rv: list[str] = []
    collect_vars(rhs, rv)
    for v in rv:
        if v not in lv:
            fail("unbound variable " + v)
    num = st.next_num
    st.next_num += 1
    st.rules.append(Rule(num, lhs, rhs))
    print(f"rule {num}")


def do_drop(st: State, args: list[str]):
    k = atom_int(args[0])
    if k is None:
        print(f"error: no rule {args[0]}")
        return
    found = False
    for r in st.rules:
        if r.num == k:
            found = True
    if not found:
        print(f"error: no rule {k}")
        return
    kept: list[Rule] = []
    for r in st.rules:
        if r.num != k:
            kept.append(r)
    st.rules = kept
    print(f"dropped {k}")


def do_rules(st: State):
    if len(st.rules) == 0:
        print("no rules")
        return
    for r in st.rules:
        print(f"{r.num}: {show(r.lhs)} => {show(r.rhs)}")


def do_match(args: list[str]):
    p = Parser(args, 0)
    pat = parse_term(p)
    tm = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    if is_seq_term(pat):
        fail("misplaced sequence variable " + pat.text)
    bad = first_bad_seq(pat, False)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    tv: list[str] = []
    collect_vars(tm, tv)
    if len(tv) > 0:
        fail("variable in term " + tv[0])
    sg: dict[str, Term] = {}
    sq: dict[str, list[Term]] = {}
    if not match_pat(pat, tm, sg, sq):
        print("no match")
        return
    pv: list[str] = []
    collect_vars(pat, pv)
    names: list[str] = []
    for v in pv:
        if v not in names:
            names.append(v)
    names.sort()
    line = "match"
    for v in names:
        if is_seq(v):
            parts: list[str] = []
            for y in sq[v]:
                parts.append(show(y))
            line = line + f" {v}=[" + " ".join(parts) + "]"
        else:
            line = line + f" {v}={show(sg[v])}"
    print(line)


def do_eval(st: State, args: list[str], trace_on: bool):
    p = Parser(args, 0)
    t = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    tv: list[str] = []
    collect_vars(t, tv)
    if len(tv) > 0:
        fail("variable in term " + tv[0])
    run_eval(st, t, trace_on)


def handle(st: State, toks: list[str]):
    cmd = toks[0]
    args = toks[1:]
    try:
        check_vars(args)
        if cmd == "rule":
            do_rule(st, args)
        elif cmd == "drop":
            do_drop(st, args)
        elif cmd == "rules":
            do_rules(st)
        elif cmd == "match":
            do_match(args)
        elif cmd == "eval":
            do_eval(st, args, False)
        elif cmd == "trace":
            do_eval(st, args, True)
        else:
            fail("unknown command " + cmd)
    except e:
        print(f"error: {e}")


def main():
    st = State([], 1)
    for line in read_lines():
        toks = tokenize(line)
        if len(toks) > 0:
            handle(st, toks)
```