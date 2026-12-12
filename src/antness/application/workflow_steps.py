"""Registered workflow step operations (DEX-31).

A workflow step can execute only if its ``operation`` is registered here and its
declared capability name and version match. Step handlers delegate to the existing
application services. Policy classification happens inside ``run_operation`` for
configured commands. No handler accepts a command from the workflow definition itself:
build and test commands come from ``project.json`` only.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any

from antness.config.loader import ConfigurationLoadError, load_configuration_layers


@dataclass(frozen=True)
class StepContext:
    root: Path
    config: dict[str, Any]
    run_id: str
    cancellation: Event
    produced: list[str] = field(default_factory=list)
    step_id: str = ""


@dataclass(frozen=True)
class StepOutcome:
    status: str  # succeeded | failed | cancelled
    side_effect_state: str  # not_started | completed | uncertain
    summary: str
    evidence_file: str | None = None
    outputs: dict[str, Any] = field(default_factory=dict)
    validated_on: str = "host"
    # True when the step's process was observed to reach a terminal state (exited,
    # was killed and reaped). Effects may still be uncertain, but nothing is running.
    process_terminal: bool = True


Handler = Callable[[StepContext, dict[str, Any]], StepOutcome]


def _inspect(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.projects import detect

    detected = detect(ctx.root)
    summary = f"tracks {detected.get('tracks')}, frameworks {detected.get('frameworks', [])}"
    return StepOutcome("succeeded", "not_started", summary, outputs={"report": json.dumps(detected, default=str)[:60_000]})


def _validate(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    try:
        load_configuration_layers(ctx.root)
    except (ConfigurationLoadError, OSError, ValueError) as error:
        return StepOutcome("failed", "not_started", f"configuration invalid: {error}")
    return StepOutcome("succeeded", "not_started", "configuration layers valid", outputs={"report": "valid"})


def _preflight(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.doctor import diagnose

    report = diagnose(ctx.root)
    counts = report.get("severity_counts", {})
    blocking = counts.get("ERROR", 0)
    summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    return StepOutcome("failed" if blocking else "succeeded", "not_started", summary,
                       outputs={"report": json.dumps(report, default=str)[:60_000]})


def _configured(operation: str) -> Handler:
    def handler(ctx: StepContext, params: dict[str, Any]) -> StepOutcome:
        from antness.application.operations import run_operation

        track = params["track"]
        if (ctx.config.get("tracks", {}).get(track) or {}).get(operation) is None:
            return StepOutcome("failed", "not_started",
                               f"tracks.{track}.{operation} is not configured; Antness will not guess")
        try:
            code, result = run_operation(ctx.root, ctx.config, track, operation, params.get("target"),
                                         cancellation=ctx.cancellation)
        except (OSError, ValueError) as error:
            return StepOutcome("failed", "not_started", f"could not start: {error}")
        ctx.produced.extend([result["result_file"], result["log"]])
        status = {"ok": "succeeded", "cancelled": "cancelled"}.get(result["status"], "failed")
        effect = "completed" if result.get("side_effect_state") != "uncertain" else "uncertain"
        return StepOutcome(status, effect, f"{track} {operation}: {result['status']} (exit {code})",
                           evidence_file=result["result_file"],
                           outputs={"evidence_reference": result["result_file"]},
                           # A configured command runs on the host; its configured
                           # validated_on is a declaration and never elevates the run.
                           validated_on="host")
    return handler


def _artifacts(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    listed = []
    for relative in ctx.produced:
        path = ctx.root / relative
        if path.is_file():
            listed.append({"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                           "size_bytes": path.stat().st_size})
    return StepOutcome("succeeded", "not_started", f"{len(listed)} artifacts from this run",
                       outputs={"report": json.dumps(listed)})


def _report(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.engineering_report import write_report

    written = write_report(ctx.root)
    return StepOutcome("succeeded", "completed", f"report {written['markdown']}",
                       evidence_file=written["json"], outputs={"report": written["markdown"]})


def _run_spec(ctx: StepContext, label: str, operation: str, spec: Any, working_root: str,
              target: str | None) -> StepOutcome:
    """Run one declared command under ``working_root`` with evidence named after ``label``."""
    from antness.application.operations import run_operation

    relative = (Path(working_root) / spec.working_directory).as_posix()
    settings = spec.model_dump() | {"working_directory": relative}
    synthetic = {"tracks": {label: {operation: settings}}, "evidence": ctx.config.get("evidence", {})}
    try:
        code, result = run_operation(ctx.root, synthetic, label, operation, target,
                                     cancellation=ctx.cancellation, policy_track="system")
    except (OSError, ValueError) as error:
        return StepOutcome("failed", "not_started", f"{label} {operation}: could not start: {error}")
    ctx.produced.extend([result["result_file"], result["log"]])
    status = {"ok": "succeeded", "cancelled": "cancelled"}.get(result["status"], "failed")
    effect = "completed" if result.get("side_effect_state") != "uncertain" else "uncertain"
    return StepOutcome(status, effect, f"{label} {operation}: {result['status']} (exit {code})",
                       evidence_file=result["result_file"], outputs={"evidence_reference": result["result_file"]},
                       validated_on="host")


def _system_component(operation: str) -> Handler:
    def handler(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
        from antness.application.system_pilot import SEPARATOR, load_system

        component_id = ctx.step_id.split(SEPARATOR, 1)[0]
        component = load_system(ctx.config).components[component_id]
        spec = getattr(component, operation)
        if spec is None:
            return StepOutcome("failed", "not_started", f"{component_id}.{operation} is not declared")
        return _run_spec(ctx, component_id, operation, spec, component.repository, component.target)
    return handler


def _system_inspect(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.system_pilot import inspect_system, load_system

    report = inspect_system(ctx.root, load_system(ctx.config))
    absent = [cid for cid, c in report["components"].items() if not c.get("exists")]
    summary = f"{len(report['components'])} components ({', '.join(report['kinds'])})"
    if absent:
        return StepOutcome("failed", "not_started", f"{summary}; missing repositories: {', '.join(absent)}",
                           outputs={"report": json.dumps(report)})
    return StepOutcome("succeeded", "not_started", summary, outputs={"report": json.dumps(report)})


def _system_artifacts(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.system_pilot import load_system, validate_artifacts

    result = validate_artifacts(ctx.root, load_system(ctx.config))
    count = sum(len(items) for items in result["artifacts"].values())
    if result["missing"]:
        return StepOutcome("failed", "not_started", f"{count} artifacts; missing: {', '.join(result['missing'])}",
                           outputs={"report": json.dumps(result)})
    return StepOutcome("succeeded", "not_started", f"{count} artifacts validated", outputs={"report": json.dumps(result)})


def _system_link(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.system_pilot import SEPARATOR, load_system

    name = ctx.step_id.split(SEPARATOR, 1)[0]
    link = next(item for item in load_system(ctx.config).links if item.name == name)
    if link.check is None:
        return StepOutcome("failed", "not_started", f"link {name} has no check")
    return _run_spec(ctx, f"link-{name}", "test", link.check, ".", None)


def _system_hil(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.system_pilot import load_system

    bench = load_system(ctx.config).hil
    if bench is None:
        return StepOutcome("failed", "not_started", "no HIL bench is declared")
    outcome = _run_spec(ctx, f"hil-{bench.bench_id}", "test", bench.command, ".", None)
    note = "executed on the bench command; hardware validation needs a reviewed record of the bench evidence"
    return StepOutcome(outcome.status, outcome.side_effect_state, f"{outcome.summary}; {note}",
                       evidence_file=outcome.evidence_file, outputs=outcome.outputs, validated_on="host")


def _system_report(ctx: StepContext, _params: dict[str, Any]) -> StepOutcome:
    from antness.application.system_pilot import load_system, write_report
    from antness.application.workflow_runner import load_run

    written = write_report(ctx.root, load_run(ctx.root, ctx.run_id), load_system(ctx.config))
    return StepOutcome("succeeded", "completed", f"report {written['markdown']}",
                       evidence_file=written["json"], outputs={"report": written["markdown"]})


# operation -> (capability name, capability version, handler)
REGISTRY: dict[str, tuple[str, str, Handler]] = {
    "project.inspect": ("antness.project.inspect", "1.0", _inspect),
    "project.validate": ("antness.project.validate", "1.0", _validate),
    "doctor": ("antness.doctor", "1.0", _preflight),
    "build": ("antness.host.build", "1.0", _configured("build")),
    "test": ("antness.host.test", "1.0", _configured("test")),
    "artifact.list": ("antness.artifact.list", "1.0", _artifacts),
    "report": ("antness.report", "1.0", _report),
    # Mixed-system workflow (DEX-39), generated from the project's "system" declaration
    "system.inspect": ("antness.system.inspect", "1.0", _system_inspect),
    "system.component.build": ("antness.system.component.build", "1.0", _system_component("build")),
    "system.component.test": ("antness.system.component.test", "1.0", _system_component("test")),
    "system.artifacts": ("antness.system.artifacts", "1.0", _system_artifacts),
    "system.link.check": ("antness.system.link.check", "1.0", _system_link),
    "system.hil": ("antness.system.hil", "1.0", _system_hil),
    "system.report": ("antness.system.report", "1.0", _system_report),
}
