"""CLI presentation for ``antness profile list|inspect`` (DEX-09)."""
from __future__ import annotations

import argparse

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def run_profile(args: argparse.Namespace) -> int:
    from antness.application.profiles import (
        ProfileError,
        describe_profiles,
        load_profiles,
        resolve_profiles,
    )

    if args.subcommand == "list":
        rows = describe_profiles()
        text = "\n".join(
            [f"{'PROFILE':<16} {'SKILLS':>6}  {'EXTENDS':<16} TITLE"]
            + [
                f"{r['id']:<16} {r['skills']:>6}  {','.join(r['extends']) or '-':<16} {r['title']}"
                for r in rows
            ]
        )
        emit_output({"status": "ok", "profiles": rows}, args.format, text=text)
        return int(ExitCode.SUCCESS)
    try:
        resolved = resolve_profiles([args.profile_id])
    except ProfileError as error:
        emit_error(str(error), args.format)
        return int(ExitCode.INVALID_REQUEST)
    profile = load_profiles()[args.profile_id]
    result = {"status": "ok", "profile": profile, "resolved": resolved}
    text = "\n".join(
        [
            f"{args.profile_id}: {profile.get('title', '')}",
            "Resolved profiles: " + " -> ".join(resolved["profiles"]),
            "Tracks: " + (", ".join(resolved["tracks"]) or "none"),
            "Skills: " + ", ".join(resolved["skills"]),
            "Optional tools: " + (", ".join(resolved["optional_tools"]) or "none"),
            "Diagnostics (registered, read-only): " + (", ".join(resolved["diagnostics"]) or "none"),
            "Workflows (names only; not executed): " + (", ".join(resolved["workflows"]) or "none"),
            "Profiles declare no hardware facts; record board, pins and recovery from evidence.",
        ]
    )
    emit_output(result, args.format, text=text)
    return int(ExitCode.SUCCESS)
