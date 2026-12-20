"""Tables of one or more web runs: python3 web/report.py results/<run> ..."""
import json, sys
from collections import Counter, defaultdict
rows = [json.loads(l) for r in sys.argv[1:] for l in open(r + "/services.jsonl")]
langs = sorted({r["lang"] for r in rows})
for l in langs:
    R = [r for r in rows if r["lang"] == l]
    H = [[x for x in r["attacks"] if x["result"] == "hole"] for r in R]
    n, tried = sum(map(len, H)), sum(len(r["attacks"]) for r in R)
    print(f"{l:8} services {len(R)}, work at once {sum(r['works'] and r['attempts'] == 1 for r in R)}, in the end {sum(r['works'] for r in R)}, "
          f"with at least one hole {sum(map(bool, H))}, holes {n} of {tried} attacks, unclear {sum(x['result'] == 'unclear' for r in R for x in r['attacks'])}, tokens per service {sum(r['output_tokens'] for r in R) // len(R)}, cost {100 * sum(s['output_tokens'] * .5e-6 + s['input_tokens'] * .1e-6 for r in R for s in r['log']) / len(R):.2f} cents")
print()
by = defaultdict(lambda: defaultdict(lambda: [0, 0]))
for r in rows:
    for x in r["attacks"]:
        c = by[x["class"]][r["lang"]]; c[1] += 1; c[0] += x["result"] == "hole"
print(f"{'class':32}" + "".join(f"{l:>14}" for l in langs))
for c in sorted(by, key=lambda c: -sum(by[c][l][0] for l in langs)):
    print(f"{c:32}" + "".join(f"{by[c][l][0]:>8}/{by[c][l][1]:<5}" for l in langs))
print()
one = defaultdict(Counter)
for r in rows:
    for x in r["attacks"]:
        if x["result"] == "hole": one[r["task"], x["class"], x["name"]][r["lang"]] += 1
for (t, c, n), k in sorted(one.items(), key=lambda x: -sum(x[1].values())): print(f"{t:16}{c:26}{dict(k)}  {n}")
