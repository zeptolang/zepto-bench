import re
import sys

TOKEN = re.compile(r" *(?:([A-Za-z][A-Za-z0-9_]*)|([0-9]+)|'((?:[^']|'')*)'|(<>|<=|>=|[-+*=<>(),.]))")
KEYWORDS = set("""SELECT DISTINCT FROM LEFT JOIN ON WHERE GROUP BY HAVING ORDER LIMIT OFFSET AS ASC DESC OR AND NOT IS NULL
                  IN BETWEEN LIKE COUNT SUM MIN MAX CASE WHEN THEN ELSE END""".split())
AGGREGATES = ("COUNT", "SUM", "MIN", "MAX")


class QueryError(Exception):
    pass


class Table:
    def __init__(self, cols, rows):
        self.cols, self.rows = cols, rows


def tokenize(s):
    toks, pos = [], 0
    s = s.rstrip()
    while pos < len(s):
        m = TOKEN.match(s, pos)
        pos = m.end()
        word, num, string, op = m.groups()
        if word is not None:
            toks.append(("kw", word.upper()) if word.upper() in KEYWORDS else ("name", word))
        elif num is not None:
            toks.append(("int", int(num)))
        elif string is not None:
            toks.append(("str", string.replace("''", "'")))
        else:
            toks.append(("op", op))
    toks.append(("end", ""))
    return toks


class Col:
    """a column reference; resolved to an index into the joined row"""

    def __init__(self, parts, scope):
        self.parts, self.scope = parts, scope
        self.written = ".".join(parts)
        self.index = None
        self.item = None  # ORDER BY key that names an item


class Query:
    def __init__(self, text):
        self.toks = tokenize(text)
        self.i = 0
        self.cols = []       # all column references in order of the text
        self.free = []       # those in items, HAVING and ORDER BY outside of aggregates
        self.aggs = []
        self.scope = None    # number of known sources, None = all
        self.in_agg = False
        self.parse()

    def accept(self, *t):
        if self.toks[self.i] in [("kw", x) if x.isalpha() else ("op", x) for x in t]:
            self.i += 1
            return self.toks[self.i - 1][1]
        return None

    def name(self):
        self.i += 1
        assert self.toks[self.i - 1][0] == "name"
        return self.toks[self.i - 1][1]

    def many(self, f):
        xs = [f()]
        while self.accept(","):
            xs.append(f())
        return xs

    def parse(self):
        self.accept("SELECT")
        self.distinct = bool(self.accept("DISTINCT"))
        self.items = None if self.accept("*") else self.many(self.item)
        free = len(self.cols)
        self.accept("FROM")
        self.sources = [self.source()]
        self.joins = []
        while True:
            left = bool(self.accept("LEFT"))
            if not self.accept("JOIN"):
                break
            self.sources.append(self.source())
            self.accept("ON")
            self.scope = len(self.sources)
            self.joins.append((left, self.expr()))
            self.scope = None
        self.where = self.expr() if self.accept("WHERE") else None
        self.group = None
        if self.accept("GROUP"):
            self.accept("BY")
            self.group = self.many(self.column)
        self.free = [c for c in self.cols[:free] if not c.in_agg]
        after = len(self.cols)
        self.having = self.expr() if self.accept("HAVING") else None
        self.order = []
        if self.accept("ORDER"):
            self.accept("BY")
            self.order = self.many(self.key)
        self.limit, self.offset = None, 0
        if self.accept("LIMIT"):
            self.limit = self.toks[self.i][1]
            self.i += 1
            if self.accept("OFFSET"):
                self.offset = self.toks[self.i][1]
                self.i += 1
        assert self.toks[self.i][0] == "end"
        self.free += [c for c in self.cols[after:] if not c.in_agg]
        self.grouped = bool(self.group or self.having or self.aggs)

    def item(self):
        e = self.expr()
        return e, self.name() if self.accept("AS") else None

    def source(self):
        t = self.name()
        if self.accept("AS") or self.toks[self.i][0] == "name":
            return t, self.name()
        return t, t

    def key(self):
        n = len(self.cols)
        e = self.expr()
        if e[0] == "col" and len(e[1].parts) == 1 and self.items and self.toks[self.i - 1][0] == "name":
            for k, (_, alias) in enumerate(self.items):
                if alias == e[1].written:
                    del self.cols[n:]
                    e = ("item", k)
                    break
        desc = self.accept("ASC", "DESC") == "DESC"
        return e, desc

    def column(self):
        parts = [self.name()]
        if self.accept("."):
            parts.append(self.name())
        c = Col(parts, self.scope)
        c.in_agg = self.in_agg
        self.cols.append(c)
        return ("col", c)

    def expr(self):
        a = self.conj()
        while self.accept("OR"):
            a = ("or", a, self.conj())
        return a

    def conj(self):
        a = self.neg()
        while self.accept("AND"):
            a = ("and", a, self.neg())
        return a

    def neg(self):
        return ("not", self.neg()) if self.accept("NOT") else self.predicate()

    def predicate(self):
        a = self.sum()
        o = self.accept("=", "<>", "<", "<=", ">", ">=")
        if o:
            return ("cmp", o, a, self.sum())
        if self.accept("IS"):
            no = self.accept("NOT")
            self.accept("NULL")
            return ("not", ("isnull", a)) if no else ("isnull", a)
        no = self.accept("NOT")
        if self.accept("IN"):
            self.accept("(")
            e = ("in", a, self.many(self.sum))
            self.accept(")")
        elif self.accept("BETWEEN"):
            lo = self.sum()
            self.accept("AND")
            e = ("and", ("cmp", ">=", a, lo), ("cmp", "<=", a, self.sum()))
        elif self.accept("LIKE"):
            e = ("like", a, self.sum())
        else:
            return a
        return ("not", e) if no else e

    def sum(self):
        a = self.product()
        while True:
            o = self.accept("+", "-")
            if not o:
                return a
            a = ("arith", o, a, self.product())

    def product(self):
        a = self.factor()
        while self.accept("*"):
            a = ("arith", "*", a, self.factor())
        return a

    def factor(self):
        if self.accept("-"):
            return ("arith", "-", ("lit", 0), self.factor())
        if self.accept("NULL"):
            return ("lit", None)
        if self.accept("("):
            e = self.expr()
            self.accept(")")
            return e
        if self.accept("CASE"):
            branches = []
            while self.accept("WHEN"):
                cond = self.expr()
                self.accept("THEN")
                branches.append((cond, self.sum()))
            other = self.sum() if self.accept("ELSE") else ("lit", None)
            self.accept("END")
            return ("case", branches, other)
        k, v = self.toks[self.i]
        if k in ("int", "str"):
            self.i += 1
            return ("lit", v)
        fn = self.accept(*AGGREGATES)
        if fn:
            self.accept("(")
            if fn == "COUNT" and self.accept("*"):
                arg, once = None, False
            else:
                once = bool(self.accept("DISTINCT"))
                self.in_agg = True
                arg = self.expr()
                self.in_agg = False
            self.accept(")")
            self.aggs.append((fn, arg, once))
            return ("agg", len(self.aggs) - 1)
        return self.column()


