import operator
import re
import sys

TAGS = {"alpha": 0, "beta": 1, "rc": 2, None: 3}
COND = re.compile(r"(!=|<=|>=|[=<>~^])(.*)")
OPS = {"=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def parse_version(s):
    core, _, pre = s.partition("-")
    a, b, c = map(int, core.split("."))
    tag, n = None, 0
    if pre:
        tag, n = pre.split(".")
    return a, b, c, TAGS[tag], int(n)


def show(v):
    s = f"{v[0]}.{v[1]}.{v[2]}"
    return s if v[3] == 3 else f"{s}-{('alpha', 'beta', 'rc')[v[3]]}.{v[4]}"


class Constraint:
    cache = {}

    def __init__(self, text):
        self.alts = []
        for alt in text.split("||"):
            conds, previews = [], set()
            for cond in alt.split(","):
                if cond == "*":
                    continue
                op, v = COND.fullmatch(cond).groups()
                v = parse_version(v)
                if v[3] < 3:
                    previews.add(v[:3])
                if op in OPS:
                    conds.append((OPS[op], v))
                    continue
                a, b, c = v[:3]
                if op == "~":
                    top = (a, b + 1, 0)
                elif a:
                    top = (a + 1, 0, 0)
                elif b:
                    top = (0, b + 1, 0)
                else:
                    top = (0, 0, c + 1)
                conds += [(operator.ge, v), (operator.lt, (*top, 3, 0))]
            self.alts.append((conds, previews))
        self.memo = {}

    @staticmethod
    def get(text):
        if text not in Constraint.cache:
            Constraint.cache[text] = Constraint(text)
        return Constraint.cache[text]

    def fits(self, v):
        r = self.memo.get(v)
        if r is None:
            r = self.memo[v] = any(
                (v[3] == 3 or v[:3] in previews) and all(op(v, w) for op, w in conds) for conds, previews in self.alts
            )
        return r


class Manager:
    def __init__(self):
        self.packages = {}      # name -> {version: [(dep, constraint, optional)]}
        self.yanked = set()
        self.required = {}      # in order
        self.installed = {}

    def solve(self, reqs, usable, fixed):
        """any solution that agrees with fixed (name -> version or None for 'not in the set')"""
        chosen = {}
        options = {}            # needed but not chosen -> fitting versions
        limits = {}             # constraints from optional dependencies of chosen versions

        def need(name, con, undo):
            """False if this cannot work"""
            if name in chosen:
                return con.fits(chosen[name])
            old = options.get(name)
            if old is None:
                old_list = usable.get(name, ())
                if name in fixed:
                    old_list = [v for v in old_list if v == fixed[name]]
                for c in limits.get(name, ()):
                    old_list = [v for v in old_list if c.fits(v)]
            else:
                old_list = old
            new = [v for v in old_list if con.fits(v)]
            undo.append((name, old))
            options[name] = new
            return bool(new)

        def restore(undo):
            for name, old in reversed(undo):
                if old is None:
                    del options[name]
                else:
                    options[name] = old

        def search():
            if not options:
                return True
            name = min(options, key=lambda n: (len(options[n]), n))
            versions = options.pop(name)
            for v in versions:
                chosen[name] = v
                undo = []
                deps = self.packages[name][v]
                soft = [(d, c) for d, c, optional in deps if optional]
                for d, c in soft:
                    limits.setdefault(d, []).append(c)
                # an optional dependency only matters here if the package is needed already
                if (
                    all(need(d, c, undo) for d, c in soft if d in chosen or d in options)
                    and all(need(d, c, undo) for d, c, optional in deps if not optional)
                    and search()
                ):
                    return True
                restore(undo)
                for d, _ in soft:
                    limits[d].pop()
                del chosen[name]
            options[name] = versions
            return False

        start = []
        if all(need(n, c, start) for n, c in reqs) and search():
            return chosen
        return None

    def select(self, keep):
        """-> (solution, None) or (None, name of the requirement)"""
        usable = {}
        for name, vs in self.packages.items():
            mine = self.installed.get(name) if keep else None
            good = [v for v in vs if (name, v) not in self.yanked or v == mine]
            good.sort(reverse=True)
            if mine in good:
                good.remove(mine)
                good.insert(0, mine)
            usable[name] = good
        reqs = list(self.required.items())
        best = self.solve(reqs, usable, {})
        if best is None:
            for k in range(1, len(reqs) + 1):
                if self.solve(reqs[:k], usable, {}) is None:
                    return None, reqs[k - 1][0]
        fixed = {}
        for name in list(self.required) + sorted(n for n in self.packages if n not in self.required):
            for v in [None] + usable.get(name, []):
                if best.get(name) == v:
                    break
                if v is None and name in self.required:
                    continue
                fixed[name] = v
                other = self.solve(reqs, usable, fixed)
                if other is not None:
                    best = other
                    break
            fixed[name] = best.get(name)
        return best, None

    def listing(self):
        if not self.installed:
            return ["nothing installed"]
        users = {n: ["project"] if n in self.required else [] for n in self.installed}
        for n in sorted(self.installed):
            for d, _, optional in self.packages[n][self.installed[n]]:
                if d in users:
                    users[d].append(n + "?" * optional)
        out = []
        for n in sorted(self.installed):
            v = self.installed[n]
            top = max((w for w in self.packages[n] if w[3] == 3 and (n, w) not in self.yanked), default=v)
            more = f" ({show(top)} available)" if top > v else ""
            out.append(f"{n} {show(v)} by {','.join(users[n]) or '-'}{more}")
        return out


def solve(data: str) -> str:
    m = Manager()
    out = []
    for line in data.split("\n"):
        if not line:
            continue
        cmd, *a = line.split(" ")
        if cmd in ("publish", "yank"):
            name, v = a[0], parse_version(a[1])
            known = m.packages.get(name, {})
            if cmd == "publish":
                if v in known:
                    out.append(f"error: {name} {a[1]} exists")
                    continue
                deps = [d.split("@") for d in a[2:]]
                m.packages.setdefault(name, {})[v] = [(d.rstrip("?"), Constraint.get(c), d.endswith("?")) for d, c in deps]
            elif v not in known:
                out.append(f"error: no {name} {a[1]}")
            elif (name, v) in m.yanked:
                out.append(f"error: {name} {a[1]} is yanked")
            else:
                m.yanked.add((name, v))
        elif cmd == "require":
            m.required[a[0]] = Constraint.get(a[1])
        elif cmd == "drop":
            if a[0] in m.required:
                del m.required[a[0]]
            else:
                out.append(f"error: {a[0]} is not required")
        elif cmd == "list":
            out += m.listing()
        else:
            sol, culprit = m.select(cmd == "resolve")
            if sol is None:
                out.append(f"conflict {culprit}")
                continue
            out.append(f"ok {len(sol)}")
            for n in sorted({*sol, *m.installed}):
                old, new = m.installed.get(n), sol.get(n)
                if old is None:
                    out.append(f"+ {n} {show(new)}")
                elif new is None:
                    out.append(f"- {n} {show(old)}")
                elif old != new:
                    out.append(f"~ {n} {show(old)} -> {show(new)}")
            m.installed = dict(sol)
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
