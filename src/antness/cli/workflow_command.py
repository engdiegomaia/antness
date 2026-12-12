"""CLI for the application-level workflow executor (DEX-31, DEX-32)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from antness.application import workflow_runner as wr
from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output
from antness.workflows.scheduler import WorkflowScheduler


def _definition(args: argparse.Namespace, config: dict[str, Any]) -> Any:
    if args.definition:
        return wr.load_definition(Path(args.definition))
    if getattr(args, "name", None) == "system":
        from antness.application.system_pilot import SystemPilotError, system_workflow

        try:
            return system_workflow(config)
        except SystemPilotError as error:
            raise wr.WorkflowRunError(str(error)) from error
    return wr.engineering_workflow()


def _track(args: argparse.Namespace, config: dict[str, Any]) -> str:
    track = getattr(args, "track", None)
    if track:
        return str(track)
    tracks: list[str] = sorted(config.get("tracks", {}))
    if len(tracks) != 1:
        raise wr.WorkflowRunError("select a track with --track (configured: " + (", ".join(tracks) or "none") + ")")
    return tracks[0]


def _run_text(run: dict[str, Any]) -> str:
    lines = [f"Run {run['run_id']} ({run['workflow_id']}): {run['status']} — validated on {run['validated_on']}"]
    for step_id, state in run["steps"].items():
        summary = f" — {state['summary']}" if state.get("summary") else ""
        lines.append(f"  {state['status']:<24} {step_id}{summary}")
    if run["status"] == "awaiting_approval":
        lines.append(f"Approve with: antness workflow resume {run['run_id']} --approve STEP --reviewer NAME")
    if run["status"] == "reconciliation_required":
        lines.append("Inspect the target state, then: antness workflow reconcile "
                     f"{run['run_id']} STEP --outcome completed|not_applied --reviewer NAME")
    return "\n".join(lines)


def _emit_run(run: dict[str, Any], fmt: str) -> int:
    emit_output(run, fmt, text=_run_text(run))
    return int(ExitCode.SUCCESS if run["status"] == "completed" else ExitCode.OPERATION_FAILED)


def run_workflow_command(args: argparse.Namespace, root: Path, config: dict[str, Any]) -> int:
    try:
        return _dispatch(args, root, config)
    except wr.WorkflowRunError as error:
        emit_error(str(error), args.format)
        return int(ExitCode.INVALID_REQUEST)


def _dispatch(args: argparse.Namespace, root: Path, config: dict[str, Any]) -> int:
    action = args.subcommand
    if action == "plan" or (action == "run" and args.dry_run):
        definition = _definition(args, config)
        wr.check_registered(definition)
        batches = WorkflowScheduler(max_parallel=getattr(args, "parallel", 1) or 1).plan(definition).batches
        plan = {"workflow": definition.workflow_id, "status": "planned", "batches": [list(b) for b in batches],
                "validated_on": "host"}
        emit_output(plan, args.format, text="\n".join(f"{i + 1}. {', '.join(b)}" for i, b in enumerate(batches)))
        return int(ExitCode.SUCCESS)
    if action == "run":
        definition = _definition(args, config)
        inputs: dict[str, object] = {}
        if any(item.name == "track" for item in definition.inputs):
            inputs["track"] = _track(args, config)
        run = wr.start_run(root, config, definition, inputs, max_parallel=max(1, args.parallel))
        return _emit_run(run, args.format)
    if action == "status":
        if not args.run_id:
            runs = wr.list_runs(root)
            emit_output({"runs": runs, "validated_on": "host"}, args.format,
                        text="\n".join(f"{r['run_id']}  {r['status']:<24} {r['workflow_id']}" for r in runs)
                        or "No workflow runs.")
            return int(ExitCode.SUCCESS)
        run = wr.observe(root, args.run_id)
        emit_output(run, args.format, text=_run_text(run))
        return int(ExitCode.SUCCESS)
    if action == "cancel":
        result = wr.request_cancel(root, args.run_id)
        emit_output(result, args.format, text=f"Cancellation requested for {args.run_id}. {result['note']}.")
        return int(ExitCode.SUCCESS)
    if action == "reconcile":
        run = wr.reconcile(root, args.run_id, args.step_id, args.outcome, args.reviewer, args.note)
        emit_output(run, args.format, text=_run_text(run))
        return int(ExitCode.SUCCESS)
    run = wr.resume(root, config, args.run_id, approve=args.approve, reviewer=args.reviewer)
    return _emit_run(run, args.format)
