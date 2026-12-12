"""Application-level workflow executor with persistent runs (DEX-31, DEX-32).

The deterministic ``WorkflowScheduler`` builds the batches, ``workflow_steps.REGISTRY``
provides the step handlers, and ``WorkflowRecoveryPlanner`` decides what may resume.
A run is stored as ``.antness/runs/<run_id>/run.json``, and every state change
increments ``sequence``.

Safety rules:
- A step whose operation or capability is not registered stops the run before
  anything executes.
- A step that declares ``approval: always`` stops the run in ``awaiting_approval``. Only
  ``resume --approve STEP --reviewer NAME``, a human decision made through the CLI, lets
  it proceed. The run records who approved it.
- A run whose executor process died is marked ``interrupted``. A step that was running
  with side effects becomes ``reconciliation_required``. Resume refuses until a person
  records the outcome with ``reconcile``. Antness never repeats it automatically.
- ``cancel`` only requests cancellation. The run reaches ``cancelled`` after the
  executor observes the request and the child process reaches a terminal state.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.application.workflow_steps import REGISTRY, StepContext, StepOutcome
from antness.workflows.checkpoints import WorkflowCheckpoint, WorkflowStepCheckpoint
from antness.workflows.contracts import (
    WorkflowCapabilityReference,
    WorkflowDefinition,
    WorkflowInput,
    WorkflowOutput,
    WorkflowResourceClaim,
    WorkflowStep,
    WorkflowValueDeclaration,
)
from antness.workflows.recovery import WorkflowRecoveryPlanner, workflow_definition_sha256
from antness.workflows.scheduler import WorkflowScheduler

RUNS_DIR = ".antness/runs"
TERMINAL = {"completed", "failed", "cancelled"}
# Operations whose side effects stay inside the project's result directory and that
# are deterministic host commands: a failed or cancelled attempt may be retried.
_HOST_RERUNNABLE = {"project.inspect", "project.validate", "doctor", "build", "test", "artifact.list", "report",
                    "system.inspect", "system.component.build", "system.component.test", "system.artifacts",
                    "system.link.check", "system.report"}
# system.hil is deliberately absent: a bench run is never retried automatically.
_READ_ONLY = {"project.inspect", "project.validate", "doctor", "artifact.list", "system.inspect", "system.artifacts"}
_CANCEL_POLL_SECONDS = 0.2


class WorkflowRunError(ValueError):
    """The workflow cannot be started, resumed or changed as requested."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def engineering_workflow() -> WorkflowDefinition:
    """The initial deterministic workflow: inspect, validate, preflight, build, test, artifacts, report."""
    chain = [
        ("project_inspection", "project.inspect", ()),
        ("configuration_validation", "project.validate", ()),
        ("toolchain_preflight", "doctor", ()),
        ("configured_build", "build", ("track",)),
        ("configured_test", "test", ("track",)),
        ("artifact_inspection", "artifact.list", ()),
        ("evidence_report", "report", ()),
    ]
    steps = []
    previous: tuple[str, ...] = ()
    for step_id, operation, inputs in chain:
        name, version, _ = REGISTRY[operation]
        writes = operation in {"build", "test", "report"}
        output = "evidence_reference" if operation in {"build", "test"} else "report"
        steps.append(WorkflowStep(
            step_id=step_id, operation=operation,
            capability=WorkflowCapabilityReference(name=name, version=version),
            depends_on=previous, inputs=inputs,
            resources=(WorkflowResourceClaim(name="workspace", mode="exclusive" if writes else "shared"),),
            outputs=(WorkflowValueDeclaration(name=output, value_type="string", required=False),),
        ))
        previous = (step_id,)
    return WorkflowDefinition(
        workflow_id="engineering",
        inputs=(WorkflowInput(name="track", value_type="string", max_bytes=8),),
        steps=tuple(steps),
        outputs=(WorkflowOutput(name="report", source_step_id="evidence_report",
                                source_output_name="report", value_type="string", required=False),),
    )


def load_definition(path: Path) -> WorkflowDefinition:
    try:
        return WorkflowDefinition.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise WorkflowRunError(f"invalid workflow definition {path}: {error}") from error


def _stored_definition(run: dict[str, Any]) -> WorkflowDefinition:
    try:
        return WorkflowDefinition.model_validate(run["definition"])
    except ValueError as error:
        raise WorkflowRunError(f"stored workflow definition is invalid: {error}") from error


def check_registered(definition: WorkflowDefinition) -> None:
    """Refuse any step not backed by a registered operation with the same capability."""
    for step in definition.steps:
        entry = REGISTRY.get(step.operation)
        if entry is None:
            raise WorkflowRunError(f"step {step.step_id!r}: operation {step.operation!r} is not registered")
        if (step.capability.name, step.capability.version) != entry[:2]:
            raise WorkflowRunError(
                f"step {step.step_id!r}: capability {step.capability.name} {step.capability.version} "
                f"does not match the registered {entry[0]} {entry[1]}")


