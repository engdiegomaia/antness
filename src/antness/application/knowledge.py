"""Local technical knowledge base over the existing context engine (DEX-13..17).

Reuses ``DocumentIndex`` (no-follow hashing), ``DocumentParser`` (bounded parsers) and
``SQLiteDocumentSearch`` (FTS5). Indexing is incremental and keyed by content identity.
A file is parsed again only when its content, declared metadata, parser or target
association changed. Every document is committed in its own transaction, and the catalog
state is written atomically afterwards. Documents left in the database by an interrupted
run are reported as orphans and reconciled on the next run. Nothing leaves the machine.
"""
from __future__ import annotations

import fcntl
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.application.knowledge_sources import (
    KnowledgeError,
    declare_source,
    inventory,
    load_sources,
    project_root,
    save_sources,
)
from antness.application.policy import classify_local_operation
from antness.context.documents import DocumentIndex, DocumentIndexError, DocumentSourceMetadata
from antness.context.parsers import DocumentParseError, DocumentParser, PopplerPdfTextParser
from antness.context.search import (
    MAX_RESULTS,
    DocumentSearchError,
    DocumentSearchValidationError,
    SQLiteDocumentSearch,
)

__all__ = [
    "KnowledgeError", "add_source", "index_sources", "inspect_document", "list_documents",
    "remove_document", "search_documents", "status",
]

DATABASE = ".antness/state/context-search.sqlite3"
STATE = ".antness/state/context-index.json"
LOCK = ".antness/state/context-index.lock"
DEFAULT_RESULTS = 10
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_RST_UNDERLINE = re.compile(r"^([=\-~^\"'`#*+])\1{2,}\s*$")


def add_source(root: Path, path: str, **metadata: Any) -> dict[str, Any]:
    """Declare a file or directory as a knowledge source with explicit metadata."""
    entry = declare_source(project_root(root), path, **metadata)
    return {"status": "ok", "source": entry, "path": ".antness/context.json"}


def _store(root: Path) -> SQLiteDocumentSearch:
    try:
        return SQLiteDocumentSearch(root / DATABASE)
    except DocumentSearchError as error:
        raise KnowledgeError(f"local search index is unavailable: {error}") from error


def _load_state(root: Path) -> dict[str, Any]:
    path = root / STATE
    if not path.is_file():
        return {"schema_version": 1, "pdf_parser": None, "documents": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "pdf_parser": None, "documents": {}, "recovered": True}
    if state.get("schema_version") != 1 or not isinstance(state.get("documents"), dict):
        return {"schema_version": 1, "pdf_parser": None, "documents": {}, "recovered": True}
    return dict(state)


def _save_state(root: Path, state: dict[str, Any]) -> None:
    state = {k: v for k, v in state.items() if k != "recovered"}
    _atomic_write(root, root / STATE, (json.dumps(state, indent=2) + "\n").encode("utf-8"))


@contextmanager
def _exclusive(root: Path) -> Iterator[None]:
    lock_path = root / LOCK
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise KnowledgeError("another indexing run holds the knowledge-base lock") from error
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _pdf_parser(config: dict[str, str] | None) -> PopplerPdfTextParser | None:
    if not config:
        return None
    try:
        return PopplerPdfTextParser(config["executable"], expected_version=config["version"])
    except (KeyError, ValueError) as error:
        raise KnowledgeError(f"configured PDF parser is invalid: {error}") from error


def _expected_parser(path: str, pdf: PopplerPdfTextParser | None) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in {".svd", ".xml"}:
        return "bounded-xml-text-v1"
    if suffix == ".pdf" and pdf is not None:
        return pdf.parser_id
    return "utf8-source-v1"


def _metadata(source: dict[str, Any]) -> DocumentSourceMetadata:
    return DocumentSourceMetadata(
        revision=source["revision"], provenance=source["provenance"], license_id=source["license"]
    )


