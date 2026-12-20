"""The strong comparison, with intervals: python3 web/strong.py results/<run> ... (the first language is the base)"""
import json, math, random, sys
from collections import defaultdict
F = {"go-sheet": "main.go", "go": "main.go", "zepto": "main.zepto"}
D = defaultdict(lambda: defaultdict(list)); rows = defaultdict(list)
for p in sys.argv[1:]:
    for l in open(p + "/services.jsonl"):
        r = json.loads(l); L = r["log"]
        code = open(f"{p}/{r['dir']}/{F.get(r['lang'], 'main.py')}").read()
        cost = sum(s["output_tokens"] * .5e-4 + s["input_tokens"] * .1e-4 for s in L)          # cents
        D[r["lang"]][r["task"]].append((cost, sum(s["output_tokens"] for s in L), code.count("\n"), len(code)))
        rows[r["lang"]].append(r)
def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n; m = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{100 * (m - h):.0f}-{100 * (m + h):.0f}%"
mean = lambda v: sum(v) / len(v)
rnd = random.Random(1)
print(f"{'':10}{'first try':>18}{'in the end':>12}{'cents':>7}{'tokens':>8}{'lines':>7}{'chars':>7}{'attacks':>9}   cost and lines of Zepto relative to it (95%, resampling services and samples)")
for l in sorted(D, key=lambda l: mean([mean([x[0] for x in v]) for v in D[l].values()])):
    R, T = rows[l], D[l]; k = sum(r["works"] and r["attempts"] == 1 for r in R)
    col = [mean([mean([x[i] for x in v]) for v in T.values()]) for i in range(4)]
    s = f"{l:10}{k:>4}/{len(R)} {wilson(k, len(R)):>9}{sum(r['works'] for r in R):>8}/{len(R)}{col[0]:>7.2f}{col[1]:>8.0f}{col[2]:>7.0f}{col[3]:>7.0f}{sum(x['result'] == 'hole' for r in R for x in r['attacks']):>5}/{sum(len(r['attacks']) for r in R)}"
    for i in (0, 2):
        ks, B = sorted(T), []
        for _ in range(3000):
            c = rnd.choices(ks, k=len(ks)); pick = lambda X, k: mean([x[i] for x in rnd.choices(X[k], k=len(X[k]))])
            B.append(sum(pick(D["zepto"], k) for k in c) / sum(pick(T, k) for k in c))
        B.sort(); s += f"   {sum(mean([x[i] for x in D['zepto'][k]]) for k in ks) / sum(mean([x[i] for x in T[k]]) for k in ks):.2f}x ({B[75]:.2f}-{B[2925]:.2f})"
    print(s)
