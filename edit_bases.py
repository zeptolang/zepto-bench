"""Collect the starting programs of the editing experiment: for every task, language and sample the
program that Haiku itself wrote earlier and that passed all tests of the original task, in the
language's standard format. If a sample was never solved, the next solved one is used.

Run inside the toolchain container: python3 edit_bases.py
"""
import glob, json, re, subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paths import COMPILER, RESULTS, TASKS

OUT = TASKS / "edit-bases"
EXAM = ["e06-patch", "e07-spreadsheet", "e08-layout", "e09-sql", "e10-scheduler", "e11-terminal", "e12-resolver"]
DEV = ["d05-stack-machine", "d07-falling-blocks", "d08-binary-dump", "d09-order-book", "d10-road-map"]
SRC = [(EXAM, "exam-tasks", {"zepto": "-exam", "go": "-exam-go"}), (DEV, "dev-tasks", {"zepto": "-dev3", "go": "-dev-go-note"})]
EXT = {"zepto": "zepto", "go": "go"}
norm = lambda s: "\n".join(x.rstrip() for x in s.rstrip().split("\n"))

def solved(run, task, lang):
    rows = [json.loads(l) for l in open(run / "attempts.jsonl")]
    return {a["sample"]: run / "code" / task / lang / a["model"] / f"s{a['sample']}" / f"a{a['attempt']}" / f"main.{EXT[lang]}"
            for a in rows if a["task"] == task and a["status"] == "pass"}

def one(job):
    tasks, task, lang, run = job
    ok = solved(run, task, lang)
    info = []
    for s in range(3):
        k = next(x % 3 for x in range(s, s + 3) if x % 3 in ok)
        dst = OUT / task / lang / f"s{s}.{EXT[lang]}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(ok[k].read_text())
        fmt = [COMPILER, "fmt", dst] if lang == "zepto" else ["gofmt", "-w", dst]
        subprocess.run(fmt, check=True)
        exe = f"/tmp/base-{task}-{lang}-{s}"
        build = [COMPILER, "build", dst, "-o", exe] if lang == "zepto" else ["go", "build", "-o", exe, dst]
        subprocess.run(build, check=True)
        for t in (TASKS / tasks / task / "tests").glob("*.in"):
            p = subprocess.run([exe], stdin=open(t), capture_output=True, text=True)
            assert norm(p.stdout) == norm(t.with_suffix(".out").read_text()), (dst, t)
        text = dst.read_text()
        info.append((text.count("\n"), len(re.findall(r"^\s*(?:return |let \w+ = )?match ", text, re.M)), "" if k == s else f"from s{k}"))
    return task, lang, info

jobs = []
for names, tasks, runs in SRC:
    for lang, suffix in runs.items():
        run = Path(next(r for r in glob.glob(str(RESULTS / "*")) if r.endswith(suffix)))
        jobs += [(tasks, n, lang, run) for n in names]
with ThreadPoolExecutor(4) as ex:
    res = sorted(ex.map(one, jobs))
for t, l, i in res:
    print(f"{t:20}{l:5} lines/match: {i}")
for l in EXT:
    print(l, "lines in total", sum(x[0] for t, m, i in res if m == l for x in i))
