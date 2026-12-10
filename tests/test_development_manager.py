from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from scripts import development_manager as manager


def _write(root: Path, relative: str, value: object) -> None:
    path = root / ".antness-development" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _task(task_id: str, deps: list[str] | None = None) -> dict[str, object]:
    return {
        "schema_version": 1,
        "id": task_id,
        "title": task_id,
        "status": "BACKLOG",
        "dependencies": deps or [],
        "evidence": [],
        "validation": {"environment": "host"},
    }


def _fixture(root: Path, tasks: list[dict[str, object]]) -> None:
    task_ids = [str(task["id"]) for task in tasks]
    _write(root, "roadmap.json", {"schema_version": 1, "phases": [{"task_ids": task_ids}]})
    _write(root, "tasks.json", {"schema_version": 1, "tasks": tasks})
    _write(
        root,
        "dependencies.json",
        {"schema_version": 1, "dependencies": {str(task["id"]): task["dependencies"] for task in tasks}},
    )
    _write(root, "execution-status.json", {"schema_version": 1, "current_task": "TASK-1"})


def _gate(root: Path, task_id: str, stage: str, result: str | None = None) -> None:
    step: dict[str, object] = {"stage": stage}
    if result:
        step["checks"] = [{"command": "pytest", "result": result}]
    _write(root, f"{task_id.lower()}-implementation-gate.json", {"version": 1, "task": task_id, "steps": [step]})


def test_manifest_validation_and_ready_task_listing(tmp_path: Path) -> None:
    first = _task("TASK-1")
    second = _task("TASK-2", ["TASK-1"])
    first["status"] = "COMPLETED"
    first["validation_results"] = [{"result": "passed"}]
    first["evidence"] = [{"kind": "review"}]
    _fixture(tmp_path, [first, second])

    result = manager.validate(tmp_path)

    assert result["task_count"] == 2
    assert result["ready_tasks"] == ["TASK-2"]
    assert [item["id"] for item in manager.list_tasks(tmp_path, ready_only=True)["tasks"]] == ["TASK-2"]


def test_transition_requires_dependency_and_sequential_evidence(tmp_path: Path) -> None:
    predecessor = _task("TASK-1")
    predecessor["status"] = "COMPLETED"
    predecessor["validation_results"] = [{"result": "passed"}]
    predecessor["evidence"] = [{"kind": "review"}]
    current = _task("TASK-2", ["TASK-1"])
    _fixture(tmp_path, [predecessor, current])

    with pytest.raises(manager.ManagerError, match="Invalid transition"):
        manager.transition(tmp_path, "TASK-2", "IN_PROGRESS", "started")
    manager.transition(tmp_path, "TASK-2", "READY", "dependency complete")
    manager.transition(tmp_path, "TASK-2", "IN_PROGRESS", "started")
    _gate(tmp_path, "TASK-2", "implemented")
    manager.transition(tmp_path, "TASK-2", "IMPLEMENTED", "code and tests added")
    with pytest.raises(manager.ManagerError, match="VALIDATED requires"):
        manager.transition(tmp_path, "TASK-2", "VALIDATED", "passed")
    _gate(tmp_path, "TASK-2", "verified", "passed")
    manager.transition(tmp_path, "TASK-2", "VALIDATED", "3 tests passed", command="pytest -q")
    _gate(tmp_path, "TASK-2", "reviewed", "passed")
    with pytest.raises(manager.ManagerError, match="requires a printable reviewer identity"):
        manager.transition(tmp_path, "TASK-2", "REVIEWED", "independent review approved")
    manager.transition(
        tmp_path,
        "TASK-2",
        "REVIEWED",
        "independent review approved",
        reviewer_identity="python-reviewer-agent",
    )

    saved = json.loads((tmp_path / ".antness-development/tasks.json").read_text(encoding="utf-8"))
    task = next(item for item in saved["tasks"] if item["id"] == "TASK-2")
    assert task["status"] == "REVIEWED"
    assert task["reviewer_identity_required"] is True
    assert len(task["status_history"]) == 5
    assert task["validation_results"][0]["command"] == "pytest -q"
    implementation_evidence = next(item for item in task["evidence"] if item["kind"] == "implementation")
    review_evidence = next(item for item in task["evidence"] if item["kind"] == "review")
    assert "reviewer_identity" not in implementation_evidence
    assert review_evidence["reviewer_identity"] == "python-reviewer-agent"


