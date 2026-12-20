# Direct search in the order of the statement: first complete set found is the best one.
# Domains are bit masks, kept consistent by propagation; neededness is checked by reachability.
import sys
from functools import cmp_to_key


class V:
    def __init__(self, s):
        self.s = s
        core, dash, pre = s.partition("-")
        self.core = [int(x) for x in core.split(".")]
        self.pre = None
        if dash:
            t, n = pre.split(".")
            self.pre = [["alpha", "beta", "rc"].index(t), int(n)]


def cmp(a, b):
    if a.core != b.core:
        return -1 if a.core < b.core else 1
    if a.pre == b.pre:
        return 0
    if a.pre is None:
        return 1
    if b.pre is None:
        return -1
    return -1 if a.pre < b.pre else 1


def plain(a, b, c):
    return V(f"{a}.{b}.{c}")


def holds(cond, v):
    if cond == "*":
        return True
    for op in ("!=", "<=", ">=", "=", "<", ">", "~", "^"):
        if cond.startswith(op):
            w = V(cond[len(op):])
            break
    d = cmp(v, w)
    if op == "~":
        return d >= 0 and cmp(v, plain(w.core[0], w.core[1] + 1, 0)) < 0
    if op == "^":
        a, b, c = w.core
        hi = plain(a + 1, 0, 0) if a else plain(0, b + 1, 0) if b else plain(0, 0, c + 1)
        return d >= 0 and cmp(v, hi) < 0
    return {"!=": d != 0, "<=": d <= 0, ">=": d >= 0, "=": d == 0, "<": d < 0, ">": d > 0}[op]


memo = {}


def fits(con, v):
    k = (con, v.s)
    if k not in memo:
        ok = False
        for alt in con.split("||"):
            conds = alt.split(",")
            if not all(holds(c, v) for c in conds):
                continue
            if v.pre is None or any("-" in c and V(c.lstrip("!=<>~^")).core == v.core for c in conds):
                ok = True
        memo[k] = ok
    return memo[k]


pk = {}        # name -> list of [V, deps dict, withdrawn, dict of optional deps]
req = []       # [name, constraint]
inst = {}      # name -> version text


def search(reqs, keep):
    names = [n for n, _ in reqs] + sorted(set(pk) - {n for n, _ in reqs})
    pref, deps, maybe = {}, {}, {}
    for n in names:
        vs = [e for e in pk.get(n, []) if not e[2] or (keep and inst.get(n) == e[0].s)]
        vs.sort(key=cmp_to_key(lambda a, b: cmp(b[0], a[0])))
        if keep:
            vs.sort(key=lambda e: inst.get(n) != e[0].s)
        pref[n] = [e[0] for e in vs]
        deps[n] = [e[1] for e in vs]
        maybe[n] = [e[3] for e in vs]
    table = {}

    def mask(d, con):
        if (d, con) not in table:
            table[d, con] = sum(1 << i for i, v in enumerate(pref.get(d, [])) if fits(con, v))
        return table[d, con]

    roots = {n for n, _ in reqs}

    def propagate(dom, must):
        # dom: name -> mask of versions still possible (0 = cannot be in the set); must: names that are in the set
        again = True
        while again:
            again = False
            for n in names:
                m = dom[n]
                if not m:
                    if n in must:
                        return False
                    continue
                good = 0
                common = None
                for i, ds in enumerate(deps[n]):
                    if any(d in must and d in dom and not dom[d] & mask(d, c) for d, c in maybe[n][i].items()):
                        continue
                    if m >> i & 1 and all(dom.get(d, 0) & mask(d, c) for d, c in ds.items()):
                        good |= 1 << i
                        common = set(ds) if common is None else common & set(ds)
                if good != m:
                    dom[n] = good
                    again = True
                    if not good:
                        if n in must:
                            return False
                        continue
                if n in must:
                    if good & (good - 1) == 0:  # decided: what it can live with
                        for d, c in maybe[n][good.bit_length() - 1].items():
                            if d in dom and dom[d] & ~mask(d, c):
                                dom[d] &= mask(d, c)
                                again = True
                    for d in common:
                        u = 0
                        for i, ds in enumerate(deps[n]):
                            if good >> i & 1:
                                u |= mask(d, ds[d])
                        if d not in must or dom[d] & ~u:
                            must.add(d)
                            dom[d] &= u
                            again = True
            # what can still be needed?
            reach, todo = set(roots), list(roots)
            while todo:
                n = todo.pop()
                for i, ds in enumerate(deps[n]):
                    if dom[n] >> i & 1:
                        for d in ds:
                            if d in dom and d not in reach:
                                reach.add(d)
                                todo.append(d)
            for n in names:
                if dom[n] and n not in reach:
                    dom[n] = 0
                    again = True
        return True

    def rec(k, dom, must):
        if not propagate(dom, must):
            return None
        while k < len(names) and not dom[names[k]]:
            k += 1
        if k == len(names):
            return {n: pref[n][dom[n].bit_length() - 1].s for n in names if dom[n]}
        n = names[k]
        if n not in must:
            r = rec(k + 1, {**dom, n: 0}, set(must))
            if r is not None:
                return r
        for i in range(len(pref[n])):
            if dom[n] >> i & 1:
                r = rec(k + 1, {**dom, n: 1 << i}, must | {n})
                if r is not None:
                    return r
        return None

    dom = {n: (1 << len(pref[n])) - 1 for n in names}
    for n, c in reqs:
        dom[n] &= mask(n, c)
    return rec(0, dom, set(roots))


