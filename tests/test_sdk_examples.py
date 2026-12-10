from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_COMMANDS = (
    ("agent_event.py", "No agent provider was contacted."),
    ("workflow_plan.py", "No workflow operation was executed."),
    ("simulation_request.py", "No simulator was launched"),
    ("hil_pending_report.py", "HIL report status: pending"),
)


@pytest.mark.parametrize(("script", "expected_output"), EXAMPLE_COMMANDS)
def test_documented_sdk_contract_example_runs_offline(script: str, expected_output: str) -> None:
    example_index = (ROOT / "examples/README.md").read_text(encoding="utf-8")
    assert f"uv run python examples/sdk-plans/{script}" in example_index

    result = subprocess.run(
        [sys.executable, str(ROOT / "examples/sdk-plans" / script)],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert expected_output in result.stdout
