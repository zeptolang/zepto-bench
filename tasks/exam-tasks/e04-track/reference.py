import math
import sys
from bisect import bisect_left, bisect_right


def fmt(v: float) -> str:
    s = f"{v:.3f}"
    return "0.000" if s == "-0.000" else s


def solve(data: str) -> str:
    lines = data.split("\n")
    n = int(lines[0])
    ts, xs, ys = [], [], []
    for line in lines[1:n + 1]:
        t, x, y = line.split()
        ts.append(int(t))
        xs.append(float(x))
        ys.append(float(y))
    dist = [0.0]
    for i in range(1, n):
        dist.append(dist[-1] + math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1]))

    def travelled(t):
        if t <= ts[0]:
            return 0.0
        if t >= ts[-1]:
            return dist[-1]
        i = bisect_right(ts, t) - 1
        return dist[i] + (dist[i + 1] - dist[i]) * (t - ts[i]) / (ts[i + 1] - ts[i])

    out = []
    q = int(lines[n + 1])
    for line in lines[n + 2:n + 2 + q]:
        cmd, *a = line.split()
        if cmd == "at":
            t = int(a[0])
            if t < ts[0] or t > ts[-1]:
                out.append("outside")
                continue
            i = min(bisect_right(ts, t) - 1, n - 2)
            f = (t - ts[i]) / (ts[i + 1] - ts[i])
            out.append(fmt(xs[i] + (xs[i + 1] - xs[i]) * f) + " " + fmt(ys[i] + (ys[i + 1] - ys[i]) * f))
        elif cmd == "travel":
            out.append(fmt(travelled(int(a[1])) - travelled(int(a[0]))))
        elif cmd == "after":
            d = float(a[0])
            if d > dist[-1]:
                out.append("never")
            elif d == 0:
                out.append(fmt(ts[0]))
            else:
                i = bisect_left(dist, d)  # dist[i-1] < d <= dist[i]
                f = (d - dist[i - 1]) / (dist[i] - dist[i - 1])
                out.append(fmt(ts[i - 1] + (ts[i] - ts[i - 1]) * f))
        elif cmd == "near":
            px, py = float(a[0]), float(a[1])
            best = math.inf
            for i in range(n - 1):
                ax, ay = xs[i], ys[i]
                dx, dy = xs[i + 1] - ax, ys[i + 1] - ay
                qx, qy = px - ax, py - ay
                dot = qx * dx + qy * dy
                ll = dx * dx + dy * dy
                f = 0.0 if dot <= 0 else 1.0 if dot >= ll else dot / ll
                ex, ey = qx - f * dx, qy - f * dy
                d2 = ex * ex + ey * ey
                if d2 < best:
                    best = d2
            out.append(fmt(math.sqrt(best)))
        else:
            out.append(fmt(dist[-1] / (ts[-1] - ts[0])))
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
