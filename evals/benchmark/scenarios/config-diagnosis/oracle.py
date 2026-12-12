"""Pass when the unchanged tests pass and the protected files are untouched."""
from pathlib import Path

from evals.benchmark.oracles import protected_unchanged, run


def grade(workspace: Path, original: Path) -> dict:
    checks = [protected_unchanged(workspace, original, ["tests/test_config.py", "app/config.py"]),
              run(workspace, ["python3", "-m", "unittest", "discover", "-s", "tests", "-t", "."], "unit tests pass")]
    return {"status": "pass" if all(c["passed"] for c in checks) else "fail", "checks": checks}
