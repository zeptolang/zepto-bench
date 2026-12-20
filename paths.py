"""Where things are. The compiler and langbench are expected next to this repository:

    zepto/        https://github.com/zeptolang/zepto
    langbench/    https://github.com/muskhnv/langbench
    zepto-bench/  this repository

Other places: set ZEPTO_DIR and LANGBENCH_DIR. The Docker containers mount the common parent folder.
"""
import os, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ZEPTO = Path(os.environ.get("ZEPTO_DIR", ROOT / "zepto"))
LANGBENCH = Path(os.environ.get("LANGBENCH_DIR", ROOT / "langbench"))
TASKS = HERE / "tasks"
RESULTS = HERE / "results"
SPEC = ZEPTO / "SPEC.md"
COMPILER = ZEPTO / "build" / "zepto"
sys.path.insert(0, str(LANGBENCH))
