"""CLI presentation for ``antness case`` and ``antness report --engineering`` (DEX-28/29)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _status_text(result: dict[str, Any]) -> str:
    record = result["record"]
    lines = [f"{record['case_id']}: {record['title']} [{record['status']}]",
             (f"Observations {result['observations']}, actions {result['actions']}, "
              f"findings {result['findings']}, hypotheses {result['hypotheses'] or {}}")]
    lines += [f"  {o['id']} ({o['source']}): {o['text'][:120]}" for o in record["observations"]]
    lines += [f"  {h['id']} [{h['state']}]: {h['text'][:120]}" for h in record["hypotheses"]]
    lines += [f"  {f['id']} (reviewed by {f['reviewed_by']}): {f['text'][:120]}" for f in record["findings"]]
    return "\n".join(lines)


def run_case(args: argparse.Namespace) -> int:
    from antness.application import cases
    from antness.application.engineering_report import write_report

    root = Path(args.project)
    try:
        action = args.subcommand
        if action == "create":
            result = cases.create_case(root, args.case_id, title=args.title, problem=args.problem,
                                       expected=args.expected, observed=args.observed,
                                       target_id=getattr(args, "target", None))
            text = (f"Created case at {result['path']}; kept existing: "
                    f"{', '.join(result['kept_existing']) or 'none'}")
        elif action == "list":
            items = cases.list_cases(root)
            result = {"status": "ok", "cases": items}
            text = "\n".join(f"{c['case_id']:<24} {c['status']:<14} {c['title']}" for c in items) or "No cases."
        elif action == "status":
            if args.set_status:
                cases.set_status(root, args.set_status, summary=args.summary)
            result = cases.case_status(root)
            text = _status_text(result)
        elif action == "observe":
            result = cases.observe(root, note=args.note, result=args.result, summary=args.summary)
            text = f"Recorded {result['observation']['id']}: {result['observation']['text'][:200]}"
        elif action == "hypothesis":
            if args.hyp_action == "add":
                result = cases.add_hypothesis(root, args.value)
            else:
                if not args.state:
                    raise cases.CaseError("update needs --state")
                result = cases.update_hypothesis(root, args.value, state=args.state,
                                                 evidence=args.evidence, reviewer=args.reviewer,
                                                 note=args.note)
            hypothesis = result["hypothesis"]
            text = f"{hypothesis['id']} [{hypothesis['state']}]: {hypothesis['text']}"
        elif action == "finding":
            result = cases.add_finding(root, args.text, evidence=args.evidence, reviewer=args.reviewer)
            text = f"Recorded {result['finding']['id']}"
        else:
            cases.load_case(root)
            result = write_report(root, sanitized=args.sanitize, terms=args.redact)
            text = f"Report: {result['markdown']} and {result['json']}" + (" (sanitized)" if args.sanitize else "")
            result = {k: v for k, v in result.items() if k != "text"}
    except (OSError, ValueError, json.JSONDecodeError) as error:
        emit_error(f"case {args.subcommand}: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=text)
    return int(ExitCode.SUCCESS)


def run_engineering_report(args: argparse.Namespace) -> int:
    from antness.application.engineering_report import write_report

    try:
        result = write_report(Path(args.project), sanitized=args.sanitize, terms=args.redact)
    except (OSError, ValueError) as error:
        emit_error(f"report: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    text = result.pop("text")
    emit_output(result, args.format, text=text + f"\nWritten: {result['markdown']}, {result['json']}")
    return int(ExitCode.SUCCESS)