# --- persistence -----------------------------------------------------------------

def _run_dir(root: Path, run_id: str) -> Path:
    if not run_id.replace("-", "").isalnum():
        raise WorkflowRunError(f"invalid run id {run_id!r}")
    return root / RUNS_DIR / run_id


def load_run(root: Path, run_id: str) -> dict[str, Any]:
    path = _run_dir(root, run_id) / "run.json"
    if not path.is_file():
        raise WorkflowRunError(f"unknown run {run_id!r}")
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _save(root: Path, run: dict[str, Any], lock: threading.Lock | None = None) -> None:
    def write() -> None:
        run["sequence"] += 1
        run["updated_at"] = _now()
        directory = _run_dir(root, run["run_id"])
        _atomic_write(root, directory / "run.json", (json.dumps(run, indent=2) + "\n").encode())
    if lock is None:
        write()
    else:
        with lock:
            write()


def list_runs(root: Path) -> list[dict[str, Any]]:
    base = root / RUNS_DIR
    runs = []
    for path in sorted(base.glob("*/run.json")) if base.is_dir() else []:
        record = json.loads(path.read_text(encoding="utf-8"))
        runs.append({k: record[k] for k in ("run_id", "workflow_id", "status", "created_at", "updated_at")})
    return runs


# --- execution ---------------------------------------------------------------------

def start_run(root: Path, config: dict[str, Any], definition: WorkflowDefinition,
              inputs: dict[str, object], *, max_parallel: int = 1) -> dict[str, Any]:
    check_registered(definition)
    values = definition.validate_inputs(inputs)
    run_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"
    run: dict[str, Any] = {
        "schema_version": 1, "run_id": run_id, "workflow_id": definition.workflow_id,
        "definition": definition.model_dump(mode="json"),
        "definition_sha256": workflow_definition_sha256(definition),
        "inputs": values, "max_parallel": max_parallel, "sequence": -1, "status": "pending",
        "created_at": _now(), "updated_at": _now(), "executor_pid": None,
        "steps": {s.step_id: {"status": "pending", "side_effect_state": "not_started"} for s in definition.steps},
        "approvals": [], "reconciliations": [], "outputs": {}, "validated_on": "host",
    }
    _save(root, run)
    return execute(root, config, run)


