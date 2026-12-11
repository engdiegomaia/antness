"""CLI presentation for ``antness adopt`` (DEX-07)."""
from __future__ import annotations

import argparse
from pathlib import Path

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _action(args: argparse.Namespace) -> str:
    if args.apply:
        return "apply"
    if args.uninstall:
        return "uninstall"
    if args.diff:
        return "diff"
    return "preview"


def run_adopt(args: argparse.Namespace) -> int:
    from antness.application.adoption import AdoptionError, adopt_project

    action = _action(args)
    try:
        result = adopt_project(
            Path(args.project), action=action, track=args.track, profiles=args.profile
        )
    except (OSError, AdoptionError) as error:
        emit_error(f"Adoption could not run: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    lines = [f"adopt {action}: {result['status']} (tracks: {', '.join(result['tracks']) or 'none'})"]
    lines.append("Plan: " + ", ".join(f"{k}={v}" for k, v in result["summary"].items()))
    for item in result["operations"]:
        if item["action"] not in {"create", "unchanged", "remove"}:
            lines.append(f"  {item['action']}: {item['path']}")
        if item.get("diff"):
            lines.append(item["diff"].rstrip())
    inventory = result["inventory"]
    if inventory["agent_configuration"]:
        lines.append("Existing agent configuration: " + ", ".join(inventory["agent_configuration"]))
    if inventory["project_skills"]:
        lines.append("Project skills kept: " + ", ".join(inventory["project_skills"]))
    lines.extend(result["suggestions"])
    if result["conflicts"]:
        lines.append("Blocked by conflicts; nothing was written.")
    elif action in {"preview", "diff"}:
        lines.append("Preview only; rerun with --apply to write.")
    else:
        lines.append(f"Changed {len(result['mutations'])} paths.")
    emit_output(result, args.format, text="\n".join(lines))
    return int(ExitCode.SUCCESS if result["status"] == "ok" else ExitCode.INVALID_REQUEST)
