import random

FIRST = ["Ann", "Bob", "Cy", "Dora", "Eli", "Fay", "Gus", "Hal", "Ida", "Jo", "ann", "ANN"]
LAST = ["Lee", "Ray", "Moe", "Stone", "Katz", "de la Cruz", "Li", ""]
DOMS = ["corp.example", "mail.example", "home.example", "a-b.test", "x", "mail.example.org"]


def style(r, s):
    k = r.random()
    if k < 0.1:
        return s.upper()
    if k < 0.2:
        return "".join(c.upper() if r.random() < 0.3 else c for c in s)
    return s


def address(r, i, doms):
    r2 = random.Random(i)
    dom = r2.choice(doms)
    local = "".join(r2.choice("abcdefghij0123456789._-") for _ in range(r2.randint(1, 8))) + r2.choice("klmnopqrstuvwxyz")
    if dom == "mail.example" and r.random() < 0.6:
        j = r.randrange(len(local))
        local = local[:j] + "." + local[j:]
    if r.random() < 0.25:
        local += "+" + r.choice(["", "shop", "a+b", "x.y", "News"])
    return style(r, local) + "@" + style(r, dom)


def make(r, n, pool, most, doms=DOMS, first=FIRST, chain=False):
    rows = [str(n)]
    for i in range(n):
        name = (r.choice(first) + " " + r.choice(LAST)).strip()
        if chain:
            ids = [i * 7919 % n, (i * 7919 + 1) % n] if i else [0]
        else:
            ids = [r.randrange(pool) for _ in range(r.randint(0, most))]
        rows.append(name + ":" + ",".join(" " + address(r, k, doms) for k in ids))
    return "\n".join(rows) + "\n"


def cases() -> list[str]:
    r = random.Random(7105)
    cs = [
        "0\n",
        "1\nZed:\n",
        "4\nAb: a@x\nAc: a+1@X\nAbc: A+2@x, a@x, a@x\naBc: A@x\n",
        # dots matter except in one domain, a subdomain is another domain
        "6\nA: a.b@mail.example\nB: ab@mail.example\nC: a.b@mail.example.org\nD: ab@mail.example.org\nE: ..A.b.+..@MAIL.example\nF: a.b@x.mail.example\n",
        # ranges
        "12\nA: k@x\nA: k@x\nB: z@x\nA: k@x\nA: k@x\nA: k@x\nB: z@x\nB: z@x\nA: k@x\nB: z@x\nA: k@x\nA: k@x\n",
        # two big groups joined by the last record
        "7\nQ: a@x\nR: b@x\nQ: a@x\nR: b@x\nS: c@x\nT:\nQ: b+@x, a@x\n",
        "5\nAa Bb: p@x\nAa Cc: p@x\nAa B b: p@x\nX: q-1@x, q_1@x, q.1@x, Q1@x, q@x-y, q@x.y\nX: q0@X.Y\n",
    ]
    cs.append(make(r, 15, 14, 2))
    cs.append(make(r, 60, 70, 3))
    cs.append(make(r, 400, 500, 3))
    cs.append(make(r, 3000, 6000, 4))
    cs.append(make(r, 8000, 8000, 0, chain=True))
    cs.append(make(r, 20000, 22000, 2))
    return cs
