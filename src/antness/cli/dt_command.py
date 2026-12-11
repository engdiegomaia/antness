"""CLI presentation for ``antness dt`` (DEX-24)."""
from __future__ import annotations

import argparse
from typing import Any

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _inspect_text(result: dict[str, Any]) -> str:
    head = f"{result['path']} ({result['format']}, origin {result['origin']})"
    lines = [f"{head}: analysis level {result['analysis_level']}"]
    if "lexical" in result:
        lex = result["lexical"]
        lines += [f"Compilation failed at {result['compiler']['stage']}: {result['compiler']['error']}",
                  (f"Lexical scan: {len(lex['compatibles'])} compatibles, {len(lex['labels'])} labels, "
                   f"includes {lex['includes'] or 'none'}"), lex["note"]]
        return "\n".join(lines)
    if "node" in result:
        node = result["node"]
        lines.append(f"Node {node['path']} (phandle {node['phandle']})")
        lines += [f"  {name} = {value}" for name, value in node["properties"].items()]
        lines += [f"  child {child}" for child in node["children"]]
        return "\n".join(lines)
    s = result["summary"]
    refs = s["references"]
    lines += [
        f"Model: {s['model']}; root compatible: {s['root_compatible']}",
        (f"Nodes: {s['node_count']}; compatibles: {s['compatibles']['total']}; "
         f"non-okay status: {s['non_okay_status']['total']}"),
        "References: " + ", ".join(f"{k} {v['total']}" for k, v in refs.items()),
        (f"Interrupts: {s['interrupts']['total']}; bus children: {s['bus_children']['total']}; "
         f"endpoints: {s['endpoints']['total']}; aliases: {len(s['aliases'])}; labels: {len(s['labels'])}"),
    ]
    lines += [f"  {item['status']:<9} {item['node']}" for item in s["non_okay_status"]["items"][:20]]
    if s["overlay"]:
        for fragment in s["overlay"]["fragments"]:
            target = fragment["target_path"] or fragment["target_label"] or fragment["target_phandle"]
            lines.append(f"Overlay {fragment['fragment']} -> {target} ({fragment['overlay_nodes']} nodes)")
        lines.append(s["overlay"]["note"])
    lines.append(s["interpretation"])
    return "\n".join(lines)


def _validate_text(result: dict[str, Any]) -> str:
    lines = [f"{result['path']}"]
    for level in ("structural", "binding_schema", "running_state"):
        entry = result[level]
        lines.append(f"  {level:<15} {entry['status']}" + (f" - {entry['reason']}" if "reason" in entry else ""))
        lines += [f"      {message}" for message in entry.get("messages", [])[:40]]
    return "\n".join(lines)


def _compare_text(result: dict[str, Any]) -> str:
    if result["identical"]:
        return "No node or property differences."
    lines = [(f"Added nodes: {result['nodes_added']['total']}; removed: "
              f"{result['nodes_removed']['total']}; changed: {result['nodes_changed']['total']}")]
    lines += [f"  + {path}" for path in result["nodes_added"]["items"][:50]]
    lines += [f"  - {path}" for path in result["nodes_removed"]["items"][:50]]
    for change in result["nodes_changed"]["items"][:50]:
        lines.append(f"  ~ {change['node']}")
        lines += [f"      {k}: {v['from']} -> {v['to']}" for k, v in change["changed"].items()]
        lines += [f"      + {k} = {v}" for k, v in change["added"].items()]
        lines += [f"      - {k}" for k in change["removed"]]
    lines.append(result["note"])
    return "\n".join(lines)


def run_dt(args: argparse.Namespace) -> int:
    from antness.application.devicetree_tools import (
        DeviceTreeToolError,
        compare_trees,
        inspect_tree,
        validate_tree,
    )

    try:
        if args.subcommand == "inspect":
            result = inspect_tree(args.path, includes=args.include, origin=args.origin, node=args.node)
            text = _inspect_text(result)
        elif args.subcommand == "validate":
            result = validate_tree(args.path, includes=args.include, schema=args.schema)
            text = _validate_text(result)
        else:
            result = compare_trees(args.path, args.other, includes=args.include)
            text = _compare_text(result)
    except (OSError, DeviceTreeToolError) as error:
        emit_error(f"dt {args.subcommand}: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=text)
    return int(ExitCode.SUCCESS if result["status"] in {"ok", "partial"} else ExitCode.OPERATION_FAILED)
