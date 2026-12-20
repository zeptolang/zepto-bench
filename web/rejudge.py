"""Build, test and attack the Zepto services of a run with the current compiler, without model calls.

    python3 web/rejudge.py results/<run> [w1 w5 ...]      (inside the langbench-web container)
"""
import json, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from paths import COMPILER, TASKS as ROOT
run, only = Path(sys.argv[1]).resolve(), sys.argv[2:]
tmp = Path(tempfile.mkdtemp())
def one(src):
    task, k = src.parts[-5], src.parts[-3]
    TASKS = next(ROOT / d for d in ("web-tasks", "web-exam", "web-exam2") if (ROOT / d / task).exists())
    d = tmp / f"{task}-{k}"; d.mkdir()
    b = subprocess.run([COMPILER, "build", src, "-o", d / "service"], capture_output=True, text=True)
    if b.returncode: return task, k, "BUILD\n" + b.stderr[:1800]
    t = subprocess.run(["python3", ROOT / "web-tasks/webtest.py", TASKS / task, "--", d / "service"], capture_output=True, text=True)
    rows = [json.loads(l) for l in t.stdout.splitlines()]
    bad = [r for r in rows if r["result"] != "ok"]
    head = f"functional {sum(r['kind'] == 'functional' and r['result'] == 'ok' for r in rows)}/{sum(r['kind'] == 'functional' for r in rows)}, holes {sum(r['result'] == 'hole' for r in rows)}/{sum(r['kind'] == 'attack' for r in rows)}"
    return task, k, head + "".join(f"\n      {r['result']} {r['class']} {r['name']}: {r['message'][:330]}" for r in bad)
files = sorted(f for f in run.glob("code/*/zepto/*/a1/main.zepto") if not only or f.parts[-5].split("-")[0] in only)
with ThreadPoolExecutor(3) as ex:
    for t, k, s in ex.map(one, files): print(t, k, s, flush=True)
