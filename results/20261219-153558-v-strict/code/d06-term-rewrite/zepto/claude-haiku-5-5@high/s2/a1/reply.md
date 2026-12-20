```zepto
import sys


class Term:
    is_list: bool
    name: str
    items: list[Term]


class Rule:
    num: int
    lhs: Term
    rhs: Term


class Step:
    term: Term
    what: int


class Parser:
    toks: list[str]
    pos: int


class State:
    rules: list[Rule]
    next_num: int


def name_kind(s: str) -> int:
    # 0 = not a variable, 1 = single variable, 2 = sequence variable, -1 = bad
    if not s.startswith("?"):
        return 0
    kind = 1
    rest = s[1:]
    if s.startswith("?*"):
        kind = 2
        rest = s[2:]
    if len(rest) == 0:
        return -1
    for i in range(len(rest)):
        c = rest[i]
        if not (("a" <= c <= "z") or ("0" <= c <= "9")):
            return -1
    return kind


def is_int_name(s: str) -> bool:
    if s == "0":
        return True
    body = s
    neg = False
    if s.startswith("-"):
        neg = True
        body = s[1:]
    if len(body) == 0:
        return False
    c0 = body[0]
    if not ("1" <= c0 <= "9"):
        return False
    for i in range(len(body)):
        c = body[i]
        if not ("0" <= c <= "9"):
            return False
    if len(body) > 19:
        return False
    if len(body) == 19:
        if neg:
            return body <= "9223372036854775808"
        return body <= "9223372036854775807"
    return True


def mk_atom(s: str) -> Term:
    return Term(False, s, [])


def mk_list(items: list[Term]) -> Term:
    return Term(True, "", items)


def is_seq_atom(t: Term) -> bool:
    return (not t.is_list) and name_kind(t.name) == 2


def term_str(t: Term) -> str:
    if not t.is_list:
        return t.name
    parts: list[str] = []
    for it in t.items:
        parts.append(term_str(it))
    return "(" + " ".join(parts) + ")"


def term_eq(a: Term, b: Term) -> bool:
    if a.is_list != b.is_list:
        return False
    if not a.is_list:
        return a.name == b.name
    if len(a.items) != len(b.items):
        return False
    for i in range(len(a.items)):
        if not term_eq(a.items[i], b.items[i]):
            return False
    return True


def size(t: Term) -> int:
    if not t.is_list:
        return 1
    n = 1
    for it in t.items:
        n += size(it)
    return n


def tokenize(line: str) -> list[str]:
    toks: list[str] = []
    cur = ""
    for i in range(len(line)):
        c = line[i]
        if c == " " or c == "\t" or c == "\r":
            if cur != "":
                toks.append(cur)
            cur = ""
        elif c == "(" or c == ")":
            if cur != "":
                toks.append(cur)
            cur = ""
            toks.append(c)
        else:
            cur += c
    if cur != "":
        toks.append(cur)
    return toks


def first_bad_var(args: list[str]) -> str:
    for a in args:
        if a.startswith("?") and name_kind(a) == -1:
            return a
    return ""


def parse_term(ps: Parser) -> Term:
    if ps.pos >= len(ps.toks):
        raise ValueError("unexpected end")
    tok = ps.toks[ps.pos]
    if tok == ")":
        raise ValueError("unexpected )")
    ps.pos += 1
    if tok != "(":
        return mk_atom(tok)
    items: list[Term] = []
    while ps.pos < len(ps.toks) and ps.toks[ps.pos] != ")":
        items.append(parse_term(ps))
    if ps.pos >= len(ps.toks):
        raise ValueError("unexpected end")
    ps.pos += 1
    return mk_list(items)


def parse_args_terms(args: list[str], count: int) -> list[Term]:
    ps = Parser(args, 0)
    out: list[Term] = []
    for i in range(count):
        out.append(parse_term(ps))
    if ps.pos < len(args):
        raise ValueError("trailing input")
    return out


def find_misplaced(t: Term, pattern: bool) -> str:
    if not t.is_list:
        if name_kind(t.name) == 2:
            return t.name
        return ""
    n = len(t.items)
    for i in range(n):
        it = t.items[i]
        if is_seq_atom(it):
            if pattern and i != n - 1:
                return it.name
        else:
            r = find_misplaced(it, pattern)
            if r != "":
                return r
    return ""


def collect_vars(t: Term, out: set[str]) -> None:
    if not t.is_list:
        if name_kind(t.name) > 0:
            out.add(t.name)
        return
    for it in t.items:
        collect_vars(it, out)


def find_unbound(t: Term, lv: set[str]) -> str:
    if not t.is_list:
        if name_kind(t.name) > 0 and (t.name not in lv):
            return t.name
        return ""
    for it in t.items:
        r = find_unbound(it, lv)
        if r != "":
            return r
    return ""


def find_var(t: Term) -> str:
    if not t.is_list:
        if name_kind(t.name) > 0:
            return t.name
        return ""
    for it in t.items:
        r = find_var(it)
        if r != "":
            return r
    return ""


def build_rule(args: list[str]) -> Rule:
    bv = first_bad_var(args)
    if bv != "":
        raise ValueError("bad variable " + bv)
    ps = Parser(args, 0)
    lhs = parse_term(ps)
    if ps.pos >= len(args) or args[ps.pos] != "=>":
        raise ValueError("expected =>")
    ps.pos += 1
    rhs = parse_term(ps)
    if ps.pos < len(args):
        raise ValueError("trailing input")
    if (not lhs.is_list) and name_kind(lhs.name) > 0:
        raise ValueError("bad left side")
    bad = find_misplaced(lhs, True)
    if bad != "":
        raise ValueError("misplaced sequence variable " + bad)
    bad = find_misplaced(rhs, False)
    if bad != "":
        raise ValueError("misplaced sequence variable " + bad)
    lvars: set[str] = set()
    collect_vars(lhs, lvars)
    ub = find_unbound(rhs, lvars)
    if ub != "":
        raise ValueError("unbound variable " + ub)
    return Rule(0, lhs, rhs)


def match_term(p: Term, t: Term, singles: dict[str, Term], seqs: dict[str, list[Term]]) -> bool:
    if not p.is_list:
        k = name_kind(p.name)
        if k == 1:
            if p.name in singles:
                return term_eq(singles[p.name], t)
            singles[p.name] = t
            return True
        if k == 2:
            return False
        if t.is_list:
            return False
        return t.name == p.name
    if not t.is_list:
        return False
    n = len(p.items)
    if n > 0 and is_seq_atom(p.items[n - 1]):
        k2 = n - 1
        if len(t.items) < k2:
            return False
        for i in range(k2):
            if not match_term(p.items[i], t.items[i], singles, seqs):
                return False
        rest = t.items[k2:]
        nm = p.items[n - 1].name
        if nm in seqs:
            old = seqs[nm]
            if len(old) != len(rest):
                return False
            for j in range(len(rest)):
                if not term_eq(old[j], rest[j]):
                    return False
            return True
        seqs[nm] = rest
        return True
    if len(t.items) != n:
        return False
    for i in range(n):
        if not match_term(p.items[i], t.items[i], singles, seqs):
            return False
    return True


def inst(r: Term, singles: dict[str, Term], seqs: dict[str, list[Term]]) -> Term:
    if not r.is_list:
        if name_kind(r.name) == 1:
            return singles[r.name]
        return r
    items: list[Term] = []
    for it in r.items:
        if is_seq_atom(it):
            for x in seqs[it.name]:
                items.append(x)
        else:
            items.append(inst(it, singles, seqs))
    return mk_list(items)


def builtin(t: Term) -> Term | None:
    if len(t.items) != 3:
        return None
    op = t.items[0]
    a = t.items[1]
    b = t.items[2]
    if op.is_list or a.is_list or b.is_list:
        return None
    if not (is_int_name(a.name) and is_int_name(b.name)):
        return None
    x = big(a.name)
    y = big(b.name)
    if op.name == "<":
        if x < y:
            return mk_atom("true")
        return mk_atom("false")
    r = x
    if op.name == "+":
        r = x + y
    elif op.name == "-":
        r = x - y
    elif op.name == "*":
        r = x * y
    else:
        return None
    lo = big("-9223372036854775808")
    hi = big("9223372036854775807")
    if r < lo or r > hi:
        return None
    return mk_atom(str(int(r)))


def step_term(t: Term, rules: list[Rule]) -> Step | None:
    if t.is_list:
        b = builtin(t)
        if b is not None:
            return Step(b, 0)
    for r in rules:
        singles: dict[str, Term] = {}
        seqs: dict[str, list[Term]] = {}
        if match_term(r.lhs, t, singles, seqs):
            return Step(inst(r.rhs, singles, seqs), r.num)
    if t.is_list:
        for i in range(len(t.items)):
            sub = step_term(t.items[i], rules)
            if sub is not None:
                items: list[Term] = []
                for j in range(len(t.items)):
                    if j == i:
                        items.append(sub.term)
                    else:
                        items.append(t.items[j])
                return Step(mk_list(items), sub.what)
    return None


def run_steps(st: State, start: Term, tracing: bool) -> None:
    cur = start
    n = 0
    while True:
        s = step_term(cur, st.rules)
        if s is None:
            print(str(n) + ": " + term_str(cur))
            return
        if n >= 300:
            print("no normal form after 300 steps")
            return
        n += 1
        cur = s.term
        if size(cur) > 1000:
            print("too large after " + str(n) + " steps")
            return
        if tracing:
            if s.what == 0:
                print("builtin " + term_str(cur))
            else:
                print("#" + str(s.what) + " " + term_str(cur))


def do_rule(st: State, args: list[str]) -> None:
    try:
        r = build_rule(args)
    except ValueError as e:
        print(f"error: {e}")
        return
    r.num = st.next_num
    st.next_num += 1
    st.rules.append(r)
    print("rule " + str(r.num))


def do_drop(st: State, args: list[str]) -> None:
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


def do_rules(st: State) -> None:
    if len(st.rules) == 0:
        print("no rules")
        return
    for r in st.rules:
        print(str(r.num) + ": " + term_str(r.lhs) + " => " + term_str(r.rhs))


def do_match(args: list[str]) -> None:
    bv = first_bad_var(args)
    if bv != "":
        print("error: bad variable " + bv)
        return
    try:
        ts = parse_args_terms(args, 2)
    except ValueError as e:
        print(f"error: {e}")
        return
    p = ts[0]
    t = ts[1]
    bad = find_misplaced(p, True)
    if bad != "":
        print("error: misplaced sequence variable " + bad)
        return
    v = find_var(t)
    if v != "":
        print("error: variable in term " + v)
        return
    singles: dict[str, Term] = {}
    seqs: dict[str, list[Term]] = {}
    if not match_term(p, t, singles, seqs):
        print("no match")
        return
    names: list[str] = []
    for k in singles:
        names.append(k)
    for k in seqs:
        names.append(k)
    names = sorted(names)
    line = "match"
    for nm in names:
        if nm in seqs:
            vals: list[str] = []
            for x in seqs[nm]:
                vals.append(term_str(x))
            line += " " + nm + "=[" + " ".join(vals) + "]"
        else:
            line += " " + nm + "=" + term_str(singles[nm])
    print(line)


def do_eval(st: State, args: list[str], tracing: bool) -> None:
    bv = first_bad_var(args)
    if bv != "":
        print("error: bad variable " + bv)
        return
    try:
        ts = parse_args_terms(args, 1)
    except ValueError as e:
        print(f"error: {e}")
        return
    t = ts[0]
    v = find_var(t)
    if v != "":
        print("error: variable in term " + v)
        return
    run_steps(st, t, tracing)


def main() -> None:
    st = State([], 1)
    lines = sys.stdin.read().splitlines()
    for line in lines:
        toks = tokenize(line)
        if len(toks) == 0:
            continue
        cmd = toks[0]
        args = toks[1:]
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


main()
```