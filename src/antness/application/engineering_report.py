"""Engineering diagnostic reports from persisted evidence (DEX-29).

A report is built only from what is already on disk:
- the project configuration,
- the case record, when the project is a case,
- result files under ``.antness/results`` (diagnostics, builds, configured runs).

It keeps observed facts, user-declared configuration, reviewed conclusions, unverified
hypotheses and missing evidence in separate sections. Each evidence reference is
re-hashed, so a changed or deleted file is visible.

``sanitize`` produces a sharing copy with addresses, e-mails, home paths and caller-named
terms masked. Source evidence is never modified, and nothing is sent anywhere.
"""
from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from antness.application.cases import CASE_FILE, load_case
from antness.application.harness_management import _atomic_write

_TOOLS = (("gcc", "--version"), ("dtc", "--version"), ("kas", "--version"), ("west", "--version"),
          ("cmake", "--version"), ("docker", "--version"), ("ssh", "-V"))
_MAX_RESULTS = 20
_OPEN_STATES = {"proposed", "under_investigation", "inconclusive"}


def _sdk_version() -> str:
    try:
        return version("antness-sdk")
    except PackageNotFoundError:
        return "unknown"


def _tool_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for tool, flag in _TOOLS:
        path = shutil.which(tool)
        if path is None:
            versions[tool] = None
            continue
        try:
            completed = subprocess.run([path, flag], capture_output=True, text=True, timeout=10,
                                       check=False)
            line = (completed.stdout or completed.stderr).strip().splitlines()
            versions[tool] = line[0][:200] if line else "unknown"
        except (OSError, subprocess.SubprocessError):
            versions[tool] = "unknown"
    return versions


def _reference(root: Path, relative: str, expected: str | None = None) -> dict[str, Any]:
    path = root / relative
    if not path.is_file():
        return {"path": relative, "integrity": "missing"}
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    integrity = "unverified" if expected is None else "intact" if digest == expected else "modified"
    return {"path": relative, "sha256": digest, "integrity": integrity}


def _recent_results(root: Path) -> list[Path]:
    base = root / ".antness/results"
    if not base.is_dir():
        return []
    files = [p for p in base.rglob("*.json") if p.name in {"report.json", "result.json"}
             or p.parent == base]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:_MAX_RESULTS]