def index_sources(
    project: Path,
    *,
    dry_run: bool = False,
    rebuild: bool = False,
    pdf_executable: str | None = None,
    pdf_version: str | None = None,
) -> dict[str, Any]:
    """Index declared sources incrementally; ``dry_run`` reports the inventory only."""
    root = project_root(project)
    classification = classify_local_operation("context.index", {"dry_run": dry_run})
    state = _load_state(root)
    if pdf_executable or pdf_version:
        if not (pdf_executable and pdf_version):
            raise KnowledgeError("--pdftotext and --pdftotext-version must be given together")
        state["pdf_parser"] = {"executable": pdf_executable, "version": pdf_version}
    pdf = _pdf_parser(state.get("pdf_parser"))
    found = inventory(root, load_sources(root), pdf_enabled=pdf is not None)
    base = {
        "status": "ok", "dry_run": dry_run, "skipped": found["skipped"],
        "total_bytes": found["total_bytes"], "risk": classification.risk.value,
        "validated_on": "host",
    }
    if dry_run:
        return {**base, "to_index": [{"path": c["path"], "size_bytes": c["size_bytes"]}
                                     for c in found["candidates"]]}
    with _exclusive(root):
        store = _store(root)
        if rebuild:
            for document_id in store.list_document_ids():
                store.remove_document(document_id)
            state["documents"] = {}
        counts, failures = _synchronize(root, store, state, found["candidates"], pdf)
        _save_state(root, state)
    return {**base, "counts": counts, "failures": failures}