def entry(n, s):
    return next((e for e in pk.get(n, []) if e[0].s == s), None)


for line in sys.stdin.read().splitlines():
    w = line.split()
    if not w:
        continue
    if w[0] == "publish":
        if entry(w[1], w[2]):
            print("error:", w[1], w[2], "exists")
        else:
            pk.setdefault(w[1], []).append([V(w[2]), dict(d.split("@") for d in w[3:] if "?" not in d), False, dict(d.split("?@") for d in w[3:] if "?" in d)])
    elif w[0] == "yank":
        e = entry(w[1], w[2])
        if e is None:
            print("error: no", w[1], w[2])
        elif e[2]:
            print("error:", w[1], w[2], "is yanked")
        else:
            e[2] = True
    elif w[0] == "require":
        for r in req:
            if r[0] == w[1]:
                r[1] = w[2]
                break
        else:
            req.append([w[1], w[2]])
    elif w[0] == "drop":
        if any(r[0] == w[1] for r in req):
            req = [r for r in req if r[0] != w[1]]
        else:
            print("error:", w[1], "is not required")
    elif w[0] == "list":
        for n in sorted(inst):
            who = []
            for m in sorted(inst):
                _, hard, _, soft = entry(m, inst[m])
                if n in hard or n in soft:
                    who.append(m if n in hard else m + "?")
            if any(r[0] == n for r in req):
                who.insert(0, "project")
            new = entry(n, inst[n])[0]
            for v, _, gone, _ in pk[n]:
                if not gone and v.pre is None and cmp(v, new) > 0:
                    new = v
            print(n, inst[n], "by", ",".join(who) or "-", *([f"({new.s} available)"] if new.s != inst[n] else []))
        if not inst:
            print("nothing installed")
    else:
        keep = w[0] == "resolve"
        sol = search(req, keep)
        if sol is None:
            k = 1
            while search(req[:k], keep) is not None:
                k += 1
            print("conflict", req[k - 1][0])
            continue
        print("ok", len(sol))
        for n in sorted(set(sol) | set(inst)):
            a, b = inst.get(n), sol.get(n)
            if a != b:
                print(f"+ {n} {b}" if a is None else f"- {n} {a}" if b is None else f"~ {n} {a} -> {b}")
        inst = sol
