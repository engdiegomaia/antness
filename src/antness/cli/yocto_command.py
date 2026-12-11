"""CLI presentation for ``antness yocto`` (DEX-27)."""
from __future__ import annotations

import argparse
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _inspect(root: Path, build_dir: Path | None) -> dict[str, Any]:
    from antness.core.models import OperationRequest
    from antness.platforms.yocto import YoctoBackend

    backend = YoctoBackend(root, build_directory=build_dir)
    out: dict[str, Any] = {"status": "ok", "validated_on": "host"}
    for operation in ("project.detect", "project.inspect", "diagnostics"):
        response = backend.execute(OperationRequest(
            operation_id=f"yocto-{uuid.uuid4().hex}", operation=operation,
            requesting_principal="local-cli", correlation_id=f"yocto-{uuid.uuid4().hex[:12]}",
            created_at=datetime.now(UTC)))
        out[operation.split(".")[-1]] = {
            "status": response.status.value, **dict(response.details),
            "errors": [error.message for error in response.errors],
        }
    return out


def _kas_text(kas: dict[str, Any]) -> list[str]:
    lines = [(f"kas {kas['kas_file']}: machine {kas['machine']}, distro {kas['distro']}, "
              f"target {kas['target']}")]
    lines += [f"  {r['name']:<20} {r['pin']:<20} {r['ref'] or '-':<42} {r['url'] or ''}"
              for r in kas["repos"]]
    lines.append(f"Lock file: {kas['lock_file'] or 'none'}; unpinned: {', '.join(kas['unpinned_repos']) or 'none'}")
    lines.append(kas["note"])
    return lines


def _build_text(result: dict[str, Any]) -> str:
    if "kas" in result and result["status"] != "succeeded":
        lines = _kas_text(result["kas"]) + ["Command: " + " ".join(result["argv"]),
                                            result["execution_boundary"]]
        lines += [f"  blocked: {item}" for item in result.get("blockers", [])]
        if result["status"] == "confirmation_required":
            lines.append(result["message"])
        return "\n".join(lines)
    lines = [f"Build {result['status']} (exit {result['exit_code']}) in {result['duration_ms']} ms; log {result['log']}"]
    if result.get("failure"):
        failure = result["failure"]
        lines.append(f"Failure: {failure['category']}; recipes: {', '.join(failure['failed_recipes']) or '-'}")
        lines += [f"  {line}" for line in failure["error_lines"][-10:]]
    if result.get("artifacts"):
        lines.append(f"Artifacts: {result['artifacts']['status']} {result['artifacts'].get('directory', '')}")
    return "\n".join(lines)


def run_yocto(args: argparse.Namespace) -> int:
    from antness.application.yocto_build import YoctoBuildError, run_build
    from antness.application.yocto_kas import KasError, inspect_kas, preflight

    root = Path(args.project).expanduser().resolve()
    try:
        if args.subcommand == "inspect":
            result = _inspect(root, args.build_dir)
            text = "\n".join(f"{k}: {v.get('status')} {v.get('errors') or ''}"
                             for k, v in result.items() if isinstance(v, dict))
        elif args.subcommand == "kas":
            result = {"status": "ok", **inspect_kas(root, args.kas_file), "validated_on": "host"}
            text = "\n".join(_kas_text(result))
        elif args.subcommand == "preflight":
            kas = inspect_kas(root, args.kas_file) if args.kas_file else None
            result = {"status": "ok", **preflight(root, kas), "validated_on": "host"}
            text = "\n".join([f"Missing tools: {', '.join(result['missing_tools']) or 'none'}",
                              (f"Free disk: {result['free_disk_gib']} GiB; CPUs: {result['cpu_count']}; "
                               f"UTF-8 locale: {result['locale_utf8']}"),
                              *(f"  blocker: {b}" for b in result["blockers"]), result["note"]])
        else:
            result = run_build(root, dry_run=args.dry_run, confirm=args.confirm)
            text = _build_text(result)
    except (OSError, ValueError, ModuleNotFoundError, KasError, YoctoBuildError) as error:
        emit_error(f"yocto {args.subcommand}: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=text)
    if result["status"] in {"ok", "planned", "succeeded"}:
        return int(ExitCode.SUCCESS)
    if result["status"] in {"confirmation_required", "blocked"}:
        return int(ExitCode.UNAVAILABLE)
    return int(ExitCode.OPERATION_FAILED)
