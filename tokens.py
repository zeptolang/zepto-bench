"""First-reply tokens of several runs per task, relative to the first run given.

    python3 tokens.py results/<base> results/<run> ...
"""
import json, math, random, sys
from collections import defaultdict

def load(run):
    t = defaultdict(list)
    for l in open(run + "/attempts.jsonl"):
        a = json.loads(l)
        if a["attempt"] == 1 and "output_tokens" in a:
            t[a["task"]].append(a["output_tokens"])
    return t

runs = [load(r) for r in sys.argv[1:]]
mean = lambda v: sum(v) / len(v)
keys = sorted(set.intersection(*[set(r) for r in runs]))
print("tasks in all runs:", len(keys))
for name, r in zip(sys.argv[1:], runs):
    rnd, boot = random.Random(1), []
    ratio = lambda a, b: sum(mean(a[k]) for k in keys) / sum(mean(b[k]) for k in keys)
    for _ in range(2000):  # resample the replies of each task
        a = {k: rnd.choices(r[k], k=len(r[k])) for k in keys}
        b = {k: rnd.choices(runs[0][k], k=len(runs[0][k])) for k in keys}
        boot.append(ratio(a, b))
    boot.sort()
    geo = math.exp(mean([math.log(mean(r[k]) / mean(runs[0][k])) for k in keys]))
    print(f"{name.split('/')[-1][16:]:14} total {ratio(r, runs[0]):.2f} [{boot[50]:.2f}-{boot[1949]:.2f}]  typical task {geo:.2f}  ", *[f"{mean(r[k]) / 1000:.1f}k" for k in keys])
