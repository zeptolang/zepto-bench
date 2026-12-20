# Tree-walking evaluator over environments {source: row}; values wrapped for sorting; LIKE through regular expressions.
import functools
import re
import sys

CMPS = ["=", "<>", "<", "<=", ">", ">="]
WORDS = {"select", "distinct", "from", "left", "join", "on", "where", "group", "by", "having", "order", "limit", "offset",
         "as", "asc", "desc", "or", "and", "not", "is", "null", "in", "between", "like", "count", "sum", "min", "max",
         "case", "when", "then", "else", "end"}


class Failure(Exception):
    pass


class P:
    def __init__(self, s):
        self.t = []
        for m in re.finditer(r"'(?:[^']|'')*'|\w+|<>|<=|>=|[^\s\w]", s):
            x = m.group()
            if x[0] == "'":
                self.t.append(("'", x[1:-1].replace("''", "'")))
            elif x[0].isdigit():
                self.t.append(("0", int(x)))
            elif x.lower() in WORDS:
                self.t.append(("k", x.lower()))
            elif x[0].isalpha():
                self.t.append(("n", x))
            else:
                self.t.append(("k", x))
        self.t += [("$", "$")] * 3
        self.p = 0

    def see(self, *w):
        return self.t[self.p][0] == "k" and self.t[self.p][1] in w

    def take(self, *w):
        if self.see(*w):
            self.p += 1
            return True
        return False

    def must(self, w):
        if not self.take(w):
            raise AssertionError((w, self.t[self.p]))

    def next(self):
        self.p += 1
        return self.t[self.p - 1][1]

    def expr(self, level=0):
        # levels: 0 or, 1 and, 2 not, 3 predicate, 4 sum, 5 product, 6 factor
        if level in (0, 1):
            w = ("or", "and")[level]
            parts = [self.expr(level + 1)]
            while self.take(w):
                parts.append(self.expr(level + 1))
            return parts[0] if len(parts) == 1 else [w, parts]
        if level == 2:
            return ["not", self.expr(2)] if self.take("not") else self.expr(3)
        if level == 3:
            a = self.expr(4)
            if self.see(*CMPS):
                o = self.next()
                return ["cmp", o, a, self.expr(4)]
            if self.take("is"):
                inv = self.take("not")
                self.must("null")
                return ["null?", a, inv]
            inv = self.take("not")
            if self.take("in"):
                self.must("(")
                bs = [self.expr(4)]
                while self.take(","):
                    bs.append(self.expr(4))
                self.must(")")
                r = ["in", a, bs]
            elif self.take("between"):
                x = self.expr(4)
                self.must("and")
                r = ["between", a, x, self.expr(4)]
            elif self.take("like"):
                r = ["like", a, self.expr(4)]
            else:
                return a
            return ["not", r] if inv else r
        if level in (4, 5):
            a = self.expr(level + 1)
            while self.see(*(("+", "-") if level == 4 else ("*",))):
                o = self.next()
                a = ["math", o, a, self.expr(level + 1)]
            return a
        if self.take("-"):
            return ["minus", self.expr(6)]
        if self.take("("):
            e = self.expr()
            self.must(")")
            return e
        if self.take("null"):
            return ["const", None]
        if self.see("count", "sum", "min", "max"):
            f = self.next()
            self.must("(")
            unique = self.take("distinct")
            if f == "count" and self.take("*"):
                e = None
            else:
                e = self.expr()
            self.must(")")
            return ["agg", f, e, unique]
        if self.take("case"):
            # nested: [if, condition, value, rest]
            self.must("when")
            return self.branch()
        if self.t[self.p][0] in "0'":
            return ["const", self.next()]
        return self.column()

    def branch(self):
        c = self.expr()
        self.must("then")
        v = self.expr(4)
        if self.take("when"):
            return ["if", c, v, self.branch()]
        rest = self.expr(4) if self.take("else") else ["const", None]
        self.must("end")
        return ["if", c, v, rest]

    def column(self):
        assert self.t[self.p][0] == "n", self.t[self.p]
        a = self.next()
        if self.take("."):
            return ["col", a, self.next(), None]
        return ["col", None, a, None]


