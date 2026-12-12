"""Mixed-system workflow (DEX-39): components, attribution, pending resources, HIL approval."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from antness.application import workflow_runner as wr
from antness.application.system_pilot import SystemPilotError, load_system, system_workflow

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mixed-system"
HAS_GIT = shutil.which("git") is not None


def _workspace(tmp_path: Path, *, with_git: bool = True) -> tuple[Path, dict[str, Any]]:
    root = tmp_path / "workspace"
    shutil.copytree(EXAMPLE, root)
    if with_git and HAS_GIT:
        for component in sorted((root / "components").iterdir()):
            for args in (["init", "-q"], ["add", "-A"],
                         ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "init"]):
                subprocess.run(["git", "-C", str(component), *args], check=True)
    return root, json.loads((root / ".antness/project.json").read_text())


def _with(config: dict[str, Any], **system: Any) -> dict[str, Any]:
    return {**config, "system": {**config["system"], **system}}


def test_example_runs_end_to_end_with_attributable_evidence(tmp_path: Path) -> None:
    root, config = _workspace(tmp_path)

    run = wr.start_run(root, config, system_workflow(config), {})

    assert run["status"] == "completed", {k: v.get("summary") for k, v in run["steps"].items()}
    report = json.loads((root / run["steps"]["system_report"]["evidence_file"]).read_text())
    by_component = {c["component"]: c for c in report["components"]}
    assert set(by_component) == {"plc-runtime", "io-coprocessor", "plant-sim"}
    build = json.loads((root / by_component["io-coprocessor"]["build"]["evidence_file"]).read_text())
    assert build["track"] == "io-coprocessor"
    assert build["working_directory"] == "components/io-coprocessor"
    assert build["execution_environment"] == "host"
    assert [a["path"] for a in by_component["plc-runtime"]["artifacts"]] == [
        "components/plc-runtime/build/plc-runtime.pyz"]
    if HAS_GIT:
        repository = by_component["plant-sim"]["repository"]
        assert repository["independent_repository"] is True and len(repository["commit"]) == 40
    assert report["validated_on"] == "host"


def test_unavailable_resources_stay_pending(tmp_path: Path) -> None:
    root, config = _workspace(tmp_path, with_git=False)

    run = wr.start_run(root, config, system_workflow(config), {})

    report = json.loads((root / run["steps"]["system_report"]["evidence_file"]).read_text())
    links = {link["link"]: link["state"] for link in report["links"]}
    assert links == {"runtime-io": "completed", "runtime-plant": "pending"}
    assert report["hil"] == {"state": "pending", "reason": "no HIL bench is declared"}
    assert any("verdin-imx95-01" in item for item in report["pending"])
    assert "hil_execution" not in run["steps"]


def test_hil_waits_for_a_human_and_is_never_reported_as_validated(tmp_path: Path) -> None:
    root, config = _workspace(tmp_path, with_git=False)
    bench = {"bench_id": "bench-a", "controlled_laboratory": True,
             "command": {"command": "python3 -c \"print('bench sequence')\""},
             "abort_procedure": "Press the bench E-stop; the runtime holds outputs off.",
             "recovery_procedure": "Power-cycle the bench and reflash the last released images."}
    config = _with(config, hil=bench)

    run = wr.start_run(root, config, system_workflow(config), {})
    assert run["status"] == "awaiting_approval"
    assert run["steps"]["hil_execution"]["status"] == "awaiting_approval"
    assert run["steps"]["system_report"]["status"] == "pending"

    run = wr.resume(root, config, run["run_id"], approve=["hil_execution"], reviewer="lab-lead")

    assert run["status"] == "completed"
    report = json.loads((root / run["steps"]["system_report"]["evidence_file"]).read_text())
    assert report["hil"]["state"] == "executed_awaiting_review"
    assert run["steps"]["hil_execution"]["validated_on"] == "host"
    assert "HIL: bench evidence not reviewed" in report["pending"]


def test_bench_without_procedures_is_refused(tmp_path: Path) -> None:
    _root, config = _workspace(tmp_path, with_git=False)
    bench = {"bench_id": "bench-a", "controlled_laboratory": True, "command": {"command": "true"},
             "abort_procedure": "stop", "recovery_procedure": "Power-cycle the bench."}
    with pytest.raises(SystemPilotError, match="abort_procedure"):
        load_system(_with(config, hil=bench))


@pytest.mark.parametrize("change, message", [
    ({"links": [{"name": "x", "endpoints": ["plc-runtime", "ghost"], "interface": "can"}]}, "two declared"),
    ({"components": {"plc-runtime": {"kind": "linux", "repository": "../outside"}}, "links": []},
     "inside the project"),
    ({"components": {"plc-runtime": {"kind": "linux", "repository": "a", "target": "nope"}}, "links": []},
     "undeclared target"),
])
def test_invalid_declarations_are_refused(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    _root, config = _workspace(tmp_path, with_git=False)
    with pytest.raises(SystemPilotError, match=message):
        load_system(_with(config, **change))


def test_missing_repository_fails_inspection_before_any_build(tmp_path: Path) -> None:
    root, config = _workspace(tmp_path, with_git=False)
    shutil.rmtree(root / "components" / "plant-sim")

    run = wr.start_run(root, config, system_workflow(config), {})

    assert run["steps"]["workspace_inspection"]["status"] == "failed"
    assert "plant-sim" in run["steps"]["workspace_inspection"]["summary"]
    assert all(run["steps"][s]["status"] == "skipped" for s in run["steps"] if s != "workspace_inspection")


def test_a_project_without_a_system_section_is_refused() -> None:
    with pytest.raises(SystemPilotError, match="no 'system' section"):
        system_workflow({"schema_version": 1, "tracks": {}})
