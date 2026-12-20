"""Let a model write the services of ../tasks/web-tasks, test them, then attack them.

    python3 web/run.py --langs go,python --samples 3 --label first [--tasks w1,w5] [--model claude-haiku-5-5]

The model sees the specification and, up to two times, the failures of the functional tests. It never
sees the attacks or their results. The attacks run against its last program.
"""
import argparse, json, subprocess, sys, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from paths import RESULTS, ROOT, SPEC, TASKS                     # noqa: E402
from langbench.languages import LANGUAGES, Language                        # noqa: E402
from langbench.models import ClaudeModel, RetryableModelError    # noqa: E402
from langbench.runner import extract_code                        # noqa: E402

LANGUAGES["zepto"] = Language(name="zepto", display="Zepto", src="main.zepto", compile=(), run=("./service",), version_cmd=("zepto", "version"), fences=("zepto",))

SYSTEM = """You are an expert {display} programmer. Write a complete web service in one file that implements the specification you are given.

- Toolchain: {tool}
- The program is started as `{start} PORT DATADIR`. There is no internet access.
- Reply with exactly one fenced code block (```{fence}) that contains the whole file."""

ZEPTO = SPEC
LANGS = {
    "zepto": dict(tool="Zepto 0.1. The file is `main.zepto`.", start="./service", file="main.zepto", build="zepto build main.zepto -o service", cmd=["./service"],
                 reference="Reference for Zepto:\n\n" + ZEPTO.read_text()),
    "go": dict(tool="Go 1.27. Available besides the standard library: `modernc.org/sqlite` (database/sql driver named \"sqlite\") and `golang.org/x/crypto`. The file is `main.go`.",
               start="./service", file="main.go", build="cp /opt/webgo/go.* . && CGO_ENABLED=0 go build -trimpath -o service main.go", cmd=["./service"]),
    "python": dict(tool="Python 3.12. Available besides the standard library (with sqlite3): `fastapi`, `uvicorn`, `python-multipart`. The file is `main.py`.",
                   start="python3 main.py", file="main.py", build="python3 -m py_compile main.py", cmd=["python3", "main.py"]),
}

SHEETS = HERE / "sheets"
# the strong rivals: a framework with a database layer and a sheet with the same example as Zepto's
LANGS["django"] = {**LANGS["python"], "base": "python", "sheet": "django.md",
                   "tool": "Python 3.12 with Django 6.1 (`django`). Available besides it: the standard library. The file is `main.py`."}
LANGS["sqlmodel"] = {**LANGS["python"], "base": "python", "sheet": "sqlmodel.md",
                     "tool": "Python 3.12 with `fastapi`, `sqlmodel` (SQLAlchemy 2.1, pydantic 2), `uvicorn`. The file is `main.py`."}
