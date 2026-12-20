```zepto
class Term:
    atom: bool = True
    name: str = ""
    items: list[Term] = []


class Rule:
    num: int
    lhs: Term
    rhs: Term


class Hit:
    t: Term
    what: int


class Reader:
    toks: list[str]
    pos: int = 0

    def term(self) -> Term:
        if self.pos >= len(self.toks):
            fail("unexpected end")
        tok = self.toks[self.pos]
        if tok == ")":
            fail("unexpected )")
        self.pos += 1
        if tok == "(":
            items: list[Term] = []
            while True:
                if self.pos >= len(self.toks):
                    fail("unexpected end")
                if self.toks[self.pos] == ")":
                    self.pos += 1
                    break
                items.append(self.term())
            return Term(atom=False, items=items)
        return Term(atom=True, name=tok)


def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for c in line:
        if c == "(" or c == ")" or c == " " or c == "\x09" or c == "\x0d":
            if cur != "":
                toks.append(cur)
                cur = ""
            if c == "(" or c == ")":
                toks.append(c)
        else:
            cur += c
    if cur != "":
        toks.append(cur)
    return toks


def name_chars_ok(s: str) -> bool:
    if len(s) == 0:
        return False
    for c in s:
        if not ((c >= "a" and c <= "z") or (c >= "0" and c <= "9")):
            return False
    return True


def valid_var(a: str) -> bool:
    if a.startswith("?*"):
        return name_chars_ok(a[2:])
    return name_chars_ok(a[1:])


def check_args(args: list[str]):
    for a in args:
        if a.startswith("?") and not valid_var(a):
            fail("bad variable " + a)


def is_var(name: str) -> bool:
    return name.startswith("?")


def is_seq(name: str) -> bool:
    return name.startswith("?*")


def parse_intatom(s: str) -> int | None:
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
    if s[i] < "1" or s[i] > "9":
        return None
    for j in range(i, n):
        if s[j] < "0" or s[j] > "9":
            return None
    digits = s[i:]
    if len(digits) > 19:
        return None
    if len(digits) == 19:
        lim = "9223372036854775807"
        if neg:
            lim = "9223372036854775808"
        if digits > lim:
            return None
    return int(s)


def term_str(t: Term) -> str:
    if t.atom:
        return t.name
    parts: list[str] = []
    for x in t.items:
        parts.append(term_str(x))
    return "(" + " ".join(parts) + ")"


def seq_str(xs: list[Term]) -> str:
    parts: list[str] = []
    for x in xs:
        parts.append(term_str(x))
    return "[" + " ".join(parts) + "]"


def term_eq(a: Term, b: Term) -> bool:
    return term_str(a) == term_str(b)


def seq_eq(xs: list[Term], ys: list[Term]) -> bool:
    return term_str(Term(atom=False, items=xs)) == term_str(Term(atom=False, items=ys))


def match_pat(p: Term, t: Term, sb: dict[str, Term], qb: dict[str, list[Term]]) -> bool:
    if p.atom:
        if is_var(p.name):
            if p.name in sb:
                return term_eq(sb[p.name], t)
            sb[p.name] = t
            return True
        if t.atom and t.name == p.name:
            return True
        return False
    n = len(p.items)
    has_seq = False
    if n > 0:
        last = p.items[n - 1]
        if last.atom and is_seq(last.name):
            has_seq = True
    k = n
    if has_seq:
        k = n - 1
        if t.atom or len(t.items) < k:
            return False
    else:
        if t.atom or len(t.items) != n:
            return False
    for i in range(k):
        if not match_pat(p.items[i], t.items[i], sb, qb):
            return False
    if has_seq:
        name = p.items[n - 1].name
        rest = t.items[k:]
        if name in qb:
            return seq_eq(qb[name], rest)
        qb[name] = rest
    return True


def subst(r: Term, sb: dict[str, Term], qb: dict[str, list[Term]]) -> Term:
    if r.atom:
        if is_var(r.name):
            return sb[r.name]
        return r
    items: list[Term] = []
    for x in r.items:
        if x.atom and is_seq(x.name):
            items.extend(qb[x.name])
        else:
            items.append(subst(x, sb, qb))
    return Term(atom=False, items=items)


def find_var(t: Term) -> str | None:
    if t.atom:
        if is_var(t.name):
            return t.name
        return None
    for x in t.items:
        r = find_var(x)
        if r is not None:
            return r
    return None


def collect_vars(t: Term, out: list[str]):
    if t.atom:
        if is_var(t.name):
            out.append(t.name)
        return
    for x in t.items:
        collect_vars(x, out)


def mis_pat(t: Term) -> str | None:
    if t.atom:
        if is_seq(t.name):
            return t.name
        return None
    n = len(t.items)
    for i in range(n):
        x = t.items[i]
        if i == n - 1 and x.atom and is_seq(x.name):
            continue
        r = mis_pat(x)
        if r is not None:
            return r
    return None


def mis_rhs(t: Term, top: bool) -> str | None:
    if t.atom:
        if top and is_seq(t.name):
            return t.name
        return None
    for x in t.items:
        r = mis_rhs(x, False)
        if r is not None:
            return r
    return None


def to_int(x: Term) -> int | None:
    if x.atom:
        return parse_intatom(x.name)
    return None


def arith(op: str, a: int, b: int) -> int | None:
    res: int | None = None
    try:
        if op == "+":
            res = a + b
        elif op == "-":
            res = a - b
        else:
            res = a * b
    except e:
        res = None
    return res


def apply_rule(rule: Rule, t: Term) -> Term | None:
    sb: dict[str, Term] = {}
    qb: dict[str, list[Term]] = {}
    if match_pat(rule.lhs, t, sb, qb):
        return subst(rule.rhs, sb, qb)
    return None


def try_at(rules: list[Rule], t: Term) -> Hit | None:
    if not t.atom and len(t.items) == 3 and t.items[0].atom:
        op = t.items[0].name
        if op == "+" or op == "-" or op == "*" or op == "<":
            a = to_int(t.items[1])
            b = to_int(t.items[2])
            if a is not None:
                if b is not None:
                    if op == "<":
                        if a < b:
                            return Hit(t=Term(atom=True, name="true"), what=0)
                        return Hit(t=Term(atom=True, name="false"), what=0)
                    r = arith(op, a, b)
                    if r is not None:
                        return Hit(t=Term(atom=True, name=str(r)), what=0)
    for rule in rules:
        res = apply_rule(rule, t)
        if res is not None:
            return Hit(t=res, what=rule.num)
    if not t.atom:
        for i in range(len(t.items)):
            h = try_at(rules, t.items[i])
            if h is not None:
                ni = t.items.copy()
                ni[i] = h.t
                return Hit(t=Term(atom=False, items=ni), what=h.what)
    return None


def size_capped(t: Term, acc: list[int]):
    acc[0] += 1
    if not t.atom:
        for x in t.items:
            if acc[0] > 1000:
                return
            size_capped(x, acc)


def run_eval(rules: list[Rule], t0: Term, tracing: bool):
    cur = t0
    n = 0
    while True:
        h = try_at(rules, cur)
        if h is None:
            print(f"{n}: {term_str(cur)}")
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        n += 1
        acc = [0]
        size_capped(h.t, acc)
        if acc[0] > 1000:
            print(f"too large after {n} steps")
            return
        if tracing:
            if h.what == 0:
                print(f"builtin {term_str(h.t)}")
            else:
                print(f"#{h.what} {term_str(h.t)}")
        cur = h.t


def cmd_rule(rules: list[Rule], counter: list[int], args: list[str]):
    check_args(args)
    rd = Reader(toks=args, pos=0)
    lhs = rd.term()
    if rd.pos >= len(args) or args[rd.pos] != "=>":
        fail("expected =>")
    rd.pos += 1
    rhs = rd.term()
    if rd.pos < len(args):
        fail("trailing input")
    if lhs.atom and is_var(lhs.name):
        fail("bad left side")
    m1 = mis_pat(lhs)
    if m1 is not None:
        fail("misplaced sequence variable " + m1)
    m2 = mis_rhs(rhs, True)
    if m2 is not None:
        fail("misplaced sequence variable " + m2)
    lvars: list[str] = []
    collect_vars(lhs, lvars)
    rvars: list[str] = []
    collect_vars(rhs, rvars)
    for v in rvars:
        if v not in lvars:
            fail("unbound variable " + v)
    num = counter[0]
    counter[0] += 1
    rules.append(Rule(num=num, lhs=lhs, rhs=rhs))
    print(f"rule {num}")


def cmd_drop(rules: list[Rule], args: list[str]):
    n = int(args[0])
    idx = -1
    for i in range(len(rules)):
        if rules[i].num == n:
            idx = i
            break
    if idx < 0:
        print(f"error: no rule {n}")
        return
    rules.pop(idx)
    print(f"dropped {n}")


def cmd_rules(rules: list[Rule]):
    if len(rules) == 0:
        print("no rules")
        return
    for r in rules:
        print(f"{r.num}: {term_str(r.lhs)} => {term_str(r.rhs)}")


def cmd_match(args: list[str]):
    check_args(args)
    rd = Reader(toks=args, pos=0)
    p = rd.term()
    t = rd.term()
    if rd.pos < len(args):
        fail("trailing input")
    m = mis_pat(p)
    if m is not None:
        fail("misplaced sequence variable " + m)
    v = find_var(t)
    if v is not None:
        fail("variable in term " + v)
    sb: dict[str, Term] = {}
    qb: dict[str, list[Term]] = {}
    if not match_pat(p, t, sb, qb):
        print("no match")
        return
    names: list[str] = []
    collect_vars(p, names)
    uniq: list[str] = []
    for nm in names:
        if nm not in uniq:
            uniq.append(nm)
    uniq.sort()
    line = "match"
    for nm in uniq:
        if is_seq(nm):
            line += " " + nm + "=" + seq_str(qb[nm])
        else:
            line += " " + nm + "=" + term_str(sb[nm])
    print(line)


def cmd_eval(rules: list[Rule], args: list[str], tracing: bool):
    check_args(args)
    rd = Reader(toks=args, pos=0)
    t = rd.term()
    if rd.pos < len(args):
        fail("trailing input")
    v = find_var(t)
    if v is not None:
        fail("variable in term " + v)
    run_eval(rules, t, tracing)


def main():
    rules: list[Rule] = []
    counter: list[int] = [1]
    for line in read_lines():
        toks = tokenize(line)
        if len(toks) == 0:
            continue
        cmd = toks[0]
        args = toks[1:]
        try:
            if cmd == "rule":
                cmd_rule(rules, counter, args)
            elif cmd == "drop":
                cmd_drop(rules, args)
            elif cmd == "rules":
                cmd_rules(rules)
            elif cmd == "match":
                cmd_match(args)
            elif cmd == "eval":
                cmd_eval(rules, args, False)
            elif cmd == "trace":
                cmd_eval(rules, args, True)
        except e:
            print("error: " + e)
```