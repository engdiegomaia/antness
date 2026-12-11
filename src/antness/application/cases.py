"""Engineering cases: organized technical investigations (DEX-28).

A case is a small workspace with a reviewable record at ``.antness/case.json``. It is
not a ticketing system. The record holds the problem statement, observations,
hypotheses, diagnostic actions and findings.

Evidence stays where Antness already writes it (``.antness/results``). Observations
reference those files by path and SHA-256, so a report can show whether they changed.

Hypotheses move through ``proposed``, ``under_investigation``, ``supported``,
``rejected`` and ``inconclusive``. Moving to ``supported`` or ``rejected`` needs at
least one observation as evidence and an explicitly named reviewer. There is no
"confirmed" state, and confidence is never a reason to change state.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write

CASE_FILE = ".antness/case.json"
HYPOTHESIS_STATES = ("proposed", "under_investigation", "supported", "rejected", "inconclusive")
CASE_STATUSES = ("open", "investigating", "resolved", "abandoned")
_REVIEWED_STATES = {"supported", "rejected"}
_CASE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_MAX_TEXT = 8000
_DIRECTORIES = ("docs/datasheets", "docs/references", "hardware", "logs", "reproducer", "scripts")
_TEMPLATES = {
    "hypotheses.md": "# Hypotheses\n\nTracked in `.antness/case.json`; use `antness case hypothesis`.\n",
    "findings.md": "# Findings\n\nOnly findings backed by recorded observations belong here.\n",
    "report.md": "# Report\n\nGenerate with `antness case report`; this file is yours to edit.\n",
    "AGENTS.md": ("# Engineering case\n\nThis directory is an Antness engineering case. Facts come from "
                  "recorded observations (`antness case status`). Do not mark a hypothesis supported "
                  "or rejected yourself; propose it and let a named reviewer decide.\n"),
    ".gitignore": ".antness/local.json\n.antness/state/\n.antness/backups/\n",
}


class CaseError(ValueError):
    """The case request is invalid."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _text(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value or len(value) > _MAX_TEXT or "\x00" in value:
        raise CaseError(f"{label} must be 1..{_MAX_TEXT} characters")
    return value


def create_case(parent: Path, case_id: str, *, title: str, problem: str | None = None,
                expected: str | None = None, observed: str | None = None,
                target_id: str | None = None) -> dict[str, Any]:
    """Create a case workspace; existing files are never overwritten."""
    if not _CASE_ID.fullmatch(case_id):
        raise CaseError("case id must be 2-64 lowercase letters, digits or hyphens")
    root = parent.expanduser().resolve() / case_id
    if (root / CASE_FILE).exists():
        raise CaseError(f"case {case_id!r} already exists at {root}")
    created, kept = [], []
    for directory in _DIRECTORIES:
        (root / directory).mkdir(parents=True, exist_ok=True)
    for name, content in _TEMPLATES.items():
        path = root / name
        if path.exists():
            kept.append(name)
        else:
            _atomic_write(root, path, content.encode())
            created.append(name)
    project_file = root / ".antness/project.json"
    if project_file.exists():
        kept.append(".antness/project.json")
    else:
        project = {"schema_version": 1, "project": {"name": case_id}, "tracks": {},
                   "evidence": {"directory": ".antness/results"}}
        if target_id:
            project["targets"] = [{"target_id": target_id, "kind": "board"}]
        _atomic_write(root, project_file, (json.dumps(project, indent=2) + "\n").encode())
        created.append(".antness/project.json")
    record = {
        "schema_version": 1, "case_id": case_id, "title": _text(title, "title"),
        "created_at": _now(), "status": "open",
        "problem": _text(problem, "problem"), "expected": _text(expected, "expected"),
        "observed": _text(observed, "observed"), "target_id": target_id,
        "versions": {}, "reproduction": [], "observations": [], "hypotheses": [],
        "actions": [], "findings": [], "resolution": None,
    }
    _save(root, record)
    created.append(CASE_FILE)
    return {"status": "ok", "case_id": case_id, "path": str(root), "created": created,
            "kept_existing": kept}


