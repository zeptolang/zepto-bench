"""Run Zepto in langbench without changing langbench.

    python3 bench.py [--tasks-dir DIR] [--spec FILE] run --model claude-haiku-5-5 --samples 3 ...

Adds the language, the Docker image with the compiler and SPEC.md, then calls langbench's own command.
"""
import sys
from pathlib import Path

from paths import RESULTS, SPEC, TASKS, ZEPTO  # noqa: F401

from langbench import cli, errors, languages, tasks  # noqa: E402

IMAGE = "langbench-toolchains:2026.12-zepto"
ZEPTO = languages.Language(
    name="zepto", display="Zepto", src="main.zepto",
    compile=("zepto", "build", "main.zepto", "-o", "prog"), run=("./prog",),
    version_cmd=("zepto", "version"), fences=("zepto",),
)
languages.LANGUAGES["zepto"] = ZEPTO
errors._RULES["zepto"] = [
    (r"internal compiler error", "compiler_bug"),
    (r"has no method|has no field|has no variant", errors.NO_MEMBER),
    (r"is not declared|there is no function|unknown type", errors.UNRESOLVED),
    (r"expected|unexpected|not closed|comment|statements must be|there (is|are) no", errors.SYNTAX),
    (r"", errors.TYPE),
]

if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--tasks-dir":
        tasks.TASKS_DIR = Path(args[1]).resolve()
        args = args[2:]
    spec = SPEC
    if args and args[0] == "--spec":
        spec = Path(args[1]).resolve()
        args = args[2:]
    if args and args[0] == "run":
        args += ["--lang", "zepto", "--docker", IMAGE, "--out", str(RESULTS)]
        if "--resume" not in args:
            args += ["--notes", f"zepto={spec}"]
    sys.exit(cli.main(args))
