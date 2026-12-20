import random


def version(r, span, pre=0.2):
    s = f"{r.choice([0, 1, 1, 2, 3][:span + 1])}.{r.randint(0, span)}.{r.randint(0, span)}"
    if r.random() < pre:
        s += f"-{r.choice(['alpha', 'beta', 'rc'])}.{r.choice([0, 1, 2, 10])}"
    return s


def key(v):
    core, _, pre = v.partition("-")
    return [int(x) for x in core.split(".")], pre or "z"


def constraint(r, known, span, loose):
    def v():
        return r.choice(known) if known and r.random() < 0.8 else version(r, span)

    alts = []
    for _ in range(r.choice([1, 1, 1, 2])):
        k = r.random()
        if k < loose:
            c = r.choice(["*", ">=0.0.0", ">=" + v(), "*,!=" + v()])
        elif k < loose + (1 - loose) * 0.5:
            c = r.choice("^^~") + v()
        elif k < loose + (1 - loose) * 0.8:
            a, b = sorted((v(), v()), key=key)
            c = f"{r.choice(['>', '>='])}{a},{r.choice(['<', '<='])}{b}"
        else:
            c = r.choice(["=", "=", "<", "<=", ">", "!="]) + v()
        alts.append(c)
    return "||".join(alts)


def make(r, npk, nver, ndeps, rounds, span=2, loose=0.4, cyclic=0.1, roots=3, pre=0.2):
    names = [r.choice(["lib", "a", "z_", "q"]) + str(i) for i in range(npk)]
    known = {n: [] for n in names}
    out = []

    def publish(i):
        n = names[i]
        v = version(r, span, pre)
        for _ in range(20 if r.random() < 0.97 else 0):
            if v not in known[n]:
                break
            v = version(r, span, pre)
        pool = [x for j, x in enumerate(names) if j != i and (j > i or r.random() < cyclic)]
        ds = r.sample(pool, min(len(pool), r.randint(0, ndeps)))
        out.append(" ".join([f"publish {n} {v}"] + [f"{d}@{constraint(r, known[d], span, loose)}" for d in ds]))
        known[n].append(v)

    for i in reversed(range(npk)):
        for _ in range(r.randint(1, nver)):
            publish(i)
    top = names[:max(roots, npk // 2)]
    for _ in range(r.randint(1, roots)):
        n = r.choice(top)
        out.append(f"require {n} {constraint(r, known[n], span, 0.6)}")
    out += ["resolve", "list"]
    for _ in range(rounds):
        for _ in range(r.randint(1, 4)):
            k = r.random()
            n = r.choice(names)
            if k < 0.35:
                publish(names.index(n))
            elif k < 0.6:
                out.append(f"yank {n} {r.choice(known[n]) if r.random() < 0.95 else version(r, span)}")
            elif k < 0.8:
                n = r.choice(top)
                out.append(f"require {n} {constraint(r, known[n], span, 0.6)}")
            else:
                out.append(f"drop {r.choice(top)}")
        out.append(r.choice(["resolve", "resolve", "upgrade"]))
        if r.random() < 0.3:
            out.append("list")
    return "\n".join(out) + "\n"


def cases() -> list[str]:
    r = random.Random(7112)
    vs = ["0.0.3", "0.0.4", "0.0.4-rc.1", "0.2.3", "0.2.9", "0.3.0-alpha.1", "0.3.0", "1.0.0-alpha.2", "1.0.0-alpha.10", "1.0.0-beta.0", "1.0.0-rc.1", "1.0.0", "1.2.0", "1.2.10", "1.2.9", "1.10.0", "2.0.0-rc.1", "2.0.0", "10.0.0"]
    cons = ["*", "^0.0.3", "^0.2.3", "~0.2.3", "~0.0.3", "^1.0.0", "~1.2.0", "^1.0.0-alpha.3", "~1.0.0-beta.0", ">=1.0.0-alpha.2,<1.0.0", "<1.0.0", "<2.0.0", "<2.0.0-rc.5", ">1.0.0-rc.1", "!=2.0.0-alpha.0", "=1.0.0-rc.1", "=1.0.1",
            "<0.0.4", "<=0.0.4-rc.1", ">=1.2.0,<1.10.0", ">10.0.0||=0.2.3", "<0.0.1||~2.0.0-rc.0,<2.0.0", "!=10.0.0,!=2.0.0", "^0.2.9-rc.1", "^0.0.4-alpha.1,!=0.0.4", ">=1.0.0-rc.0||<0.0.4"]
    rows = [f"publish p {v}" for v in vs]
    for c in cons:
        rows += [f"require p {c}", "upgrade"]
    cs = [
        "list\nresolve\nupgrade\nlist\ndrop x\nrequire x *\nresolve\nlist\npublish x 1.0.0-rc.1\nresolve\npublish x 1.0.0\npublish x 1.0.0\nresolve\nyank x 1.0.0\nyank x 1.0.0\nyank y 1.0.0\nyank x 1.0.1\nresolve\nlist\nupgrade\nlist\ndrop x\nupgrade\nresolve\nlist\n",
        "\n".join(rows) + "\n",
        # cycles, packages that are only needed by each other, the order of the requirements decides
        "publish a 1.0.0 b@*\npublish a 2.0.0 b@=1.0.0\npublish b 1.0.0 a@*\npublish b 2.0.0 a@=1.0.0\npublish c 1.0.0\npublish c 2.0.0 a@*\nrequire a *\nrequire b *\nupgrade\nlist\ndrop a\nrequire a *\nresolve\nupgrade\ndrop a\ndrop b\nlist\nrequire c <2.0.0\nresolve\nrequire c *\nresolve\nupgrade\nlist\n",
        # a package that can be avoided is avoided, even if this needs an older version of a package later in the order
        "publish top 1.0.0 x@* y@*\npublish x 1.0.0\npublish x 2.0.0 extra@*\npublish y 1.0.0 extra@*\npublish y 0.9.0\npublish extra 1.0.0\npublish y 0.8.0\nrequire top *\nresolve\nyank y 0.9.0\nresolve\nlist\nupgrade\nyank y 0.8.0\nresolve\nyank top 1.0.0\nresolve\nrequire x ^2.0.0\nresolve\nupgrade\nlist\n",
    ]
    cs.append(make(r, 4, 3, 2, 10))
    cs.append(make(r, 6, 5, 2, 25, loose=0.2, cyclic=0.3))
    cs.append(make(r, 10, 6, 3, 40, loose=0.5))
    cs.append(make(r, 12, 8, 3, 50, span=3, loose=0.35, pre=0.4))
    cs.append(make(r, 20, 8, 3, 50, span=3, loose=0.5, roots=5))
    cs.append(make(r, 30, 10, 3, 60, span=4, loose=0.45, roots=6))
    cs.append(make(r, 60, 12, 3, 60, span=5, loose=0.5, roots=8, cyclic=0.02))
    cs.append(make(r, 40, 36, 4, 50, span=6, loose=0.6, roots=8, cyclic=0.02, pre=0.1))
    return cs
