import random
from bisect import bisect_left, bisect_right
from decimal import Decimal as D, getcontext

getcontext().prec = 40


def num(r, centi):
    s = "-" if centi < 0 else ""
    a, b = divmod(abs(centi), 100)
    if b == 0:
        return f"{s}{a}"
    if b % 10 == 0 and r.random() < 0.7:
        return f"{s}{a}.{b // 10}"
    return f"{s}{a}.{b:02d}"


def safe(v):
    """not close to a rounding border"""
    return abs(abs(v) * 1000 % 1 - D("0.5")) > D("0.005")


def make(r, n, q, step, dt, mix, scale=1, origin=(0, 0), stand=0.1, t0=0):
    pts = []
    t, (x, y) = t0, origin
    for _ in range(n):
        pts.append((t, x, y))
        t += r.randint(1, dt)
        if r.random() >= stand:
            x += r.randint(-step, step) * scale
            y += r.randint(-step, step) * scale
    T = [p[0] for p in pts]
    P = [(D(a) / 100, D(b) / 100) for _, a, b in pts]
    cum = [D(0)]
    for a, b in zip(P, P[1:]):
        cum.append(cum[-1] + ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2).sqrt())
    assert cum[-1] <= 10**6

    def until(t):
        t = max(T[0], min(T[-1], t))
        i = min(bisect_right(T, t) - 1, n - 2)
        return cum[i] + (cum[i + 1] - cum[i]) * (t - T[i]) / (T[i + 1] - T[i])

    def near(px, py):
        best = None
        for a, b in zip(P, P[1:]):
            vx, vy, wx, wy = b[0] - a[0], b[1] - a[1], px - a[0], py - a[1]
            l2 = vx * vx + vy * vy
            s = min(D(1), max(D(0), (wx * vx + wy * vy) / l2)) if l2 else D(0)
            d = (wx - s * vx) ** 2 + (wy - s * vy) ** 2
            if best is None or d < best:
                best = d
        return best.sqrt()

    rows = []
    left = 50
    while len(rows) < q:
        k = r.choices(["at", "travel", "after", "near", "speed"], mix)[0]
        anytime = lambda: max(0, r.choice([r.randint(T[0] - dt, T[-1] + dt), r.randint(T[0], T[-1]), r.choice(T)]))
        if k == "at":
            t = anytime()
            if T[0] <= t <= T[-1]:
                i = min(bisect_right(T, t) - 1, n - 2)
                f = D(t - T[i]) / (T[i + 1] - T[i])
                if not all(safe(P[i][c] + (P[i + 1][c] - P[i][c]) * f) for c in (0, 1)):
                    continue
            rows.append(f"at {t}")
        elif k == "travel":
            a, b = sorted((anytime(), anytime()))
            if safe(until(b) - until(a)):
                rows.append(f"travel {a} {b}")
        elif k == "after":
            c = 0 if r.random() < 0.01 else r.randint(1, min(99999999, int(cum[-1] * 100) * 21 // 20 + 100))
            d = D(c) / 100
            if c:
                i = bisect_left(cum, d)
                if any(abs(v - d) < D("0.001") for v in cum[max(0, i - 1):i + 1]):
                    continue
                if i < n and not safe(T[i - 1] + (T[i] - T[i - 1]) * (d - cum[i - 1]) / (cum[i] - cum[i - 1])):
                    continue
            rows.append("after " + num(r, c))
        elif k == "near":
            if not left:
                continue
            i = r.randrange(n)
            px = pts[i][1] + r.randint(-4 * step, 4 * step) * scale
            py = pts[i][2] + r.randint(-4 * step, 4 * step) * scale
            if n < 1000 and not safe(near(D(px) / 100, D(py) / 100)):
                continue
            left -= 1
            rows.append(f"near {num(r, px)} {num(r, py)}")
        elif safe(cum[-1] / (T[-1] - T[0])):
            rows.append("speed")
    head = [str(n)] + [f"{t} {num(r, x)} {num(r, y)}" for t, x, y in pts]
    return "\n".join(head + [str(q)] + rows) + "\n"


def cases() -> list[str]:
    r = random.Random(7104)
    cs = [
        "2\n5 1.5 -2.25\n6 1.5 -2.25\n9\nat 5\nat 6\nat 7\nat 4\ntravel 0 100\nafter 0\nafter 0.01\nnear 1.5 -2.25\nnear 4.5 1.75\n",
        # results around zero must not get a minus sign
        "3\n0 -0.01 0\n100000 0 -0.01\n1000000000 0 0\n8\nat 99999\nat 0\nat 100000\nat 98000\nat 999999999\nspeed\ntravel 3 3\nat 1000000000\n",
        "5\n10 0 0\n20 10 0\n30 10 0\n40 10 0\n50 10 10\n9\nafter 9.99\nafter 10.01\nafter 20.01\ntravel 20 40\ntravel 15 45\ntravel 0 5\nnear 12 -1\nnear 5 3\nnear 100 10\n",
        "2\n0 -999999.99 999999.99\n1000000000 -299999.99 299999.99\n5\nat 1\nat 123456789\nafter 999999\nspeed\nnear -300000.99 300000.99\n",
    ]
    mix = [4, 4, 4, 3, 1]
    cs.append(make(r, 3, 30, 3000, 20, mix))
    cs.append(make(r, 10, 60, 5000, 30, mix, origin=(-100000, 2500), t0=12345))
    cs.append(make(r, 50, 200, 400, 100, mix, scale=25, stand=0.4))
    cs.append(make(r, 300, 400, 30000, 5000, mix, t0=998000000))
    cs.append(make(r, 400, 1000, 10, 3, mix, scale=100, stand=0.6))
    cs.append(make(r, 5000, 5000, 9000, 2000, [4, 4, 4, 0.04, 0.001]))
    cs.append(make(r, 20000, 20000, 3000, 900, [4, 4, 4, 0.005, 0.001]))
    return cs
