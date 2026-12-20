# Formulas as trees with mutable reference leaves; values by memoised recursion, cycles by Kosaraju on the whole sheet.
import sys
import threading

CMP = ("=", "<>", "<", "<=", ">", ">=")


class Ref:
    def __init__(self, cf, col, rf, row):
        self.cf, self.col, self.rf, self.row = cf, col, rf, row

    def txt(self):
        return ("$" if self.cf else "") + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[self.col - 1] + ("$" if self.rf else "") + str(self.row)


class Node:
    # kinds: num str log ref rng dead par neg op if not agg
    def __init__(self, kind, val=None, kids=()):
        self.kind, self.val, self.kids = kind, val, list(kids)

    def clone(self):
        v = self.val
        if self.kind == "ref":
            v = Ref(v.cf, v.col, v.rf, v.row)
        elif self.kind == "rng":
            v = [Ref(q.cf, q.col, q.rf, q.row) for q in v]
        return Node(self.kind, v, [k.clone() for k in self.kids])

    def txt(self):
        k = self.kind
        if k in ("num", "log"):
            return self.val
        if k == "str":
            return '"' + self.val + '"'
        if k == "ref":
            return self.val.txt()
        if k == "rng":
            return self.val[0].txt() + ":" + self.val[1].txt()
        if k == "dead":
            return "#REF!"
        if k == "par":
            return "(" + self.kids[0].txt() + ")"
        if k == "neg":
            return "-" + self.kids[0].txt()
        if k == "op":
            return self.kids[0].txt() + self.val + self.kids[1].txt()
        return self.val + "(" + ",".join(x.txt() for x in self.kids) + ")"

    def leaves(self):
        if self.kind in ("ref", "rng"):
            yield self
        for k in self.kids:
            yield from k.leaves()


class Wrong(Exception):
    pass


def lex(s):
    i, out = 0, []
    while i < len(s):
        c = s[i]
        if c == " ":
            i += 1
        elif c == '"':
            j = s.find('"', i + 1)
            if j < 0:
                raise Wrong
            out.append(("s", s[i + 1:j]))
            i = j + 1
        elif s.startswith("#REF!", i):
            out.append(("d", ""))
            i += 5
        elif c.isalnum() or c == "$":
            j = i
            while j < len(s) and (s[j].isalnum() or s[j] == "$"):
                j += 1
            out.append(word(s[i:j]))
            i = j
        elif s[i:i + 2] in CMP:
            out.append(("o", s[i:i + 2]))
            i += 2
        elif c in "=<>+-*/&(),:":
            out.append(("o", c))
            i += 1
        else:
            raise Wrong
    out.append(("e", ""))
    return out


def word(w):
    if w.isdigit():
        if len(w) > 15:
            raise Wrong
        return "n", w
    u = w.upper()
    if u in ("IF", "NOT", "SUM", "MIN", "MAX", "COUNT"):
        return "f", u
    if u in ("TRUE", "FALSE"):
        return "b", u
    cf = u[0] == "$"
    u = u[cf:]
    if not u or not u[0].isalpha():
        raise Wrong
    col = ord(u[0]) - 64
    u = u[1:]
    rf = u[:1] == "$"
    u = u[rf:]
    if not u.isdigit() or u[0] == "0" or len(u) > 3:
        raise Wrong
    return "r", (cf, col, rf, int(u))


LEVEL = {**{c: 1 for c in CMP}, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4}


def build(s):
    toks = lex(s)
    at = 0

    def eat(v):
        nonlocal at
        if toks[at] != ("o", v):
            raise Wrong
        at += 1

    def binary(level):  # precedence climbing
        nonlocal at
        left = prefix()
        used_cmp = False
        while toks[at][0] == "o" and LEVEL.get(toks[at][1], 0) >= level:
            op = toks[at][1]
            lv = LEVEL[op]
            if lv == 1:
                if used_cmp:
                    raise Wrong
                used_cmp = True
            at += 1
            left = Node("op", op, [left, binary(lv + 1)])
        return left

    def prefix():
        nonlocal at
        k, v = toks[at]
        at += 1
        if (k, v) == ("o", "-"):
            return Node("neg", None, [prefix()])
        if (k, v) == ("o", "("):
            e = binary(1)
            eat(")")
            return Node("par", None, [e])
        if k == "n":
            return Node("num", v)
        if k == "s":
            return Node("str", v)
        if k == "b":
            return Node("log", v)
        if k == "d":
            return Node("dead")
        if k == "r":
            return Node("ref", Ref(*v))
        if k != "f":
            raise Wrong
        eat("(")
        args = []
        while True:
            if v not in ("IF", "NOT") and toks[at][0] == "r" and toks[at + 1] == ("o", ":") and toks[at + 2][0] == "r":
                args.append(Node("rng", [Ref(*toks[at][1]), Ref(*toks[at + 2][1])]))
                at += 3
            else:
                args.append(binary(1))
            if toks[at] == ("o", ","):
                at += 1
            else:
                break
        eat(")")
        if v == "IF" and len(args) != 3 or v == "NOT" and len(args) != 1:
            raise Wrong
        return Node({"IF": "if", "NOT": "not"}.get(v, "agg"), v, args)

    e = binary(1)
    if toks[at][0] != "e":
        raise Wrong
    return e


