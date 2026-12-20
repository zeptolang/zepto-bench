"""The editing experiment: Haiku changes a working program it wrote earlier, in Zepto and in Go.

    python3 edit.py run --model claude-haiku-5-5 --samples 3 --label edit
"""
import dataclasses, sys
from pathlib import Path

import bench
from paths import RESULTS, SPEC, TASKS
from langbench import cli, runner, tasks

tasks.TASKS_DIR = TASKS / "edit-tasks"

PROMPT = """This program works and passes all tests of its specification. Change it as requested at the end. \
Reply with the complete changed program.

# Specification of the current program

{spec}
# The current program

```{fence}
{code}```

# Change request

{change}"""

run_job = runner.run_job

def edit_job(job, *rest):
    base = TASKS / "edit-bases" / job.task.id / job.lang.name / f"s{job.sample}{job.lang.ext}"
    home = "exam-tasks" if job.task.id[0] == "e" else "dev-tasks"
    spec = tasks.load(TASKS / home / job.task.id).statement
    text = PROMPT.format(spec=spec, fence=job.lang.fences[0], code=base.read_text(), change=job.task.statement)
    return run_job(dataclasses.replace(job, task=dataclasses.replace(job.task, statement=text)), *rest)

runner.run_job = edit_job

if __name__ == "__main__":
    args = sys.argv[1:] + ["--lang", "zepto,go", "--docker", bench.IMAGE, "--out", str(RESULTS),
                           "--notes", f"zepto={SPEC}"]
    sys.exit(cli.main(args))
