```zepto
import sys


class Term:
    is_atom: bool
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


class CmdError(Exception):
    pass


VARCH = "abcdefghijklmnopqrstuvwxyz0123456789"
step_label: list[str] = [""]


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


def var_ok(tok: str) -> bool:
    if not tok.startswith("?"):
        return True
    body = tok[1:]
    if body.startswith("*"):
        body = body[1:]
    if body == "":
        return False
    for c in body:
        if c not in VARCH:
            return False
    return True


def parse_term(p: Parser) -> Term:
    if p.pos >= len(p.toks):
        raise CmdError("unexpected end")
    tok = p.toks[p.pos]
    if tok == ")":
        raise CmdError("unexpected )")
    if tok == "(":
        p.pos += 1
        items: list[Term] = []
        while True:
            if p.pos >= len(p.toks):
                raise CmdError("unexpected end")
            if p.toks[p.pos] == ")":
                p.pos += 1
                break
            items.append(parse_term(p))
        return Term(False, "", items)
    p.pos += 1
    return Term(True, tok, [])


def show(t: Term) -> str:
    if t.is_atom:
        return t.text
    parts: list[str] = []
    for x in t.items:
        parts.append(show(x))
    return "(" + " ".join(parts) + ")"


def seq_text(items: list[Term]) -> str:
    parts: list[str] = []
    for x in items:
        parts.append(show(x))
    return " ".join(parts)


def size(t: Term) -> int:
    if t.is_atom:
        return 1
    n = 1
    for x in t.items:
        n += size(x)
    return n


def term_eq(a: Term, b: Term) -> bool:
    if a.is_atom != b.is_atom:
        return False
    if a.is_atom:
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


def find_seq(t: Term, last_only: bool, allowed: bool) -> str:
    if t.is_atom:
        if t.text.startswith("?*") and not allowed:
            return t.text
        return ""
    n = len(t.items)
    for i in range(n):
        ok = True
        if last_only:
            ok = i == n - 1
        r = find_seq(t.items[i], last_only, ok)
        if r != "":
            return r
    return ""


def collect_vars(t: Term, out: list[str]) -> None:
    if t.is_atom:
        if t.text.startswith("?") and t.text not in out:
            out.append(t.text)
        return
    for x in t.items:
        collect_vars(x, out)


def to_int(t: Term) -> int | None:
    if not t.is_atom:
        return None
    s = t.text
    if s == "0":
        return 0
    neg = False
    if s.startswith("-"):
        neg = True
        s = s[1:]
    if s == "" or s[0] not in "123456789":
        return None
    for c in s:
        if c not in "0123456789":
            return None
    v = 0
    try:
        for c in s:
            d = ord(c) - 48
            if neg:
                v = v * 10 - d
            else:
                v = v * 10 + d
    except OverflowError:
        return None
    return v


def builtin(t: Term) -> Term | None:
    if t.is_atom or len(t.items) != 3:
        return None
    op = t.items[0]
    if not op.is_atom:
        return None
    if op.text != "+" and op.text != "-" and op.text != "*" and op.text != "<":
        return None
    a = to_int(t.items[1])
    if a is None:
        return None
    b = to_int(t.items[2])
    if b is None:
        return None
    if op.text == "<":
        if a < b:
            return Term(True, "true", [])
        return Term(True, "false", [])
    v = 0
    try:
        if op.text == "+":
            v = a + b
        elif op.text == "-":
            v = a - b
        else:
            v = a * b
    except OverflowError:
        return None
    return Term(True, str(v), [])


def matches(p: Term, t: Term, sv: dict[str, Term], qv: dict[str, list[Term]]) -> bool:
    if p.is_atom:
        if p.text.startswith("?"):
            if p.text in sv:
                return term_eq(sv[p.text], t)
            sv[p.text] = t
            return True
        return t.is_atom and t.text == p.text
    if t.is_atom:
        return False
    n = len(p.items)
    if n > 0 and p.items[n - 1].is_atom and p.items[n - 1].text.startswith("?*"):
        k = n - 1
        if len(t.items) < k:
            return False
        for i in range(k):
            if not matches(p.items[i], t.items[i], sv, qv):
                return False
        name = p.items[k].text
        rest = t.items[k:]
        if name in qv:
            return seq_eq(qv[name], rest)
        qv[name] = rest
        return True
    if len(t.items) != n:
        return False
    for i in range(n):
        if not matches(p.items[i], t.items[i], sv, qv):
            return False
    return True


def inst(r: Term, sv: dict[str, Term], qv: dict[str, list[Term]]) -> Term:
    if r.is_atom:
        if r.text.startswith("?"):
            return sv[r.text]
        return r
    items: list[Term] = []
    for x in r.items:
        if x.is_atom and x.text.startswith("?*"):
            for y in qv[x.text]:
                items.append(y)
        else:
            items.append(inst(x, sv, qv))
    return Term(False, "", items)


def try_here(t: Term, rules: list[Rule]) -> Term | None:
    b = builtin(t)
    if b is not None:
        step_label[0] = "builtin"
        return b
    for r in rules:
        sv: dict[str, Term] = {}
        qv: dict[str, list[Term]] = {}
        if matches(r.lhs, t, sv, qv):
            step_label[0] = "#" + str(r.num)
            return inst(r.rhs, sv, qv)
    return None


def step(t: Term, rules: list[Rule]) -> Term | None:
    r = try_here(t, rules)
    if r is not None:
        return r
    if t.is_atom:
        return None
    for i in range(len(t.items)):
        s = step(t.items[i], rules)
        if s is not None:
            items = t.items[:]
            items[i] = s
            return Term(False, "", items)
    return None


def run(t: Term, rules: list[Rule], trace: bool) -> None:
    cur = t
    n = 0
    while True:
        nxt = step(cur, rules)
        if nxt is None:
            print(str(n) + ": " + show(cur))
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        label = step_label[0]
        n += 1
        if size(nxt) > 1000:
            print("too large after " + str(n) + " steps")
            return
        cur = nxt
        if trace:
            print(label + " " + show(cur))


def run_cmd(st: State, toks: list[str]) -> None:
    name = toks[0]
    args = toks[1:]
    for tok in args:
        if not var_ok(tok):
            raise CmdError("bad variable " + tok)
    if name == "rule":
        p = Parser(args, 0)
        lhs = parse_term(p)
        if p.pos >= len(args) or args[p.pos] != "=>":
            raise CmdError("expected =>")
        p.pos += 1
        rhs = parse_term(p)
        if p.pos < len(args):
            raise CmdError("trailing input")
        if lhs.is_atom and lhs.text.startswith("?"):
            raise CmdError("bad left side")
        bad = find_seq(lhs, True, False)
        if bad == "":
            bad = find_seq(rhs, False, False)
        if bad != "":
            raise CmdError("misplaced sequence variable " + bad)
        lvars: list[str] = []
        collect_vars(lhs, lvars)
        rvars: list[str] = []
        collect_vars(rhs, rvars)
        for v in rvars:
            if v not in lvars:
                raise CmdError("unbound variable " + v)
        num = st.next_num
        st.next_num += 1
        st.rules.append(Rule(num, lhs, rhs))
        print("rule " + str(num))
    elif name == "drop":
        n = int(args[0])
        idx = -1
        for i in range(len(st.rules)):
            if st.rules[i].num == n:
                idx = i
        if idx < 0:
            print("error: no rule " + str(n))
        else:
            st.rules.pop(idx)
            print("dropped " + str(n))
    elif name == "rules":
        if len(st.rules) == 0:
            print("no rules")
        else:
            for r in st.rules:
                print(str(r.num) + ": " + show(r.lhs) + " => " + show(r.rhs))
    elif name == "match":
        p = Parser(args, 0)
        pat = parse_term(p)
        t = parse_term(p)
        if p.pos < len(args):
            raise CmdError("trailing input")
        bad = find_seq(pat, True, False)
        if bad != "":
            raise CmdError("misplaced sequence variable " + bad)
        tv: list[str] = []
        collect_vars(t, tv)
        if len(tv) > 0:
            raise CmdError("variable in term " + tv[0])
        sv: dict[str, Term] = {}
        qv: dict[str, list[Term]] = {}
        ok = matches(pat, t, sv, qv)
        if not ok:
            print("no match")
        else:
            pvars: list[str] = []
            collect_vars(pat, pvars)
            pvars.sort()
            out = "match"
            for v in pvars:
                if v.startswith("?*"):
                    out += " " + v + "=[" + seq_text(qv[v]) + "]"
                else:
                    out += " " + v + "=" + show(sv[v])
            print(out)
    elif name == "eval" or name == "trace":
        p = Parser(args, 0)
        t = parse_term(p)
        if p.pos < len(args):
            raise CmdError("trailing input")
        tv2: list[str] = []
        collect_vars(t, tv2)
        if len(tv2) > 0:
            raise CmdError("variable in term " + tv2[0])
        run(t, st.rules, name == "trace")


def main() -> None:
    st = State([], 1)
    lines = sys.stdin.read().splitlines()
    for line in lines:
        toks = tokenize(line)
        if len(toks) == 0:
            continue
        try:
            run_cmd(st, toks)
        except CmdError as e:
            print("error: " + str(e))


main()
```