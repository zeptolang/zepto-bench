```zepto
import sys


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
    counter: int
    what: int


class Parser:
    toks: list[str]
    pos: int


class CmdError(Exception):
    pass


def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur: str = ""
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


def valid_var(tok: str) -> bool:
    if tok.startswith("?*"):
        rest = tok[2:]
    else:
        rest = tok[1:]
    if rest == "":
        return False
    for c in rest:
        if c not in "abcdefghijklmnopqrstuvwxyz0123456789":
            return False
    return True


def is_int(s: str) -> bool:
    if s == "0":
        return True
    neg = s.startswith("-")
    body = s[1:] if neg else s
    if len(body) == 0 or len(body) > 19:
        return False
    if body[0] not in "123456789":
        return False
    for c in body:
        if c not in "0123456789":
            return False
    if len(body) < 19:
        return True
    if neg:
        return body <= "9223372036854775808"
    return body <= "9223372036854775807"


def to_int(s: str) -> int:
    neg = s.startswith("-")
    start = 1 if neg else 0
    v = 0
    for i in range(start, len(s)):
        d = ord(s[i]) - 48
        if neg:
            v = v * 10 - d
        else:
            v = v * 10 + d
    return v


def parse_term(p: Parser) -> Term:
    if p.pos >= len(p.toks):
        raise CmdError("unexpected end")
    tok: str = p.toks[p.pos]
    if tok == ")":
        raise CmdError("unexpected )")
    p.pos += 1
    if tok == "(":
        items: list[Term] = []
        while True:
            if p.pos >= len(p.toks):
                raise CmdError("unexpected end")
            if p.toks[p.pos] == ")":
                p.pos += 1
                break
            items.append(parse_term(p))
        return Term(1, "", items)
    return Term(0, tok, [])


def show(t: Term) -> str:
    if t.kind == 0:
        return t.text
    parts: list[str] = []
    for e in t.items:
        parts.append(show(e))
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


def size(t: Term) -> int:
    n = 1
    if t.kind == 1:
        for e in t.items:
            n += size(e)
    return n


def find_var(t: Term) -> str:
    if t.kind == 0:
        if t.text.startswith("?"):
            return t.text
        return ""
    for e in t.items:
        r = find_var(e)
        if r != "":
            return r
    return ""


def collect_vars(t: Term, out: list[str]) -> None:
    if t.kind == 0:
        if t.text.startswith("?"):
            out.append(t.text)
        return
    for e in t.items:
        collect_vars(e, out)


def find_misplaced(t: Term, pat: bool) -> str:
    if t.kind == 0:
        if t.text.startswith("?*"):
            return t.text
        return ""
    n = len(t.items)
    for i in range(n):
        e = t.items[i]
        if e.kind == 0:
            if e.text.startswith("?*") and pat and i != n - 1:
                return e.text
        else:
            r = find_misplaced(e, pat)
            if r != "":
                return r
    return ""


def builtin(t: Term) -> Term | None:
    if t.kind != 1 or len(t.items) != 3:
        return None
    op: Term = t.items[0]
    a: Term = t.items[1]
    b: Term = t.items[2]
    if op.kind != 0 or a.kind != 0 or b.kind != 0:
        return None
    if not is_int(a.text) or not is_int(b.text):
        return None
    if op.text == "<":
        x = to_int(a.text)
        y = to_int(b.text)
        if x < y:
            return Term(0, "true", [])
        return Term(0, "false", [])
    if op.text == "+" or op.text == "-" or op.text == "*":
        bx = big(to_int(a.text))
        by = big(to_int(b.text))
        if op.text == "+":
            r = bx + by
        elif op.text == "-":
            r = bx - by
        else:
            r = bx * by
        if r > big(9223372036854775807) or r < big(-9223372036854775807 - 1):
            return None
        return Term(0, str(int(r)), [])
    return None


def match_pat(p: Term, t: Term, binds: dict[str, Term]) -> bool:
    if p.kind == 0:
        if p.text.startswith("?"):
            if p.text in binds:
                return term_eq(binds[p.text], t)
            binds[p.text] = t
            return True
        return t.kind == 0 and t.text == p.text
    if t.kind != 1:
        return False
    n = len(p.items)
    has_seq = False
    if n > 0:
        last = p.items[n - 1]
        if last.kind == 0 and last.text.startswith("?*"):
            has_seq = True
    m = n
    if has_seq:
        m = n - 1
        if len(t.items) < m:
            return False
    elif len(t.items) != n:
        return False
    for i in range(m):
        if not match_pat(p.items[i], t.items[i], binds):
            return False
    if has_seq:
        name = p.items[n - 1].text
        wrapped = Term(1, "", t.items[m:])
        if name in binds:
            return term_eq(binds[name], wrapped)
        binds[name] = wrapped
    return True


def inst(r: Term, binds: dict[str, Term]) -> Term:
    if r.kind == 0:
        if r.text.startswith("?"):
            return binds[r.text]
        return r
    items: list[Term] = []
    for e in r.items:
        if e.kind == 0 and e.text.startswith("?*"):
            for x in binds[e.text].items:
                items.append(x)
        else:
            items.append(inst(e, binds))
    return Term(1, "", items)


def step(t: Term, st: State) -> Term | None:
    b = builtin(t)
    if b is not None:
        st.what = 0
        return b
    for rule in st.rules:
        binds: dict[str, Term] = {}
        if match_pat(rule.lhs, t, binds):
            st.what = rule.num
            return inst(rule.rhs, binds)
    if t.kind == 1:
        for i in range(len(t.items)):
            r = step(t.items[i], st)
            if r is not None:
                items: list[Term] = []
                for j in range(len(t.items)):
                    if j == i:
                        items.append(r)
                    else:
                        items.append(t.items[j])
                return Term(1, "", items)
    return None


def run_steps(t: Term, st: State, trace: bool) -> None:
    cur: Term = t
    n = 0
    while True:
        r = step(cur, st)
        if r is None:
            print(f"{n}: {show(cur)}")
            return
        if n == 300:
            print("no normal form after 300 steps")
            return
        w = st.what
        n += 1
        if size(r) > 1000:
            print(f"too large after {n} steps")
            return
        cur = r
        if trace:
            if w == 0:
                print("builtin " + show(cur))
            else:
                print(f"#{w} " + show(cur))


def cmd_rule(args: list[str], st: State) -> None:
    p = Parser(args, 0)
    lhs = parse_term(p)
    if p.pos >= len(args) or args[p.pos] != "=>":
        raise CmdError("expected =>")
    p.pos += 1
    rhs = parse_term(p)
    if p.pos < len(args):
        raise CmdError("trailing input")
    if lhs.kind == 0 and lhs.text.startswith("?"):
        raise CmdError("bad left side")
    m = find_misplaced(lhs, True)
    if m != "":
        raise CmdError("misplaced sequence variable " + m)
    m = find_misplaced(rhs, False)
    if m != "":
        raise CmdError("misplaced sequence variable " + m)
    lv: list[str] = []
    collect_vars(lhs, lv)
    rv: list[str] = []
    collect_vars(rhs, rv)
    for v in rv:
        if v not in lv:
            raise CmdError("unbound variable " + v)
    st.counter += 1
    st.rules.append(Rule(st.counter, lhs, rhs))
    print(f"rule {st.counter}")


def cmd_drop(args: list[str], st: State) -> None:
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
        print(f"dropped {n}")
    else:
        print(f"error: no rule {n}")


def cmd_rules(st: State) -> None:
    if len(st.rules) == 0:
        print("no rules")
        return
    for r in st.rules:
        print(f"{r.num}: {show(r.lhs)} => {show(r.rhs)}")


def cmd_match(args: list[str], st: State) -> None:
    p = Parser(args, 0)
    pat = parse_term(p)
    t = parse_term(p)
    if p.pos < len(args):
        raise CmdError("trailing input")
    m = find_misplaced(pat, True)
    if m != "":
        raise CmdError("misplaced sequence variable " + m)
    v = find_var(t)
    if v != "":
        raise CmdError("variable in term " + v)
    binds: dict[str, Term] = {}
    if not match_pat(pat, t, binds):
        print("no match")
        return
    keys = sorted(binds.keys())
    line = "match"
    for k in keys:
        b = binds[k]
        if k.startswith("?*"):
            inner: list[str] = []
            for x in b.items:
                inner.append(show(x))
            line += " " + k + "=[" + " ".join(inner) + "]"
        else:
            line += " " + k + "=" + show(b)
    print(line)


def cmd_eval(args: list[str], st: State, trace: bool) -> None:
    p = Parser(args, 0)
    t = parse_term(p)
    if p.pos < len(args):
        raise CmdError("trailing input")
    v = find_var(t)
    if v != "":
        raise CmdError("variable in term " + v)
    run_steps(t, st, trace)


def run_command(toks: list[str], st: State) -> None:
    name = toks[0]
    args: list[str] = toks[1:]
    for a in args:
        if a.startswith("?") and not valid_var(a):
            raise CmdError("bad variable " + a)
    if name == "rule":
        cmd_rule(args, st)
    elif name == "drop":
        cmd_drop(args, st)
    elif name == "rules":
        cmd_rules(st)
    elif name == "match":
        cmd_match(args, st)
    elif name == "eval":
        cmd_eval(args, st, False)
    elif name == "trace":
        cmd_eval(args, st, True)


def main() -> None:
    st = State([], 0, 0)
    lines = sys.stdin.read().splitlines()
    for line in lines:
        toks = tokenize(line)
        if len(toks) == 0:
            continue
        try:
            run_command(toks, st)
        except CmdError as e:
            print("error: " + str(e))


main()
```