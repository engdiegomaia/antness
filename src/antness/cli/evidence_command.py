"""`antness evidence list|inspect|export|retention` (DEX-33, DEX-34)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from antness.application import evidence_export, evidence_index
from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _list_text(page: dict[str, Any]) -> str:
    rows = [f"{r['evidence_id']:<22} {r['kind']:<12} {r['status']!s:<10} "
            f"observed={r['observed_validation_environment']:<9} {r['validation_status']:<13} {r['source']}"
            for r in page["records"]]
    more = f"\n… {page['total'] - page['offset'] - len(rows)} more (--offset {page['next_offset']})" \
        if page["next_offset"] is not None else ""
    return ("\n".join(rows) or "No evidence recorded.") + more


def run_evidence(args: argparse.Namespace) -> int:
    root = Path(args.project).expanduser().resolve()
    target = getattr(args, "target", None)
    try:
        if args.subcommand == "list":
            page = evidence_index.query(
                root, kind=args.kind, target=target, operation=args.operation, status=args.status,
                environment=args.environment, workflow=args.workflow, origin=args.origin, since=args.since,
                until=args.until, limit=args.limit, offset=args.offset)
            emit_output({**page, "validated_on": "host"}, args.format, text=_list_text(page))
            return int(ExitCode.SUCCESS)
        if args.subcommand == "inspect":
            record = evidence_index.find(root, args.evidence_id)
            emit_output({**record.as_dict(),
                         "satisfies_physical_qualification": record.satisfies_physical_qualification},
                        args.format, text=evidence_export.to_markdown(record))
            return int(ExitCode.SUCCESS)
        if args.subcommand == "export":
            result = evidence_export.export(root, args.evidence_id, args.export_format, bundle=args.bundle,
                                            terms=args.redact)
            emit_output(result, args.format,
                        text=f"Exported {args.evidence_id} to {result.get('bundle') or result.get('file')}")
            return int(ExitCode.SUCCESS)
        report = evidence_export.retention(root, args.older_than)
        emit_output(report, args.format,
                    text=f"{len(report['candidates'])} records older than {args.older_than} days "
                         f"({report['total_bytes']} bytes). {report['note']}")
        return int(ExitCode.SUCCESS)
    except KeyError:
        emit_error(f"unknown evidence id {args.evidence_id!r}; see `antness evidence list`", args.format)
    except ValueError as error:
        emit_error(str(error), args.format)
    return int(ExitCode.INVALID_REQUEST)
