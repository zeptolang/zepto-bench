```zepto
class Term:
    isl: bool
    name: str
    items: list[Term]

class Rule:
    num: int
    lhs: Term
    rhs: Term

class State:
    rules: list[Rule]
    nxt: int

class Reader:
    toks: list[str]
    pos: int

    def has(self) -> bool:
        return self.pos < len(self.toks)

    def term(self) -> Term:
        if self.pos >= len(self.toks):
            fail("unexpected end")
        t = self.toks[self.pos]
        if t == ")":
            fail("unexpected )")
        self.pos = self.pos + 1
        if t == "(":
            items: list[Term] = []
            while True:
                if self.pos >= len(self.toks):
                    fail("unexpected end")
                if self.toks[self.pos] == ")":
                    self.pos = self.pos + 1
                    break
                items.append(self.term())
            return Term(isl=True, name="", items=items)
        return Term(isl=False, name=t, items=[])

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

def var_ok(a: str) -> bool:
    body = a[1:]
    if a.startswith("?*"):
        body = a[2:]
    if len(body) == 0:
        return False
    for c in body:
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")):
            return False
    return True

def is_var(t: Term) -> bool:
    return (not t.isl) and t.name.startswith("?")

def is_seq(t: Term) -> bool:
    return (not t.isl) and t.name.startswith("?*")

def is_int(s: str) -> bool:
    if s == "0":
        return True
    t = s
    neg = False
    if t.startswith("-"):
        neg = True
        t = t[1:]
    if len(t) == 0:
        return False
    if not (t[0] >= "1" and t[0] <= "9"):
        return False
    for c in t:
        if not (c >= "0" and c <= "9"):
            return False
    if len(t) < 19:
        return True
    if len(t) > 19:
        return False
    if neg:
        return t <= "9223372036854775808"
    return t <= "9223372036854775807"

def show(t: Term) -> str:
    if not t.isl:
        return t.name
    parts: list[str] = []
    for x in t.items:
        parts.append(show(x))
    return "(" + " ".join(parts) + ")"

def size(t: Term) -> int:
    if not t.isl:
        return 1
    n = 1
    for x in t.items:
        n = n + size(x)
    return n

def same(a: Term, b: Term) -> bool:
    if a.isl != b.isl:
        return False
    if not a.isl:
        return a.name == b.name
    if len(a.items) != len(b.items):
        return False
    for i in range(len(a.items)):
        if not same(a.items[i], b.items[i]):
            return False
    return True

def same_list(xs: list[Term], ys: list[Term]) -> bool:
    if len(xs) != len(ys):
        return False
    for i in range(len(xs)):
        if not same(xs[i], ys[i]):
            return False
    return True

def match_pat(p: Term, t: Term, b: dict[str, Term], s: dict[str, list[Term]]) -> bool:
    if not p.isl:
        if p.name.startswith("?*"):
            return False
        if p.name.startswith("?"):
            if p.name in b:
                return same(b[p.name], t)
            b[p.name] = t
            return True
        return (not t.isl) and t.name == p.name
    if not t.isl:
        return False
    n = len(p.items)
    if n > 0 and is_seq(p.items[n - 1]):
        k = n - 1
        if len(t.items) < k:
            return False
        for i in range(k):
            if not match_pat(p.items[i], t.items[i], b, s):
                return False
        rest = t.items[k:]
        sv = p.items[n - 1].name
        if sv in s:
            return same_list(s[sv], rest)
        s[sv] = rest
        return True
    if len(t.items) != n:
        return False
    for i in range(n):
        if not match_pat(p.items[i], t.items[i], b, s):
            return False
    return True

def build(r: Term, b: dict[str, Term], s: dict[str, list[Term]]) -> Term:
    if not r.isl:
        if r.name.startswith("?") and not r.name.startswith("?*"):
            return b[r.name]
        return r
    items: list[Term] = []
    for x in r.items:
        if is_seq(x):
            items.extend(s[x.name])
        else:
            items.append(build(x, b, s))
    return Term(isl=True, name="", items=items)

def collect_vars(t: Term, acc: list[str]):
    if not t.isl:
        if t.name.startswith("?"):
            acc.append(t.name)
        return
    for x in t.items:
        collect_vars(x, acc)

def bad_in_pattern(t: Term) -> str:
    if not t.isl:
        if t.name.startswith("?*"):
            return t.name
        return ""
    n = len(t.items)
    for i in range(n):
        x = t.items[i]
        if is_seq(x) and i == n - 1:
            continue
        bad = bad_in_pattern(x)
        if bad != "":
            return bad
    return ""

def bad_in_result(t: Term) -> str:
    if not t.isl:
        if t.name.startswith("?*"):
            return t.name
        return ""
    for x in t.items:
        if is_seq(x):
            continue
        bad = bad_in_result(x)
        if bad != "":
            return bad
    return ""

def builtin(t: Term) -> Term | None:
    if not t.isl:
        return None
    if len(t.items) != 3:
        return None
    h = t.items[0]
    a = t.items[1]
    c = t.items[2]
    if h.isl or a.isl or c.isl:
        return None
    if not (is_int(a.name) and is_int(c.name)):
        return None
    x = int(a.name)
    y = int(c.name)
    if h.name == "<":
        if x < y:
            return Term(isl=False, name="true", items=[])
        return Term(isl=False, name="false", items=[])
    if h.name == "+" or h.name == "-" or h.name == "*":
        bx = big(x)
        by = big(y)
        if h.name == "+":
            r = bx + by
        elif h.name == "-":
            r = bx - by
        else:
            r = bx * by
        lo = big(-9223372036854775807) - big(1)
        hi = big(9223372036854775807)
        if r < lo or r > hi:
            return None
        return Term(isl=False, name=str(int(r)), items=[])
    return None

def step(t: Term, rules: list[Rule], info: list[int]) -> Term | None:
    bi = builtin(t)
    if bi is not None:
        info[0] = 0
        return bi
    b: dict[str, Term] = {}
    s: dict[str, list[Term]] = {}
    for rl in rules:
        b.clear()
        s.clear()
        if match_pat(rl.lhs, t, b, s):
            info[0] = rl.num
            return build(rl.rhs, b, s)
    if t.isl:
        for i in range(len(t.items)):
            sub = step(t.items[i], rules, info)
            if sub is not None:
                items = t.items.copy()
                items[i] = sub
                return Term(isl=True, name="", items=items)
    return None

def run(t: Term, rules: list[Rule], tracing: bool):
    cur = t
    n = 0
    info: list[int] = [0]
    while True:
        nxt = step(cur, rules, info)
        if nxt is None:
            print(str(n) + ": " + show(cur))
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        n = n + 1
        if size(nxt) > 1000:
            print("too large after " + str(n) + " steps")
            return
        if tracing:
            what = "builtin"
            if info[0] != 0:
                what = "#" + str(info[0])
            print(what + " " + show(nxt))
        cur = nxt

def one_term(args: list[str]) -> Term:
    r = Reader(toks=args, pos=0)
    t = r.term()
    if r.has():
        fail("trailing input")
    tv: list[str] = []
    collect_vars(t, tv)
    if len(tv) > 0:
        fail("variable in term " + tv[0])
    return t

def do_rule(st: State, args: list[str]):
    r = Reader(toks=args, pos=0)
    lhs = r.term()
    if not r.has():
        fail("expected =>")
    if r.toks[r.pos] != "=>":
        fail("expected =>")
    r.pos = r.pos + 1
    rhs = r.term()
    if r.has():
        fail("trailing input")
    if is_var(lhs):
        fail("bad left side")
    bad = bad_in_pattern(lhs)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    bad = bad_in_result(rhs)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    lv: list[str] = []
    collect_vars(lhs, lv)
    rv: list[str] = []
    collect_vars(rhs, rv)
    for v in rv:
        if not (v in lv):
            fail("unbound variable " + v)
    num = st.nxt
    st.nxt = st.nxt + 1
    st.rules.append(Rule(num=num, lhs=lhs, rhs=rhs))
    print("rule " + str(num))

def do_drop(st: State, args: list[str]):
    k = int(args[0])
    idx = -1
    for i in range(len(st.rules)):
        if st.rules[i].num == k:
            idx = i
    if idx < 0:
        print("error: no rule " + str(k))
    else:
        st.rules.pop(idx)
        print("dropped " + str(k))

def do_rules(st: State):
    if len(st.rules) == 0:
        print("no rules")
        return
    for rl in st.rules:
        print(str(rl.num) + ": " + show(rl.lhs) + " => " + show(rl.rhs))

def do_match(args: list[str]):
    r = Reader(toks=args, pos=0)
    p = r.term()
    t = r.term()
    if r.has():
        fail("trailing input")
    bad = bad_in_pattern(p)
    if bad != "":
        fail("misplaced sequence variable " + bad)
    tv: list[str] = []
    collect_vars(t, tv)
    if len(tv) > 0:
        fail("variable in term " + tv[0])
    b: dict[str, Term] = {}
    s: dict[str, list[Term]] = {}
    if not match_pat(p, t, b, s):
        print("no match")
        return
    names: list[str] = []
    names.extend(b.keys())
    names.extend(s.keys())
    names = sorted(names)
    line = "match"
    parts: list[str] = []
    for nm in names:
        if nm in b:
            line = line + " " + nm + "=" + show(b[nm])
        else:
            parts = []
            for x in s[nm]:
                parts.append(show(x))
            line = line + " " + nm + "=[" + " ".join(parts) + "]"
    print(line)

def handle(st: State, toks: list[str]):
    cmd = toks[0]
    args = toks[1:]
    for a in args:
        if a.startswith("?") and not var_ok(a):
            fail("bad variable " + a)
    if cmd == "rule":
        do_rule(st, args)
    elif cmd == "drop":
        do_drop(st, args)
    elif cmd == "rules":
        do_rules(st)
    elif cmd == "match":
        do_match(args)
    elif cmd == "eval":
        t = one_term(args)
        run(t, st.rules, False)
    elif cmd == "trace":
        t2 = one_term(args)
        run(t2, st.rules, True)

def main():
    st = State(rules=[], nxt=1)
    for line in read_lines():
        toks = tokenize(line)
        if len(toks) == 0:
            continue
        try:
            handle(st, toks)
        except e:
            print("error: " + e)
```