def _result_entry(root: Path, path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    relative = path.relative_to(root).as_posix()
    entry: dict[str, Any] = {"file": relative, "status": data.get("status"),
                             "validated_on": data.get("validated_on")}
    if isinstance(data.get("results"), list):
        entry["kind"] = "diagnostics"
        entry["target_id"] = data.get("target_id")
        entry["commands"] = [r.get("diagnostic") for r in data["results"] if isinstance(r, dict)]
        entry["findings"] = {r.get("diagnostic"): r.get("status") for r in data["results"]
                             if isinstance(r, dict) and r.get("status") != "ok"}
    elif "argv" in data:
        entry["kind"] = "build"
        entry["commands"] = [" ".join(map(str, data["argv"]))]
        entry["findings"] = data.get("failure") or {}
    else:
        entry["kind"] = str(data.get("operation") or data.get("workflow") or "run")
        entry["commands"] = [data["command"]] if isinstance(data.get("command"), str) else []
        entry["findings"] = {}
    return entry


def build_report(project: Path) -> dict[str, Any]:
    """Assemble an engineering report from persisted files; never runs diagnostics."""
    root = project.expanduser().resolve()
    config_path = root / ".antness/project.json"
    config = json.loads(config_path.read_text()) if config_path.is_file() else {}
    case = load_case(root) if (root / CASE_FILE).is_file() else None
    paths = _recent_results(root)
    for observation in (case or {}).get("observations", []):
        attached = root / observation.get("evidence", {}).get("path", "")
        if observation.get("source") == "tool-result" and attached.is_file() and attached not in paths:
            paths.append(attached)
    results = [entry for path in paths if (entry := _result_entry(root, path))]
    target_id = (case or {}).get("target_id")
    facts = (config.get("target_facts") or {}).get(target_id) if target_id else None
    observations = (case or {}).get("observations", [])
    hypotheses = (case or {}).get("hypotheses", [])
    missing = [f"{r['file']}: {name} {state}" for r in results if r["kind"] == "diagnostics"
               for name, state in r["findings"].items()]
    if case is None and not results:
        missing.append("no recorded runs or case observations in this project")
    references = [{**_reference(root, o["evidence"]["path"], o["evidence"]["sha256"]), "observation": o["id"]}
                  for o in observations if o.get("evidence")]
    attached = {ref["path"] for ref in references}
    references += [_reference(root, r["file"]) for r in results if r["file"] not in attached]
    files = {r["file"] for r in results}
    listed = {o["id"] for o in observations if o.get("evidence", {}).get("path") in files}
    next_actions = [f"collect evidence for {h['id']}: {h['text']}" for h in hypotheses
                    if h["state"] in {"proposed", "under_investigation"}]
    next_actions += [f"re-check modified or missing evidence {ref['path']}" for ref in references
                     if ref["integrity"] in {"modified", "missing"}]
    if missing:
        next_actions.append("resolve the missing evidence listed above")
    return {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "objective": (case or {}).get("title") or "project diagnostics",
        "project": {"name": (config.get("project") or {}).get("name"), "path": str(root)},
        "target": {"target_id": target_id, "declared_facts": facts, "facts_verified": False},
        "sdk_version": _sdk_version(),
        "environment": {"os": platform.platform(), "python": sys.version.split()[0],
                        "machine": platform.machine()},
        "toolchain_versions": _tool_versions(),
        "expected_behavior": (case or {}).get("expected"),
        "observed_behavior": (case or {}).get("observed"),
        "case": {"case_id": case["case_id"], "status": case["status"],
                 "resolution": case.get("resolution")} if case else None,
        "commands_executed": [{"file": r["file"], "kind": r["kind"], "commands": r["commands"],
                               "validated_on": r["validated_on"]} for r in results]
        + [{"action": a["id"], "kind": a["kind"], "commands": a["commands"],
            "validated_on": a.get("validated_on")} for a in (case or {}).get("actions", [])
           if a.get("observation") not in listed],
        "observed_facts": [o for o in observations if o["source"] in {"tool-result", "attached-file"}]
        + [{"file": r["file"], "status": r["status"], "findings": r["findings"]} for r in results],
        "user_declared": {"notes": [o for o in observations if o["source"] == "user-declared"],
                          "configuration": {k: config.get(k) for k in ("tracks", "targets")}},
        "inferred_conclusions": (case or {}).get("findings", []),
        "unverified_hypotheses": [h for h in hypotheses if h["state"] in _OPEN_STATES],
        "reviewed_hypotheses": [h for h in hypotheses if h["state"] not in _OPEN_STATES],
        "validation_results": sorted({str(r["validated_on"]) for r in results if r["validated_on"]}),
        "evidence_references": references,
        "missing_evidence": missing,
        "known_limitations": [
            "built from recorded files only; nothing was re-run to produce this report",
            "declared target facts are not verified by Antness",
            "hypotheses listed as unverified have not been reviewed against evidence",
        ],
        "recommended_next_actions": next_actions,
    }


def _md_list(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items] or ["- none"]


def to_markdown(report: dict[str, Any]) -> str:
    lines = [f"# Engineering report: {report['objective']}", "",
             f"Generated {report['generated_at']} by Antness SDK {report['sdk_version']}.", "",
             "## Identity", f"- Project: {report['project']['name']}",
             f"- Target: {report['target']['target_id'] or 'not specified'}"]
    if report["target"]["declared_facts"]:
        lines.append(f"- Declared target facts (not verified): {json.dumps(report['target']['declared_facts'])}")
    lines += ["", "## Environment", f"- {report['environment']['os']}, Python {report['environment']['python']}"]
    lines += [f"- {tool}: {value or 'not installed'}" for tool, value in report["toolchain_versions"].items()]
    lines += ["", "## Expected behavior", report["expected_behavior"] or "_not recorded_",
              "", "## Observed behavior", report["observed_behavior"] or "_not recorded_",
              "", "## Commands executed"]
    lines += _md_list([f"{c.get('file') or c.get('action')} ({c['kind']}, {c['validated_on']}): "
                       + "; ".join(map(str, c["commands"])) for c in report["commands_executed"]])
    lines += ["", "## Observed facts"]
    lines += _md_list([f"{f.get('id') or f.get('file')}: {f.get('text') or f.get('status')}"
                       + (f" {f['findings']}" if f.get("findings") else "") for f in report["observed_facts"]])
    lines += ["", "## User-declared"]
    lines += _md_list([f"{n['id']}: {n['text']}" for n in report["user_declared"]["notes"]])
    lines += ["", "## Conclusions (reviewed findings)"]
    lines += _md_list([f"{c['id']}: {c['text']} (evidence {', '.join(c['evidence'])}; reviewed by "
                       f"{c['reviewed_by']})" for c in report["inferred_conclusions"]])
    lines += ["", "## Hypotheses — unverified"]
    lines += _md_list([f"{h['id']} [{h['state']}]: {h['text']}" for h in report["unverified_hypotheses"]])
    lines += ["", "## Hypotheses — reviewed"]
    lines += _md_list([f"{h['id']} [{h['state']} by {h['reviewed_by']}; evidence {', '.join(h['evidence'])}]: "
                       f"{h['text']}" for h in report["reviewed_hypotheses"]])
    lines += ["", "## Validation", f"- Layers: {', '.join(report['validation_results']) or 'none recorded'}",
              "", "## Evidence references"]
    lines += _md_list([f"`{r['path']}` — {r['integrity']}" for r in report["evidence_references"]])
    lines += ["", "## Missing evidence"] + _md_list(report["missing_evidence"])
    lines += ["", "## Known limitations"] + _md_list(report["known_limitations"])
    lines += ["", "## Recommended next actions"] + _md_list(report["recommended_next_actions"])
    return "\n".join(lines) + "\n"


_PATTERNS = (
    (re.compile(r"\b(?:10|127)(?:\.\d{1,3}){3}\b|\b192\.168(?:\.\d{1,3}){2}\b|"
                r"\b172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}\b"), "<private-ipv4>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ipv4>"),
    (re.compile(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.IGNORECASE), "<mac>"),
    (re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), "<email>"),
    (re.compile(r"(/home|/Users)/[^/\s\"']+"), r"\1/<user>"),
    (re.compile(r"\b(?:fe80|fd[0-9a-f]{2}|fc[0-9a-f]{2}):[0-9a-f:]+\b", re.IGNORECASE), "<private-ipv6>"),
)


def sanitize(text: str, *, terms: list[str] | None = None) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    for term in terms or []:
        if term.strip():
            text = re.sub(re.escape(term.strip()), "<redacted>", text, flags=re.IGNORECASE)
    return text


def write_report(project: Path, *, sanitized: bool = False, terms: list[str] | None = None) -> dict[str, Any]:
    """Write Markdown and JSON reports under ``.antness/results/reports``."""
    root = project.expanduser().resolve()
    report = build_report(root)
    markdown, document = to_markdown(report), json.dumps(report, indent=2) + "\n"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    suffix = "-shareable" if sanitized else ""
    if sanitized:
        markdown, document = sanitize(markdown, terms=terms), sanitize(document, terms=terms)
    base = root / ".antness/results/reports"
    md_path, json_path = base / f"{stamp}-report{suffix}.md", base / f"{stamp}-report{suffix}.json"
    _atomic_write(root, md_path, markdown.encode())
    _atomic_write(root, json_path, document.encode())
    return {"status": "ok", "markdown": md_path.relative_to(root).as_posix(),
            "json": json_path.relative_to(root).as_posix(), "sanitized": sanitized,
            "report": json.loads(document), "text": markdown}
