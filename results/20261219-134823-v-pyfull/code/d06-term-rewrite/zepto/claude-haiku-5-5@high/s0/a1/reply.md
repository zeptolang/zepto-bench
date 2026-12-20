```zepto
MAXV = 9223372036854775807
MINV = -9223372036854775807 - 1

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

class Parser:
    toks: list[str]
    pos: int

class Step:
    term: Term
    how: str

def valid_name(s: str) -> bool:
    if len(s) == 0:
        return False
    for c in s:
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")):
            return False
    return True

def var_ok(a: str) -> bool:
    if a.startswith("?*"):
        return valid_name(a[2:])
    return valid_name(a[1:])

def is_var(s: str) -> bool:
    return s.startswith("?")

def is_seq(s: str) -> bool:
    return s.startswith("?*")

def is_seq_atom(x: Term) -> bool:
    return x.kind == 0 and is_seq(x.text)

def int_val(a: str) -> int | None:
    if a == "0":
        return 0
    neg = False
    d = a
    if a.startswith("-"):
        neg = True
        d = a[1:]
    if len(d) == 0 or len(d) > 19:
        return None
    c0 = d[0]
    if c0 < "1" or c0 > "9":
        return None
    for c in d:
        if c < "0" or c > "9":
            return None
    if len(d) == 19:
        lim = "9223372036854775807"
        if neg:
            lim = "9223372036854775808"
        if d > lim:
            return None
    v = 0
    for c in d:
        v = v * 10 - (ord(c) - 48)
    if neg:
        return v
    return -v

def atom_int(x: Term) -> int | None:
    if x.kind != 0:
        return None
    return int_val(x.text)

def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for c in line:
        if c == "(" or c == ")":
            if cur != "":
                toks.append(cur)
                cur = ""
            toks.append(c)
        elif c == " " or c == "\t" or c == "\r":
            if cur != "":
                toks.append(cur)
                cur = ""
        else:
            cur += c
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
    if t != "(":
        return Term(0, t, [])
    items: list[Term] = []
    done = False
    while not done:
        if p.pos >= len(p.toks):
            fail("unexpected end")
        if p.toks[p.pos] == ")":
            p.pos += 1
            done = True
        else:
            items.append(parse_term(p))
    return Term(1, "", items)

def show_term(t: Term) -> str:
    if t.kind == 0:
        return t.text
    parts: list[str] = []
    for x in t.items:
        parts.append(show_term(x))
    return "(" + " ".join(parts) + ")"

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

def term_size(t: Term) -> int:
    if t.kind == 0:
        return 1
    s = 1
    for x in t.items:
        s += term_size(x)
    return s

def bad_seq_in_pattern(t: Term) -> str:
    if t.kind == 0:
        if is_seq(t.text):
            return t.text
        return ""
    n = len(t.items)
    for i in range(n):
        x = t.items[i]
        if x.kind == 0 and is_seq(x.text):
            if i != n - 1:
                return x.text
        else:
            r = bad_seq_in_pattern(x)
            if r != "":
                return r
    return ""

def collect_vars(t: Term, names: list[str]):
    if t.kind == 0:
        if is_var(t.text):
            if t.text not in names:
                names.append(t.text)
        return
    for x in t.items:
        collect_vars(x, names)

def first_unbound(t: Term, names: list[str]) -> str:
    if t.kind == 0:
        if is_var(t.text) and t.text not in names:
            return t.text
        return ""
    for x in t.items:
        r = first_unbound(x, names)
        if r != "":
            return r
    return ""

def find_var(t: Term) -> str:
    if t.kind == 0:
        if is_var(t.text):
            return t.text
        return ""
    for x in t.items:
        r = find_var(x)
        if r != "":
            return r
    return ""

def match_pat(p: Term, t: Term, b: dict[str, Term]) -> bool:
    if p.kind == 0:
        if is_var(p.text):
            if p.text in b:
                return term_eq(b[p.text], t)
            b[p.text] = t
            return True
        return t.kind == 0 and t.text == p.text
    n = len(p.items)
    if n > 0 and is_seq_atom(p.items[n - 1]):
        if t.kind != 1 or len(t.items) < n - 1:
            return False
        for i in range(n - 1):
            if not match_pat(p.items[i], t.items[i], b):
                return False
        rest = Term(1, "", t.items[n - 1:])
        name = p.items[n - 1].text
        if name in b:
            return term_eq(b[name], rest)
        b[name] = rest
        return True
    if t.kind != 1 or len(t.items) != n:
        return False
    for i in range(n):
        if not match_pat(p.items[i], t.items[i], b):
            return False
    return True

def build(r: Term, b: dict[str, Term]) -> Term:
    if r.kind == 0:
        if is_var(r.text):
            return b[r.text]
        return r
    items: list[Term] = []
    for x in r.items:
        if x.kind == 0 and is_seq(x.text):
            items.extend(b[x.text].items)
        else:
            items.append(build(x, b))
    return Term(1, "", items)

def add_ok(a: int, b: int) -> int | None:
    if b > 0 and a > MAXV - b:
        return None
    if b < 0 and a < MINV - b:
        return None
    return a + b

def sub_ok(a: int, b: int) -> int | None:
    if b < 0 and a > MAXV + b:
        return None
    if b > 0 and a < MINV + b:
        return None
    return a - b

def mul_ok(a: int, b: int) -> int | None:
    if a == 0 or b == 0:
        return 0
    if a == MINV:
        if b == 1:
            return MINV
        return None
    if b == MINV:
        if a == 1:
            return MINV
        return None
    x = abs(a)
    y = abs(b)
    if x > MAXV // y:
        return None
    p = x * y
    if (a < 0) != (b < 0):
        return -p
    return p

def reduce_builtin(t: Term) -> Term | None:
    if t.kind != 1 or len(t.items) != 3:
        return None
    h = t.items[0]
    if h.kind != 0:
        return None
    a = atom_int(t.items[1])
    if a is None:
        return None
    b = atom_int(t.items[2])
    if b is None:
        return None
    op = h.text
    if op == "<":
        if a < b:
            return Term(0, "true", [])
        return Term(0, "false", [])
    r: int | None = None
    if op == "+":
        r = add_ok(a, b)
    elif op == "-":
        r = sub_ok(a, b)
    elif op == "*":
        r = mul_ok(a, b)
    else:
        return None
    if r is None:
        return None
    return Term(0, str(r), [])

def try_here(t: Term, rules: list[Rule]) -> Step | None:
    r = reduce_builtin(t)
    if r is not None:
        return Step(r, "builtin")
    for ru in rules:
        b: dict[str, Term] = {}
        if match_pat(ru.lhs, t, b):
            return Step(build(ru.rhs, b), "#" + str(ru.num))
    return None

def step_at(t: Term, rules: list[Rule]) -> Step | None:
    s = try_here(t, rules)
    if s is not None:
        return s
    if t.kind == 1:
        for i in range(len(t.items)):
            s2 = step_at(t.items[i], rules)
            if s2 is not None:
                items: list[Term] = []
                for j in range(len(t.items)):
                    if j == i:
                        items.append(s2.term)
                    else:
                        items.append(t.items[j])
                return Step(Term(1, "", items), s2.how)
    return None

def evaluate(t0: Term, rules: list[Rule], tracing: bool):
    cur = t0
    n = 0
    while True:
        s = step_at(cur, rules)
        if s is None:
            print(str(n) + ": " + show_term(cur))
            return
        if n >= 300:
            print("no normal form after 300 steps")
            return
        n += 1
        cur = s.term
        if term_size(cur) > 1000:
            print("too large after " + str(n) + " steps")
            return
        if tracing:
            print(s.how + " " + show_term(cur))

def cmd_rule(args: list[str], st: State):
    p = Parser(args, 0)
    lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>":
        fail("expected =>")
    p.pos += 1
    rhs = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    if lhs.kind == 0 and is_var(lhs.text):
        fail("bad left side")
    bad = bad_seq_in_pattern(lhs)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    if rhs.kind == 0 and is_seq(rhs.text):
        fail("misplaced sequence variable " + rhs.text)
    lvars: list[str] = []
    collect_vars(lhs, lvars)
    unb = first_unbound(rhs, lvars)
    if unb != "":
        fail("unbound variable " + unb)
    num = st.next_num
    st.next_num += 1
    st.rules.append(Rule(num, lhs, rhs))
    print("rule " + str(num))

def cmd_drop(args: list[str], st: State):
    n = parse_int(args[0])
    idx = -1
    if n is not None:
        for i in range(len(st.rules)):
            if st.rules[i].num == n:
                idx = i
    if idx < 0:
        fail("no rule " + args[0])
    st.rules.pop(idx)
    print("dropped " + args[0])

def cmd_rules(st: State):
    if len(st.rules) == 0:
        print("no rules")
        return
    for ru in st.rules:
        print(str(ru.num) + ": " + show_term(ru.lhs) + " => " + show_term(ru.rhs))

def cmd_match(args: list[str], st: State):
    p = Parser(args, 0)
    pat = parse_term(p)
    tgt = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    bad = bad_seq_in_pattern(pat)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    v = find_var(tgt)
    if v != "":
        fail("variable in term " + v)
    b: dict[str, Term] = {}
    if not match_pat(pat, tgt, b):
        print("no match")
        return
    names: list[str] = []
    collect_vars(pat, names)
    names = sorted(names)
    line = "match"
    for nm in names:
        val = b[nm]
        if is_seq(nm):
            parts: list[str] = []
            for x in val.items:
                parts.append(show_term(x))
            line += " " + nm + "=[" + " ".join(parts) + "]"
        else:
            line += " " + nm + "=" + show_term(val)
    print(line)

def cmd_eval(args: list[str], st: State, tracing: bool):
    p = Parser(args, 0)
    t = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    v = find_var(t)
    if v != "":
        fail("variable in term " + v)
    evaluate(t, st.rules, tracing)

def handle(line: str, st: State):
    toks = tokenize(line)
    if len(toks) == 0:
        return
    cmd = toks[0]
    args = toks[1:]
    try:
        for a in args:
            if a.startswith("?") and not var_ok(a):
                fail("bad variable " + a)
        if cmd == "rule":
            cmd_rule(args, st)
        elif cmd == "drop":
            cmd_drop(args, st)
        elif cmd == "rules":
            cmd_rules(st)
        elif cmd == "match":
            cmd_match(args, st)
        elif cmd == "eval":
            cmd_eval(args, st, False)
        elif cmd == "trace":
            cmd_eval(args, st, True)
    except e:
        print("error: " + e)

def main():
    st = State([], 1)
    for line in read_lines():
        handle(line, st)
```