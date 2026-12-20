# Direct transcription of the rules: keeps full history, recomputes by bisecting on prefix sums.
import sys
from bisect import bisect_right

rows = sys.stdin.read().split()
L, W, P = int(rows[0]), int(rows[1]), int(rows[2])
hist = {}  # name -> [times, prefix costs, ban, requests]
for i in range(3, len(rows), 3):
    t, who, cost = int(rows[i]), rows[i + 1], int(rows[i + 2])
    h = hist.setdefault(who, [[], [0], None, 0])
    h[3] += 1
    times, pre = h[0], h[1]
    if h[2] is not None and t < h[2]:
        print("banned", h[2])
        continue
    total = pre[-1]
    used = total - pre[bisect_right(times, t - W)]
    if used + cost <= L:
        times.append(t)
        pre.append(total + cost)
        print("ok", L - used - cost)
    elif cost > L:
        print("too big")
    else:
        # earliest time e: total - pre[#times <= e-W] <= L - cost
        lo, hi = t, t + W
        while lo < hi:
            mid = (lo + hi) // 2
            if total - pre[bisect_right(times, mid - W)] + cost <= L:
                hi = mid
            else:
                lo = mid + 1
        h[2] = max(t + P, lo)
        print("limit", h[2])
for who in sorted(hist):
    h = hist[who]
    print(f"{who} {len(h[0])}/{h[3]} {h[1][-1]}")
