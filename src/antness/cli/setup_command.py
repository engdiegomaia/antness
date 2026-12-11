"""CLI presentation for ``antness setup`` (DEX-05)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _tool_line(tool: dict[str, Any]) -> str:
    where = tool["path"] or "not found"
    return f"  {tool['status']:<8} {tool['name']:<20} {where}  ({', '.join(tool['required_by'])})"


def run_setup(args: argparse.Namespace) -> int:
    from antness.application.setup import SetupError, plan_setup

    try:
        result = plan_setup(Path(args.project), profiles=args.profile, apply=args.apply)
    except SetupError as error:
        emit_error(f"Setup could not run: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    host, sdk = result["host"], result["sdk"]
    lines = [
        f"Host: {host['os']} {host['release']} {host['machine']}, Python {host['python']}",
        f"Antness {sdk['version']} ({sdk['install_mode']}) at {sdk['package_path']}",
        "Extras: " + ", ".join(
            f"{name}={'yes' if info['available'] else 'no'}" for name, info in result["extras"].items()
        ),
        "Profiles: " + (" -> ".join(result["profiles"]) or "none"),
        "Tools:",
        *(_tool_line(tool) for tool in result["tools"]),
        "Agents: " + ", ".join(
            f"{a['name']}={'found' if a['path'] else 'missing'}" for a in result["agents"]
        ),
        *(f"{a['action']}: {a['path']}" for a in result["actions"]),
    ]
    if result["guidance"]:
        lines.append("Next steps:")
        lines.extend(f"  - {line}" for line in result["guidance"])
    lines.append(
        "Wrote: " + ", ".join(result["mutations"]) if result["mutations"]
        else "Nothing was written; no processes were run or packages installed."
    )
    emit_output(result, args.format, text="\n".join(lines))
    return int(ExitCode.SUCCESS)
