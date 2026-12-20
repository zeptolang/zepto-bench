import random

HOPS = ["core", "lab", "uplink", "dmz", "a1", "7", "office", "backup"]


def show(a):
    return f"{a >> 24}.{a >> 16 & 255}.{a >> 8 & 255}.{a & 255}"


def network(r, pool, bits=32):
    n = r.choice([8, 12, 16, 20, 24, 28, 30, 31, 32, r.randint(0, 32)])
    a = r.choice(pool) ^ (r.getrandbits(bits) if bits else 0)
    a &= 0xFFFFFFFF << (32 - n) & 0xFFFFFFFF
    return a, n


def spoil(r, s):
    k = r.randrange(9)
    i = r.randrange(len(s) + 1)
    if k == 0:
        return s[:i] + r.choice("./0 x-+".replace(" ", "")) + s[i:]
    if k == 1 and len(s) > 1:
        return s[:i] + s[i + 1:]
    if k == 2:
        return s.split("/")[0]
    if k == 3:
        return s.replace(".", ".0", 1)
    if k == 4:
        return s.split("/")[0] + "/" + r.choice(["33", "032", "00", "", "-1", "99999999999999999999", "8/8", "1a"])
    if k == 5:
        return s.replace(".", ".256.", 1)
    if k == 6:
        return s.replace(".", "", 1)
    if k == 7:
        return s + "."
    return r.choice(["", "1"]) + s.replace(".", "..", 1)


def make(r, n, pool, bits, wrong, mix, lists):
    rows, known = [], []
    for _ in range(n):
        c = r.choices(["add", "del", "get", "split"], mix)[0]
        if c == "get":
            s = show(r.choice(pool) ^ r.getrandbits(bits))
            if r.random() < wrong:
                s = spoil(r, s)
            rows.append("get " + (s or "x"))
            continue
        if c == "add" or not known or r.random() < 0.2:
            a, l = network(r, pool, bits)
            if r.random() < wrong / 3:
                a |= 1
        else:
            a, l = r.choice(known)
        s = f"{show(a)}/{l}"
        known.append((a, l))
        if c == "split" and l < 32:
            known.append((a, l + 1))
        if r.random() < wrong:
            s = spoil(r, s)
        rows.append(f"{c} {s or 'x'}" + (f" {r.choice(HOPS)}" if c == "add" else ""))
    for i in range(lists):
        rows.insert(len(rows) * (i + 1) // lists, "list")
    return "\n".join(rows) + "\n"


def cases() -> list[str]:
    r = random.Random(7103)
    cs = [
        "list\n",
        "get 0.0.0.0\nadd 0.0.0.0/0 x\nget 0.0.0.0\nget 255.255.255.255\nsplit 0.0.0.0/0\nlist\nget 127.255.255.255\nget 128.0.0.0\ndel 0.0.0.0/0\ndel 0.0.0.0/1\nget 1.1.1.1\nlist\n",
        "add 255.255.255.255/32 a\nadd 255.255.255.254/31 b\nsplit 255.255.255.254/31\nsplit 255.255.255.255/32\nsplit 255.255.255.254/32\nlist\nadd 128.0.0.0/1 c\nget 255.255.255.253\nget 127.0.0.1\nadd 128.0.0.0/1 c\n",
        "get 1.2.3\nget 1.2.3.4.5\nget 1.2.3.256\nget 1.2.3.04\nget 1.2.3.00\nget 1.2.3.0\nget 1..2.3\nget .1.2.3\nget 1.2.3.\nget 1.2.3.4/32\nget +1.2.3.4\nget 1.2.3.-4\nget a.b.c.d\nget 1234567890.1.1.1\nget 1.2.3.4x\nget 99999999999999999999999999.1\n",
        "add 1.2.3.4 x\nadd 1.2.3.4/ x\nadd / x\nadd /8 x\nadd 1.2.3/8/8 x\nadd 1.2.3/a x\nadd 1.2.3/99 x\nadd 1.2.3.4/033 x\nadd 1.2.3.4/99999999999999999999 x\nadd 1.2.3.4/31 x\nadd 1.2.3.4/30 x\nadd 1.2.3.4/29 x\nadd 1.2.3.4/00 x\nadd 1.2.3.4/0 x\nadd 1.2.3.4/-1 x\nadd 1.2.3.4/+8 x\ndel 1.2.3.4\ndel 1.2.3.4/8\nsplit 1.0.0.0/8\nsplit 01.0.0.0/8\ndel 1.2.3.4/30\nlist\n",
    ]
    cs.append(make(r, 80, [0x0A000000], 4, 0.0, [5, 2, 5, 2], 3))
    cs.append(make(r, 150, [0xC0A80000, 0xC0A80100], 8, 0.3, [5, 1, 4, 2], 3))
    cs.append(make(r, 300, [0x0A000000, 0x80000000, 0x7FFFFFFF], 6, 0.05, [4, 3, 5, 4], 4))
    pool = [r.getrandbits(32) for _ in range(30)]
    cs.append(make(r, 2000, pool, 10, 0.05, [5, 2, 5, 2], 5))
    cs.append(make(r, 5000, pool, 14, 0.01, [6, 1, 5, 1], 2))
    pool = [r.getrandbits(32) for _ in range(3000)]
    cs.append(make(r, 20000 - 2, pool, 16, 0.002, [6, 1, 8, 1], 2))
    return cs