def load_case(root: Path) -> dict[str, Any]:
    path = root.expanduser().resolve() / CASE_FILE
    if not path.is_file():
        raise CaseError(f"no engineering case at {root} (missing {CASE_FILE})")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("schema_version") != 1:
        raise CaseError("unsupported case record version")
    return dict(record)


def _save(root: Path, record: dict[str, Any]) -> None:
    _atomic_write(root, root / CASE_FILE, (json.dumps(record, indent=2) + "\n").encode())


def list_cases(parent: Path) -> list[dict[str, Any]]:
    base = parent.expanduser().resolve()
    candidates = [base, *sorted(p for p in base.iterdir() if p.is_dir())] if base.is_dir() else []
    cases = []
    for directory in candidates:
        if (directory / CASE_FILE).is_file():
            record = load_case(directory)
            cases.append({"case_id": record["case_id"], "title": record["title"],
                          "status": record["status"], "path": str(directory),
                          "open_hypotheses": sum(1 for h in record["hypotheses"]
                                                 if h["state"] in {"proposed", "under_investigation"})})
    return cases


def _next_id(items: list[dict[str, Any]], prefix: str) -> str:
    return f"{prefix}-{len(items) + 1}"


def _evidence(root: Path, relative: str) -> dict[str, Any]:
    path = (root / relative).resolve()
    if root not in path.parents or not path.is_file():
        raise CaseError("evidence must be an existing file inside the case directory")
    return {"path": path.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size_bytes": path.stat().st_size}


def _summarize_result(path: Path) -> tuple[str | None, dict[str, Any] | None]:
    """Summarize an Antness result file (diagnostics, build) when it is one."""
    if path.suffix != ".json":
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        statuses = {r.get("diagnostic"): r.get("status") for r in data["results"] if isinstance(r, dict)}
        action = {"kind": "diagnostics", "target_id": data.get("target_id"),
                  "commands": sorted(k for k in statuses if k), "validated_on": data.get("validated_on"),
                  "started_at": data.get("started_at")}
        return f"diagnostics on {data.get('target_id')}: {data.get('status')} {statuses}", action
    if isinstance(data, dict) and "argv" in data:
        action = {"kind": "build", "commands": [" ".join(map(str, data["argv"]))],
                  "validated_on": data.get("validated_on"), "started_at": data.get("started_at")}
        return f"build {data.get('status')} (exit {data.get('exit_code')})", action
    return None, None


def observe(root: Path, *, note: str | None = None, result: str | None = None,
            summary: str | None = None) -> dict[str, Any]:
    """Record a user note or attach an evidence file (and the action that produced it)."""
    root = root.expanduser().resolve()
    record = load_case(root)
    if (note is None) == (result is None):
        raise CaseError("give exactly one of --note or --result")
    observation: dict[str, Any] = {"id": _next_id(record["observations"], "O"), "recorded_at": _now()}
    if note is not None:
        observation |= {"kind": "note", "source": "user-declared", "text": _text(note, "note")}
    else:
        evidence = _evidence(root, str(result))
        derived, action = _summarize_result(root / evidence["path"])
        observation |= {"kind": "result", "source": "tool-result" if derived else "attached-file",
                        "text": _text(summary, "summary") or derived or f"attached {evidence['path']}",
                        "evidence": evidence}
        if action is not None:
            record["actions"].append({"id": _next_id(record["actions"], "A"), **action,
                                      "observation": observation["id"]})
    record["observations"].append(observation)
    if record["status"] == "open":
        record["status"] = "investigating"
    _save(root, record)
    return {"status": "ok", "observation": observation}


def add_hypothesis(root: Path, text: str) -> dict[str, Any]:
    root = root.expanduser().resolve()
    record = load_case(root)
    hypothesis = {"id": _next_id(record["hypotheses"], "H"), "text": _text(text, "hypothesis"),
                  "state": "proposed", "evidence": [], "reviewed_by": None,
                  "history": [{"state": "proposed", "at": _now()}]}
    record["hypotheses"].append(hypothesis)
    _save(root, record)
    return {"status": "ok", "hypothesis": hypothesis}


def _check_evidence(record: dict[str, Any], evidence: list[str]) -> list[str]:
    known = {o["id"] for o in record["observations"]}
    unknown = [item for item in evidence if item not in known]
    if unknown:
        raise CaseError(f"unknown observation(s): {', '.join(unknown)}")
    return list(dict.fromkeys(evidence))


def update_hypothesis(root: Path, hypothesis_id: str, *, state: str, evidence: list[str] | None = None,
                      reviewer: str | None = None, note: str | None = None) -> dict[str, Any]:
    root = root.expanduser().resolve()
    record = load_case(root)
    if state not in HYPOTHESIS_STATES:
        raise CaseError(f"state must be one of {', '.join(HYPOTHESIS_STATES)}")
    hypothesis = next((h for h in record["hypotheses"] if h["id"] == hypothesis_id), None)
    if hypothesis is None:
        raise CaseError(f"unknown hypothesis {hypothesis_id}")
    cited = _check_evidence(record, evidence or [])
    if state in _REVIEWED_STATES and (not cited and not hypothesis["evidence"]):
        raise CaseError(f"'{state}' needs at least one observation as --evidence")
    if state in _REVIEWED_STATES and not (reviewer and reviewer.strip()):
        raise CaseError(f"'{state}' needs an explicit --reviewer (the person who reviewed the evidence)")
    hypothesis["state"] = state
    hypothesis["evidence"] = list(dict.fromkeys([*hypothesis["evidence"], *cited]))
    if reviewer:
        hypothesis["reviewed_by"] = _text(reviewer, "reviewer")
    hypothesis["history"].append({"state": state, "at": _now(), "by": reviewer,
                                  "evidence": cited, "note": _text(note, "note")})
    _save(root, record)
    return {"status": "ok", "hypothesis": hypothesis}


def add_finding(root: Path, text: str, *, evidence: list[str], reviewer: str) -> dict[str, Any]:
    root = root.expanduser().resolve()
    record = load_case(root)
    cited = _check_evidence(record, evidence)
    if not cited or not reviewer.strip():
        raise CaseError("a finding needs --evidence (observation ids) and a --reviewer")
    finding = {"id": _next_id(record["findings"], "F"), "text": _text(text, "finding"),
               "evidence": cited, "reviewed_by": _text(reviewer, "reviewer"), "recorded_at": _now()}
    record["findings"].append(finding)
    _save(root, record)
    return {"status": "ok", "finding": finding}


def set_status(root: Path, status: str, *, summary: str | None = None) -> dict[str, Any]:
    root = root.expanduser().resolve()
    record = load_case(root)
    if status not in CASE_STATUSES:
        raise CaseError(f"status must be one of {', '.join(CASE_STATUSES)}")
    if status == "resolved" and not record["findings"]:
        raise CaseError("a case is resolved by a reviewed finding; add one with `case finding add`")
    record["status"] = status
    record["resolution"] = {"status": status, "summary": _text(summary, "summary"), "at": _now()}
    _save(root, record)
    return {"status": "ok", "case_status": status}


def case_status(root: Path) -> dict[str, Any]:
    record = load_case(root)
    states: dict[str, int] = {}
    for hypothesis in record["hypotheses"]:
        states[hypothesis["state"]] = states.get(hypothesis["state"], 0) + 1
    return {"status": "ok", "case_id": record["case_id"], "title": record["title"],
            "case_status": record["status"], "observations": len(record["observations"]),
            "actions": len(record["actions"]), "hypotheses": states,
            "findings": len(record["findings"]), "record": record}
