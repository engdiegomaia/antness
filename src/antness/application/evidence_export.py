"""Evidence export and bundles (DEX-34). Read-only on sources; output under .antness/results/exports."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from antness.application.engineering_report import _tool_versions, sanitize
from antness.application.evidence_index import EvidenceRecord, collect, find
from antness.application.harness_management import _atomic_write

MAX_LOG_BYTES = 64_000
_EXCLUDED_NAMES = ("local.json", "known_hosts", ".pem", ".key", "id_rsa", "id_ed25519", ".env")


def to_markdown(record: EvidenceRecord) -> str:
    lines = [f"# Evidence {record.evidence_id}", "",
             f"- Kind: {record.kind}", f"- Origin: {record.origin}", f"- Source: `{record.source}`",
             f"- SHA-256: `{record.sha256}`" if record.sha256 else "- SHA-256: (store record)",
             f"- Status: {record.status}", f"- Created: {record.created_at}",
             f"- Target: {record.target_id or '-'}", f"- Operation: {record.operation or '-'}",
             f"- Requested environment: {record.requested_environment or '-'}",
             f"- Execution environment: {record.execution_environment}",
             f"- Observed validation environment: {record.observed_validation_environment}",
             f"- Validation status: {record.validation_status}",
             f"- Satisfies physical qualification: {'yes' if record.satisfies_physical_qualification else 'no'}",
             "", "## Details", "", "```json", json.dumps(record.details, indent=2, default=str), "```"]
    return "\n".join(lines) + "\n"


def to_junit(records: list[EvidenceRecord]) -> str:
    cases = []
    failures = 0
    for record in records:
        name = quoteattr(record.operation or record.kind)
        body = ""
        if record.validation_status == "failed":
            failures += 1
            body = f"<failure message={quoteattr(str(record.status))}>{escape(record.source)}</failure>"
        elif record.validation_status == "not_verified":
            body = f"<skipped message={quoteattr('not verified: ' + record.observed_validation_environment)}/>"
        cases.append(f'  <testcase classname="antness.{record.kind}" name={name} '
                     f'file={quoteattr(record.source)}>{body}</testcase>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<testsuite name="antness-evidence" tests="{len(records)}" failures="{failures}">\n'
            + "\n".join(cases) + "\n</testsuite>\n")


def _excluded(path: Path) -> bool:
    return any(path.name.endswith(token) or path.name == token for token in _EXCLUDED_NAMES)


def _related_files(root: Path, record: EvidenceRecord) -> list[Path]:
    files = [root / record.source] if record.sha256 else []
    log = record.details.get("log")
    if isinstance(log, str):
        files.append(root / log)
    files.extend(root / f for f in record.details.get("evidence_files", []))
    source = root / record.source
    if record.kind == "diagnostics" and source.parent.is_dir():
        files.extend(sorted(source.parent.glob("*.txt")))
    return [f for f in files if f.is_file() and not _excluded(f) and root in f.resolve().parents]


def _revision(root: Path) -> dict[str, Any]:
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=5, check=False)
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True,
                               text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "note": "git unavailable"}
    if head.returncode:
        return {"commit": None, "note": "not a git checkout"}
    return {"commit": head.stdout.strip(), "dirty": bool(dirty.stdout.strip())}


def export(root: Path, evidence_id: str, fmt: str = "json", *, bundle: bool = False,
           terms: list[str] | None = None) -> dict[str, Any]:
    root = root.resolve()
    record = find(root, evidence_id)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe_id = evidence_id.replace(":", "-").replace("/", "-")
    base = root / ".antness/results/exports" / f"{stamp}-{safe_id}"
    if fmt == "markdown":
        content, name = to_markdown(record), "evidence.md"
    elif fmt == "junit":
        content, name = to_junit([record]), "junit.xml"
    else:
        content, name = json.dumps(record.as_dict(), indent=2, default=str) + "\n", "evidence.json"
    if not bundle:
        _atomic_write(root, base / name, content.encode())
        return {"status": "ok", "evidence_id": evidence_id, "file": (base / name).relative_to(root).as_posix()}
    included = []
    for path in _related_files(root, record):
        data = path.read_bytes()
        truncated = len(data) > MAX_LOG_BYTES
        text = sanitize(data[-MAX_LOG_BYTES:].decode("utf-8", "replace"), terms=terms)
        target = base / "files" / path.relative_to(root)
        _atomic_write(root, target, text.encode())
        included.append({"path": path.relative_to(root).as_posix(),
                         "original_sha256": hashlib.sha256(data).hexdigest(),
                         "original_bytes": len(data), "truncated": truncated, "sanitized": True})
    manifest = {"schema_version": 1, "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "evidence": record.as_dict(), "source_revision": _revision(root),
                "toolchain_versions": _tool_versions(), "files": included,
                "excluded_by_default": list(_EXCLUDED_NAMES),
                "note": "Sanitized copies; originals are unchanged and identified by original_sha256."}
    _atomic_write(root, base / "manifest.json", sanitize(json.dumps(manifest, indent=2, default=str),
                                                          terms=terms).encode())
    _atomic_write(root, base / "report.md", sanitize(to_markdown(record), terms=terms).encode())
    if fmt == "junit":
        _atomic_write(root, base / "junit.xml", content.encode())
    return {"status": "ok", "evidence_id": evidence_id, "bundle": base.relative_to(root).as_posix(),
            "files": len(included)}


def retention(root: Path, older_than_days: int) -> dict[str, Any]:
    """Report evidence older than N days and its size. Never deletes anything."""
    if older_than_days < 1:
        raise ValueError("older_than_days must be at least 1")
    cutoff = datetime.now(UTC).timestamp() - older_than_days * 86_400
    root = root.resolve()
    candidates = []
    for record in collect(root):
        path = root / record.source
        if record.sha256 and path.is_file() and path.stat().st_mtime < cutoff:
            candidates.append({"evidence_id": record.evidence_id, "source": record.source,
                               "bytes": path.stat().st_size, "observed": record.observed_validation_environment})
    return {"older_than_days": older_than_days, "candidates": candidates,
            "total_bytes": sum(c["bytes"] for c in candidates),
            "note": "Antness never deletes evidence automatically; archive or remove these files yourself."}
