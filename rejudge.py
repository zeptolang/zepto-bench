"""Rebuild the first attempts of a run with the current compiler and test them again (no model calls).

    python3 rejudge.py TASKS_DIR results/<run> [task ...]     (inside the toolchain container)
"""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

tasks, run, only = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
from paths import COMPILER as zepto
norm = lambda s: "\n".join(x.rstrip() for x in s.rstrip().split("\n"))

def judge(a):
    src = run / "code" / a["task"] / "zepto" / a["model"] / f"s{a['sample']}" / "a1" / "main.zepto"
    if not src.exists():
        return a, "no code"
    exe = f"/tmp/rj-{run.name}-{a['task']}-{a['sample']}-{a['model']}"
    b = subprocess.run([zepto, "build", src, "-o", exe], capture_output=True, text=True)
    if b.returncode:
        return a, b.stderr[:300]
    for t in sorted((tasks / a["task"] / "tests").glob("*.in")):
        try:
            p = subprocess.run([exe], stdin=open(t), capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            return a, f"{t.name}: timeout"
        if p.returncode or norm(p.stdout) != norm(t.with_suffix(".out").read_text()):
            return a, f"{t.name}: " + (p.stderr[:200] or "wrong output")
    return a, "pass"

rows = [json.loads(l) for l in open(run / "attempts.jsonl")]
rows = [a for a in rows if a["attempt"] == 1 and (not only or a["task"] in only)]
with ThreadPoolExecutor(4) as ex:
    res = list(ex.map(judge, rows))
for a, r in res:
    if r != "pass" or a["status"] != "pass":
        print(a["task"], f"s{a['sample']}", "was", a["status"], "now", r)
print(sum(r == "pass" for _, r in res), "of", len(res), "pass")
