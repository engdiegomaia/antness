"""DEX-35: reusable diagnostic workflows (host; SSH via fake executor, never a real target)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from antness.application import cases
from antness.application.diagnostic_workflows import (
    WORKFLOWS,
    DiagnosticWorkflowError,
    run_workflow,
)
from tests.test_linux_diagnostics import FakeExecutor, _project

FIXTURES = Path(__file__).parent / "fixtures/devicetree"


def test_every_workflow_declares_prerequisites() -> None:
    assert set(WORKFLOWS) >= {"linux-system", "ssh-connection", "devicetree", "camera", "containers",
                              "yocto-build", "mcu-build", "serial"}
    assert all(spec.prerequisites for spec in WORKFLOWS.values())


def test_remote_workflow_plans_first_and_never_contacts_without_token(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor()

    planned = run_workflow(root, "linux-system", target_id="verdin-1", executor=executor)

    assert planned["status"] == "confirmation_required" and executor.calls == []
    token = planned["plan"]["token"]
    result = run_workflow(root, "linux-system", target_id="verdin-1", confirm=token, executor=executor)
    assert executor.calls
    assert result["validated_on"] == "hardware"
    assert (root / result["summary_file"]).is_file()


def test_individual_failures_are_visible_and_partial_results_kept(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor({"dmesg": (1, "", "dmesg: read kernel buffer failed: Operation not permitted")})
    token = run_workflow(root, "linux-system", target_id="verdin-1", executor=executor)["plan"]["token"]

    result = run_workflow(root, "linux-system", target_id="verdin-1", confirm=token, executor=executor)

    statuses = {p["probe"]: p["status"] for p in result["probes"]}
    assert statuses["kernel"] == "ok"
    assert statuses["kernel_log"] == "failed"
    assert result["status"] == "partial"
    assert any("kernel_log" in m for m in result["missing_information"])
    assert "not authorizations" in result["suggestions_note"]


def test_summary_attaches_to_a_case(tmp_path: Path) -> None:
    root = _project(tmp_path)
    cases.create_case(tmp_path, "c1", title="t")
    executor = FakeExecutor()
    token = run_workflow(root, "ssh-connection", target_id="verdin-1", executor=executor)["plan"]["token"]

    result = run_workflow(root, "ssh-connection", target_id="verdin-1", confirm=token, executor=executor,
                          case=tmp_path / "c1")

    record = cases.load_case(tmp_path / "c1")
    assert result["case_observation"] == record["observations"][0]["id"]
    assert record["observations"][0]["evidence"]["path"].startswith("logs/")


@pytest.mark.skipif(shutil.which("dtc") is None, reason="dtc not installed")
def test_devicetree_workflow_runs_inspect_and_validate(tmp_path: Path) -> None:
    root = _project(tmp_path)
    result = run_workflow(root, "devicetree", file=FIXTURES / "board.dts")
    assert {p["probe"] for p in result["probes"]} == {"inspect", "validate"}
    assert result["validated_on"] == "host"


def test_missing_inputs_are_reported_not_guessed(tmp_path: Path) -> None:
    root = _project(tmp_path)
    assert run_workflow(root, "devicetree")["missing_information"] == ["device tree source or blob (--file)"]
    yocto = run_workflow(root, "yocto-build")
    assert yocto["status"] == "failed" and "tracks.linux.yocto" in yocto["missing_information"][0]
    serial = run_workflow(root, "serial", target_id="verdin-1")
    assert "device_mappings.verdin-1.port" in serial["missing_information"][0]
    with pytest.raises(DiagnosticWorkflowError, match="needs a target"):
        run_workflow(root, "camera")
    with pytest.raises(DiagnosticWorkflowError, match="unknown"):
        run_workflow(root, "flash-recovery")


def test_serial_checks_never_open_the_port(tmp_path: Path) -> None:
    root = _project(tmp_path)
    local = json.loads((root / ".antness/local.json").read_text())
    local["device_mappings"] = {"verdin-1": {"port": "/dev/null"}}
    (root / ".antness/local.json").write_text(json.dumps(local))

    result = run_workflow(root, "serial", target_id="verdin-1")

    assert {p["probe"] for p in result["probes"]} >= {"port_present", "permissions", "lock_files"}


def test_mcu_build_workflow_extracts_error_lines(tmp_path: Path) -> None:
    root = _project(tmp_path)
    results = root / ".antness/results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "1-mcu-build.log").write_text("cc main.c\nmain.c:3: error: 'x' undeclared\n"
                                              "region `FLASH' overflowed by 12 bytes\n")
    (results / "1-mcu-build.json").write_text(json.dumps(
        {"status": "failed", "exit_code": 1, "log": ".antness/results/1-mcu-build.log"}))

    result = run_workflow(root, "mcu-build")

    last = next(p for p in result["probes"] if p["probe"] == "last_build")
    assert len(last["detail"]["error_lines"]) == 2
    assert last["suggestion"] and "memory budget" in last["suggestion"]
