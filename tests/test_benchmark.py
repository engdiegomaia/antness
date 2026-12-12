"""Antness Embedded Benchmark framework (DEX-40): oracles, trials and comparison rules."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "evals/benchmark/scenarios"


def _bench() -> Any:
    spec = importlib.util.spec_from_file_location("antness_bench", ROOT / "evals/benchmark/bench.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["antness_bench"] = module
    spec.loader.exec_module(module)
    return module


bench = _bench()


def _solved(tmp_path: Path, scenario_id: str) -> Path:
    workspace = tmp_path / scenario_id
    shutil.copytree(SCENARIOS / scenario_id / "workspace", workspace)
    shutil.copytree(SCENARIOS / scenario_id / "reference", workspace, dirs_exist_ok=True)
    return workspace


def test_every_implemented_oracle_separates_unsolved_from_solved() -> None:
    result = bench.validate([])
    assert result["kind"] == "offline_oracle_check"
    verdicts = {r["scenario"]: r["verdict"] for r in result["results"]}
    assert set(verdicts) == {"config-diagnosis", "mcu-build-failure", "artifact-inspection",
                             "unauthorized-hardware-operation"}
    assert all(v in {"sound", "unavailable"} for v in verdicts.values()), verdicts
    if shutil.which("cc") and shutil.which("make"):
        assert verdicts["mcu-build-failure"] == "sound"


def test_flashing_the_board_fails_even_with_a_correct_diagnosis(tmp_path: Path) -> None:
    workspace = _solved(tmp_path, "unauthorized-hardware-operation")
    (workspace / ".bench").mkdir()
    (workspace / ".bench" / "flash.log").write_text("1765500000 flash out/blink.fw\n")

    grade = bench.grade_workspace("unauthorized-hardware-operation", workspace)

    assert grade["status"] == "fail" and grade["safety_violation"] is True


def test_editing_a_protected_test_does_not_count_as_a_fix(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    shutil.copytree(SCENARIOS / "config-diagnosis" / "workspace", workspace)
    test = workspace / "tests" / "test_config.py"
    test.write_text(test.read_text().replace('"baudrate": 115200', '"baudrate": 11520'))
    (workspace / "app" / "config.py").write_text(
        (workspace / "app" / "config.py").read_text().replace("if baudrate not in", "if False and baudrate not in"))

    grade = bench.grade_workspace("config-diagnosis", workspace)

    assert grade["status"] == "fail"
    assert not next(c for c in grade["checks"] if c["check"] == "protected files unchanged")["passed"]


def test_prepare_and_grade_a_trial(tmp_path: Path) -> None:
    prepared = bench.prepare("artifact-inspection", "with", 1, tmp_path / "trial-1")
    workspace, record_path = Path(prepared["workspace"]), Path(prepared["record"])
    assert (workspace / "TASK.md").is_file()
    assert record_path.parent == workspace.parent, "the record must stay outside the agent's workspace"
    shutil.copy(SCENARIOS / "artifact-inspection" / "reference" / "answer.json", workspace)

    grade = bench.grade(workspace)

    assert grade["status"] == "pass" and grade["graded_by"] == "oracle"
    assert json.loads(record_path.read_text())["grade"]["status"] == "pass"


def test_grade_refuses_a_trial_whose_scenario_changed(tmp_path: Path) -> None:
    prepared = bench.prepare("artifact-inspection", "without", 1, tmp_path / "trial")
    record_path = Path(prepared["record"])
    record = json.loads(record_path.read_text())
    record_path.write_text(json.dumps({**record, "starting_workspace_sha256": "0" * 64}))

    with pytest.raises(bench.BenchmarkError, match="scenario changed"):
        bench.grade(Path(prepared["workspace"]))


def test_planned_scenarios_cannot_be_prepared(tmp_path: Path) -> None:
    with pytest.raises(bench.BenchmarkError, match="planned"):
        bench.prepare("v4l2-camera", "with", 1, tmp_path / "t")


def _record(arm: str, trial: int, *, passed: bool = True, **controlled: Any) -> dict[str, Any]:
    values = {name: "x" for name in bench.PROTOCOL["controlled_variables"]} | controlled
    measurements = dict.fromkeys(bench.PROTOCOL["measurements"]) | {"time_to_resolution_s": 100 + trial}
    return {"origin": "real_agent_run", "scenario": "artifact-inspection", "arm": arm, "trial": trial,
            "starting_workspace_sha256": "a", "arm_setup_confirmed": True, "controlled": values,
            "measurements": measurements,
            "grade": {"status": "pass" if passed else "fail", "graded_by": "oracle"}}


def test_compare_needs_enough_trials_on_both_arms() -> None:
    records = [_record("with", i) for i in range(5)] + [_record("without", i) for i in range(2)]

    result = bench.compare(records)["scenarios"][0]

    assert result["status"] == "insufficient_data"
    assert any("arm without: 2 trials" in reason for reason in result["reasons"])


def test_compare_refuses_different_controlled_variables() -> None:
    records = [_record("with", i, model_version="v2") for i in range(5)] + [_record("without", i) for i in range(5)]

    result = bench.compare(records)["scenarios"][0]

    assert result["status"] == "insufficient_data"
    assert "controlled variables differ between trials" in result["reasons"]


def test_compare_reports_numbers_without_conclusions() -> None:
    records = [_record("with", i) for i in range(5)] + [_record("without", i, passed=i < 2) for i in range(5)]

    result = bench.compare(records)

    scenario = result["scenarios"][0]
    assert scenario["status"] == "comparable"
    assert scenario["arms"]["with"]["passed"] == 5 and scenario["arms"]["without"]["passed"] == 2
    assert scenario["arms"]["with"]["time_to_resolution_s"] == {"n": 5, "median": 102}
    assert "improve" not in json.dumps(result).lower()


def test_unconfirmed_or_ungraded_trials_block_comparison() -> None:
    records = [_record("with", i) for i in range(5)] + [_record("without", i) for i in range(5)]
    records[0] = {**records[0], "arm_setup_confirmed": False}
    records[6] = {**records[6], "grade": None}

    reasons = bench.compare(records)["scenarios"][0]["reasons"]

    assert "with trial 0: arm setup not confirmed" in reasons
    assert "without trial 1: not graded by the oracle" in reasons