def columns(e, in_agg=False):
    """all column nodes below e in text order, with a flag"""
    if not isinstance(e, list) or not e:
        return
    if e[0] == "col":
        yield e, in_agg
        return
    for x in e[1:] if isinstance(e[0], str) else e:
        yield from columns(x, in_agg or e[0] == "agg")


def has_agg(e):
    return isinstance(e, list) and bool(e) and (e[0] == "agg" or (e[0] != "const" and any(map(has_agg, e))))


def ev(e, env, group):
    k = e[0]
    if k == "const":
        return e[1]
    if k == "col":
        src, j = e[3]
        row = env[src]
        return None if row is None else row[j]
    if k == "agg":
        if e[2] is None:
            return len(group)
        best, cnt, used = None, 0, set()
        for g in group:
            v = ev(e[2], g, None)
            if v is None or v in used:
                continue
            if e[3]:
                used.add(v)
            cnt += 1
            if best is None:
                best = v
            elif e[1] == "sum":
                best += v
            elif e[1] == "min" and v < best or e[1] == "max" and v > best:
                best = v
        return cnt if e[1] == "count" else best
    if k in ("or", "and"):
        vals = [ev(x, env, group) for x in e[1]]
        if (k == "or") in vals:
            return k == "or"
        return None if None in vals else k == "and"
    if k == "if":
        return ev(e[2] if ev(e[1], env, group) is True else e[3], env, group)
    if k == "null?":
        return (ev(e[1], env, group) is None) != e[2]
    if k == "in":
        return ev(["or", [["cmp", "=", e[1], b] for b in e[2]]], env, group)
    if k == "between":
        return ev(["and", [["cmp", ">=", e[1], e[2]], ["cmp", "<=", e[1], e[3]]]], env, group)
    vals = [ev(x, env, group) for x in e[(2 if k in ("cmp", "math") else 1):]]
    if None in vals:
        return None
    if k == "not":
        return not vals[0]
    if k == "minus":
        return -vals[0]
    a, b = vals
    if k == "like":
        rx = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in b)
        return re.fullmatch(rx, a, re.S) is not None
    o = e[1]
    if k == "math":
        return a + b if o == "+" else a - b if o == "-" else a * b
    s = (a > b) - (a < b)
    return s in {"=": [0], "<>": [1, -1], "<": [-1], "<=": [-1, 0], ">": [1], ">=": [1, 0]}[o]


