# Second solution, written from the statement only. Terms are Python lists and strings; a step finds a path.
import string
import sys

sys.setrecursionlimit(100000)
NAME = set(string.ascii_lowercase + string.digits)


class E(Exception):
    pass


def tokenize(line):
    for ch in "()":
        line = line.replace(ch, f" {ch} ")
    return [x for x in line.split(" ") if x]


def kind(a):
    if not isinstance(a, str):
        return "list"
    if a[0] != "?":
        return "atom"
    if len(a) > 1 and set(a[1:]) <= NAME:
        return "one"
    if len(a) > 2 and a[1] == "*" and set(a[2:]) <= NAME:
        return "seq"
    return "bad"


def parse(toks, i):
    """Term at toks[i]; returns it and the next index. Uses its own stack of open lists."""
    stack = []
    while True:
        if i >= len(toks):
            raise E("unexpected end")
        t = toks[i]
        i += 1
        if t == "(":
            stack.append([])
            continue
        if t == ")":
            if not stack:
                raise E("unexpected )")
            t = stack.pop()
        if not stack:
            return t, i
        stack[-1].append(t)


def text(t):
    return t if isinstance(t, str) else "(" + " ".join([text(x) for x in t]) + ")"


def flat(t, inside=None, last=True):
    """All atoms with: is it an element of a list, and is it the last one there."""
    if isinstance(t, str):
        return [(t, inside is not None, last)]
    res = []
    for i, x in enumerate(t):
        res += flat(x, t, i == len(t) - 1)
    return res


def number(a):
    if not isinstance(a, str):
        return None
    body = a[1:] if a[0] == "-" else a
    if not body or any(c not in "0123456789" for c in body) or (body[0] == "0" and a != "0"):
        return None
    v = int(a)
    return v if -(2**63) <= v < 2**63 else None


def unify(p, t, env):
    k = kind(p)
    if k == "atom":
        return p == t
    if k in ("one", "seq"):
        return env.setdefault(p, t) == t
    if isinstance(t, str):
        return False
    if p and kind(p[-1]) == "seq":
        m = len(p) - 1
        return len(t) >= m and all([unify(a, b, env) for a, b in zip(p[:m], t)]) and unify(p[-1], t[m:], env)
    return len(p) == len(t) and all([unify(a, b, env) for a, b in zip(p, t)])


def build(t, env):
    """Returns the list of terms that t turns into (one, or any number for a sequence variable)."""
    k = kind(t)
    if k == "one":
        return [env[t]]
    if k == "seq":
        return list(env[t])
    if k == "atom":
        return [t]
    return [[y for x in t for y in build(x, env)]]


def at(t, rules):
    if isinstance(t, list) and len(t) == 3 and t[0] in ("+", "-", "*", "<"):
        a, b = number(t[1]), number(t[2])
        if a is not None and b is not None:
            if t[0] == "<":
                return "builtin", "true" if a < b else "false"
            v = {"+": a + b, "-": a - b, "*": a * b}[t[0]]
            if number(str(v)) is not None:
                return "builtin", str(v)
    for n in sorted(rules):
        env = {}
        if unify(rules[n][0], t, env):
            return f"#{n}", build(rules[n][1], env)[0]
    return None


def step(t, rules):
    """Pre-order walk with an explicit stack of (parent, index)."""
    root = [t]
    todo = [(root, 0)]
    while todo:
        parent, i = todo.pop()
        x = parent[i]
        r = at(x, rules)
        if r:
            if parent is root:
                return r
            return r[0], rebuild_path(root, parent, i, r[1])[0]
        if isinstance(x, list):
            todo += [(x, j) for j in range(len(x) - 1, -1, -1)]
    return None


def rebuild_path(u, parent, i, new):
    """Copy of u where element i of (the first visited) `parent` is replaced."""
    state = [False]

    def go(v):
        if state[0] or isinstance(v, str):
            return v
        if v is parent:
            state[0] = True
            return v[:i] + [new] + v[i + 1 :]
        return [go(w) for w in v]

    return go(u)


def main():
    rules = {}
    count = 0
    for line in sys.stdin.read().split("\n"):
        toks = tokenize(line)
        if not toks:
            continue
        cmd, args = toks[0], toks[1:]
        try:
            for a in args:
                if a not in "()" and kind(a) == "bad":
                    raise E("bad variable " + a)
            if cmd == "rules":
                for n in sorted(rules):
                    print(f"{n}: {text(rules[n][0])} => {text(rules[n][1])}")
                if not rules:
                    print("no rules")
                continue
            if cmd == "drop":
                if int(args[0]) not in rules:
                    raise E("no rule " + args[0])
                del rules[int(args[0])]
                print("dropped", args[0])
                continue
            first, i = parse(args, 0)
            second = None
            if cmd == "rule":
                if i >= len(args) or args[i] != "=>":
                    raise E("expected =>")
                i += 1
            if cmd in ("rule", "match"):
                second, i = parse(args, i)
            if i < len(args):
                raise E("trailing input")
            if cmd == "rule" and kind(first) in ("one", "seq"):
                raise E("bad left side")
            if cmd in ("rule", "match"):
                for a, inside, last in flat(first):
                    if kind(a) == "seq" and not (inside and last):
                        raise E("misplaced sequence variable " + a)
            if cmd == "rule":
                if kind(second) == "seq":
                    raise E("misplaced sequence variable " + second)
                have = [a for a, _, _ in flat(first)]
                for a, _, _ in flat(second):
                    if kind(a) != "atom" and a not in have:
                        raise E("unbound variable " + a)
                count += 1
                rules[count] = (first, second)
                print("rule", count)
                continue
            for a, _, _ in flat(second if cmd == "match" else first):
                if kind(a) != "atom":
                    raise E("variable in term " + a)
            if cmd == "match":
                env = {}
                if not unify(first, second, env):
                    print("no match")
                    continue
                print(" ".join(["match"] + [f"{v}=" + (text(env[v]) if v[1] != "*" else "[" + " ".join(map(text, env[v])) + "]") for v in sorted(env)]))
                continue
            t = first
            for n in range(301):
                r = step(t, rules)
                if r is None:
                    print(f"{n}: {text(t)}")
                    break
                if n == 300:
                    print("no normal form after 300 steps")
                    break
                t = r[1]
                s = text(t)
                if s.count("(") + len([x for x in tokenize(s) if x not in "()"]) > 1000:
                    print(f"too large after {n + 1} steps")
                    break
                if cmd == "trace":
                    print(r[0], s)
        except E as e:
            print(f"error: {e}")


main()
