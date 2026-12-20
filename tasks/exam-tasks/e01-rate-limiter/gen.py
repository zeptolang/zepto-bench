import random


def make(r, limit, window, penalty, n, names, maxcost, maxstep, start=0):
    t = start
    rows = [f"{limit} {window} {penalty}"]
    for _ in range(n):
        if r.random() < 0.7:
            t += r.randint(0, maxstep)
        rows.append(f"{min(t, 10**15)} {r.choice(names)} {r.randint(1, maxcost)}")
    return "\n".join(rows) + "\n"


def cases() -> list[str]:
    r = random.Random(7101)
    cs = [
        "3 10 5\n",
        "1 1 0\n0 a 1\n0 a 1\n1 a 1\n1 a 1\n2 a 2\n",
        "10 100 0\n5 x 4\n5 x 4\n5 x 4\n105 x 10\n105 x 1\n",
        "1000 1000000000000000 1000000000000000\n0 Z 1000\n1000000000000000 Z 1\n1000000000000000 _ 1000\n1000000000000000 _ 1000\n1000000000000000 z9 7\n",
        # a later request with a small cost is still banned although it would fit
        "4 8 0\n0 q 1\n1 q 3\n2 q 4\n3 q 1\n8 q 1\n9 q 4\n10 q 1\n17 q 5\n17 q 4\n",
        "5 50 7\n" + "".join(f"{i * 3} {'abC_'[i % 4]} {1 + i % 3}\n" for i in range(40)),
    ]
    cs.append(make(r, 10, 20, 5, 60, ["ann", "bob"], 5, 4))
    cs.append(make(r, 10, 20, 40, 200, ["ann", "Ann", "a_n"], 12, 3))
    cs.append(make(r, 1000, 10**12, 10**11, 400, [f"u{i}" for i in range(7)], 900, 10**11, 10**13))
    cs.append(make(r, 50, 1000, 0, 3000, [f"client{i}" for i in range(40)], 30, 20))
    cs.append(make(r, 1000, 5000, 10, 25000, ["busy", "busier"], 4, 12))
    cs.append(make(r, 30, 100000, 2000, 40000, [f"host_{i}" for i in range(3000)], 12, 30))
    return cs
