"""First-reply tokens and program size per service: python3 web/tokens.py results/<run> ..."""
import json, sys
from collections import defaultdict
t, n = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(list))
F = {"go": "main.go", "go-sheet": "main.go", "python": "main.py", "django": "main.py", "sqlmodel": "main.py", "zepto": "main.zepto"}
for p in sys.argv[1:]:
    for l in open(p + "/services.jsonl"):
        r = json.loads(l); t[r["lang"]][r["task"]].append(r["log"][0]["output_tokens"])
        try: n[r["lang"]][r["task"]].append(open(f"{p}/code/{r['task']}/{r['lang']}/s{r['sample']}/a1/{F[r['lang']]}").read().count("\n"))
        except FileNotFoundError: pass
m = lambda v: sum(v) / len(v) if v else float("nan")
langs = sorted(t); tasks = sorted(set.intersection(*[set(t[l]) for l in langs]))
print(f"{'':16}" + "".join(f"{l:>20}" for l in langs) + "    tokens, lines")
for k in tasks: print(f"{k:16}" + "".join(f"{m(t[l][k]):>12.0f}{m(n[l][k]):>8.0f}" for l in langs), len(t[langs[1]][k]))
print(f"{'mean':16}" + "".join(f"{m([m(t[l][k]) for k in tasks]):>12.0f}{m([m(n[l][k]) for k in tasks]):>8.0f}" for l in langs))
