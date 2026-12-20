import random


def make(subs):
    return f"{len(subs)}\n" + "".join(" ".join(map(str, s)) + "\n" for s in subs)


def cases() -> list[str]:
    r = random.Random(203)
    cs = [
        "0\n",
        make([(5, "solo", "A", "CE")]),
        make([(5, "t", "A", "OK"), (5, "t", "A", "WA"), (5, "t", "A", "OK")]),
        make([(5, "t", "A", "WA"), (5, "t", "A", "OK"), (4, "u", "A", "WA"), (25, "u", "A", "CE")]),
        # equal rank, order by name in byte order
        make([(10, "b", "A", "OK"), (10, "a", "B", "OK"), (10, "B", "A", "OK"), (11, "_", "A", "OK"), (9, "z9", "A", "WA")]),
        # same solved and penalty, different last time
        make([(30, "x", "A", "OK"), (10, "x", "B", "OK"), (20, "y", "A", "OK"), (20, "y", "B", "OK"), (0, "w", "A", "OK"), (20, "w", "B", "OK"), (3, "w", "B", "WA")]),
        make([(0, "zero", "10", "OK"), (0, "zero", "9", "OK"), (0, "zero", "A1", "WA"), (0, "nil", "2", "WA")]),
    ]

    def rand(n, nt, np, tmax, names=None):
        names = names or [r.choice(["team", "T", "x_", "Zed"]) + str(i) for i in range(nt)]
        probs = [chr(65 + i % 26) + (str(i // 26) if i >= 26 else "") for i in range(np)]
        return make([(r.randint(0, tmax), r.choice(names), r.choice(probs), r.choices(["OK", "WA", "CE"], [3, 5, 1])[0]) for _ in range(n)])

    cs.append(rand(40, 6, 4, 10))
    cs.append(rand(200, 30, 5, 5))
    cs.append(rand(500, 12, 12, 300))
    cs.append(rand(3000, 700, 4, 40))
    cs.append(rand(30000, 9000, 8, 100000))
    cs.append(rand(30000, 60, 120, 100000))
    return cs
