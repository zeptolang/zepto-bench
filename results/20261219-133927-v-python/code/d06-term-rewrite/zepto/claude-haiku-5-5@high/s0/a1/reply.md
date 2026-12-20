```zepto
class Term:
    is_list: bool
    text: str
    items: list[Term]

class Rule:
    num: int
    lhs: Term
    rhs: Term

class Parser:
    toks: list[str]
    pos: int

class State:
    rules: list[Rule] = []
    next_num: int = 1

class Eng:
    label: str = ""


def atom(s: str) -> Term:
    return Term(False, s, [])


def lst(xs: list[Term]) -> Term:
    return Term(True, "", xs)


def is_var_text(s: str) -> bool:
    return s.startswith("?")


def is_seq_text(s: str) -> bool:
    return s.startswith("?*")


def valid_var(s: str) -> bool:
    i = 1
    if len(s) > 1 and s[1] == "*":
        i = 2
    if i >= len(s):
        return False
    for j in range(i, len(s)):
        o = ord(s[j])
        if not ((o >= 97 and o <= 122) or (o >= 48 and o <= 57)):
            return False
    return True


def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for c in line:
        o = ord(c)
        if o == 32 or o == 9 or o == 13:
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


def check_tokens(args: list[str]):
    for t in args:
        if t.startswith("?") and not valid_var(t):
            fail("bad variable " + t)


def parse_term(p: Parser) -> Term:
    if p.pos >= len(p.toks):
        fail("unexpected end")
    t = p.toks[p.pos]
    p.pos += 1
    if t == ")":
        fail("unexpected )")
    if t == "(":
        items: list[Term] = []
        while True:
            if p.pos >= len(p.toks):
                fail("unexpected end")
            if p.toks[p.pos] == ")":
                p.pos += 1
                break
            items.append(parse_term(p))
        return lst(items)
    return atom(t)


def same(a: Term, b: Term) -> bool:
    if a.is_list != b.is_list:
        return False
    if not a.is_list:
        return a.text == b.text
    if len(a.items) != len(b.items):
        return False
    for i in range(len(a.items)):
        if not same(a.items[i], b.items[i]):
            return False
    return True


def mt(p: Term, t: Term, b: dict[str, Term]) -> bool:
    if not p.is_list:
        if is_var_text(p.text):
            if p.text in b:
                return same(b[p.text], t)
            b[p.text] = t
            return True
        if t.is_list:
            return False
        return p.text == t.text
    if not t.is_list:
        return False
    pitems = p.items
    titems = t.items
    n = len(pitems)
    if n > 0 and not pitems[n - 1].is_list and is_seq_text(pitems[n - 1].text):
        k = n - 1
        if len(titems) < k:
            return False
        for i in range(k):
            if not mt(pitems[i], titems[i], b):
                return False
        rest: list[Term] = []
        for i in range(k, len(titems)):
            rest.append(titems[i])
        sv = pitems[n - 1].text
        if sv in b:
            return same(b[sv], lst(rest))
        b[sv] = lst(rest)
        return True
    if len(titems) != n:
        return False
    for i in range(n):
        if not mt(pitems[i], titems[i], b):
            return False
    return True


def inst(t: Term, b: dict[str, Term]) -> Term:
    if not t.is_list:
        if is_var_text(t.text):
            return b[t.text]
        return t
    out: list[Term] = []
    for x in t.items:
        if not x.is_list and is_seq_text(x.text):
            sv = b[x.text]
            for y in sv.items:
                out.append(y)
        else:
            out.append(inst(x, b))
    return lst(out)


def size(t: Term) -> int:
    if not t.is_list:
        return 1
    n = 1
    for x in t.items:
        n += size(x)
    return n


def show(t: Term) -> str:
    if not t.is_list:
        return t.text
    parts: list[str] = []
    for x in t.items:
        parts.append(show(x))
    return "(" + " ".join(parts) + ")"


def collect_vars(t: Term, out: list[str]):
    if not t.is_list:
        if is_var_text(t.text):
            if t.text not in out:
                out.append(t.text)
        return
    for x in t.items:
        collect_vars(x, out)


def misplaced(t: Term) -> str:
    if not t.is_list:
        if is_seq_text(t.text):
            return t.text
        return ""
    n = len(t.items)
    for i in range(n):
        x = t.items[i]
        if not x.is_list and is_seq_text(x.text):
            if i != n - 1:
                return x.text
        else:
            m = misplaced(x)
            if m != "":
                return m
    return ""


def to_int(s: str) -> int | None:
    n = len(s)
    if s == "0":
        return 0
    i = 0
    neg = False
    if n > 0 and s[0] == "-":
        neg = True
        i = 1
    if i >= n:
        return None
    c0 = ord(s[i])
    if c0 < 49 or c0 > 57:
        return None
    for j in range(i, n):
        o = ord(s[j])
        if o < 48 or o > 57:
            return None
    digits = n - i
    if digits > 19:
        return None
    if digits == 19:
        ds = ""
        for j in range(i, n):
            ds = ds + s[j]
        lim = "9223372036854775808"
        if not neg:
            lim = "9223372036854775807"
        if ds > lim:
            return None
    val = 0
    for j in range(i, n):
        d = ord(s[j]) - 48
        if neg:
            val = val * 10 - d
        else:
            val = val * 10 + d
    return val


def arith(op: str, x: int, y: int) -> int | None:
    p: big = x
    if op == "+":
        p = p + y
    elif op == "-":
        p = p - y
    else:
        p = p * y
    lo = -9223372036854775807 - 1
    hi = 9223372036854775807
    if p < lo or p > hi:
        return None
    if op == "+":
        return x + y
    if op == "-":
        return x - y
    return x * y


def apply_here(t: Term, rules: list[Rule], eng: Eng) -> Term | None:
    if t.is_list and len(t.items) == 3:
        h = t.items[0]
        if not h.is_list and (h.text == "+" or h.text == "-" or h.text == "*" or h.text == "<"):
            xa = t.items[1]
            yb = t.items[2]
            if not xa.is_list and not yb.is_list:
                x = to_int(xa.text)
                y = to_int(yb.text)
                if x is not None and y is not None:
                    if h.text == "<":
                        eng.label = "builtin"
                        if x < y:
                            return atom("true")
                        return atom("false")
                    r = arith(h.text, x, y)
                    if r is not None:
                        eng.label = "builtin"
                        return atom(str(r))
    for r in rules:
        res = try_rule(r, t)
        if res is not None:
            eng.label = "#" + str(r.num)
            return res
    return None


def try_rule(r: Rule, t: Term) -> Term | None:
    b: dict[str, Term] = {}
    if mt(r.lhs, t, b):
        return inst(r.rhs, b)
    return None


def step(t: Term, rules: list[Rule], eng: Eng) -> Term | None:
    here = apply_here(t, rules, eng)
    if here is not None:
        return here
    if t.is_list:
        for i in range(len(t.items)):
            s = step(t.items[i], rules, eng)
            if s is not None:
                out: list[Term] = []
                for j in range(len(t.items)):
                    if j == i:
                        out.append(s)
                    else:
                        out.append(t.items[j])
                return lst(out)
    return None


def run(rules: list[Rule], t: Term, is_trace: bool):
    cur = t
    n = 0
    eng = Eng()
    while True:
        r = step(cur, rules, eng)
        if r is None:
            print(str(n) + ": " + show(cur))
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        n += 1
        cur = r
        if size(cur) > 1000:
            print("too large after " + str(n) + " steps")
            return
        if is_trace:
            print(eng.label + " " + show(cur))


def cmd_rule(st: State, args: list[str]):
    check_tokens(args)
    p = Parser(args, 0)
    lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>":
        fail("expected =>")
    p.pos += 1
    rhs = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    if not lhs.is_list and is_var_text(lhs.text):
        fail("bad left side")
    m = misplaced(lhs)
    if m != "":
        fail("misplaced sequence variable " + m)
    if not rhs.is_list and is_seq_text(rhs.text):
        fail("misplaced sequence variable " + rhs.text)
    lv: list[str] = []
    collect_vars(lhs, lv)
    rv: list[str] = []
    collect_vars(rhs, rv)
    for v in rv:
        if v not in lv:
            fail("unbound variable " + v)
    st.rules.append(Rule(st.next_num, lhs, rhs))
    print("rule " + str(st.next_num))
    st.next_num += 1


def cmd_drop(st: State, args: list[str]):
    n = int(args[0])
    found = False
    keep: list[Rule] = []
    for r in st.rules:
        if r.num == n:
            found = True
        else:
            keep.append(r)
    if found:
        st.rules = keep
        print("dropped " + str(n))
    else:
        print("error: no rule " + str(n))


def cmd_rules(st: State):
    if len(st.rules) == 0:
        print("no rules")
        return
    for r in st.rules:
        print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))


def cmd_match(st: State, args: list[str]):
    check_tokens(args)
    p = Parser(args, 0)
    pat = parse_term(p)
    tm = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    m = misplaced(pat)
    if m != "":
        fail("misplaced sequence variable " + m)
    tv: list[str] = []
    collect_vars(tm, tv)
    if len(tv) > 0:
        fail("variable in term " + tv[0])
    b: dict[str, Term] = {}
    if not mt(pat, tm, b):
        print("no match")
        return
    pv: list[str] = []
    collect_vars(pat, pv)
    pv.sort()
    line = "match"
    for name in pv:
        v = b[name]
        if is_seq_text(name):
            parts: list[str] = []
            for x in v.items:
                parts.append(show(x))
            line = line + " " + name + "=[" + " ".join(parts) + "]"
        else:
            line = line + " " + name + "=" + show(v)
    print(line)


def cmd_eval(st: State, args: list[str], is_trace: bool):
    check_tokens(args)
    p = Parser(args, 0)
    t = parse_term(p)
    if p.pos < len(args):
        fail("trailing input")
    tv: list[str] = []
    collect_vars(t, tv)
    if len(tv) > 0:
        fail("variable in term " + tv[0])
    run(st.rules, t, is_trace)


def handle(st: State, cmd: str, args: list[str]):
    if cmd == "rule":
        cmd_rule(st, args)
    elif cmd == "drop":
        cmd_drop(st, args)
    elif cmd == "rules":
        cmd_rules(st)
    elif cmd == "match":
        cmd_match(st, args)
    elif cmd == "eval":
        cmd_eval(st, args, False)
    elif cmd == "trace":
        cmd_eval(st, args, True)


def main():
    st = State()
    lines = read_lines()
    for line in lines:
        toks = tokenize(line)
        if len(toks) == 0:
            continue
        args: list[str] = []
        for i in range(1, len(toks)):
            args.append(toks[i])
        try:
            handle(st, toks[0], args)
        except e:
            print("error: " + e)
```