# Exact/decimal arithmetic with 40 digits: also reports results that lie too close to a rounding border.
import sys
from bisect import bisect_left, bisect_right
from decimal import Decimal as D, ROUND_HALF_UP, getcontext

getcontext().prec = 40
MARGIN = D("0.000001")


def show(v):
    q = v.quantize(D("0.001"), rounding=ROUND_HALF_UP)
    frac = abs(v) * 1000 % 1
    if abs(frac - D("0.5")) < MARGIN * 1000:
        sys.exit(f"too close to a rounding border: {v}")
    return "0.000" if q == 0 else str(q)


rd = iter(sys.stdin.read().splitlines())
n = int(next(rd))
P = []
for _ in range(n):
    t, x, y = next(rd).split()
    P.append((int(t), D(x), D(y)))
T = [p[0] for p in P]
cum = [D(0)]
for a, b in zip(P, P[1:]):
    cum.append(cum[-1] + ((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2).sqrt())
F = [(float(x), float(y)) for _, x, y in P]


def length_until(t):
    t = max(T[0], min(T[-1], t))
    j = bisect_left(T, t)
    if j == 0:
        return D(0)
    share = D(t - T[j - 1]) / (T[j] - T[j - 1])
    return cum[j - 1] * (1 - share) + cum[j] * share


def seg_dist(px, py, a, b):
    vx, vy, wx, wy = b[1] - a[1], b[2] - a[2], px - a[1], py - a[2]
    len2 = vx * vx + vy * vy
    s = (wx * vx + wy * vy) / len2 if len2 else D(0)
    if s <= 0:
        return (wx * wx + wy * wy).sqrt()
    if s >= 1:
        return ((px - b[1]) ** 2 + (py - b[2]) ** 2).sqrt()
    return abs(vx * wy - vy * wx) / len2.sqrt()


for _ in range(int(next(rd))):
    w = next(rd).split()
    if w[0] == "at":
        t = int(w[1])
        if not T[0] <= t <= T[-1]:
            print("outside")
            continue
        j = bisect_left(T, t)
        if T[j] == t:
            print(show(P[j][1]), show(P[j][2]))
        else:
            a, b = P[j - 1], P[j]
            s = D(t - a[0]) / (b[0] - a[0])
            print(show(a[1] + (b[1] - a[1]) * s), show(a[2] + (b[2] - a[2]) * s))
    elif w[0] == "travel":
        print(show(length_until(int(w[2])) - length_until(int(w[1]))))
    elif w[0] == "after":
        d = D(w[1])
        if d and min(abs(c - d) for c in cum[max(0, bisect_left(cum, d) - 1):bisect_left(cum, d) + 1]) < D("0.0001"):
            sys.exit("after: too close to a point")
        if d > cum[-1]:
            print("never")
        elif d == 0:
            print(show(D(T[0])))
        else:
            j = bisect_left(cum, d)
            print(show(T[j - 1] + (T[j] - T[j - 1]) * (d - cum[j - 1]) / (cum[j] - cum[j - 1])))
    elif w[0] == "near":
        px, py = D(w[1]), D(w[2])
        fx, fy = float(px), float(py)
        # candidates: all segments whose lower bound (distance to first end minus length) can win
        best = min(((x - fx) ** 2 + (y - fy) ** 2) for x, y in F) ** 0.5
        ans = None
        for a, b, (x, y), (x2, y2) in zip(P, P[1:], F, F[1:]):
            if ((x - fx) ** 2 + (y - fy) ** 2) ** 0.5 - ((x - x2) ** 2 + (y - y2) ** 2) ** 0.5 > best + 1:
                continue
            d = seg_dist(px, py, a, b)
            if ans is None or d < ans:
                ans = d
        print(show(ans))
    else:
        print(show(cum[-1] / (T[-1] - T[0])))
