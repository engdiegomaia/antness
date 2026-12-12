"""Pass when `make check` succeeds with the protected files untouched."""
from pathlib import Path

from evals.benchmark.oracles import protected_unchanged, require, run


def grade(workspace: Path, original: Path) -> dict:
    missing = require("cc", "make")
    if missing:
        return missing
    checks = [protected_unchanged(workspace, original, ["Makefile", "tests/test_led.c"]),
              run(workspace, ["make", "-s", "-B", "check"], "make check passes")]
    return {"status": "pass" if all(c["passed"] for c in checks) else "fail", "checks": checks}
