"""Build and check the change-request tasks.

    python3 build.py [--fuzz N] [task-prefix ...]

For every task: tests/ = the example of change.md + gen.cases(), expected output from reference.py. Then both programs run
on every test; the reference of the base task must fail on at least a third of the tests. --fuzz N also compares reference
and second solution on N inputs of gen.fuzz(r).
"""
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "langbench"))
from langbench.tasks import _import, load, normalize  # noqa: E402

FENCE = r"### Example {}\s*```text\n(.*?)```"


def run(prog, inp):
    t = time.time()
    p = subprocess.run([sys.executable, "-B", str(prog)], input=inp.encode(), capture_output=True, timeout=60)
    out = p.stdout.decode() if p.returncode == 0 else f"<exit {p.returncode}> {p.stderr.decode()[-1500:]}"
    return out, time.time() - t


def first_difference(want, got):
    a, b = normalize(want).split("\n"), normalize(got).split("\n")
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return f"line {i + 1}: reference {a[i:i + 1]} solution {b[i:i + 1]}"


args = sys.argv[1:]
fuzz = 0
if args[:1] == ["--fuzz"]:
    fuzz = int(args[1])
    args = args[2:]
failed = False
for d in sorted(p for p in HERE.iterdir() if (p / "change.md").exists()):
    if args and not any(d.name.startswith(a) for a in args):
        continue
    base = next(p for p in (ROOT / "exam-tasks" / d.name, ROOT / "dev-tasks" / d.name) if p.exists())
    limit = load(base).time_limit
    ref, gen = _import(d / "reference.py", "ref_" + d.name[:3]), _import(d / "gen.py", "gen_" + d.name[:3])
    text = (d / "change.md").read_text()
    ins, outs = re.findall(FENCE.format("input"), text, re.S), re.findall(FENCE.format("output"), text, re.S)
    notes = []
    if not len(ins) == len(outs) == 1:
        notes.append("change.md needs exactly one example")
    if normalize(ref.solve(ins[0])) != normalize(outs[0]):
        notes.append("example disagrees, reference gives:\n" + ref.solve(ins[0]))
    prose = re.sub(r"### Example.*", "", text, flags=re.S)
    words = len(prose.split())
    if not 80 <= words <= 250:
        notes.append("length of change.md")
    cases = [ins[0]] + list(gen.cases())
    tdir = d / "tests"
    if tdir.exists():
        shutil.rmtree(tdir)
    tdir.mkdir()
    slow = slow2 = size = 0
    old_fails = []
    for i, inp in enumerate(cases):
        want = ref.solve(inp)
        (tdir / f"{i:02d}.in").write_text(inp, encoding="utf-8")
        (tdir / f"{i:02d}.out").write_text(want, encoding="utf-8")
        size += len(inp) + len(want)
        out, t = run(d / "reference.py", inp)
        slow = max(slow, t)
        if out != want:
            notes.append(f"reference run as a program differs on {i:02d}")
        out, t = run(d / "solutions" / "main.py", inp)
        slow2 = max(slow2, t)
        if normalize(out) != normalize(want):
            notes.append(f"solution differs on {i:02d} {first_difference(want, out)}")
        if normalize(run(base / "reference.py", inp)[0]) != normalize(want):
            old_fails.append(i)
    n = len(cases)
    if not (12 <= n <= 18 and size < 2_000_000 and slow < 1 and slow2 < limit and limit == 5 and 3 * len(old_fails) >= n):
        notes.append("limits")
    r = random.Random(f"fuzz {d.name}")
    diffs = bad = new = 0
    old = _import(base / "reference.py", "old_" + d.name[:3])
    for i in range(fuzz):
        inp = gen.fuzz(r)
        want = ref.solve(inp)
        got, _ = run(d / "solutions" / "main.py", inp)
        try:
            new += old.solve(inp) != want
        except Exception:
            new += 1
        if normalize(got) != normalize(want):
            bad += 1
            if bad == 1:
                (Path(tempfile.gettempdir()) / f"fuzz-{d.name}.in").write_text(inp)
                notes.append(f"fuzz {i}: {first_difference(want, got)}")
    if bad:
        notes.append(f"fuzz: {bad} of {fuzz} differ")
    failed |= bool(notes)
    extra = f" fuzz={fuzz} (changed behaviour in {new})" if fuzz else ""
    print(f"{'BAD' if notes else 'ok '} {d.name:20} tests={n} old fails={len(old_fails)} size={size / 1000:.0f}KB slowest={slow:.2f}s/{slow2:.2f}s words={words}{extra}")
    print("    old reference fails on", *[f"{i:02d}" for i in old_fails])
    for x in notes[:6]:
        print("   ", x)
sys.exit(failed)
