import re
import sys

ROWS = 999
FUNCS = ("SUM", "MIN", "MAX", "COUNT")
SINGLE = {"IF": 3, "NOT": 1}  # functions without ranges -> number of arguments
BOOLS = {"TRUE": True, "FALSE": False}
TOKEN = re.compile(r' *(?:([A-Za-z0-9$]+)|"([^"]*)"|(#REF!)|(<>|<=|>=|[-+*/&=<>(),:]))')
REF = re.compile(r"(\$?)([A-Z])(\$?)([1-9][0-9]{0,2})")
BAD = ("bad",)


class Syntax(Exception):
    pass


class Err(str):
    pass


E_REF, E_DIV, E_VALUE, E_CYCLE = Err("#REF!"), Err("#DIV/0!"), Err("#VALUE!"), Err("#CYCLE!")


# ---------- formulas are kept as token lists: ("ref", colfix, col, rowfix, row), ("range", ref, ref), ...

def tokenize(s):
    toks = []
    pos = 0
    s = s.rstrip(" ")
    while pos < len(s):
        m = TOKEN.match(s, pos)
        if not m:
            raise Syntax
        pos = m.end()
        word, string, bad, op = m.groups()
        if word is not None:
            word = word.upper()
            r = REF.fullmatch(word)
            if r:
                toks.append(("ref", r.group(1), ord(r.group(2)) - 65, r.group(3), int(r.group(4))))
            elif word in FUNCS or word in SINGLE:
                toks.append(("fn", word))
            elif word in BOOLS:
                toks.append(("bool", word))
            elif word.isdigit() and len(word) <= 15:
                toks.append(("num", word))
            else:
                raise Syntax
        elif string is not None:
            toks.append(("str", string))
        elif bad:
            toks.append(BAD)
        else:
            toks.append(("op", op))
    out = []
    i = 0
    while i < len(toks):
        if toks[i][0] == "ref" and i + 2 < len(toks) and toks[i + 1] == ("op", ":") and toks[i + 2][0] == "ref":
            out.append(("range", toks[i], toks[i + 2]))
            i += 3
        else:
            out.append(toks[i])
            i += 1
    return out


def show_token(t):
    k = t[0]
    if k == "ref":
        return f"{t[1]}{chr(65 + t[2])}{t[3]}{t[4]}"
    if k == "range":
        return show_token(t[1]) + ":" + show_token(t[2])
    if k == "str":
        return f'"{t[1]}"'
    return "#REF!" if k == "bad" else t[1]


class Parser:
    def __init__(self, toks):
        self.toks = toks + [("end", "")]
        self.i = 0

    def op(self, *ops):
        t = self.toks[self.i]
        if t[0] == "op" and t[1] in ops:
            self.i += 1
            return t[1]
        return None

    def expect(self, op):
        if not self.op(op):
            raise Syntax

    def parse(self):
        e = self.comparison()
        if self.toks[self.i][0] != "end":
            raise Syntax
        return e

    def comparison(self):
        a = self.concat()
        o = self.op("=", "<>", "<", "<=", ">", ">=")
        return ("cmp", o, a, self.concat()) if o else a

    def chain(self, sub, *ops):
        a = sub()
        while True:
            o = self.op(*ops)
            if not o:
                return a
            a = ("cat" if o == "&" else "bin", o, a, sub())

    def concat(self):
        return self.chain(self.sum, "&")

    def sum(self):
        return self.chain(self.product, "+", "-")

    def product(self):
        return self.chain(self.unary, "*", "/")

    def unary(self):
        if self.op("-"):
            return ("neg", self.unary())
        t = self.toks[self.i]
        self.i += 1
        if t[0] == "num":
            return ("lit", int(t[1]))
        if t[0] == "str":
            return ("lit", t[1])
        if t[0] == "bool":
            return ("lit", BOOLS[t[1]])
        if t[0] == "bad":
            return ("lit", E_REF)
        if t[0] == "ref":
            return ("cell", (t[4], t[2]))
        if t == ("op", "("):
            e = self.comparison()
            self.expect(")")
            return e
        if t[0] != "fn":
            raise Syntax
        self.expect("(")
        args = [self.argument(t[1])]
        while self.op(","):
            args.append(self.argument(t[1]))
        self.expect(")")
        if len(args) != SINGLE.get(t[1], len(args)):
            raise Syntax
        return ("fn", t[1], args)

    def argument(self, fn):
        t = self.toks[self.i]
        if t[0] == "range" and fn not in SINGLE:
            self.i += 1
            return ("range", rectangle(t))
        return self.comparison()


