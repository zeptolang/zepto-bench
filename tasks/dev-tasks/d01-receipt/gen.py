import random


def make(items, d, a):
    return f"{len(items)}\n" + "".join(f"{q} {p} {n}\n" for q, p, n in items) + f"{d} {a}\n"


def cases() -> list[str]:
    r = random.Random(201)
    cs = [
        make([], 0, 0),
        make([], 50, -1),
        make([(1, 1, "a")], 50, 0),  # half a cent, rounded up
        make([(-1, 1, "a")], 50, 0),  # half a cent, negative
        make([(1, 49, "x"), (-1, 49, "y")], 100, 5),
        make([(-3, 33333, "Returned lamp"), (0, 99, "Free sticker")], 33, 100000),
        make([(999, 99999999, "Exactly18character"), (-999, 99999999, "Nineteen characters"), (5, 100000, "two  spaces   inside")], 7, -(10**12)),
        make([(1, 99999, "below thousand"), (1, 100000, "a thousand"), (1, 100000000 - 1, "~"), (10, 10000000, "million")], 1, 10**12),
        make([(1, 5, "n"), (1, 45, "m")], 3, -99),  # 1.5 cents
    ]
    chars = "abcdefghijklmnopqrstuvwxyzABCDEFGH0123456789-,.%&'  "
    for n in (6, 40, 1000):
        items = []
        for _ in range(n):
            name = "".join(r.choice(chars) for _ in range(r.randint(1, 30))).strip() or "item"
            items.append((r.choice([1, 1, 2, 3, -1, r.randint(-999, 999)]), r.choice([r.randint(0, 999), r.randint(0, 99999), r.randint(0, 99999999)]), name))
        cs.append(make(items, r.randint(1, 99), r.randint(-100000, 100000)))
    cs.append(make([(999, 99999999 - i, f"bulk order {i}") for i in range(1000)], 99, 12345))
    return cs
