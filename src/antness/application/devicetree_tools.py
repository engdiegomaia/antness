"""Offline Device Tree inspection, validation and comparison on the host (DEX-24).

How each file type is handled:
- ``.dtb``/``.dtbo`` are parsed directly by the bounded FDT parser.
- ``.dts``/``.dtsi``/``.dtso`` are compiled with the host ``dtc``. When the source uses
  C-preprocessor ``#include`` (kernel style), it is first run through ``cpp -nostdinc``
  with only the include directories the caller names.
- If compilation is not possible, a lexical summary of the source is returned, labelled
  as such.

Each result states which analysis level it reached. Binding/schema validation runs only
when ``dt-validate`` and a processed schema are supplied, and is otherwise reported as
not performed. Nothing here touches a target or applies an overlay.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from antness.application.devicetree_view import TreeView, compare, node_detail, summarize
from antness.context.devicetree import (
    DEFAULT_MAX_DTB_BYTES,
    DeviceTreeParseError,
    DeviceTreeParser,
)
from antness.context.documents import DocumentIndex, DocumentSourceMetadata
from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessStatus

SOURCE_SUFFIXES = {".dts", ".dtsi", ".dtso"}
BLOB_SUFFIXES = {".dtb", ".dtbo"}
ORIGINS = ("file", "build-output", "running-capture")
_TIMEOUT = 60
_MAX_DIAGNOSTIC_LINES = 200


class DeviceTreeToolError(ValueError):
    """The request cannot be served (unsupported file, missing tool, invalid input)."""


def _check_file(path: Path) -> Path:
    resolved = path.expanduser()
    if not resolved.is_file():
        raise DeviceTreeToolError(f"{path} is not a readable regular file")
    suffix = resolved.suffix.lower()
    if suffix not in SOURCE_SUFFIXES | BLOB_SUFFIXES:
        raise DeviceTreeToolError(f"unsupported file type {suffix or '(none)'}; "
                                  "expected .dts, .dtsi, .dtso, .dtb or .dtbo")
    if resolved.stat().st_size > DEFAULT_MAX_DTB_BYTES:
        raise DeviceTreeToolError("file exceeds the 16 MiB Device Tree limit")
    return resolved.resolve()


def _run(argv: list[str], cwd: Path, executor: ProcessExecutor) -> tuple[bool, str]:
    result = executor.execute(ProcessRequest(
        argv=argv, cwd=cwd, timeout_seconds=_TIMEOUT, environment={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
        inherit_environment=False, max_output_bytes=256_000,
    ))
    ok = result.status is ProcessStatus.SUCCESS and result.exit_code == 0
    return ok, (result.stderr or result.error_message or "").strip()


def _parse_blob(blob: Path, origin: str) -> TreeView:
    index = DocumentIndex(blob.parent)
    document = index.index(blob.name, metadata=DocumentSourceMetadata(
        revision="unknown", provenance=origin, license_id="unknown"))
    try:
        return TreeView(DeviceTreeParser(index).parse(document.document_id))
    except DeviceTreeParseError as error:
        raise DeviceTreeToolError(f"not a valid flattened Device Tree: {error}") from error


def _needs_cpp(text: str) -> bool:
    return re.search(r"^\s*#\s*(include|define|if)", text, re.MULTILINE) is not None


def _compile(source: Path, includes: list[Path], work: Path, *, warnings: bool,
             executor: ProcessExecutor) -> dict[str, Any]:
    """Compile a DTS-family file; return blob path (or None) and tool diagnostics."""
    dtc = shutil.which("dtc")
    if dtc is None:
        return {"blob": None, "stage": "dtc", "error": "dtc not found on PATH (package: device-tree-compiler)"}
    text = source.read_text(encoding="utf-8", errors="replace")
    dtc_input = source
    include_args = [arg for directory in [source.parent, *includes] for arg in ("-I", str(directory))]
    if _needs_cpp(text):
        cpp = shutil.which("cpp")
        if cpp is None:
            return {"blob": None, "stage": "cpp", "error": "source uses #include/#define but cpp is not installed"}
        dtc_input = work / "preprocessed.dts"
        ok, stderr = _run([cpp, "-nostdinc", "-undef", "-x", "assembler-with-cpp", "-D__DTS__",
                           *include_args, "-o", str(dtc_input), str(source)], work, executor)
        if not ok:
            return {"blob": None, "stage": "cpp", "error": stderr[:4000] or "preprocessing failed"}
    if source.suffix.lower() == ".dtsi" and "/dts-v1/" not in text:
        wrapped = work / "wrapped.dts"
        wrapped.write_text("/dts-v1/;\n" + dtc_input.read_text(encoding="utf-8", errors="replace"))
        dtc_input = wrapped
    blob = work / "compiled.dtb"
    dtc_includes = [arg for directory in [source.parent, *includes] for arg in ("-i", str(directory))]
    argv = [dtc, "-I", "dts", "-O", "dtb", "-@", *dtc_includes, "-o", str(blob), str(dtc_input)]
    if not warnings:
        argv.insert(1, "-q")
    ok, stderr = _run(argv, work, executor)
    return {"blob": blob if ok and blob.is_file() else None, "stage": "dtc",
            "preprocessed": dtc_input.name == "preprocessed.dts",
            "error": None if ok else (stderr[:4000] or "dtc failed"), "diagnostics": stderr}


def _lexical(source: Path) -> dict[str, Any]:
    text = source.read_text(encoding="utf-8", errors="replace")
    return {
        "includes": re.findall(r'^\s*(?:#include|/include/)\s*[<"]([^>"]+)[>"]', text, re.MULTILINE),
        "compatibles": sorted(set(re.findall(r'compatible\s*=\s*"([^"]+)"', text))),
        "labels": sorted(set(re.findall(r"^\s*([A-Za-z_][\w]*)\s*:\s*[\w@,.-]+\s*\{", text, re.MULTILINE))),
        "references": sorted(set(re.findall(r"&([A-Za-z_]\w*)", text))),
        "status_values": sorted(set(re.findall(r'status\s*=\s*"([^"]+)"', text))),
        "note": "lexical scan of the source text only; not a parsed or compiled tree",
    }


def _load(path: Path, includes: list[Path], origin: str, work: Path,
          executor: ProcessExecutor) -> tuple[TreeView | None, dict[str, Any]]:
    resolved = _check_file(path)
    if origin not in ORIGINS:
        raise DeviceTreeToolError(f"origin must be one of {', '.join(ORIGINS)}")
    meta: dict[str, Any] = {"path": str(resolved), "format": resolved.suffix.lower().lstrip("."),
                            "origin": origin}
    if resolved.suffix.lower() in BLOB_SUFFIXES:
        meta["analysis_level"] = "compiled-blob"
        return _parse_blob(resolved, origin), meta
    compiled = _compile(resolved, includes, work, warnings=False, executor=executor)
    meta["compiler"] = {k: v for k, v in compiled.items() if k not in {"blob", "diagnostics"}}
    if compiled["blob"] is None:
        meta["analysis_level"] = "source-lexical"
        meta["lexical"] = _lexical(resolved)
        return None, meta
    meta["analysis_level"] = "compiled-from-source"
    return _parse_blob(compiled["blob"], origin), meta


def inspect_tree(path: Path, *, includes: list[Path] | None = None, origin: str = "file",
                 node: str | None = None, executor: ProcessExecutor | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="antness-dt-") as temp:
        view, meta = _load(path, includes or [], origin, Path(temp), executor or ProcessExecutor())
    result: dict[str, Any] = {"status": "ok" if view else "partial", **meta, "validated_on": "host"}
    if view is None:
        return result
    if node is not None:
        detail = node_detail(view, node)
        if detail is None:
            raise DeviceTreeToolError(f"node {node!r} is not present in the tree")
        result["node"] = detail
    else:
        result["summary"] = summarize(view)
    if origin == "running-capture":
        result["origin_note"] = ("user-supplied capture of a running target's tree; Antness did "
                                 "not acquire it and cannot vouch for when it was taken")
    return result


def _warnings(text: str) -> list[str]:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[:_MAX_DIAGNOSTIC_LINES]


def validate_tree(path: Path, *, includes: list[Path] | None = None, schema: Path | None = None,
                  executor: ProcessExecutor | None = None) -> dict[str, Any]:
    """Structural validation with dtc; binding validation only with dt-validate + schema."""
    runner = executor or ProcessExecutor()
    resolved = _check_file(path)
    with tempfile.TemporaryDirectory(prefix="antness-dt-") as temp:
        work = Path(temp)
        if resolved.suffix.lower() in SOURCE_SUFFIXES:
            compiled = _compile(resolved, includes or [], work, warnings=True, executor=runner)
            blob = compiled["blob"]
            structural = {
                "status": "passed" if blob and not compiled.get("diagnostics") else
                          "passed_with_warnings" if blob else "failed",
                "tool": compiled["stage"],
                "messages": _warnings(compiled.get("diagnostics") or compiled.get("error") or ""),
            }
        else:
            blob = resolved
            dtc = shutil.which("dtc")
            messages: list[str] = []
            try:
                _parse_blob(resolved, "file")
                status = "passed"
            except DeviceTreeToolError as error:
                status, messages = "failed", [str(error)]
            if status == "passed" and dtc:
                ok, stderr = _run([dtc, "-I", "dtb", "-O", "dts", "-o", str(work / "out.dts"),
                                   str(resolved)], work, runner)
                messages = _warnings(stderr)
                status = "failed" if not ok else "passed_with_warnings" if messages else "passed"
            structural = {"status": status, "tool": "antness-fdt-parser" + ("+dtc" if dtc else ""),
                          "messages": messages}
        binding = _binding(blob, schema, work, runner)
    return {
        "status": "ok" if structural["status"] != "failed" else "failed",
        "path": str(resolved),
        "structural": structural,
        "binding_schema": binding,
        "running_state": {"status": "not_observed",
                          "reason": "offline validation; no target was contacted"},
        "validated_on": "host",
    }


def _binding(blob: Path | None, schema: Path | None, work: Path,
             executor: ProcessExecutor) -> dict[str, Any]:
    tool = shutil.which("dt-validate")
    if blob is None:
        return {"status": "not_performed", "reason": "no compiled tree is available"}
    if tool is None:
        return {"status": "not_performed",
                "reason": "dt-validate (dtschema) is not installed; structural checks are not "
                          "binding validation"}
    if schema is None or not schema.is_file():
        return {"status": "not_performed",
                "reason": "pass --schema with a processed schema (e.g. the kernel's "
                          "processed-schema.json from `make dt_binding_check`)"}
    ok, stderr = _run([tool, "-s", str(schema.resolve()), str(blob)], work, executor)
    messages = _warnings(stderr)
    return {"status": "passed" if ok and not messages else "findings" if ok else "failed",
            "tool": "dt-validate", "schema": str(schema), "messages": messages}


def compare_trees(first: Path, second: Path, *, includes: list[Path] | None = None,
                  executor: ProcessExecutor | None = None) -> dict[str, Any]:
    runner = executor or ProcessExecutor()
    with tempfile.TemporaryDirectory(prefix="antness-dt-") as temp_a, \
            tempfile.TemporaryDirectory(prefix="antness-dt-") as temp_b:
        view_a, meta_a = _load(first, includes or [], "file", Path(temp_a), runner)
        view_b, meta_b = _load(second, includes or [], "file", Path(temp_b), runner)
    if view_a is None or view_b is None:
        failed = meta_a if view_a is None else meta_b
        raise DeviceTreeToolError(
            f"{failed['path']} could not be compiled ({failed['compiler'].get('error')}); "
            "comparison needs both trees parsed"
        )
    return {"status": "ok", "first": meta_a, "second": meta_b, **compare(view_a, view_b),
            "validated_on": "host"}
