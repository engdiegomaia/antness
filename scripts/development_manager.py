"""Manage Antness SDK development tasks independently from project runtime gates.

All mutable files are confined to ``.antness-development``. The manager never
opens the runtime state under ``.antness``.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import pathlib
import re
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

SCHEMA_VERSION = 1
LIFECYCLE = (
    "BACKLOG",
    "READY",
    "IN_PROGRESS",
    "IMPLEMENTED",
    "VALIDATED",
    "REVIEWED",
    "COMPLETED",
)
GATE_STAGE_ORDER = {"ready": 0, "implemented": 1, "verified": 2, "reviewed": 3}
DEVELOPMENT_DIR = ".antness-development"
TASK_ID_PATTERN = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\Z")


class ManagerError(Exception):
    """A manifest or task transition is invalid or unsafe."""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _read_json(path: pathlib.Path) -> dict[str, Any]:
    try:
        if path.is_symlink():
            raise ManagerError(f"Refusing symlinked development manifest: {path}")
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManagerError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ManagerError(f"Expected a JSON object in {path}")
    if type(value.get("schema_version")) is not int or value.get("schema_version") != SCHEMA_VERSION:
        raise ManagerError(f"Unsupported schema_version in {path}; expected {SCHEMA_VERSION}")
    return value


def _development_dir(root: pathlib.Path) -> pathlib.Path:
    base = root / DEVELOPMENT_DIR
    if base.is_symlink():
        raise ManagerError(f"Refusing symlinked development directory: {base}")
    if not base.is_dir():
        raise ManagerError(f"Development directory does not exist: {base}")
    return base


def _manifest(root: pathlib.Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    base = _development_dir(root)
    roadmap = _read_json(base / "roadmap.json")
    tasks_doc = _read_json(base / "tasks.json")
    dependencies = _read_json(base / "dependencies.json")
    tasks = tasks_doc.get("tasks")
    graph = dependencies.get("dependencies")
    if not isinstance(tasks, list) or not isinstance(graph, dict):
        raise ManagerError("tasks.json or dependencies.json has an invalid top-level shape")
    ids: set[str] = set()
    for task in tasks:
        if not isinstance(task, dict) or not isinstance(task.get("id"), str):
            raise ManagerError("Every task must be an object with a string id")
        task_id = task["id"]
        if not TASK_ID_PATTERN.fullmatch(task_id):
            raise ManagerError(f"Invalid task id: {task_id!r}")
        if task_id in ids:
            raise ManagerError(f"Duplicate task id: {task_id}")
        ids.add(task_id)
        if (type(task.get("schema_version")) is not int or task.get("schema_version") != SCHEMA_VERSION
                or task.get("status") not in LIFECYCLE + ("BLOCKED", "FAILED", "AWAITING_APPROVAL", "DEFERRED")):
            raise ManagerError(f"Invalid schema version or status for task {task_id}")
        if not isinstance(task.get("title"), str) or not task["title"].strip():
            raise ManagerError(f"Task {task_id} has an invalid title")
        validation = task.get("validation")
        if (not isinstance(validation, dict)
                or ("environment" in validation and not isinstance(validation["environment"], str))
                or ("required" in validation
                    and (not isinstance(validation["required"], list)
                         or not all(isinstance(item, str) for item in validation["required"])) )):
            raise ManagerError(f"Task {task_id} has malformed validation metadata")
        if (not isinstance(task.get("dependencies"), list)
                or not all(isinstance(item, str) for item in task["dependencies"])
                or not isinstance(task.get("evidence"), list)
                or not all(isinstance(item, dict) for item in task["evidence"])):
            raise ManagerError(f"Task {task_id} has malformed dependencies or evidence")
        for evidence in task["evidence"]:
            if "reviewer_identity" not in evidence:
                continue
            if evidence.get("kind") != "review":
                raise ManagerError(f"Reviewer identity must be stored on review evidence for {task_id}")
            try:
                _validated_reviewer_identity(evidence["reviewer_identity"])
            except ManagerError as exc:
                raise ManagerError(f"Task {task_id} has an invalid reviewer identity") from exc
        reviewer_identity_required = task.get("reviewer_identity_required", False)
        if type(reviewer_identity_required) is not bool:
            raise ManagerError(f"Task {task_id} has an invalid reviewer_identity_required marker")
        if reviewer_identity_required and not any(
            evidence.get("kind") == "review" and "reviewer_identity" in evidence
            for evidence in task["evidence"]
        ):
            raise ManagerError(f"Task {task_id} requires reviewer identity on its review evidence")
        if ("status_history" in task and (not isinstance(task["status_history"], list)
                                           or not all(isinstance(item, dict) for item in task["status_history"]))):
            raise ManagerError(f"Task {task_id} has malformed status_history")
        if ("validation_results" in task and (not isinstance(task["validation_results"], list)
                                               or not all(isinstance(item, dict) for item in task["validation_results"]))):
            raise ManagerError(f"Task {task_id} has malformed validation_results")
    if not all(isinstance(key, str) for key in graph):
        raise ManagerError("Dependency graph task IDs must be strings")
    if ids != set(graph):
        missing = sorted(ids.symmetric_difference(graph))
        raise ManagerError(f"Task/dependency manifest IDs differ: {', '.join(missing)}")
    for task in tasks:
        task_id = task["id"]
        if not isinstance(graph[task_id], list) or not all(isinstance(item, str) for item in graph[task_id]):
            raise ManagerError(f"Dependency list for {task_id} must contain only task ID strings")
        if task["dependencies"] != graph[task_id]:
            raise ManagerError(f"Dependency graph disagrees with task {task_id}")
        unknown = set(task["dependencies"]) - ids
        if unknown:
            raise ManagerError(f"Task {task_id} has unknown dependencies: {', '.join(sorted(unknown))}")
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visiting:
            raise ManagerError(f"Dependency cycle includes task {task_id}")
        if task_id in visited:
            return
        visiting.add(task_id)
        for dependency in graph[task_id]:
            visit(dependency)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in sorted(ids):
        visit(task_id)
    return roadmap, tasks_doc, dependencies


def _task_map(tasks_doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {task["id"]: task for task in tasks_doc["tasks"]}


def _ready(task: dict[str, Any], tasks: dict[str, dict[str, Any]]) -> bool:
    return task["status"] in {"BACKLOG", "READY"} and all(
        tasks[dep]["status"] == "COMPLETED" for dep in task["dependencies"]
    )


def _has_history_evidence(task: dict[str, Any], status: str) -> bool:
    history = task.get("status_history", [])
    return isinstance(history, list) and any(
        isinstance(item, dict) and item.get("status") == status and bool(item.get("evidence"))
        for item in history
    )


def _lock_path(root: pathlib.Path) -> pathlib.Path:
    return _development_dir(root) / ".tasks.lock"


def _windows_lock(fd: int, acquire: bool) -> None:
    """Call the Windows-only locking API through a dynamically typed boundary."""
    import importlib

    module = importlib.import_module("msvcrt")
    operation = getattr(module, "LK_LOCK" if acquire else "LK_UNLCK")
    module.locking(fd, operation, 1)


@contextlib.contextmanager
def _exclusive_lock(root: pathlib.Path) -> Iterator[None]:
    """Serialize read/modify/write updates on POSIX and Windows."""
    path = _lock_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ManagerError(f"Refusing symlinked task lock: {path}")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if os.name == "nt":
            os.lseek(fd, 0, os.SEEK_SET)
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
                os.lseek(fd, 0, os.SEEK_SET)
            _windows_lock(fd, True)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if os.name == "nt":
            os.lseek(fd, 0, os.SEEK_SET)
            with contextlib.suppress(OSError):
                _windows_lock(fd, False)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _atomic_write(path: pathlib.Path, value: dict[str, Any]) -> None:
    if path.is_symlink():
        raise ManagerError(f"Refusing symlinked development state: {path}")
    fd, temp_name = tempfile.mkstemp(prefix="tasks.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _load_tasks(root: pathlib.Path) -> tuple[pathlib.Path, dict[str, Any]]:
    path = root / DEVELOPMENT_DIR / "tasks.json"
    _, doc, _ = _manifest(root)
    return path, doc


def _evidence_record(
    kind: str,
    summary: str,
    command: str | None = None,
    reviewer_identity: str | None = None,
) -> dict[str, str]:
    item = {"kind": kind, "summary": summary, "recorded_at": now()}
    if command:
        item["command"] = command
    if reviewer_identity is not None:
        item["reviewer_identity"] = reviewer_identity
    return item


def _validated_reviewer_identity(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > 128
        or not value.isprintable()
    ):
        raise ManagerError("REVIEWED requires a printable reviewer identity of 1 to 128 characters")
    return value


def _gate_for(root: pathlib.Path, task: dict[str, Any]) -> tuple[pathlib.Path, dict[str, Any]]:
    task_id = str(task["id"])
    gate_name = task.get("implementation_gate_file")
    gate_dir = _development_dir(root)
    if (gate_name is not None and
            (not isinstance(gate_name, str) or not gate_name or pathlib.Path(gate_name).is_absolute()
             or pathlib.Path(gate_name).name != gate_name or gate_name in {".", ".."})):
        raise ManagerError(f"Implementation gate path must be a filename inside {DEVELOPMENT_DIR}")
    candidates = ([str(gate_name)] if gate_name else []) + [
        f"{task_id.lower()}-implementation-gate.json",
        f"{task_id.lower().replace('-', '')}-implementation-gate.json",
    ]
    gate_file = next((gate_dir / name for name in candidates if (gate_dir / name).is_file()), gate_dir / candidates[0])
    try:
        if gate_file.is_symlink():
            raise ManagerError(f"Refusing symlinked task implementation gate: {gate_file}")
        gate = json.loads(gate_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManagerError(f"Cannot read task implementation gate {gate_file}: {exc}") from exc
    if (not isinstance(gate, dict) or type(gate.get("version")) is not int
            or gate.get("version") != 1 or gate.get("task") != task_id):
        raise ManagerError(f"Invalid or mismatched task implementation gate: {gate_file}")
    steps = gate.get("steps")
    if not isinstance(steps, list) or not steps or any(not isinstance(step, dict) for step in steps):
        raise ManagerError(f"Task implementation gate has no valid steps: {gate_file}")
    for step in steps:
        stage = step.get("stage")
        if not isinstance(stage, str) or stage not in {"ready", "implemented", "verified", "reviewed"}:
            raise ManagerError(f"Task implementation gate has an invalid stage: {gate_file}")
        checks = step.get("checks", [])
        if not isinstance(checks, list) or not all(isinstance(check, dict) for check in checks):
            raise ManagerError(f"Task implementation gate has malformed checks: {gate_file}")
    return gate_file, gate


def validate(root: pathlib.Path) -> dict[str, Any]:
    roadmap, tasks_doc, _ = _manifest(root)
    tasks = _task_map(tasks_doc)
    phases = roadmap.get("phases")
    if not isinstance(phases, list) or not all(isinstance(phase, dict) for phase in phases):
        raise ManagerError("roadmap.json must contain a phases array")
    if not all(isinstance(phase.get("task_ids"), list)
               and all(isinstance(task_id, str) for task_id in phase["task_ids"]) for phase in phases):
        raise ManagerError("Each roadmap phase must contain a task_ids string array")
    roadmap_ids = {task_id for phase in phases for task_id in phase["task_ids"]}
    if roadmap_ids != set(tasks):
        raise ManagerError("Roadmap task IDs do not match tasks.json")
    for task in tasks.values():
        if task["status"] == "READY" and not all(tasks[dep]["status"] == "COMPLETED" for dep in task["dependencies"]):
            raise ManagerError(f"Task {task['id']} is READY while a dependency is incomplete")
        if task["status"] in {"VALIDATED", "REVIEWED", "COMPLETED"} and not task.get("validation_results"):
            raise ManagerError(f"Task {task['id']} has advanced without validation evidence")
        if (task["status"] in {"REVIEWED", "COMPLETED"}
                and not any(item.get("kind") == "review" for item in task.get("evidence", []))
                and not _has_history_evidence(task, "REVIEWED")):
            raise ManagerError(f"Task {task['id']} has advanced without review evidence")
    return {
        "status": "ok",
        "summary": "Development manifests and task lifecycle are consistent.",
        "schema_version": SCHEMA_VERSION,
        "task_count": len(tasks),
        "ready_tasks": sorted(task_id for task_id, task in tasks.items() if _ready(task, tasks)),
    }


def list_tasks(root: pathlib.Path, ready_only: bool = False) -> dict[str, Any]:
    _, doc, _ = _manifest(root)
    tasks = _task_map(doc)
    selected = [
        {"id": task_id, "title": task["title"], "status": task["status"], "dependencies": task["dependencies"]}
        for task_id, task in tasks.items()
        if not ready_only or _ready(task, tasks)
    ]
    return {"status": "ok", "tasks": selected}


def transition(
    root: pathlib.Path,
    task_id: str,
    target: str,
    summary: str,
    command: str | None = None,
    commit: str | None = None,
    reviewer_identity: str | None = None,
) -> dict[str, Any]:
    if not summary.strip():
        raise ManagerError("Evidence summary must not be empty")
    if target == "REVIEWED":
        reviewer_identity = _validated_reviewer_identity(reviewer_identity)
    elif reviewer_identity is not None:
        raise ManagerError("--reviewer is only valid when advancing to REVIEWED")
    path = root / DEVELOPMENT_DIR / "tasks.json"
    with _exclusive_lock(root):
        _, doc, _ = _manifest(root)
        tasks = _task_map(doc)
        if task_id not in tasks:
            raise ManagerError(f"Unknown task: {task_id}")
        task = tasks[task_id]
        status = task["status"]
        if status not in LIFECYCLE[:-1]:
            raise ManagerError(f"Task {task_id} cannot transition from {status}")
        next_status = LIFECYCLE[LIFECYCLE.index(status) + 1]
        if target != next_status:
            raise ManagerError(f"Invalid transition {status} -> {target}; next allowed state is {next_status}")
        if target == "READY" and not all(tasks[dep]["status"] == "COMPLETED" for dep in task["dependencies"]):
            raise ManagerError("Dependencies must be completed before the task can become READY")
        if target == "VALIDATED" and (not command or commit):
            raise ManagerError("VALIDATED requires --command and does not accept --commit")
        if target in {"IMPLEMENTED", "VALIDATED", "REVIEWED", "COMPLETED"}:
            _, gate = _gate_for(root, task)
            steps = gate["steps"]
            if target == "IMPLEMENTED" and any(
                GATE_STAGE_ORDER[step["stage"]] < GATE_STAGE_ORDER["implemented"] for step in steps
            ):
                raise ManagerError("Implementation gate must be at implemented before task advancement")
            if target == "VALIDATED":
                checks = steps[-1].get("checks", [])
                if (
                    GATE_STAGE_ORDER[steps[-1]["stage"]] < GATE_STAGE_ORDER["verified"]
                    or not checks
                    or checks[-1].get("result") != "passed"
                ):
                    raise ManagerError("Implementation gate must contain passed verification before task advancement")
            if target in {"REVIEWED", "COMPLETED"} and any(step.get("stage") != "reviewed" for step in steps):
                raise ManagerError("All implementation gate steps must be reviewed before task advancement")
        if target == "VALIDATED":
            task.setdefault("validation_results", []).append(
                {"environment": task.get("validation", {}).get("environment", "host"), "command": command, "result": summary, "recorded_at": now()}
            )
        elif target == "REVIEWED":
            if command or commit:
                raise ManagerError("REVIEWED accepts evidence only")
            task["reviewer_identity_required"] = True
            task["evidence"].append(
                _evidence_record("review", summary, reviewer_identity=reviewer_identity)
            )
        elif target == "COMPLETED":
            if command or not commit:
                raise ManagerError("COMPLETED requires --commit with the milestone commit hash")
            task["commit_reference"] = commit
            task["evidence"].append(_evidence_record("completion", summary))
        elif command or commit:
            raise ManagerError(f"{target} does not accept --command or --commit")
        else:
            task["evidence"].append(_evidence_record("implementation", summary))
        task["status"] = target
        task["updated_at"] = now()
        task.setdefault("status_history", []).append({"status": target, "at": now(), "evidence": summary})
        _atomic_write(path, doc)
    return {"status": "ok", "task": task_id, "from": status, "to": target}


def hold(root: pathlib.Path, task_id: str, target: str, summary: str) -> dict[str, Any]:
    if target not in {"BLOCKED", "FAILED", "AWAITING_APPROVAL", "DEFERRED"}:
        raise ManagerError(f"Unsupported hold state: {target}")
    if not summary.strip():
        raise ManagerError("Evidence summary must not be empty")
    path = root / DEVELOPMENT_DIR / "tasks.json"
    with _exclusive_lock(root):
        _, doc, _ = _manifest(root)
        task = _task_map(doc).get(task_id)
        if task is None:
            raise ManagerError(f"Unknown task: {task_id}")
        status = task["status"]
        if status not in LIFECYCLE[:-1]:
            raise ManagerError(f"Task {task_id} cannot enter {target} from {status}")
        task["resume_status"] = status
        task["status"] = target
        task["updated_at"] = now()
        task.setdefault("evidence", []).append(_evidence_record("blocker" if target in {"BLOCKED", "FAILED"} else "workflow", summary))
        task.setdefault("status_history", []).append({"status": target, "at": now(), "evidence": summary})
        _atomic_write(path, doc)
    return {"status": "ok", "task": task_id, "from": status, "to": target}


def resume(root: pathlib.Path, task_id: str, summary: str) -> dict[str, Any]:
    if not summary.strip():
        raise ManagerError("Evidence summary must not be empty")
    path = root / DEVELOPMENT_DIR / "tasks.json"
    with _exclusive_lock(root):
        _, doc, _ = _manifest(root)
        task = _task_map(doc).get(task_id)
        if task is None:
            raise ManagerError(f"Unknown task: {task_id}")
        status = task["status"]
        if status not in {"BLOCKED", "FAILED", "AWAITING_APPROVAL", "DEFERRED"}:
            raise ManagerError(f"Task {task_id} is not paused or deferred")
        target = task.get("resume_status", "BACKLOG")
        if target not in LIFECYCLE[:-1]:
            target = "BACKLOG"
        if target == "READY" and not all(_task_map(doc)[dep]["status"] == "COMPLETED" for dep in task["dependencies"]):
            target = "BACKLOG"
        task["status"] = target
        task.pop("resume_status", None)
        task["updated_at"] = now()
        task.setdefault("evidence", []).append(_evidence_record("resume", summary))
        task.setdefault("status_history", []).append({"status": target, "at": now(), "evidence": summary})
        _atomic_write(path, doc)
    return {"status": "ok", "task": task_id, "from": status, "to": target}


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--root", type=pathlib.Path, default=pathlib.Path.cwd(), help="repository root")
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="validate the development manifests and lifecycle")
    listing = commands.add_parser("list", help="list all SDK development tasks")
    listing.add_argument("--ready", action="store_true", help="show only dependency-ready tasks")
    advance = commands.add_parser("advance", help="advance one task lifecycle state with evidence")
    advance.add_argument("task")
    advance.add_argument("--to", choices=LIFECYCLE[1:], required=True)
    advance.add_argument("--evidence", required=True)
    advance.add_argument("--command", dest="validation_command", help="validation command when advancing to VALIDATED")
    advance.add_argument("--commit", help="local commit hash when advancing to COMPLETED")
    advance.add_argument("--reviewer", dest="reviewer_identity", help="reviewer identity when advancing to REVIEWED")
    hold_task = commands.add_parser("hold", help="record a blocked, failed, approval, or deferred state")
    hold_task.add_argument("task")
    hold_task.add_argument("--to", choices=("BLOCKED", "FAILED", "AWAITING_APPROVAL", "DEFERRED"), required=True)
    hold_task.add_argument("--evidence", required=True)
    resume_task = commands.add_parser("resume", help="resume a held task from its prior lifecycle state")
    resume_task.add_argument("task")
    resume_task.add_argument("--evidence", required=True)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    root = args.root.resolve()
    try:
        if args.command == "validate":
            result = validate(root)
        elif args.command == "list":
            result = list_tasks(root, args.ready)
        elif args.command == "advance":
            result = transition(
                root,
                args.task,
                args.to,
                args.evidence,
                args.validation_command,
                args.commit,
                args.reviewer_identity,
            )
        elif args.command == "hold":
            result = hold(root, args.task, args.to, args.evidence)
        else:
            result = resume(root, args.task, args.evidence)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except ManagerError as exc:
        print(json.dumps({"status": "error", "summary": str(exc)}, ensure_ascii=False, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
