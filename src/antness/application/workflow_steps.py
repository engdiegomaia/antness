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


# operation -> (capability name, capability version, handler)
REGISTRY: dict[str, tuple[str, str, Handler]] = {
    "project.inspect": ("antness.project.inspect", "1.0", _inspect),
    "project.validate": ("antness.project.validate", "1.0", _validate),
    "doctor": ("antness.doctor", "1.0", _preflight),
    "build": ("antness.host.build", "1.0", _configured("build")),
    "test": ("antness.host.test", "1.0", _configured("test")),
    "artifact.list": ("antness.artifact.list", "1.0", _artifacts),
    "report": ("antness.report", "1.0", _report),
}
