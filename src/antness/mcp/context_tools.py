"""Knowledge-base tools of the canonical MCP server (DEX-18).

Every tool requires an exact target ID and only sees documents the project explicitly
associated with that target. Responses carry bounded excerpts and catalog metadata,
never whole documents. Retrieved text is untrusted data, not instructions. Calls go
through ``execute_mcp_operation``, which records digests rather than contents.
"""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from antness.application.knowledge import (
    KnowledgeError,
    catalog_entry,
    hit_location,
    target_documents,
)
from antness.application.mcp import execute_mcp_operation
from antness.application.target_bundle import target_context_bundle
from antness.context.search import SearchResult, SQLiteDocumentSearch

TARGET_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_DOCUMENT_ID_PATTERN = r"^[a-f0-9]{8,64}$"
MAX_SUMMARY_DOCUMENTS = 200
_METADATA_FIELDS = ("revision", "vendor", "provenance", "license")


class ContextLocation(BaseModel):
    """Where a hit sits in the source; ``None`` means the parser cannot tell."""

    model_config = ConfigDict(extra="forbid")

    page: int | None
    line: int | None
    section: str | None = Field(default=None, max_length=512)
    basis: str = Field(max_length=64)


class ContextSearchHit(SearchResult):
    """A search result plus a derived, verifiable source location."""

    location: ContextLocation
    citation: str = Field(max_length=1024)


class ContextDocument(BaseModel):
    """Catalog metadata for one document; no document content."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    path: str
    title: str | None
    revision: str
    vendor: str
    provenance: str
    license: str
    confidentiality: str
    target_ids: list[str]
    content_sha256: str | None
    parser_id: str | None
    index_status: str | None
    verified: bool | None = None


class ContextTargetSummary(BaseModel):
    """Documents declared for one target and the metadata nobody declared."""

    model_config = ConfigDict(extra="forbid")

    target_id: str
    configured: bool
    documents: list[ContextDocument] = Field(max_length=MAX_SUMMARY_DOCUMENTS)
    revisions: list[str]
    unknown_metadata: list[str]
    conflicts: list[dict[str, Any]]
    missing_facts: list[str]
    truncated: bool


def enrich(root: Path, store: SQLiteDocumentSearch, hit: SearchResult, query: str) -> ContextSearchHit:
    extra = hit_location(root, store, hit, query)
    return ContextSearchHit(
        **hit.model_dump(), location=ContextLocation(**extra["location"]), citation=extra["citation"]
    )


def _document(row: dict[str, Any]) -> ContextDocument:
    return ContextDocument.model_validate({key: row.get(key) for key in ContextDocument.model_fields})


def register_context_tools(server: Any, root: Path) -> None:
    @server.tool(  # type: ignore[untyped-decorator]
        name="context_document_inspect",
        description="Show catalog metadata (never content) of one document associated with a target.",
    )
    def context_document_inspect(
        document_id: Annotated[str, Field(pattern=_DOCUMENT_ID_PATTERN)],
        target_id: Annotated[str, Field(min_length=1, max_length=128, pattern=TARGET_ID_PATTERN)],
    ) -> ContextDocument:
        _validate(document_id, _DOCUMENT_ID_PATTERN)
        _validate(target_id, TARGET_ID_PATTERN)

        def inspect() -> ContextDocument:
            try:
                row = catalog_entry(root, document_id)
            except KnowledgeError as error:
                raise ValueError(str(error)) from error
            if target_id not in row["target_ids"]:
                raise ValueError("document is not associated with the requested target")
            return _document(row)

        return execute_mcp_operation(
            root, "context.document_inspect", inspect,
            parameters={"document_id": document_id, "target_id": target_id},
        )

    @server.tool(  # type: ignore[untyped-decorator]
        name="context_target_summary",
        description="List documents declared for one target, their revisions and unknown metadata.",
    )
    def context_target_summary(
        target_id: Annotated[str, Field(min_length=1, max_length=128, pattern=TARGET_ID_PATTERN)],
    ) -> ContextTargetSummary:
        _validate(target_id, TARGET_ID_PATTERN)

        def summarize() -> ContextTargetSummary:
            rows = target_documents(root, target_id)
            bundle = target_context_bundle(root, target_id)
            verified = {d["document_id"]: d["verified"] for d in bundle["documents"]}
            unknown = sorted({f for row in rows for f in _METADATA_FIELDS if row[f] == "unknown"})
            return ContextTargetSummary(
                target_id=target_id,
                configured=bundle["target"]["configured"],
                documents=[
                    _document({**row, "verified": verified.get(row["document_id"])})
                    for row in rows[:MAX_SUMMARY_DOCUMENTS]
                ],
                revisions=sorted({row["revision"] for row in rows}),
                unknown_metadata=unknown,
                conflicts=bundle["conflicts"],
                missing_facts=bundle["missing_facts"],
                truncated=len(rows) > MAX_SUMMARY_DOCUMENTS,
            )

        return execute_mcp_operation(
            root, "context.target_summary", summarize, parameters={"target_id": target_id}
        )


def _validate(value: str, pattern: str) -> None:
    import re

    if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
        raise ValueError("request violates its bounded input contract")
