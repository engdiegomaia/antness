"""CLI presentation for ``antness skill list|search|inspect|install|update`` (DEX-08)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output

SUBCOMMANDS = ("list", "search", "inspect", "install", "update")


def _table(skills: list[dict[str, Any]]) -> str:
    rows = [f"{'SKILL':<28} {'SCOPE':<15} {'INSTALLED':<14} LOAD WHEN"]
    rows.extend(
        f"{s['name']:<28} {s['scope']:<15} {s['installed']:<14} {s['load_when'][:70]}"
        for s in skills
    )
    return "\n".join(rows)


def _managed_text(result: dict[str, Any]) -> str:
    lines = [f"{result['action']}: {result['status']}" + (" (dry run)" if result["dry_run"] else "")]
    lines.extend(f"  {op['action']}: {op['path']}" for op in result["operations"]
                 if op["action"] not in {"unchanged"})
    if result["conflicts"]:
        lines.append("Blocked by edited managed files; nothing was written.")
    lines.append(f"Changed {len(result['mutations'])} paths; bundled scripts were not executed.")
    return "\n".join(lines)


def run_skill(args: argparse.Namespace) -> int:
    from antness.application import skill_commands as commands

    project = Path(args.project)
    try:
        if args.subcommand == "list":
            result = commands.list_skills(project)
            text = _table(result["skills"])
        elif args.subcommand == "search":
            result = commands.search_skills(project, args.query)
            text = _table(result["skills"]) if result["skills"] else "No matching skills."
        elif args.subcommand == "inspect":
            result = commands.inspect_skill(project, args.skill)
            skill = result["skill"]
            text = "\n".join([
                f"{skill['name']} ({skill['scope']}) — {skill['installed']}",
                skill["description"],
                f"Load when: {skill['load_when']}",
                f"Digest: {skill['digest']}",
                f"Files: {len(skill['files'])} ({len(skill['references'])} references)",
                f"Install path: {skill['install_path']}",
            ])
        elif args.subcommand == "install":
            result = commands.install_skill(project, args.skill, dry_run=args.dry_run)
            text = _managed_text(result)
        else:
            result = commands.update_skills(project, dry_run=args.dry_run)
            text = _managed_text(result)
    except (OSError, commands.SkillCommandError) as error:
        emit_error(f"Skill command could not run: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=text)
    return int(ExitCode.SUCCESS if result["status"] == "ok" else ExitCode.INVALID_REQUEST)