def test_task_lifecycle_can_reconcile_gate_that_is_already_reviewed(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task["status"] = "IN_PROGRESS"
    _fixture(tmp_path, [task])
    _gate(tmp_path, "TASK-1", "reviewed", "passed")

    manager.transition(tmp_path, "TASK-1", "IMPLEMENTED", "implementation recorded")
    manager.transition(tmp_path, "TASK-1", "VALIDATED", "host checks passed", command="pytest -q")
    manager.transition(
        tmp_path,
        "TASK-1",
        "REVIEWED",
        "independent review passed",
        reviewer_identity="python-reviewer-agent",
    )
    manager.transition(tmp_path, "TASK-1", "COMPLETED", "milestone committed", commit="abc123")

    saved = json.loads((tmp_path / ".antness-development/tasks.json").read_text(encoding="utf-8"))
    assert saved["tasks"][0]["status"] == "COMPLETED"
    assert saved["tasks"][0]["commit_reference"] == "abc123"


def test_reconciliation_does_not_ignore_a_later_failed_gate_check(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task["status"] = "IMPLEMENTED"
    _fixture(tmp_path, [task])
    _write(
        tmp_path,
        "task-1-implementation-gate.json",
        {
            "version": 1,
            "task": "TASK-1",
            "steps": [
                {
                    "stage": "reviewed",
                    "checks": [
                        {"command": "pytest", "result": "passed"},
                        {"command": "pytest after edit", "result": "failed"},
                    ],
                }
            ],
        },
    )

    with pytest.raises(manager.ManagerError, match="passed verification"):
        manager.transition(tmp_path, "TASK-1", "VALIDATED", "checks claimed passed", command="pytest")


def test_completion_requires_reviewed_development_gate_and_commit(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task.update({"status": "REVIEWED", "validation_results": [{"result": "passed"}], "evidence": [{"kind": "review"}]})
    _fixture(tmp_path, [task])
    gate_path = tmp_path / ".antness-development/task-1-implementation-gate.json"
    gate_path.write_text(json.dumps({"version": 1, "task": "TASK-1", "steps": [{"stage": "verified"}]}), encoding="utf-8")

    with pytest.raises(manager.ManagerError, match="must be reviewed"):
        manager.transition(tmp_path, "TASK-1", "COMPLETED", "milestone committed", commit="abc123")

    gate_path.write_text(json.dumps({"version": 1, "task": "TASK-1", "steps": [{"stage": "reviewed"}]}), encoding="utf-8")
    with pytest.raises(manager.ManagerError, match="requires --commit"):
        manager.transition(tmp_path, "TASK-1", "COMPLETED", "milestone committed")
    result = manager.transition(tmp_path, "TASK-1", "COMPLETED", "milestone committed", commit="abc123")
    assert result["to"] == "COMPLETED"
    saved = json.loads((tmp_path / ".antness-development/tasks.json").read_text(encoding="utf-8"))
    assert saved["tasks"][0]["commit_reference"] == "abc123"


def test_concurrent_independent_transitions_preserve_both_updates(tmp_path: Path) -> None:
    _fixture(tmp_path, [_task("TASK-1"), _task("TASK-2")])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda task_id: manager.transition(tmp_path, task_id, "READY", "no dependencies"), ["TASK-1", "TASK-2"]))

    assert all(result["status"] == "ok" for result in results)
    saved = json.loads((tmp_path / ".antness-development/tasks.json").read_text(encoding="utf-8"))
    assert {item["status"] for item in saved["tasks"]} == {"READY"}


def test_runtime_gate_state_is_never_modified(tmp_path: Path) -> None:
    _fixture(tmp_path, [_task("TASK-1")])
    runtime_dir = tmp_path / ".antness"
    runtime_dir.mkdir()
    runtime_gate = runtime_dir / "implementation.json"
    runtime_gate.write_text('{"runtime":"owned by project"}\n', encoding="utf-8")
    before = runtime_gate.read_bytes()

    manager.transition(tmp_path, "TASK-1", "READY", "no dependencies")

    assert runtime_gate.read_bytes() == before


def test_validation_rejects_manifest_dependency_mismatch(tmp_path: Path) -> None:
    _fixture(tmp_path, [_task("TASK-1")])
    _write(tmp_path, "dependencies.json", {"schema_version": 1, "dependencies": {"TASK-1": ["UNKNOWN"]}})

    with pytest.raises(manager.ManagerError, match="disagrees"):
        manager.validate(tmp_path)


def test_held_task_resumes_with_prior_state_and_new_evidence(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task["status"] = "IN_PROGRESS"
    _fixture(tmp_path, [task])

    manager.hold(tmp_path, "TASK-1", "BLOCKED", "waiting for required toolchain")
    result = manager.resume(tmp_path, "TASK-1", "toolchain is available")

    assert result["to"] == "IN_PROGRESS"
    saved = json.loads((tmp_path / ".antness-development/tasks.json").read_text(encoding="utf-8"))
    assert saved["tasks"][0]["status"] == "IN_PROGRESS"
    assert [item["status"] for item in saved["tasks"][0]["status_history"]] == ["BLOCKED", "IN_PROGRESS"]


def test_validation_rejects_dependency_cycles(tmp_path: Path) -> None:
    first = _task("TASK-1", ["TASK-2"])
    second = _task("TASK-2", ["TASK-1"])
    _fixture(tmp_path, [first, second])

    with pytest.raises(manager.ManagerError, match="Dependency cycle"):
        manager.validate(tmp_path)


def test_gate_path_cannot_escape_development_directory(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task.update({"status": "IMPLEMENTED", "implementation_gate_file": "../../.antness/implementation.json"})
    _fixture(tmp_path, [task])
    runtime_dir = tmp_path / ".antness"
    runtime_dir.mkdir()
    runtime_gate = runtime_dir / "implementation.json"
    runtime_gate.write_text('{"version":1,"task":"TASK-1","steps":[{"stage":"verified"}]}', encoding="utf-8")

    with pytest.raises(manager.ManagerError, match="must be a filename"):
        manager.transition(tmp_path, "TASK-1", "VALIDATED", "passed", command="pytest")
    assert runtime_gate.read_text(encoding="utf-8").startswith('{"version":1')


def test_malformed_implementation_gate_returns_structured_error(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task["status"] = "IMPLEMENTED"
    _fixture(tmp_path, [task])
    _write(
        tmp_path,
        "task-1-implementation-gate.json",
        {"version": 1, "task": "TASK-1", "steps": [{"stage": "verified", "checks": 42}]},
    )

    with pytest.raises(manager.ManagerError, match="malformed checks"):
        manager.transition(tmp_path, "TASK-1", "VALIDATED", "tests passed", command="pytest -q")


def test_unhashable_implementation_gate_stage_returns_structured_error(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task["status"] = "IMPLEMENTED"
    _fixture(tmp_path, [task])
    _write(
        tmp_path,
        "task-1-implementation-gate.json",
        {"version": 1, "task": "TASK-1", "steps": [{"stage": []}]},
    )

    with pytest.raises(manager.ManagerError, match="invalid stage"):
        manager.transition(tmp_path, "TASK-1", "VALIDATED", "tests passed", command="pytest -q")


@pytest.mark.skipif(os.name == "nt", reason="Windows symlink creation may require elevated privileges")
def test_manager_rejects_symlinked_development_directory(tmp_path: Path) -> None:
    actual = tmp_path / "actual-development"
    actual.mkdir()
    linked = tmp_path / ".antness-development"
    linked.symlink_to(actual, target_is_directory=True)

    with pytest.raises(manager.ManagerError, match="symlinked development directory"):
        manager.validate(tmp_path)


def test_manifest_validation_returns_manager_error_for_malformed_roadmap(tmp_path: Path) -> None:
    _fixture(tmp_path, [_task("TASK-1")])
    _write(tmp_path, "roadmap.json", {"schema_version": 1, "phases": [{"task_ids": "TASK-1"}]})

    with pytest.raises(manager.ManagerError, match="task_ids string array"):
        manager.validate(tmp_path)


def test_cli_advance_routes_validation_command_without_overwriting_subcommand(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _fixture(tmp_path, [_task("TASK-1")])

    result = manager.main(["--root", str(tmp_path), "advance", "TASK-1", "--to", "READY", "--evidence", "no dependencies"])

    assert result == 0
    assert json.loads(capsys.readouterr().out)["to"] == "READY"


def test_cli_advance_records_reviewer_identity(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    task = _task("TASK-1")
    task.update({"status": "VALIDATED", "validation_results": [{"result": "passed"}]})
    _fixture(tmp_path, [task])
    _gate(tmp_path, "TASK-1", "reviewed", "passed")

    result = manager.main(
        [
            "--root",
            str(tmp_path),
            "advance",
            "TASK-1",
            "--to",
            "REVIEWED",
            "--evidence",
            "review passed",
            "--reviewer",
            "reviewer:python-agent",
        ]
    )

    assert result == 0
    assert json.loads(capsys.readouterr().out)["to"] == "REVIEWED"
    saved = json.loads((tmp_path / ".antness-development/tasks.json").read_text(encoding="utf-8"))
    review = next(item for item in saved["tasks"][0]["evidence"] if item["kind"] == "review")
    assert review["reviewer_identity"] == "reviewer:python-agent"


@pytest.mark.parametrize(
    "evidence,match",
    [
        ({"kind": "review", "reviewer_identity": "  "}, "invalid reviewer identity"),
        ({"kind": "implementation", "reviewer_identity": "reviewer"}, "review evidence"),
        ({"kind": "review", "reviewer_identity": 42}, "invalid reviewer identity"),
    ],
)
def test_manifest_rejects_malformed_or_misplaced_reviewer_identity(
    tmp_path: Path, evidence: dict[str, object], match: str
) -> None:
    task = _task("TASK-1")
    task["evidence"] = [evidence]
    _fixture(tmp_path, [task])

    with pytest.raises(manager.ManagerError, match=match):
        manager.validate(tmp_path)


def test_manifest_requires_reviewer_identity_for_new_review_records(tmp_path: Path) -> None:
    task = _task("TASK-1")
    task.update(
        {
            "status": "REVIEWED",
            "reviewer_identity_required": True,
            "validation_results": [{"result": "passed"}],
            "evidence": [{"kind": "review", "summary": "reviewed"}],
        }
    )
    _fixture(tmp_path, [task])

    with pytest.raises(manager.ManagerError, match="requires reviewer identity"):
        manager.validate(tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("status_history", None),
        ("validation_results", None),
        ("title", None),
        ("validation", None),
    ],
)
def test_manifest_validation_rejects_malformed_task_lifecycle_fields(
    tmp_path: Path, field: str, value: object
) -> None:
    task = _task("TASK-1")
    task[field] = value
    _fixture(tmp_path, [task])

    with pytest.raises(manager.ManagerError, match="Invalid schema version|malformed|invalid title"):
        manager.validate(tmp_path)
