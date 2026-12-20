import re
import sys

sys.setrecursionlimit(20000)
MIN, MAX = -(2**63), 2**63 - 1
TOKEN = re.compile(r"[()]|[^() ]+")
VAR = re.compile(r"\?\*?[a-z0-9]+\Z")
INT = re.compile(r"(0|-?[1-9][0-9]*)\Z")


class Err(Exception):
    pass


# a term is a str (atom) or a tuple of terms (list)
def show(t):
    return t if isinstance(t, str) else "(" + " ".join(map(show, t)) + ")"


def size(t):
    return 1 if isinstance(t, str) else 1 + sum(map(size, t))


def is_var(t):
    return isinstance(t, str) and t[0] == "?"


def is_seq(t):
    return isinstance(t, str) and t.startswith("?*")


def atoms(t):
    if isinstance(t, str):
        yield t
    else:
        for x in t:
            yield from atoms(x)


class Reader:
    def __init__(self, toks):
        self.toks = toks
        self.i = 0
        for t in toks:
            if t[0] == "?" and not VAR.match(t):
                raise Err(f"bad variable {t}")

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def term(self):
        t = self.peek()
        if t is None:
            raise Err("unexpected end")
        if t == ")":
            raise Err("unexpected )")
        self.i += 1
        if t != "(":
            return t
        items = []
        while self.peek() != ")":
            items.append(self.term())
        self.i += 1
        return tuple(items)

    def finish(self):
        if self.i < len(self.toks):
            raise Err("trailing input")


def check_seq(t, last_only):
    """Reject misplaced sequence variables."""
    if is_seq(t):
        raise Err(f"misplaced sequence variable {t}")

    def walk(lst):
        for i, x in enumerate(lst):
            if is_seq(x):
                if last_only and i != len(lst) - 1:
                    raise Err(f"misplaced sequence variable {x}")
            elif not isinstance(x, str):
                walk(x)

    if not isinstance(t, str):
        walk(t)


def check_ground(t):
    for a in atoms(t):
        if is_var(a):
            raise Err(f"variable in term {a}")


def bind(env, var, val):
    if var in env:
        return env[var] == val
    env[var] = val
    return True


def match(p, t, env):
    if isinstance(p, str):
        return bind(env, p, t) if p[0] == "?" else p == t
    if isinstance(t, str):
        return False
    n = len(p)
    if n and is_seq(p[-1]):
        n -= 1
        if len(t) < n:
            return False
        return all(match(p[i], t[i], env) for i in range(n)) and bind(env, p[-1], t[n:])
    return len(t) == n and all(match(a, b, env) for a, b in zip(p, t))


def subst(t, env):
    if isinstance(t, str):
        return env[t] if t[0] == "?" else t
    out = []
    for x in t:
        if is_seq(x):
            out.extend(env[x])
        else:
            out.append(subst(x, env))
    return tuple(out)


def integer(t):
    if isinstance(t, str) and INT.match(t):
        v = int(t)
        if MIN <= v <= MAX:
            return v
    return None


def builtin(t):
    if isinstance(t, str) or len(t) != 3 or t[0] not in ("+", "-", "*", "<"):
        return None
    a, b = integer(t[1]), integer(t[2])
    if a is None or b is None:
        return None
    if t[0] == "<":
        return "true" if a < b else "false"
    v = a + b if t[0] == "+" else a - b if t[0] == "-" else a * b
    return str(v) if MIN <= v <= MAX else None


def step(t, rules):
    r = builtin(t)
    if r is not None:
        return "builtin", r
    for n, (lhs, rhs) in rules.items():
        env = {}
        if match(lhs, t, env):
            return f"#{n}", subst(rhs, env)
    if not isinstance(t, str):
        for i, x in enumerate(t):
            res = step(x, rules)
            if res:
                return res[0], t[:i] + (res[1],) + t[i + 1 :]
    return None


def solve(data: str) -> str:
    rules = {}
    next_rule = 1
    out = []
    for line in data.split("\n"):
        toks = TOKEN.findall(line)
        if not toks:
            continue
        cmd = toks[0]
        try:
            rd = Reader(toks[1:])
            if cmd == "rule":
                lhs = rd.term()
                if rd.peek() != "=>":
                    raise Err("expected =>")
                rd.i += 1
                rhs = rd.term()
                rd.finish()
                if is_var(lhs):
                    raise Err("bad left side")
                check_seq(lhs, True)
                check_seq(rhs, False)
                known = set(atoms(lhs))
                for a in atoms(rhs):
                    if is_var(a) and a not in known:
                        raise Err(f"unbound variable {a}")
                rules[next_rule] = (lhs, rhs)
                out.append(f"rule {next_rule}")
                next_rule += 1
            elif cmd == "drop":
                n = int(toks[1])
                if n not in rules:
                    raise Err(f"no rule {n}")
                del rules[n]
                out.append(f"dropped {n}")
            elif cmd == "rules":
                out += [f"{n}: {show(a)} => {show(b)}" for n, (a, b) in rules.items()] or ["no rules"]
            elif cmd == "match":
                p = rd.term()
                t = rd.term()
                rd.finish()
                check_seq(p, True)
                check_ground(t)
                env = {}
                if match(p, t, env):
                    s = "match"
                    for k in sorted(env):
                        v = "[" + " ".join(map(show, env[k])) + "]" if is_seq(k) else show(env[k])
                        s += f" {k}={v}"
                    out.append(s)
                else:
                    out.append("no match")
            else:
                t = rd.term()
                rd.finish()
                check_ground(t)
                n = 0
                while True:
                    res = step(t, rules)
                    if res is None:
                        out.append(f"{n}: {show(t)}")
                        break
                    if n == 300:
                        out.append("no normal form after 300 steps")
                        break
                    n += 1
                    t = res[1]
                    if size(t) > 1000:
                        out.append(f"too large after {n} steps")
                        break
                    if cmd == "trace":
                        out.append(f"{res[0]} {show(t)}")
        except Err as e:
            out.append(f"error: {e}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