def box(v):
    a, b = v
    return [(c, r) for r in range(min(a.row, b.row), max(a.row, b.row) + 1) for c in range(min(a.col, b.col), max(a.col, b.col) + 1)]


sheet = {}   # (col, row) -> ("n", int) / ("t", str) / ("f", Node)
cache = None
cyc = None


def analyse():
    global cache, cyc
    cache, cyc = {}, set()
    adj = {}
    for k, v in sheet.items():
        if v[0] == "f":
            d = set()
            for l in v[1].leaves():
                d.update([(l.val.col, l.val.row)] if l.kind == "ref" else box(l.val))
            adj[k] = [x for x in d if x in sheet and sheet[x][0] == "f"]
    rev = {k: [] for k in adj}
    for k in adj:
        for d in adj[k]:
            rev[d].append(k)
    seen, order = set(), []
    for s in adj:
        if s in seen:
            continue
        seen.add(s)
        st = [(s, iter(adj[s]))]
        while st:
            k, it = st[-1]
            for d in it:
                if d not in seen:
                    seen.add(d)
                    st.append((d, iter(adj[d])))
                    break
            else:
                order.append(k)
                st.pop()
    done = set()
    for s in reversed(order):
        if s in done:
            continue
        done.add(s)
        group, st = [s], [s]
        while st:
            for d in rev[st.pop()]:
                if d not in done:
                    done.add(d)
                    group.append(d)
                    st.append(d)
        if len(group) > 1 or s in adj[s]:
            cyc.update(group)


# values: None, ("n", int), ("t", str), ("b", "TRUE" or "FALSE"), ("x", error)
def truth(x):
    return "b", "TRUE" if x else "FALSE"


def number(v):
    """an operand of arithmetic"""
    if v is None:
        return "n", 0
    if v[0] == "b":
        return "n", int(v[1] == "TRUE")
    return v


def cell_value(k):
    if cache is None:
        analyse()
    if k in cache:
        return cache[k]
    v = sheet.get(k)
    if v is not None and v[0] == "f":
        v = ("x", "#CYCLE!") if k in cyc else (ev(v[1]) or ("n", 0))
    cache[k] = v
    return v


def ev(e):
    k = e.kind
    if k == "num":
        return "n", int(e.val)
    if k == "str":
        return "t", e.val
    if k == "dead":
        return "x", "#REF!"
    if k == "ref":
        return cell_value((e.val.col, e.val.row))
    if k == "par":
        return ev(e.kids[0])
    if k == "neg":
        v = number(ev(e.kids[0]))
        return v if v[0] == "x" else ("n", -v[1]) if v[0] == "n" else ("x", "#VALUE!")
    if k == "if":
        c = number(ev(e.kids[0]))
        if c[0] == "x":
            return c
        if c[0] == "t":
            return "x", "#VALUE!"
        return ev(e.kids[2 if c[1] == 0 else 1])
    if k == "log":
        return "b", e.val
    if k == "not":
        c = number(ev(e.kids[0]))
        return c if c[0] == "x" else ("x", "#VALUE!") if c[0] == "t" else truth(c[1] == 0)
    if k == "agg":
        tot, cnt, lo, hi = 0, 0, None, None
        for a in e.kids:
            vals = (cell_value(c) for c in box(a.val)) if a.kind == "rng" else (ev(a),)
            for v in vals:
                if v is None or v[0] in "tb":
                    continue
                if v[0] == "x":
                    return v
                tot, cnt = tot + v[1], cnt + 1
                lo = v[1] if lo is None or v[1] < lo else lo
                hi = v[1] if hi is None or v[1] > hi else hi
        return "n", {"SUM": tot, "COUNT": cnt, "MIN": lo or 0, "MAX": hi or 0}[e.val]
    a, b, o = ev(e.kids[0]), ev(e.kids[1]), e.val
    for v in (a, b):
        if v and v[0] == "x":
            return v
    if o == "&":
        return "t", (str(a[1]) if a else "") + (str(b[1]) if b else "")
    if o in CMP:
        if a is None and b is None:
            a = b = ("n", 0)
        zero = {"n": 0, "t": "", "b": "FALSE"}
        a = a or (b[0], zero[b[0]])
        b = b or (a[0], zero[a[0]])
        if a[0] != b[0]:
            return "x", "#VALUE!"
        sign = (a[1] > b[1]) - (a[1] < b[1])
        return truth(sign in {"=": (0,), "<>": (-1, 1), "<": (-1,), "<=": (-1, 0), ">": (1,), ">=": (0, 1)}[o])
    a, b = number(a), number(b)
    if "t" in (a[0], b[0]):
        return "x", "#VALUE!"
    x, y = a[1], b[1]
    if o == "/":
        if y == 0:
            return "x", "#DIV/0!"
        q = x // y
        if q < 0 and q * y != x:
            q += 1
        return "n", q
    return "n", x + y if o == "+" else x - y if o == "-" else x * y