def rectangle(t):
    _, a, b = t
    r1, r2 = sorted((a[4], b[4]))
    c1, c2 = sorted((a[2], b[2]))
    return [(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]


class Formula:
    def __init__(self, toks):
        self.toks = toks
        self.ast = Parser(toks).parse()
        deps = []
        for t in toks:
            if t[0] == "ref":
                deps.append((t[4], t[2]))
            elif t[0] == "range":
                deps.extend(rectangle(t))
        self.deps = deps

    def text(self):
        return "=" + "".join(map(show_token, self.toks))

    def change(self, ref_fn, range_fn):
        toks = [ref_fn(t) if t[0] == "ref" else range_fn(t) if t[0] == "range" else t for t in self.toks]
        return self if toks == self.toks else Formula(toks)


def both(fn):
    """range adapter that changes the corners independently"""
    def g(t):
        a, b = fn(t[1]), fn(t[2])
        return BAD if a is BAD or b is BAD else ("range", a, b)
    return g


def show_value(v):
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return "" if v is None else str(v)


# ---------- the sheet

class Sheet:
    def __init__(self):
        self.cells = {}
        self.memo = {}

    def value(self, key):
        """Tarjan's algorithm: components come out in dependency order"""
        if key in self.memo:
            return self.memo[key]
        cells, memo = self.cells, self.memo
        index, low, on = {}, {}, set()
        comp = []
        work = [(key, None)]
        while work:
            k, it = work.pop()
            if it is None:
                if k in memo or k in index:
                    continue
                content = cells.get(k)
                if not isinstance(content, Formula):
                    memo[k] = content
                    continue
                index[k] = low[k] = len(index)
                comp.append(k)
                on.add(k)
                it = iter(content.deps)
            again = False
            for d in it:
                if d in on:
                    low[k] = min(low[k], index[d])
                elif d not in memo:
                    c = cells.get(d)
                    if isinstance(c, Formula):
                        work.append((k, it))
                        work.append((d, None))
                        again = True
                        break
                    memo[d] = c
            if again:
                continue
            if low[k] == index[k]:
                i = comp.index(k)
                group = comp[i:]
                del comp[i:]
                on.difference_update(group)
                if len(group) > 1 or k in cells[k].deps:
                    for g in group:
                        memo[g] = E_CYCLE
                else:
                    v = self.eval(cells[k].ast)
                    memo[k] = 0 if v is None else v
            if work and k in on:
                p = work[-1][0]
                low[p] = min(low[p], low[k])
        return memo[key]

    def eval(self, e):
        k = e[0]
        if k == "lit":
            return e[1]
        if k == "cell":
            return self.memo.get(e[1])
        if k == "neg":
            v = self.eval(e[1])
            if isinstance(v, Err):
                return v
            return E_VALUE if isinstance(v, str) else -(v or 0)
        if k == "fn":
            return self.call(e[1], e[2])
        a, b = self.eval(e[2]), self.eval(e[3])
        if isinstance(a, Err):
            return a
        if isinstance(b, Err):
            return b
        o = e[1]
        if k == "cat":
            return show_value(a) + show_value(b)
        if k == "bin":
            if isinstance(a, str) or isinstance(b, str):
                return E_VALUE
            a, b = a or 0, b or 0
            if o == "+":
                return a + b
            if o == "-":
                return a - b
            if o == "*":
                return a * b
            if b == 0:
                return E_DIV
            q = abs(a) // abs(b)
            return q if (a < 0) == (b < 0) else -q
        if a is None:
            a = 0 if b is None else type(b)()
        if b is None:
            b = type(a)()
        if type(a) is not type(b):
            return E_VALUE
        return {"=": a == b, "<>": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[o]

    def call(self, name, args):
        if name == "IF":
            c = self.eval(args[0])
            if isinstance(c, Err):
                return c
            if isinstance(c, str):
                return E_VALUE
            return self.eval(args[1] if c else args[2])
        if name == "NOT":
            v = self.eval(args[0])
            if isinstance(v, Err):
                return v
            return E_VALUE if isinstance(v, str) else not v
        nums = []
        for a in args:
            for v in [self.memo.get(k) for k in a[1]] if a[0] == "range" else [self.eval(a)]:
                if isinstance(v, Err):
                    return v
                if isinstance(v, int) and not isinstance(v, bool):
                    nums.append(v)
        if name == "COUNT":
            return len(nums)
        if not nums:
            return 0
        return {"SUM": sum, "MIN": min, "MAX": max}[name](nums)

    def rebuild(self, move, ref_fn, range_fn):
        new = {}
        for (r, c), v in self.cells.items():
            r = move(r)
            if r is not None:
                new[r, c] = v.change(ref_fn, range_fn) if isinstance(v, Formula) else v
        self.cells = new


def parse_cell(s):
    return int(s[1:]), ord(s[0]) - 65


def solve(data: str) -> str:
    sh = Sheet()
    out = []
    for line in data.split("\n"):
        if not line:
            continue
        cmd, _, rest = line.partition(" ")
        if cmd == "set":
            name, _, content = rest.partition(" ")
            if content[0] == "=":
                try:
                    v = Formula(tokenize(content[1:]))
                except Syntax:
                    out.append("error: bad formula")
                    continue
            elif re.fullmatch(r"-?[0-9]{1,15}", content):
                v = int(content)
            elif content.upper() in BOOLS:
                v = BOOLS[content.upper()]
            else:
                v = content
            sh.cells[parse_cell(name)] = v
        elif cmd == "clear":
            sh.cells.pop(parse_cell(rest), None)
        elif cmd == "get":
            v = sh.value(parse_cell(rest))
            out.append("(empty)" if v is None else show_value(v))
            continue
        elif cmd == "formula":
            v = sh.cells.get(parse_cell(rest))
            out.append("(empty)" if v is None else v.text() if isinstance(v, Formula) else show_value(v))
            continue
        elif cmd == "show":
            a, b = map(parse_cell, rest.split(":"))
            for r in range(a[0], b[0] + 1):
                vs = [sh.value((r, c)) for c in range(a[1], b[1] + 1)]
                out.append("|".join(map(show_value, vs)))
            continue
        elif cmd == "copy":
            a, b = map(parse_cell, rest.split(" "))
            v = sh.cells.get(a)
            dr, dc = b[0] - a[0], b[1] - a[1]

            def moved(t):
                c = t[2] if t[1] else t[2] + dc
                r = t[4] if t[3] else t[4] + dr
                return ("ref", t[1], c, t[3], r) if 0 <= c < 26 and 1 <= r <= ROWS else BAD

            if v is None:
                sh.cells.pop(b, None)
            else:
                sh.cells[b] = v.change(moved, both(moved)) if isinstance(v, Formula) else v
        elif cmd == "insert":
            n = int(rest)
            if any(r == ROWS for r, _ in sh.cells):
                out.append("error: sheet full")
                continue

            def down(t):
                if t[4] < n:
                    return t
                return BAD if t[4] == ROWS else (*t[:4], t[4] + 1)

            sh.rebuild(lambda r: r + (r >= n), down, both(down))
        else:
            n = int(rest)

            def up(t):
                return BAD if t[4] == n else (*t[:4], t[4] - (t[4] > n))

            def up_range(t):
                _, a, b = t
                if a[4] == b[4] == n:
                    return BAD
                ra = a[4] - (a[4] > n or (a[4] == n and b[4] < n))
                rb = b[4] - (b[4] > n or (b[4] == n and a[4] < n))
                return ("range", (*a[:4], ra), (*b[:4], rb))

            sh.rebuild(lambda r: None if r == n else r - (r > n), up, up_range)
        sh.memo = {}
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