def answer(text, db):
    p = P(text)
    p.must("select")
    distinct = p.take("distinct")
    items = None
    if not p.take("*"):
        items = []
        while True:
            e = p.expr()
            items.append((e, p.next() if p.take("as") else None))
            if not p.take(","):
                break
    p.must("from")
    srcs, joins = [], []

    def source():
        t = p.next()
        if p.take("as") or p.t[p.p][0] == "n":
            srcs.append((t, p.next()))
        else:
            srcs.append((t, t))

    source()
    while p.see("left", "join"):
        left = p.take("left")
        p.must("join")
        source()
        p.must("on")
        joins.append((left, p.expr()))
    where = p.expr() if p.take("where") else None
    by = []
    if p.take("group"):
        p.must("by")
        by.append(p.column())
        while p.take(","):
            by.append(p.column())
    having = p.expr() if p.take("having") else None
    keys = []
    if p.take("order"):
        p.must("by")
        while True:
            e = None
            if p.t[p.p][0] == "n" and (p.t[p.p + 1][0] == "$" or p.t[p.p + 1] in [("k", w) for w in ("asc", "desc", ",", "limit")]):
                for j, it in enumerate(items or []):
                    if it[1] == p.t[p.p][1]:
                        e = j
                        p.next()
            if e is None:
                e = p.expr()
            down = p.take("desc")
            if not down:
                p.take("asc")
            keys.append((e, down))
            if not p.take(","):
                break
    lim = off = None
    if p.take("limit"):
        lim = p.next()
        if p.take("offset"):
            off = p.next()
    assert p.t[p.p][0] == "$", p.t[p.p]

    for t, _ in srcs:
        if t not in db:
            raise Failure("unknown table " + t)

    def bind(e, upto):
        for c, _ in columns(e):
            found = [(i, db[t][0].index(c[2])) for i, (t, n) in enumerate(srcs[:upto]) if c[2] in db[t][0] and c[1] in (None, n)]
            full = c[2] if c[1] is None else c[1] + "." + c[2]
            if not found:
                raise Failure("unknown column " + full)
            if len(found) > 1:
                raise Failure("ambiguous column " + full)
            c[3] = found[0]

    n = len(srcs)
    sel = [e for e, _ in items or []]
    real_keys = [e for e, _ in keys if not isinstance(e, int)]
    for e in sel:
        bind(e, n)
    for i, (_, on) in enumerate(joins):
        bind(on, i + 2)
    for e in [where] + by + [having] + real_keys:
        bind(e, n)
    grouped = bool(by) or having is not None or any(map(has_agg, sel + real_keys))
    if grouped:
        ok = [c[3] for c in by]
        for e in sel + [having] + real_keys:
            for c, inside in columns(e):
                if not inside and c[3] not in ok:
                    raise Failure(f"column {c[2] if c[1] is None else c[1] + '.' + c[2]} is not grouped")

    envs = [[r] for r in db[srcs[0][0]][1]]
    for (left, on), (t, _) in zip(joins, srcs[1:]):
        new = []
        for env in envs:
            size = len(new)
            for r in db[t][1]:
                cand = env + [r]
                if ev(on, cand, None) is True:
                    new.append(cand)
            if left and len(new) == size:
                new.append(env + [None])
        envs = new
    if where is not None:
        envs = [e for e in envs if ev(where, e, None) is True]
    if grouped:
        if by:
            order, parts = [], {}
            for e in envs:
                k = repr([ev(c, e, None) for c in by])
                if k not in parts:
                    parts[k] = []
                    order.append(k)
                parts[k].append(e)
            units = [(parts[k][0], parts[k]) for k in order]
        else:
            units = [(None, envs)]
        if having is not None:
            units = [u for u in units if ev(having, *u) is True]
    else:
        units = [(e, None) for e in envs]
    if items is None:
        head = [c for t, _ in srcs for c in db[t][0]]
        res = [([v for (t, _), r in zip(srcs, u[0]) for v in (r if r is not None else [None] * len(db[t][0]))], u) for u in units]
    else:
        head = [a if a else e[2] if e[0] == "col" else "?" for e, a in items]
        res = [([ev(e, *u) for e in sel], u) for u in units]
    if distinct:
        kept, seen = [], set()
        for r in res:
            if tuple(r[0]) not in seen:
                seen.add(tuple(r[0]))
                kept.append(r)
        res = kept
    if keys:
        dec = [([r[0][e] if isinstance(e, int) else ev(e, *r[1]) for e, _ in keys], i, r) for i, r in enumerate(res)]

        def order_fn(x, y):
            for a, b, (_, down) in zip(x[0], y[0], keys):
                if a == b:
                    continue
                less = a is None or (b is not None and a < b)
                return 1 if less == down else -1
            return x[1] - y[1]
        dec.sort(key=functools.cmp_to_key(order_fn))
        res = [d[2] for d in dec]
    if off:
        res = res[off:]
    if lim is not None:
        res = res[:lim]
    print("|".join(head))
    for r, _ in res:
        print("|".join("NULL" if v is None else str(v) for v in r))
    print(f"({len(res)} rows)")


def main():
    ls = sys.stdin.read().split("\n")
    db, i = {}, 0
    while ls[i].startswith("table "):
        _, name, cnt = ls[i].split(" ")
        spec = [c.split(":") for c in ls[i + 1].split(" ")]
        i += 2
        rows = []
        for _ in range(int(cnt)):
            rows.append([None if not v else int(v) if t == "int" else v for v, (_, t) in zip(ls[i].split("|"), spec)])
            i += 1
        db[name] = ([c[0] for c in spec], rows)
    for no, l in enumerate([x for x in ls[i:] if x.strip()], 1):
        print("query", no)
        try:
            answer(l, db)
        except Failure as e:
            print("error:", e)


main()
