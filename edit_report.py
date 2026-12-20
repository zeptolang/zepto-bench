"""Results of the editing experiment: python3 edit_report.py results/<edit run>"""
import json, math, random, sys
from collections import defaultdict
run = sys.argv[1]
A = [json.loads(l) for l in open(run + "/attempts.jsonl")]
S = [json.loads(l) for l in open(run + "/samples.jsonl")]
def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z * z / n; m = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{100 * (m - h):.0f}-{100 * (m + h):.0f}%"
first, total = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
for a in A:
    total[a["lang"]][a["task"]] += a.get("output_tokens", 0)
    if a["attempt"] == 1: first[a["lang"]][a["task"]] += a.get("output_tokens", 0)
for l in ("zepto", "go"):
    s = [x for x in S if x["lang"] == l]; k = sum(x["first_try"] for x in s)
    bad = defaultdict(int)
    for a in A:
        if a["lang"] == l and a["attempt"] == 1 and a["status"] != "pass": bad[a["status"]] += 1
    cost = sum(a.get("input_tokens", 0) * .1e-6 + a.get("output_tokens", 0) * .5e-6 for a in A if a["lang"] == l)
    print(l, f"first {k}/{len(s)} ({wilson(k, len(s))}) solved {sum(x['result'] == 'pass' for x in s)} misses {dict(bad)} tokens {sum(total[l].values())} cost ${cost:.2f}")
for name, t in (("first replies", first), ("all attempts", total)):
    ks = sorted(set(t["zepto"]) & set(t["go"])); r = random.Random(1); boot = []
    for _ in range(4000):
        c = r.choices(ks, k=len(ks)); boot.append(sum(t["zepto"][k] for k in c) / sum(t["go"][k] for k in c))
    boot.sort()
    print(name, f"Zepto/Go tokens {sum(t['zepto'].values()) / sum(t['go'].values()):.2f} [{boot[100]:.2f}-{boot[3900]:.2f}]", {k: round(t["zepto"][k] / t["go"][k], 2) for k in ks})
for a in sorted(A, key=lambda a: (a["task"], a["lang"], a["sample"], a["attempt"])):
    if a["status"] != "pass": print(a["task"], a["lang"], f"s{a['sample']} try{a['attempt']}", a["status"], a.get("output_tokens"), f"{a.get('tests_passed', '-')}/{a.get('tests_total', '-')}", str(a.get("error", ""))[:140])
