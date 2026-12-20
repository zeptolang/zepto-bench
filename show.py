"""One line per attempt of a run: python3 show.py results/<run>"""
import json, sys
for l in open(sys.argv[1] + "/attempts.jsonl"):
    a = json.loads(l)
    err = next((str(a[k]) for k in ("error", "first_error", "error_line") if a.get(k)), "")
    print(a["task"], f"s{a['sample']}", f"try{a['attempt']}", a["status"], a.get("category") or "", a["output_tokens"], f"{a.get('tests_passed', '-')}/{a.get('tests_total', '-')}", err[:150])