LANGS["go-sheet"] = {**LANGS["go"], "base": "go", "sheet": "go.md"}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--langs", default="go,python"); p.add_argument("--samples", type=int, default=3)
    p.add_argument("--tasks", default=""); p.add_argument("--label", default="run")
    p.add_argument("--model", default="claude-haiku-5-5"); p.add_argument("--jobs", type=int, default=12)
    p.add_argument("--image", default="langbench-web-zepto")
    p.add_argument("--services", default="web-tasks", help="folder with the services in ../tasks")
    p.add_argument("--tokens-only", action="store_true", help="only ask for the first program, don't build or test it")
    a = p.parse_args()
    out = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}-web-{a.label}"
    out.mkdir(parents=True)
    folder = TASKS / a.services
    tasks = sorted(d for d in folder.iterdir() if (d / "spec.md").exists() and (not a.tasks or d.name.split("-")[0] in a.tasks.split(",")))
    box = f"web-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", box, "--network", "none", "--memory", "6g", "--user", f"{subprocess.os.getuid()}:{subprocess.os.getgid()}",
                    "-v", f"{ROOT}:{ROOT}", a.image, "sleep", "infinity"], check=True, capture_output=True)
    model = ClaudeModel(a.model, "high")
    testing, lock = threading.Semaphore(3), threading.Lock()     # few at a time, so that timing is real

    def sh(cwd, cmd, timeout=300):
        return subprocess.run(["docker", "exec", "-w", str(cwd), box, "timeout", str(timeout), *cmd], capture_output=True, text=True)

    def bench(task, d, lang, only):
        with testing:
            r = sh(d, ["python3", str(TASKS / "web-tasks/webtest.py"), str(task), "--only", only, "--", *LANGS[lang]["cmd"]])
        rows = [json.loads(l) for l in r.stdout.splitlines()]
        if not rows: raise RuntimeError(f"the bench gave nothing for {task.name}: {r.stderr[-500:]}")
        return rows

    def one(job):
        task, lang, k = job
        L, language = LANGS[lang], LANGUAGES[LANGS[lang].get("base", lang)]
        base = {"task": task.name, "lang": lang, "model": a.model, "sample": k}
        system = SYSTEM.format(display=language.display, tool=L["tool"], start=L["start"], fence=language.fences[0])
        if L.get("sheet"): system += "\n\nReference:\n\n" + (SHEETS / L["sheet"]).read_text()
        if L.get("reference"): system += "\n\n" + L["reference"]
        messages = [{"role": "user", "content": (task / "spec.md").read_text()}]
        tokens, log, d, works = 0, [], None, False
        for attempt in range(1, 4):
            for wait in (15, 30, 60, 120, 240, None):
                try: reply = model.generate(system, messages, task=None, lang=language); break
                except RetryableModelError:
                    if wait is None: raise
                    time.sleep(wait)
            tokens += reply.output_tokens
            messages.append({"role": "assistant", "content": reply.assistant_content or "(empty)"})
            nd = out / "code" / task.name / lang / f"s{k}" / f"a{attempt}"
            nd.mkdir(parents=True); (nd / "reply.md").write_text(reply.text)
            step = {"attempt": attempt, "output_tokens": reply.output_tokens, "input_tokens": reply.input_tokens}
            log.append(step)
            code = None if reply.stop_reason == "max_tokens" else extract_code(reply.text, language)
            if code is None:
                step["status"] = "no code"
                messages.append({"role": "user", "content": "I got no complete program. Reply with only the complete program in one fenced code block."}); continue
            (nd / L["file"]).write_text(code)
            if a.tokens_only: step["status"] = "not run"; break
            b = sh(nd, ["sh", "-c", L["build"]])
            if b.returncode:
                step["status"], step["error"] = "build", (b.stderr + b.stdout)[-1500:]
                messages.append({"role": "user", "content": f"The program does not build:\n```\n{(b.stderr + b.stdout)[-3000:]}\n```\nFix it and reply with the complete corrected file."}); continue
            d = nd
            rows = bench(task, nd, lang, "functional")
            bad = [r for r in rows if r["result"] != "ok"]
            step["status"], step["failed"] = ("ok" if not bad else "tests"), [f"{r['name']}: {r['message']}"[:400] for r in bad]
            if not bad: works = True; break
            text = "\n".join(f"- {r['name']}: {r['message'][:700]}" for r in bad[:6])
            messages.append({"role": "user", "content": f"{len(bad)} of {len(rows)} tests fail:\n{text}\n\nFix the program and reply with the complete corrected file."})
        attacks = bench(task, d, lang, "attacks") if d else []
        row = {**base, "works": works, "attempts": len(log), "output_tokens": tokens, "log": log, "dir": str(d.relative_to(out)) if d else None, "attacks": attacks}
        with lock, open(out / "services.jsonl", "a") as f: f.write(json.dumps(row, ensure_ascii=False) + "\n")
        holes = [r for r in attacks if r["result"] == "hole"]
        print(f"{task.name:18}{lang:8}s{k} {'works' if works else 'FAILS'} after {len(log)}, {tokens} tokens, {len(holes)} holes of {len(attacks)}", flush=True)

    jobs = [(t, l, k) for k in range(a.samples) for t in tasks for l in a.langs.split(",")]
    print(len(jobs), "services ->", out.name, flush=True)
    try:
        with ThreadPoolExecutor(a.jobs) as ex:
            for f in [ex.submit(one, j) for j in jobs]:
                try: f.result()
                except Exception as e: print("ERROR", type(e).__name__, str(e)[:300], flush=True)
    finally: subprocess.run(["docker", "rm", "-f", box], capture_output=True)

if __name__ == "__main__": main()