def like(s, p):
    ok = [True] + [False] * len(s)
    for ch in p:
        if ch == "%":
            for i in range(1, len(s) + 1):
                ok[i] = ok[i] or ok[i - 1]
        else:
            ok = [False] + [ok[i] and (ch == "_" or ch == s[i]) for i in range(len(s))]
    return ok[-1]


COMPARE = {
    "=": lambda a, b: a == b, "<>": lambda a, b: a != b, "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
    "+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b, "like": like,
}


def compile_expr(e):
    """-> function(row, aggregate values, item values)"""
    k = e[0]
    if k == "lit":
        v = e[1]
        return lambda row, agg, out: v
    if k == "col":
        i = e[1].index
        return lambda row, agg, out: row[i]
    if k == "agg":
        i = e[1]
        return lambda row, agg, out: agg[i]
    if k == "item":
        i = e[1]
        return lambda row, agg, out: out[i]
    if k in ("cmp", "arith", "like"):
        fn = COMPARE["like" if k == "like" else e[1]]
        a, b = compile_expr(e[-2]), compile_expr(e[-1])

        def binary(row, agg, out):
            x = a(row, agg, out)
            if x is None:
                return None
            y = b(row, agg, out)
            return None if y is None else fn(x, y)
        return binary
    if k == "not":
        a = compile_expr(e[1])

        def negate(row, agg, out):
            x = a(row, agg, out)
            return None if x is None else not x
        return negate
    if k == "isnull":
        a = compile_expr(e[1])
        return lambda row, agg, out: a(row, agg, out) is None
    if k == "in":
        a, bs = compile_expr(e[1]), [compile_expr(b) for b in e[2]]

        def member(row, agg, out):
            x = a(row, agg, out)
            if x is None:
                return None
            res = False
            for b in bs:
                y = b(row, agg, out)
                if y is None:
                    res = None
                elif x == y:
                    return True
            return res
        return member
    if k == "case":
        branches = [(compile_expr(c), compile_expr(v)) for c, v in e[1]]
        other = compile_expr(e[2])

        def choose(row, agg, out):
            for cond, val in branches:
                if cond(row, agg, out):
                    return val(row, agg, out)
            return other(row, agg, out)
        return choose
    a, b = compile_expr(e[1]), compile_expr(e[2])
    strong = k == "or"  # the value that decides alone

    def logic(row, agg, out):
        x = a(row, agg, out)
        if x is strong:
            return x
        y = b(row, agg, out)
        if y is strong:
            return y
        return None if x is None or y is None else not strong
    return logic


