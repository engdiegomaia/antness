"""`antness artifact list|inspect|validate` (DEX-37)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from antness.application import artifact_inspection as ai
from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _inspect_text(result: dict[str, Any]) -> str:
    details = result["details"]
    lines = [f"{result['artifact_id']}  {result['path']}  ({result['kind']}, {result['size_bytes']} bytes)",
             f"sha256 {result['sha256']}",
             f"compatibility: {result['target_compatibility']['status']}",
             f"producing operation: {result['producing_operation'] or 'unknown'}"]
    for key in ("architecture", "entry_point", "memory_usage", "toolchain", "start_address", "data_bytes",
                "memory_regions", "model", "compatible", "container_format", "error"):
        if key in details:
            lines.append(f"{key}: {json.dumps(details[key], default=str)}")
    return "\n".join(lines)


def run_artifact(args: argparse.Namespace) -> int:
    root = Path(args.project)
    try:
        if args.subcommand == "list":
            result = ai.list_artifacts(root)
            text = "\n".join(f"{a['artifact_id']}  {a['kind']:<6} {a['size_bytes']:>10}  {a['path']}"
                             for a in result["artifacts"]) or "No artifacts found."
            if result["container_images"]:
                text += "\n" + "\n".join(f"{i['artifact_id']}  image  {i['path']}"
                                         f"{'' if i['pinned_by_digest'] else '  (not pinned by digest)'}"
                                         for i in result["container_images"])
            emit_output(result, args.format, text=text)
            return int(ExitCode.SUCCESS)
        if args.subcommand == "inspect":
            result = ai.inspect_artifact(root, args.artifact_id)
            emit_output(result, args.format, text=_inspect_text(result))
            return int(ExitCode.SUCCESS)
        result = ai.validate_artifact(root, args.artifact_id, expected_sha256=args.expect_sha256)
        emit_output(result, args.format, text=f"{result['artifact_id']}: {result['integrity']}"
                    + (f", authorized digest match: {result['authorized_digest_match']}"
                       if "authorized_digest_match" in result else ""))
        return int(ExitCode.SUCCESS if result["status"] == "ok" else ExitCode.OPERATION_FAILED)
    except (ai.ArtifactError, OSError) as error:
        emit_error(str(error), args.format)
        return int(ExitCode.INVALID_REQUEST)