def execute(root: Path, config: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    definition = _stored_definition(run)
    if workflow_definition_sha256(definition) != run["definition_sha256"]:
        raise WorkflowRunError("stored workflow definition does not match its digest")
    check_registered(definition)
    lock = threading.Lock()
    cancel = threading.Event()
    directory = _run_dir(root, run["run_id"])
    (directory / "cancel").unlink(missing_ok=True)
    run.update(status="running", executor_pid=os.getpid())
    _save(root, run, lock)
    stop = threading.Event()
    watcher = threading.Thread(target=_watch_cancel, args=(directory / "cancel", cancel, stop), daemon=True)
    watcher.start()
    by_id = {s.step_id: s for s in definition.steps}
    produced: list[str] = []
    try:
        for batch in WorkflowScheduler(max_parallel=run["max_parallel"]).plan(definition).batches:
            runnable = [sid for sid in batch if _eligible(run, by_id[sid])]
            if cancel.is_set():
                break
            if any(run["steps"][sid]["status"] == "awaiting_approval" for sid in runnable):
                break
            if len(runnable) > 1:
                with ThreadPoolExecutor(max_workers=len(runnable)) as pool:
                    list(pool.map(lambda sid: _run_step(root, config, run, by_id[sid], lock, cancel, produced),
                                  runnable))
            else:
                for sid in runnable:
                    _run_step(root, config, run, by_id[sid], lock, cancel, produced)
            if any(run["steps"][sid]["status"] == "awaiting_approval" for sid in runnable):
                break
    finally:
        stop.set()
    _block_dependents(run, definition)
    run["status"] = _run_status(run, cancel.is_set())
    run["outputs"] = _resolve_outputs(run, definition)
    layers = {s.get("validated_on") for s in run["steps"].values() if s["status"] == "completed"}
    run["validated_on"] = next((v for v in ("hardware", "simulator", "target_build") if v in layers), "host")
    run["executor_pid"] = None
    _save(root, run, lock)
    return run


def _watch_cancel(flag: Path, cancel: threading.Event, stop: threading.Event) -> None:
    while not stop.wait(_CANCEL_POLL_SECONDS):
        if flag.exists():
            cancel.set()
            return


def _eligible(run: dict[str, Any], step: WorkflowStep) -> bool:
    state = run["steps"][step.step_id]
    if state["status"] not in {"pending", "awaiting_approval"}:
        return False
    return all(run["steps"][dep]["status"] == "completed" for dep in step.depends_on)


def _run_step(root: Path, config: dict[str, Any], run: dict[str, Any], step: WorkflowStep,
              lock: threading.Lock, cancel: threading.Event, produced: list[str]) -> None:
    state = run["steps"][step.step_id]
    if step.approval.mode == "always" and not any(a["step_id"] == step.step_id for a in run["approvals"]):
        state.update(status="awaiting_approval", summary=f"approval required: {step.approval.reason}")
        _save(root, run, lock)
        return
    if cancel.is_set():
        return
    state.update(status="running", started_at=_now(), side_effect_state=(
        "not_started" if step.operation in _READ_ONLY else "uncertain"))
    _save(root, run, lock)
    params = {name: run["inputs"].get(name) for name in step.inputs}
    handler = REGISTRY[step.operation][2]
    context = StepContext(root=root, config=config, run_id=run["run_id"], cancellation=cancel, produced=produced,
                          step_id=step.step_id)
    try:
        outcome = handler(context, params)
    except Exception as error:  # noqa: BLE001 - a step failure must be recorded, never lost
        outcome = StepOutcome("failed", "uncertain" if step.operation not in _READ_ONLY else "not_started",
                              f"{type(error).__name__}: {error}", process_terminal=step.operation in _READ_ONLY)
    status = {"succeeded": "completed"}.get(outcome.status, outcome.status)
    effect = outcome.side_effect_state
    if status != "completed" and effect == "uncertain" and not outcome.process_terminal:
        status = "reconciliation_required"
    state.update(status=status, side_effect_state=effect, completed_at=_now(), summary=outcome.summary,
                 process_terminal=outcome.process_terminal,
                 evidence_file=outcome.evidence_file, outputs=outcome.outputs, validated_on=outcome.validated_on)
    _save(root, run, lock)


def _block_dependents(run: dict[str, Any], definition: WorkflowDefinition) -> None:
    changed = True
    while changed:
        changed = False
        for step in definition.steps:
            state = run["steps"][step.step_id]
            if state["status"] != "pending":
                continue
            blocking = [d for d in step.depends_on
                        if run["steps"][d]["status"] in {"failed", "cancelled", "skipped", "reconciliation_required"}]
            if blocking:
                state.update(status="skipped", summary=f"blocked by {', '.join(blocking)}")
                changed = True


def _run_status(run: dict[str, Any], cancelled: bool) -> str:
    states = {s["status"] for s in run["steps"].values()}
    if "reconciliation_required" in states:
        return "reconciliation_required"
    if "awaiting_approval" in states:
        return "awaiting_approval"
    if "failed" in states:
        return "failed"
    if cancelled or "cancelled" in states:
        return "cancelled"
    if states == {"completed"}:
        return "completed"
    return "interrupted"


def _resolve_outputs(run: dict[str, Any], definition: WorkflowDefinition) -> dict[str, Any]:
    outputs = {}
    for output in definition.outputs:
        value = run["steps"][output.source_step_id].get("outputs", {}).get(output.source_output_name)
        if value is not None:
            outputs[output.name] = value
    return outputs


# --- status, cancel, resume, reconcile -----------------------------------------------

def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def observe(root: Path, run_id: str) -> dict[str, Any]:
    """Load a run; a running run whose executor is gone is persisted as interrupted."""
    run = load_run(root, run_id)
    if run["status"] == "running" and not _alive(run.get("executor_pid")):
        for state in run["steps"].values():
            if state["status"] == "running":
                if state["side_effect_state"] == "not_started":
                    state.update(status="pending", summary="interrupted before any side effect; safe to rerun")
                else:
                    state.update(status="reconciliation_required", side_effect_state="uncertain",
                                 summary="executor stopped while this step was running; outcome unknown")
        run.update(status="interrupted", executor_pid=None)
        if any(s["status"] == "reconciliation_required" for s in run["steps"].values()):
            run["status"] = "reconciliation_required"
        _save(root, run)
    return run


def request_cancel(root: Path, run_id: str) -> dict[str, Any]:
    run = observe(root, run_id)
    if run["status"] != "running":
        raise WorkflowRunError(f"run {run_id} is {run['status']}, not running")
    (_run_dir(root, run_id) / "cancel").write_text(_now() + "\n", encoding="utf-8")
    return {"run_id": run_id, "status": "cancel_requested",
            "note": "cancellation is complete only when status shows 'cancelled'"}


def reconcile(root: Path, run_id: str, step_id: str, outcome: str, reviewer: str, note: str = "") -> dict[str, Any]:
    """Record a person's decision about a step whose side effects were uncertain."""
    if outcome not in {"completed", "not_applied"}:
        raise WorkflowRunError("outcome must be 'completed' or 'not_applied'")
    if not reviewer.strip():
        raise WorkflowRunError("reconciliation needs an explicit --reviewer")
    run = observe(root, run_id)
    state = run["steps"].get(step_id)
    if state is None or state["status"] != "reconciliation_required":
        raise WorkflowRunError(f"step {step_id!r} does not require reconciliation")
    if outcome == "completed":
        state.update(status="completed", side_effect_state="completed")
    else:
        state.update(status="failed", side_effect_state="not_started")
    run["reconciliations"].append({"step_id": step_id, "outcome": outcome, "reviewer": reviewer,
                                   "note": note, "at": _now()})
    if not any(s["status"] == "reconciliation_required" for s in run["steps"].values()):
        run["status"] = "interrupted"
    _save(root, run)
    return run


def _checkpoint(run: dict[str, Any], project_id: str) -> WorkflowCheckpoint:
    step_map = {"completed": "succeeded", "reconciliation_required": "uncertain", "awaiting_approval": "pending",
                "skipped": "pending"}
    steps = []
    for step_id, state in run["steps"].items():
        status = step_map.get(state["status"], state["status"])
        effect = state["side_effect_state"]
        if status == "pending":
            effect = "not_started"
        elif status in {"failed", "cancelled"} and run["definition_ops"].get(step_id) in _HOST_RERUNNABLE \
                and state.get("process_terminal"):
            # Host-only R1 operation whose process was observed to terminate. Its effects
            # stay inside the project, so a retry is allowed; the attempt is kept in
            # previous_attempts. Unknown process state never takes this path.
            effect = "not_started"
        steps.append(WorkflowStepCheckpoint(step_id=step_id, status=status, side_effect_state=effect))
    run_status = {"completed": "succeeded", "reconciliation_required": "uncertain",
                  "awaiting_approval": "pending"}.get(run["status"], run["status"])
    if any(s.side_effect_state == "uncertain" for s in steps) and run_status not in {"uncertain", "interrupted"}:
        run_status = "uncertain"
    return WorkflowCheckpoint(run_id=run["run_id"], project_id=project_id, workflow_id=run["workflow_id"],
                              workflow_sha256=run["definition_sha256"], sequence=max(run["sequence"], 0),
                              status=run_status, updated_at=datetime.fromisoformat(run["updated_at"]),
                              steps=tuple(steps))


def resume(root: Path, config: dict[str, Any], run_id: str, *, approve: list[str] | None = None,
           reviewer: str | None = None) -> dict[str, Any]:
    run = observe(root, run_id)
    if run["status"] == "running":
        raise WorkflowRunError(f"run {run_id} is still running (pid {run['executor_pid']})")
    if run["status"] == "completed":
        raise WorkflowRunError(f"run {run_id} already completed; start a new run")
    definition = _stored_definition(run)
    if workflow_definition_sha256(definition) != run["definition_sha256"]:
        raise WorkflowRunError("stored workflow definition does not match its digest")
    run["definition_ops"] = {s.step_id: s.operation for s in definition.steps}
    plan = WorkflowRecoveryPlanner().plan(definition, _checkpoint(run, "local"))
    del run["definition_ops"]
    if not plan.can_resume:
        raise WorkflowRunError("reconciliation required for " + ", ".join(plan.reconciliation_required_step_ids)
                               + "; record the outcome with `antness workflow reconcile`")
    for step_id in approve or []:
        if run["steps"].get(step_id, {}).get("status") != "awaiting_approval":
            raise WorkflowRunError(f"step {step_id!r} is not awaiting approval")
        if not (reviewer or "").strip():
            raise WorkflowRunError("approval needs an explicit --reviewer")
        run["approvals"].append({"step_id": step_id, "reviewer": reviewer, "principal": "human:local-cli",
                                 "at": _now()})
    for decision in plan.decisions:
        state = run["steps"][decision.step_id]
        if decision.action in {"retry_safe", "ready", "waiting_for_dependencies"} and state["status"] != "awaiting_approval":
            if state["status"] != "pending":
                state.setdefault("previous_attempts", []).append(
                    {k: state.get(k) for k in ("status", "summary", "evidence_file", "completed_at")})
            state.update(status="pending", side_effect_state="not_started", summary=None)
        elif state["status"] == "awaiting_approval" and any(a["step_id"] == decision.step_id for a in run["approvals"]):
            state.update(status="pending", side_effect_state="not_started")
    return execute(root, config, run)
