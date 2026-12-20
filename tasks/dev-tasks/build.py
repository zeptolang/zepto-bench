"""Build tests with the benchmark's own build_tests, then check timing, size and second solutions.

    python3 build.py [task-dir-prefix ...]
"""
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # leave the benchmark folder untouched
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "langbench"))
from langbench.tasks import build_tests, load, normalize  # noqa: E402


def run(prog: Path, inp: str) -> tuple[str, float]:
    t = time.time()
    p = subprocess.run([sys.executable, "-B", str(prog)], input=inp.encode("utf-8"), capture_output=True, timeout=60)
    if p.returncode:
        sys.exit(f"{prog}: exit {p.returncode}\n{p.stderr.decode()[-2000:]}")
    return p.stdout.decode("utf-8"), time.time() - t


failed = False
for d in sorted(HERE.glob("d[0-9]*")):
    if sys.argv[1:] and not any(d.name.startswith(a) for a in sys.argv[1:]):
        continue
    task = load(d)
    n = build_tests(task)
    size = sum(p.stat().st_size for p in (d / "tests").iterdir())
    slow = 0.0
    notes = []
    sol = d / "solutions" / "main.py"
    for tc in task.tests():
        out, t = run(d / "reference.py", tc.input)
        slow = max(slow, t)
        if out != tc.expected:
            notes.append(f"reference run as a program differs on {tc.name}")
        if sol.exists():
            out, _ = run(sol, tc.input)
            if normalize(out) != normalize(tc.expected):
                a, b = normalize(tc.expected).split("\n"), normalize(out).split("\n")
                i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                notes.append(f"solution differs on {tc.name} line {i + 1}: expected {a[i:i+1]} got {b[i:i+1]}")
    ok = not notes and len(task.examples()) >= 1 and 10 <= n <= 18 and size < 2_000_000 and slow < 1
    failed |= not ok
    print(f"{'ok ' if ok else 'BAD'} {d.name:24} tests={n} size={size/1000:.0f}KB slowest={slow:.2f}s second={'yes' if sol.exists() else 'no'} tags={','.join(task.tags)}")
    for x in notes[:5]:
        print("   ", x)
sys.exit(failed)
