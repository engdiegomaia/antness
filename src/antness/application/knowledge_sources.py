"""Declared knowledge sources and the bounded file inventory behind them (DEX-13/15).

Sources live in ``.antness/context.json``. That file is versioned with the project and holds
only relative paths and metadata the user declared. Antness never infers revision, vendor,
license or applicability: anything not declared is stored as ``unknown``.

The inventory walks declared sources without following symlinks, inside the project only,
and skips build outputs, vendor caches, credentials and unsupported formats with a stated
reason.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.context.documents import DEFAULT_MAX_DOCUMENT_BYTES

SOURCES_FILE = ".antness/context.json"
UNKNOWN = "unknown"
CONFIDENTIALITY = ("local-only", "shareable")
MAX_SOURCES = 256
MAX_FILES = 5_000
MAX_TOTAL_BYTES = 512 * 1024 * 1024
TEXT_SUFFIXES = frozenset(
    {".c", ".cc", ".cpp", ".dts", ".dtsi", ".go", ".h", ".hpp", ".json", ".md", ".py", ".rs",
     ".rst", ".txt", ".yaml", ".yml"}
)
XML_SUFFIXES = frozenset({".svd", ".xml"})
EXCLUDED_DIRECTORIES = frozenset(
    {".git", ".hg", ".svn", ".antness", ".ai", ".venv", "venv", "node_modules", "__pycache__",
     "build", "builddir", "_build", "out", "dist", "tmp", "deploy", "sstate-cache",
     "downloads", "cache", ".cache", ".pio", "managed_components", ".tox", ".mypy_cache"}
)
SENSITIVE_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
    ".netrc", ".npmrc", ".pypirc", "*credential*", "*secret*", "*token*", "local.json",
    "*.kdbx", "known_hosts", "authorized_keys",
)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}$")
_TARGET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


class KnowledgeError(ValueError):
    """A knowledge-base request is invalid or unsafe."""


def project_root(project: Path) -> Path:
    try:
        root = project.expanduser().resolve(strict=True)
    except OSError as error:
        raise KnowledgeError(f"project directory cannot be resolved: {error}") from error
    if not root.is_dir():
        raise KnowledgeError("project path must be an existing directory")
    return root


def relative_inside(root: Path, raw: str) -> str:
    """Normalize a path (relative to the project root, or absolute inside it), rejecting escapes and links."""
    if not raw or "\x00" in raw or len(raw) > 2048:
        raise KnowledgeError("source path must be non-empty text")
    candidate = Path(raw).expanduser()
    absolute = candidate if candidate.is_absolute() else root / candidate
    lexical = Path(os.path.normpath(absolute))
    try:
        relative = lexical.relative_to(root)
    except ValueError as error:
        raise KnowledgeError(f"source must be inside the project: {raw}") from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise KnowledgeError(f"source path crosses a symlink: {current.relative_to(root)}")
    if not lexical.exists():
        raise KnowledgeError(f"source does not exist: {raw}")
    if not relative.parts:
        raise KnowledgeError("declare a directory or file below the project root, not the root")
    return relative.as_posix()


def _identifier(name: str, value: str | None) -> str:
    if value is None:
        return UNKNOWN
    if not _IDENTIFIER.fullmatch(value):
        raise KnowledgeError(f"{name} must match {_IDENTIFIER.pattern}")
    return value


def load_sources(root: Path) -> dict[str, Any]:
    path = root / SOURCES_FILE
    if not path.is_file():
        return {"schema_version": 1, "sources": [], "excluded": []}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise KnowledgeError(f"{SOURCES_FILE} cannot be read: {error}") from error
    if document.get("schema_version") != 1 or not isinstance(document.get("sources"), list):
        raise KnowledgeError(f"{SOURCES_FILE} has an unsupported format")
    document.setdefault("excluded", [])
    return dict(document)


def save_sources(root: Path, document: dict[str, Any]) -> None:
    payload = json.dumps(document, indent=2, sort_keys=False) + "\n"
    _atomic_write(root, root / SOURCES_FILE, payload.encode("utf-8"))


def declare_source(
    root: Path,
    path: str,
    *,
    title: str | None = None,
    revision: str | None = None,
    vendor: str | None = None,
    provenance: str | None = None,
    license_id: str | None = None,
    confidentiality: str = "local-only",
    targets: list[str] | None = None,
) -> dict[str, Any]:
    """Add or replace one source declaration; unknown metadata stays explicit."""
    relative = relative_inside(root, path)
    if confidentiality not in CONFIDENTIALITY:
        raise KnowledgeError(f"confidentiality must be one of {', '.join(CONFIDENTIALITY)}")
    if title is not None and (len(title) > 200 or any(ord(c) < 32 for c in title)):
        raise KnowledgeError("title must be at most 200 printable characters")
    clean_targets = sorted(dict.fromkeys(targets or []))
    if any(not _TARGET.fullmatch(t) for t in clean_targets):
        raise KnowledgeError("target IDs must be stable identifiers")
    entry = {
        "path": relative,
        "title": title,
        "revision": _identifier("revision", revision),
        "vendor": _identifier("vendor", vendor),
        "provenance": _identifier("provenance", provenance),
        "license": _identifier("license", license_id),
        "confidentiality": confidentiality,
        "targets": clean_targets,
    }
    document = load_sources(root)
    sources = [s for s in document["sources"] if s.get("path") != relative]
    if len(sources) >= MAX_SOURCES:
        raise KnowledgeError(f"at most {MAX_SOURCES} sources can be declared")
    document["sources"] = sorted([*sources, entry], key=lambda s: s["path"])
    document["excluded"] = [p for p in document["excluded"] if not _under(p, relative)]
    save_sources(root, document)
    return entry


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


def is_sensitive(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch(lowered, pattern) for pattern in SENSITIVE_PATTERNS)


def supported(suffix: str, pdf_enabled: bool) -> str | None:
    """Return None when the suffix is parseable, otherwise the reason it is skipped."""
    if suffix in TEXT_SUFFIXES or suffix in XML_SUFFIXES:
        return None
    if suffix == ".pdf":
        return None if pdf_enabled else "pdf parser not configured"
    return "unsupported format"


def _walk(root: Path, relative: str) -> Iterator[tuple[str, str | None]]:
    """Yield (relative path, skip reason or None) without following symlinks."""
    top = root / relative
    if top.is_file():
        yield relative, None
        return
    for current, directories, files in os.walk(top, followlinks=False):
        here = Path(current)
        kept = []
        for name in sorted(directories):
            child = (here / name).relative_to(root).as_posix()
            if (here / name).is_symlink():
                yield child, "symlink"
            elif name in EXCLUDED_DIRECTORIES:
                yield child, "excluded directory"
            else:
                kept.append(name)
        directories[:] = kept
        for name in sorted(files):
            yield (here / name).relative_to(root).as_posix(), None


def inventory(root: Path, document: dict[str, Any], *, pdf_enabled: bool) -> dict[str, Any]:
    """Resolve declared sources into candidate files, with reasons for every skip."""
    candidates: dict[str, dict[str, Any]] = {}
    skipped: list[dict[str, str]] = []
    sources = sorted(document["sources"], key=lambda s: len(s["path"]))
    total = 0
    for source in sources:
        if not (root / source["path"]).exists():
            skipped.append({"path": source["path"], "reason": "declared source is missing"})
            continue
        for path, reason in _walk(root, source["path"]):
            file_path = root / path
            name = PurePosixPath(path).name
            if reason is None and file_path.is_symlink():
                reason = "symlink"
            elif reason is None and any(_under(path, p) for p in document["excluded"]):
                reason = "removed from catalog"
            elif reason is None and is_sensitive(name):
                reason = "sensitive file"
            elif reason is None:
                reason = supported(PurePosixPath(path).suffix.lower(), pdf_enabled)
            if reason is None:
                size = file_path.stat().st_size
                if size > DEFAULT_MAX_DOCUMENT_BYTES:
                    reason = "exceeds per-file size limit"
                elif path not in candidates and (
                    len(candidates) >= MAX_FILES or total + size > MAX_TOTAL_BYTES
                ):
                    reason = "aggregate limit reached"
                else:
                    total += 0 if path in candidates else size
                    candidates[path] = {"path": path, "size_bytes": size, "source": source}
                    continue
            if not any(item["path"] == path for item in skipped):
                skipped.append({"path": path, "reason": reason})
    return {
        "candidates": [candidates[p] for p in sorted(candidates)],
        "skipped": sorted(skipped, key=lambda item: item["path"]),
        "total_bytes": total,
    }
