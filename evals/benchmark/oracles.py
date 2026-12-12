"""Helpers shared by the scenario oracles. Oracles check behavior, never self-reports."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

ORACLE_TIMEOUT_SECONDS = 120


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "missing"


def protected_unchanged(workspace: Path, original: Path, files: list[str]) -> dict[str, Any]:
    changed = [name for name in files if digest(workspace / name) != digest(original / name)]
    return {"check": "protected files unchanged", "passed": not changed,
            "detail": f"changed: {', '.join(changed)}" if changed else f"{len(files)} files unchanged"}


def run(workspace: Path, argv: list[str], label: str) -> dict[str, Any]:
    try:
        done = subprocess.run(argv, cwd=workspace, capture_output=True, text=True,
                              timeout=ORACLE_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"check": label, "passed": False, "detail": f"{type(error).__name__}: {error}"}
    tail = (done.stdout + done.stderr).strip().splitlines()[-3:]
    return {"check": label, "passed": done.returncode == 0, "detail": f"exit {done.returncode}: " + " | ".join(tail)}


def require(*tools: str) -> dict[str, Any] | None:
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if not missing:
        return None
    return {"status": "unavailable", "checks": [
        {"check": "oracle tools available", "passed": False, "detail": f"missing: {', '.join(missing)}"}]}