def kill(l):
    l.kind, l.val = "dead", None


def cell(s):
    return ord(s[0]) - 64, int(s[1:])


def main():
    global sheet, cache
    for line in sys.stdin.read().splitlines():
        p = line.split(" ", 2)
        op = p[0]
        if op == "set":
            k, c = cell(p[1]), p[2]
            if c.startswith("="):
                try:
                    sheet[k] = ("f", build(c[1:]))
                except Wrong:
                    print("error: bad formula")
            else:
                d = c[1:] if c.startswith("-") else c
                if c.upper() in ("TRUE", "FALSE"):
                    sheet[k] = ("b", c.upper())
                else:
                    sheet[k] = ("n", int(c)) if d.isdigit() and len(d) <= 15 else ("t", c)
        elif op == "clear":
            sheet.pop(cell(p[1]), None)
        elif op == "get":
            v = cell_value(cell(p[1]))
            print(v[1] if v else "(empty)")
            continue
        elif op == "formula":
            v = sheet.get(cell(p[1]))
            print("(empty)" if v is None else "=" + v[1].txt() if v[0] == "f" else v[1])
            continue
        elif op == "show":
            (c1, r1), (c2, r2) = map(cell, p[1].split(":"))
            for r in range(r1, r2 + 1):
                row = [cell_value((c, r)) for c in range(c1, c2 + 1)]
                print("|".join(str(v[1]) if v else "" for v in row))
            continue
        elif op == "copy":
            a, b = cell(p[1]), cell(p[2])
            v = sheet.get(a)
            if v is None:
                sheet.pop(b, None)
            elif v[0] != "f":
                sheet[b] = v
            else:
                t = v[1].clone()
                for l in list(t.leaves()):
                    for q in [l.val] if l.kind == "ref" else l.val:
                        q.col += 0 if q.cf else b[0] - a[0]
                        q.row += 0 if q.rf else b[1] - a[1]
                        if not (1 <= q.col <= 26 and 1 <= q.row <= 999):
                            kill(l)
                            break
                sheet[b] = ("f", t)
        elif op == "insert":
            n = int(p[1])
            if any(r == 999 for _, r in sheet):
                print("error: sheet full")
                continue
            sheet = {(c, r + 1 if r >= n else r): v for (c, r), v in sheet.items()}
            for v in sheet.values():
                if v[0] == "f":
                    for l in list(v[1].leaves()):
                        qs = [l.val] if l.kind == "ref" else l.val
                        for q in qs:
                            q.row += q.row >= n
                        if max(q.row for q in qs) > 999:
                            kill(l)
        else:
            n = int(p[1])
            sheet = {(c, r - 1 if r > n else r): v for (c, r), v in sheet.items() if r != n}
            for v in sheet.values():
                if v[0] == "f":
                    for l in list(v[1].leaves()):
                        if l.kind == "ref":
                            if l.val.row == n:
                                kill(l)
                            elif l.val.row > n:
                                l.val.row -= 1
                        else:
                            hi, lo = sorted(l.val, key=lambda q: q.row)
                            if hi.row == lo.row == n:
                                kill(l)
                                continue
                            hi.row -= hi.row > n
                            lo.row -= lo.row >= n
        cache = None


sys.setrecursionlimit(10**6)
threading.stack_size(512 * 1024 * 1024)
th = threading.Thread(target=main)
th.start()
th.join()
