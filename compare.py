"""Compare a Zepto run with the languages of the main langbench run (Haiku only).

    python3 compare.py results/<zepto run> ../langbench/results/<main run>
"""
import json, math, random, sys
from collections import defaultdict

def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n
    m = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{100 * (m - h):.0f}-{100 * (m + h):.0f}"

tok, inp = defaultdict(lambda: defaultdict(int)), defaultdict(int)
first, solved, n, cap = (defaultdict(int) for _ in range(4))
for run in sys.argv[1:]:
    for l in open(run + "/samples.jsonl"):
        s = json.loads(l)
        if "haiku" in s["model"]:
            k = s["lang"]; n[k] += 1; first[k] += bool(s["first_try"]); solved[k] += s["result"] == "pass"
    for l in open(run + "/attempts.jsonl"):
        a = json.loads(l)
        if "haiku" in a["model"]:
            tok[a["lang"]][a["task"]] += a["output_tokens"]; inp[a["lang"]] += a["input_tokens"]
            cap[a["lang"]] += a["attempt"] == 1 and a["stop_reason"] == "max_tokens"
go = tok["go"]
print(f"{'':8}{'first try':>12}{'95%':>9}{'solved':>8}{'cap':>5}{'tokens vs Go':>14}{'95%':>12}{'typical task':>14}{'cost':>8}")
for k in sorted(tok, key=lambda k: sum(tok[k].values())):
    ts = sorted(tok[k]); r = random.Random(1); boot = []
    for _ in range(4000):
        c = r.choices(ts, k=len(ts)); boot.append(sum(tok[k][t] for t in c) / sum(go[t] for t in c))
    boot.sort()
    total = sum(tok[k].values()); geo = math.exp(sum(math.log(tok[k][t] / go[t]) for t in ts) / len(ts))
    print(f"{k:8}{first[k]:>8}/{n[k]}{wilson(first[k], n[k]):>10}{solved[k]:>7}{cap[k]:>5}{total / sum(go[t] for t in ts):>13.2f}x"
          f"{boot[100]:>7.2f}-{boot[3900]:.2f}{geo:>12.2f}x{inp[k] * 0.1e-6 + total * 0.5e-6:>9.2f}")