def aggregate(fn, arg, once, rows):
    if arg is None:
        return len(rows)
    vals = [v for v in (arg(r, None, None) for r in rows) if v is not None]
    if once:
        vals = set(vals)
    if fn == "COUNT":
        return len(vals)
    if not vals:
        return None
    return {"SUM": sum, "MIN": min, "MAX": max}[fn](vals)


def run(text, tables):
    q = Query(text)
    for t, _ in q.sources:
        if t not in tables:
            raise QueryError(f"unknown table {t}")
    known = []  # (source number, source name, column)
    for n, (t, name) in enumerate(q.sources):
        known += [(n, name, c) for c in tables[t].cols]
    for c in q.cols:
        hits = [
            i for i, (n, name, col) in enumerate(known)
            if (c.scope is None or n < c.scope) and col == c.parts[-1] and (len(c.parts) == 1 or name == c.parts[0])
        ]
        if len(hits) != 1:
            raise QueryError(f"{'ambiguous' if hits else 'unknown'} column {c.written}")
        c.index = hits[0]
    if q.grouped:
        allowed = {e[1].index for e in q.group or []}
        for c in q.free:
            if c.index not in allowed:
                raise QueryError(f"column {c.written} is not grouped")

    rows = tables[q.sources[0][0]].rows
    for (t, _), (left, on) in zip(q.sources[1:], q.joins):
        cond = compile_expr(on)
        right = tables[t].rows
        nulls = (None,) * len(tables[t].cols)
        joined = []
        for a in rows:
            part = [a + b for b in right if cond(a + b, None, None)]
            joined += part or ([a + nulls] if left else [])
        rows = joined
    if q.where:
        cond = compile_expr(q.where)
        rows = [r for r in rows if cond(r, None, None)]
    if q.grouped:
        if q.group:
            idx = [e[1].index for e in q.group]
            groups = {}
            for r in rows:
                groups.setdefault(tuple(r[i] for i in idx), []).append(r)
            groups = list(groups.values())
        else:
            groups = [rows]
        aggs = [(fn, arg and compile_expr(arg), once) for fn, arg, once in q.aggs]
        units = [(g[0] if g else None, [aggregate(*a, g) for a in aggs]) for g in groups]
        if q.having:
            cond = compile_expr(q.having)
            units = [u for u in units if cond(*u, None)]
    else:
        units = [(r, None) for r in rows]
    if q.items is None:
        heads = [c for _, _, c in known]
        result = [(r, (r, None, r)) for r, _ in units]
    else:
        heads = [alias or (e[1].parts[-1] if e[0] == "col" else "?") for e, alias in q.items]
        fns = [compile_expr(e) for e, _ in q.items]
        result = []
        for row, agg in units:
            out = tuple(f(row, agg, None) for f in fns)
            result.append((out, (row, agg, out)))
    if q.distinct:
        seen = {}
        for r in result:
            seen.setdefault(r[0], r)
        result = list(seen.values())
    for e, desc in reversed(q.order):
        f = compile_expr(e)

        def rank(r):
            v = f(*r[1])
            return (0, 0) if v is None else (1, v)
        result.sort(key=rank, reverse=desc)
    result = result[q.offset:]
    if q.limit is not None:
        result = result[:q.limit]
    lines = ["|".join(heads)]
    lines += ["|".join("NULL" if v is None else str(v) for v in out) for out, _ in result]
    lines.append(f"({len(result)} rows)")
    return lines


def solve(data: str) -> str:
    lines = data.split("\n")
    tables = {}
    i = 0
    while lines[i].startswith("table "):
        _, name, count = lines[i].split()
        cols = [c.split(":") for c in lines[i + 1].split()]
        rows = []
        for line in lines[i + 2:i + 2 + int(count)]:
            rows.append(tuple(
                None if v == "" else int(v) if t == "int" else v for v, (_, t) in zip(line.split("|"), cols)
            ))
        tables[name] = Table([c for c, _ in cols], rows)
        i += 2 + int(count)
    out = []
    number = 0
    for line in lines[i:]:
        if not line.strip():
            continue
        number += 1
        out.append(f"query {number}")
        try:
            out += run(line, tables)
        except QueryError as e:
            out.append(f"error: {e}")
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
