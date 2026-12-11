"""DEX-31/32: workflow executor, cancellation, resume (host only)."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from antness.application import workflow_runner as wr
from antness.workflows.contracts import WorkflowDefinition

PY = sys.executable


def _config(build: str = "print('built')", test: str = "print('tested')") -> dict[str, Any]:
    return {"schema_version": 1, "project": {"name": "wf"},
            "tracks": {"mcu": {"build": {"command": f'{PY} -c "{build}"', "timeout": 30},
                               "test": {"command": f'{PY} -c "{test}"', "timeout": 30}}}}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness/project.json").write_text(json.dumps(_config()))
    (tmp_path / "prj.conf").touch()
    return tmp_path


def _step(step_id: str, operation: str, deps: tuple[str, ...] = (), **extra: Any) -> dict[str, Any]:
    name, version, _ = wr.REGISTRY[operation]
    return {"step_id": step_id, "operation": operation, "capability": {"name": name, "version": version},
            "depends_on": list(deps), **extra}


def test_engineering_workflow_runs_real_operations_in_order(root: Path) -> None:
    run = wr.start_run(root, _config(), wr.engineering_workflow(), {"track": "mcu"})

    assert run["status"] == "completed"
    order = [run["steps"][s]["completed_at"] for s in run["steps"]]
    assert order == sorted(order)
    evidence = json.loads((root / run["steps"]["configured_build"]["evidence_file"]).read_text())
    assert evidence["status"] == "ok" and evidence["operation"] == "build"
    assert run["outputs"]["report"].startswith(".antness/results/reports/")
    assert wr.load_run(root, run["run_id"])["sequence"] > 5


def test_failed_prerequisite_blocks_dependents_and_resume_keeps_completed(root: Path) -> None:
    run = wr.start_run(root, _config(test="raise SystemExit(3)"), wr.engineering_workflow(), {"track": "mcu"})

    assert run["status"] == "failed"
    assert run["steps"]["configured_test"]["status"] == "failed"
    assert run["steps"]["artifact_inspection"]["status"] == "skipped"
    build_evidence = run["steps"]["configured_build"]["evidence_file"]

    resumed = wr.resume(root, _config(), run["run_id"])

    assert resumed["status"] == "completed"
    assert resumed["steps"]["configured_build"]["evidence_file"] == build_evidence
    assert resumed["steps"]["configured_test"]["previous_attempts"][0]["status"] == "failed"


def test_unregistered_operation_or_capability_is_refused(root: Path) -> None:
    bad = WorkflowDefinition.model_validate({"workflow_id": "x", "steps": [
        {**_step("a", "build"), "capability": {"name": "antness.host.flash", "version": "1.0"}}]})
    with pytest.raises(wr.WorkflowRunError, match="does not match"):
        wr.start_run(root, _config(), bad, {})
    unknown = WorkflowDefinition.model_validate({"workflow_id": "x", "steps": [
        {"step_id": "a", "operation": "probe.flash", "capability": {"name": "antness.probe.flash", "version": "1.0"}}]})
    with pytest.raises(wr.WorkflowRunError, match="not registered"):
        wr.start_run(root, _config(), unknown, {})


def test_always_approval_waits_for_a_named_human(root: Path) -> None:
    definition = WorkflowDefinition.model_validate({"workflow_id": "gated", "steps": [
        _step("inspect", "project.inspect"),
        _step("artifacts", "artifact.list", ("inspect",),
              approval={"mode": "always", "reason": "operator sign-off"})]})
    run = wr.start_run(root, _config(), definition, {})
    assert run["status"] == "awaiting_approval"
    with pytest.raises(wr.WorkflowRunError, match="reviewer"):
        wr.resume(root, _config(), run["run_id"], approve=["artifacts"])

    done = wr.resume(root, _config(), run["run_id"], approve=["artifacts"], reviewer="Ana")

    assert done["status"] == "completed"
    assert done["approvals"][0]["reviewer"] == "Ana"


def test_parallel_batch_respects_shared_claims(root: Path) -> None:
    definition = WorkflowDefinition.model_validate({"workflow_id": "par", "steps": [
        _step("a", "project.inspect", resources=[{"name": "workspace", "mode": "shared"}]),
        _step("b", "project.validate", resources=[{"name": "workspace", "mode": "shared"}]),
        _step("c", "artifact.list", ("a", "b"))]})
    run = wr.start_run(root, _config(), definition, {}, max_parallel=2)
    assert run["status"] == "completed"


def test_cancel_stops_the_running_process(root: Path) -> None:
    config = _config(build="import time; time.sleep(30)")
    definition = WorkflowDefinition.model_validate({"workflow_id": "slow", "inputs": [
        {"name": "track", "value_type": "string", "max_bytes": 8}], "steps": [
        _step("build", "build", inputs=["track"]), _step("after", "artifact.list", ("build",))]})
    result: dict[str, Any] = {}
    worker = threading.Thread(target=lambda: result.update(wr.start_run(root, config, definition, {"track": "mcu"})))
    worker.start()
    for _ in range(100):
        runs = wr.list_runs(root)
        if runs and wr.load_run(root, runs[0]["run_id"])["steps"]["build"]["status"] == "running":
            break
        time.sleep(0.05)
    started = time.monotonic()
    assert wr.request_cancel(root, runs[0]["run_id"])["status"] == "cancel_requested"
    worker.join(20)

    assert time.monotonic() - started < 15
    assert result["status"] == "cancelled"
    assert result["steps"]["build"]["status"] == "cancelled"
    assert result["steps"]["after"]["status"] == "skipped"


def test_interrupted_side_effect_step_needs_reconciliation(root: Path) -> None:
    run = wr.start_run(root, _config(), wr.engineering_workflow(), {"track": "mcu"})
    record = wr.load_run(root, run["run_id"])
    record.update(status="running", executor_pid=2**22 + 12345)
    record["steps"]["configured_test"].update(status="running", side_effect_state="uncertain")
    record["steps"]["artifact_inspection"].update(status="pending")
    record["steps"]["evidence_report"].update(status="pending")
    (root / wr.RUNS_DIR / run["run_id"] / "run.json").write_text(json.dumps(record))

    observed = wr.observe(root, run["run_id"])
    assert observed["status"] == "reconciliation_required"
    with pytest.raises(wr.WorkflowRunError, match="reconciliation required"):
        wr.resume(root, _config(), run["run_id"])
    with pytest.raises(wr.WorkflowRunError, match="reviewer"):
        wr.reconcile(root, run["run_id"], "configured_test", "not_applied", " ")

    wr.reconcile(root, run["run_id"], "configured_test", "not_applied", "Ana", "no test process found")
    resumed = wr.resume(root, _config(), run["run_id"])

    assert resumed["status"] == "completed"
    assert resumed["reconciliations"][0]["reviewer"] == "Ana"


def test_tampered_definition_is_refused(root: Path) -> None:
    run = wr.start_run(root, _config(test="raise SystemExit(1)"), wr.engineering_workflow(), {"track": "mcu"})
    record = wr.load_run(root, run["run_id"])
    record["definition"]["steps"][0]["outputs"][0]["max_bytes"] = 100
    (root / wr.RUNS_DIR / run["run_id"] / "run.json").write_text(json.dumps(record))
    with pytest.raises(wr.WorkflowRunError, match="digest"):
        wr.resume(root, _config(), run["run_id"])


def test_cli_status_and_run(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from antness.cli.app import main

    assert main(["--project", str(root), "--format", "json", "workflow", "run", "engineering"]) == 0
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    assert main(["--project", str(root), "--format", "json", "workflow", "status", run_id]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "completed"
    assert main(["--project", str(root), "workflow", "cancel", run_id]) == 4