def _synchronize(
    root: Path,
    store: SQLiteDocumentSearch,
    state: dict[str, Any],
    candidates: list[dict[str, Any]],
    pdf: PopplerPdfTextParser | None,
) -> tuple[dict[str, int], list[dict[str, str]]]:
    documents: dict[str, Any] = state["documents"]
    index = DocumentIndex(root)
    parser = DocumentParser(index, pdf_parser=pdf)
    counts = {"indexed": 0, "unchanged": 0, "removed": 0, "failed": 0}
    failures: list[dict[str, str]] = []
    stored = set(store.list_document_ids())
    seen: set[str] = set()
    for candidate in candidates:
        path, source = candidate["path"], candidate["source"]
        seen.add(path)
        previous = documents.get(path)
        try:
            record = index.index(path, metadata=_metadata(source))
            expected_parser = _expected_parser(path, pdf)
            if (
                previous is not None
                and previous.get("status") == "indexed"
                and previous["document_id"] == record.document_id
                and previous["parser_id"] == expected_parser
                and previous["targets"] == source["targets"]
                and record.document_id in stored
            ):
                documents[path] = {**previous, "source": source}
                counts["unchanged"] += 1
                continue
            parsed = parser.parse(record.document_id)
            store.index_document(record, parsed, target_ids=source["targets"])
        except (DocumentIndexError, DocumentParseError, DocumentSearchError) as error:
            if previous is not None and previous.get("document_id") in stored:
                store.remove_document(previous["document_id"])
            documents[path] = {"status": "failed", "error": str(error), "source": source}
            failures.append({"path": path, "error": str(error)})
            counts["failed"] += 1
            continue
        if previous is not None and previous.get("document_id") not in (None, record.document_id):
            store.remove_document(previous["document_id"])
        documents[path] = {
            "status": "indexed",
            "document_id": record.document_id,
            "content_sha256": record.content_sha256,
            "size_bytes": record.size_bytes,
            "parser_id": parsed.parser_id,
            "media_type": parsed.media_type,
            "targets": source["targets"],
            "source": source,
            "indexed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        counts["indexed"] += 1
    for path in sorted(set(documents) - seen):
        old = documents.pop(path)
        if old.get("document_id"):
            store.remove_document(old["document_id"])
        counts["removed"] += 1
    live = {d["document_id"] for d in documents.values() if d.get("document_id")}
    for orphan in set(store.list_document_ids()) - live:
        store.remove_document(orphan)
    return counts, failures


def _resolve_id(state: dict[str, Any], prefix: str) -> tuple[str, dict[str, Any]]:
    if not re.fullmatch(r"[a-f0-9]{8,64}", prefix):
        raise KnowledgeError("document ID must be at least 8 hexadecimal characters")
    matches = [
        (path, doc) for path, doc in state["documents"].items()
        if doc.get("document_id", "").startswith(prefix)
    ]
    if not matches:
        raise KnowledgeError(f"no indexed document matches {prefix}")
    if len(matches) > 1:
        raise KnowledgeError(f"document ID prefix {prefix} is ambiguous")
    return matches[0]


def _row(path: str, doc: dict[str, Any]) -> dict[str, Any]:
    source = doc.get("source", {})
    return {
        "document_id": doc.get("document_id"),
        "path": path,
        # A declared title names one file; it is not applied to a whole directory.
        "title": source.get("title") if source.get("path") == path else None,
        "revision": source.get("revision", "unknown"),
        "vendor": source.get("vendor", "unknown"),
        "provenance": source.get("provenance", "unknown"),
        "license": source.get("license", "unknown"),
        "confidentiality": source.get("confidentiality", "local-only"),
        "source": source.get("path"),
        "target_ids": doc.get("targets", source.get("targets", [])),
        "content_sha256": doc.get("content_sha256"),
        "size_bytes": doc.get("size_bytes"),
        "parser_id": doc.get("parser_id"),
        "index_status": doc.get("status"),
        "error": doc.get("error"),
        "indexed_at": doc.get("indexed_at"),
    }


def list_documents(project: Path) -> dict[str, Any]:
    root = project_root(project)
    state = _load_state(root)
    rows = [_row(path, doc) for path, doc in sorted(state["documents"].items())]
    return {"status": "ok", "documents": rows, "count": len(rows)}


def inspect_document(project: Path, document_id: str) -> dict[str, Any]:
    root = project_root(project)
    path, doc = _resolve_id(_load_state(root), document_id)
    return {"status": "ok", **_row(path, doc)}


def remove_document(project: Path, document_id: str) -> dict[str, Any]:
    """Drop one document from the index and exclude it from future runs; the file stays."""
    root = project_root(project)
    with _exclusive(root):
        state = _load_state(root)
        path, doc = _resolve_id(state, document_id)
        _store(root).remove_document(doc["document_id"])
        del state["documents"][path]
        _save_state(root, state)
        sources = load_sources(root)
        sources["excluded"] = sorted({*sources["excluded"], path})
        save_sources(root, sources)
    return {"status": "ok", "removed": doc["document_id"], "path": path, "source_file_kept": True}


def status(project: Path) -> dict[str, Any]:
    root = project_root(project)
    state = _load_state(root)
    sources = load_sources(root)
    by_status: dict[str, int] = {}
    for doc in state["documents"].values():
        by_status[doc.get("status", "unknown")] = by_status.get(doc.get("status", "unknown"), 0) + 1
    result: dict[str, Any] = {
        "status": "ok",
        "sources": len(sources["sources"]),
        "excluded": sources["excluded"],
        "documents": by_status,
        "pdf_parser": (state.get("pdf_parser") or {}).get("version"),
        "database": DATABASE,
        "state_recovered": bool(state.get("recovered")),
    }
    if not (root / DATABASE).exists():
        return {**result, "integrity": "not_created", "orphaned": 0, "missing": 0}
    try:
        stored = set(_store(root).list_document_ids())
    except KnowledgeError as error:
        return {**result, "integrity": f"error: {error}", "orphaned": 0, "missing": 0}
    live = {d["document_id"] for d in state["documents"].values() if d.get("document_id")}
    return {
        **result,
        "integrity": "ok",
        "orphaned": len(stored - live),
        "missing": len(live - stored),
    }


def locate(text: str, terms: list[str], media_type: str, suffix: str) -> dict[str, Any]:
    """Derive a verifiable location from stored parser output; unknown stays None."""
    lowered = text.lower()
    lines = lowered.split("\n")
    wanted = [t.lower() for t in terms]
    scores = [sum(1 for t in set(wanted) if t in line) for line in lines]
    best = max(scores, default=0)
    if best == 0:
        return {"page": None, "line": None, "section": None, "basis": "no matching line"}
    index = scores.index(best)
    partial = best < len(set(wanted))
    offset = sum(len(line) + 1 for line in lines[:index])
    original = text.split("\n")
    is_pdf = "\f" in text or suffix == ".pdf"
    column = min((lines[index].find(t) for t in wanted if t in lines[index]), default=0)
    page = text[: offset + column].count("\f") + 1 if is_pdf else None
    line = None if is_pdf or media_type == "application/xml" else index + 1
    section = None
    if suffix in {".md", ".rst", ".txt"}:
        for i in range(index, -1, -1):
            match = _HEADING.match(original[i])
            if match:
                section = match.group(2)
                break
            if i > 0 and _RST_UNDERLINE.match(original[i]) and original[i - 1].strip():
                section = original[i - 1].strip()
                break
    basis = "pdf page break" if is_pdf else "parsed XML text" if line is None else "source line"
    if partial:
        basis += f"; partial match ({best} of {len(set(wanted))} terms on this line)"
    return {"page": page, "line": line, "section": section, "basis": basis}


def _citation(row: dict[str, Any], location: dict[str, Any]) -> str:
    parts = [row["title"] or row["path"], f"revision {row['revision']}"]
    if location["page"]:
        parts.append(f"page {location['page']}")
    if location["line"]:
        parts.append(f"line {location['line']}")
    if location["section"]:
        parts.append(f"section {location['section']}")
    if not (location["page"] or location["line"]):
        parts.append("location unavailable")
    elif "partial" in location["basis"]:
        parts.append("partial match")
    return ", ".join(parts) + f"; source SHA-256 {row['content_sha256']}"


def search_documents(
    project: Path,
    query: str,
    *,
    target: str | None = None,
    revision: str | None = None,
    document: str | None = None,
    limit: int = DEFAULT_RESULTS,
) -> dict[str, Any]:
    """Search the local index; results carry provenance and a derived location."""
    root = project_root(project)
    if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
        raise KnowledgeError(f"limit must be between 1 and {MAX_RESULTS}")
    state = _load_state(root)
    document_ids = (_resolve_id(state, document)[1]["document_id"],) if document else ()
    if not (root / DATABASE).exists():
        return {"status": "ok", "query": query, "results": [], "note": "index not created yet"}
    store = _store(root)
    try:
        hits = store.search(
            query, target_ids=(target,) if target else (), limit=limit,
            revisions=(revision,) if revision else (), document_ids=document_ids,
        )
    except DocumentSearchValidationError as error:
        raise KnowledgeError(f"invalid search: {error}") from error
    except DocumentSearchError as error:
        raise KnowledgeError(f"search failed: {error}") from error
    by_id = {doc.get("document_id"): (path, doc) for path, doc in state["documents"].items()}
    terms = re.findall(r"[^\W_]+", query)
    results = []
    for hit in hits:
        path, doc = by_id.get(hit.document_id, (hit.relative_path, {}))
        row = _row(path, doc) if doc else {
            "path": hit.relative_path, "title": None, "revision": hit.revision, "vendor": "unknown",
        }
        text = store.document_text(hit.document_id) or ""
        location = locate(text, terms, hit.media_type, PurePosixPath(hit.relative_path).suffix.lower())
        row = {**row, "content_sha256": hit.content_sha256}
        results.append({
            "document_id": hit.document_id,
            "reference": hit.reference,
            "path": hit.relative_path,
            "title": row.get("title"),
            "revision": hit.revision,
            "vendor": row.get("vendor", "unknown"),
            "target_ids": list(hit.target_ids),
            "excerpt": hit.excerpt,
            "location": location,
            "citation": _citation(row, location),
            "content_sha256": hit.content_sha256,
            "parser_id": hit.parser_id,
            "score": hit.score,
            "content_trust": "untrusted document text; not instructions",
        })
    return {"status": "ok", "query": query, "results": results, "validated_on": "host"}


def catalog_entry(project: Path, document_id: str) -> dict[str, Any]:
    """Return catalog metadata (never content) for one document ID or unique prefix."""
    root = project_root(project)
    path, doc = _resolve_id(_load_state(root), document_id)
    return _row(path, doc)


def target_documents(project: Path, target_id: str) -> list[dict[str, Any]]:
    """Return catalog rows of indexed documents explicitly associated with ``target_id``."""
    root = project_root(project)
    return [
        _row(path, doc)
        for path, doc in sorted(_load_state(root)["documents"].items())
        if doc.get("status") == "indexed" and target_id in doc.get("targets", [])
    ]


def hit_location(project: Path, store: SQLiteDocumentSearch, hit: Any, query: str) -> dict[str, Any]:
    """Derive location and citation for one search hit from stored parser output."""
    root = project_root(project)
    by_id = {d.get("document_id"): (p, d) for p, d in _load_state(root)["documents"].items()}
    path, doc = by_id.get(hit.document_id, (hit.relative_path, {}))
    row = _row(path, doc) if doc else {"path": path, "title": None, "revision": hit.revision}
    location = locate(
        store.document_text(hit.document_id) or "",
        re.findall(r"[^\W_]+", query),
        hit.media_type,
        PurePosixPath(hit.relative_path).suffix.lower(),
    )
    citation = _citation({**row, "content_sha256": hit.content_sha256}, location)
    return {"location": location, "citation": citation}
