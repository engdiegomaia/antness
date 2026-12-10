"""Bounded target context assembled from explicit indexed source selections."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Literal, Self

from pydantic import Field, ValidationError, model_validator

from antness.context.documents import DocumentIndex, DocumentIndexError, IndexedDocument
from antness.context.provenance import ContextFact, ContextFactLedger, ContextFactProvenance
from antness.core.models import ContractModel, TargetIdentity

DEFAULT_MAX_TARGET_CONTEXT_SOURCES = 256
DEFAULT_MAX_TARGET_CONTEXT_BYTES = 64 * 1024 * 1024
_TARGET_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_DOCUMENT_ID_PATTERN = r"^[a-f0-9]{64}$"
_REVISION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}$"
_UNKNOWN_HARDWARE_FIELDS = (
    "hardware.soc",
    "hardware.silicon_revision",
    "hardware.module",
    "hardware.module_revision",
    "hardware.carrier_board",
    "hardware.carrier_revision",
    "hardware.memory_map",
    "hardware.clock_tree",
    "hardware.power_states",
    "bootloader.version",
    "boot.media",
    "boot.order",
    "boot.chain",
    "boot.update_mechanism",
    "software.kernel",
    "software.kernel_revision",
    "software.image_revision",
    "build.system",
    "build.toolchain_revision",
)


class TargetContextResolutionError(ValueError):
    """A selected target context is inconsistent or exceeds configured bounds."""


class TargetContextSourceSelection(ContractModel):
    """Caller-declared association and exact revision lock for one indexed source."""

    target_id: str = Field(min_length=1, max_length=128, pattern=_TARGET_ID_PATTERN)
    document_id: str = Field(pattern=_DOCUMENT_ID_PATTERN)
    expected_revision: str = Field(min_length=1, max_length=128, pattern=_REVISION_PATTERN)


class TargetContextIdentity(ContractModel):
    """Non-secret configured target identity copied into a context snapshot."""

    target_id: str = Field(min_length=1, max_length=128, pattern=_TARGET_ID_PATTERN)
    kind: Literal["board", "probe", "host", "network"]
    vendor: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=128)


class TargetContextSource(ContractModel):
    """Verified indexed source identity and caller-declared provenance."""

    document_id: str = Field(pattern=_DOCUMENT_ID_PATTERN)
    content_sha256: str = Field(pattern=_DOCUMENT_ID_PATTERN)
    relative_path: str = Field(min_length=1, max_length=2048)
    format_hint: str = Field(min_length=1, max_length=64)
    revision: str = Field(min_length=1, max_length=128, pattern=_REVISION_PATTERN)
    provenance: str = Field(min_length=1, max_length=256)
    license_id: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=0, le=DEFAULT_MAX_TARGET_CONTEXT_BYTES)


class TargetContextUnknown(ContractModel):
    """A hardware or target fact the bounded metadata resolver cannot establish."""

    field: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    reason: Literal["not_declared", "source_content_not_interpreted"]


class TargetContext(ContractModel):
    """Immutable, revision-locked source inventory with explicit unresolved facts."""

    context_id: str = Field(pattern=_DOCUMENT_ID_PATTERN)
    target: TargetContextIdentity
    revision_policy: Literal["exact_declared_revision"] = "exact_declared_revision"
    sources: tuple[TargetContextSource, ...] = Field(max_length=DEFAULT_MAX_TARGET_CONTEXT_SOURCES)
    verified_source_bytes: int = Field(ge=0, le=DEFAULT_MAX_TARGET_CONTEXT_BYTES)
    facts: ContextFactLedger = Field(default_factory=ContextFactLedger)
    unknowns: tuple[TargetContextUnknown, ...] = Field(max_length=64)

    @model_validator(mode="after")
    def validate_fact_sources(self) -> Self:
        sources_by_id = {source.document_id: source for source in self.sources}
        identity_fact_paths: set[str] = set()
        for fact in self.facts.facts:
            document_id = fact.provenance.source_document_id
            if document_id is not None:
                source = sources_by_id.get(document_id)
                if source is None:
                    raise ValueError("fact provenance refers to a document outside this target context")
                if source.content_sha256 != fact.provenance.source_content_sha256:
                    raise ValueError("fact provenance content hash differs from its target context source")

            target_field = fact.field_path.removeprefix("target.")
            if fact.field_path.startswith("target.") and target_field in {
                "target_id",
                "kind",
                "vendor",
                "model",
            }:
                if target_field in identity_fact_paths:
                    raise ValueError("target identity facts must not contain duplicate fields")
                identity_fact_paths.add(target_field)
                if fact.provenance.classification != "declared":
                    raise ValueError("target identity facts must be caller-declared")
                if json.loads(fact.value_json) != getattr(self.target, target_field):
                    raise ValueError("target identity fact differs from the selected target")

        if _context_id(self.target, self.sources, self.facts) != self.context_id:
            raise ValueError("context ID does not match its target, sources, and fact ledger")
        return self


class TargetContextResolver:
    """Resolve explicit target/source selections without inferring hardware facts.

    Each source must be selected for the exact target ID and locked to its indexed
    revision. The resolver rechecks source bytes against their indexed SHA-256 within
    one aggregate byte budget, but does not parse document contents or read hardware.
    """

    __slots__ = ("_index", "_max_bytes", "_max_sources")

    def __init__(
        self,
        index: DocumentIndex,
        *,
        max_sources: int = DEFAULT_MAX_TARGET_CONTEXT_SOURCES,
        max_total_source_bytes: int = DEFAULT_MAX_TARGET_CONTEXT_BYTES,
    ) -> None:
        if not isinstance(index, DocumentIndex):
            raise TypeError("index must be a DocumentIndex")
        if type(max_sources) is not int or not 1 <= max_sources <= DEFAULT_MAX_TARGET_CONTEXT_SOURCES:
            raise ValueError(f"max_sources must be between 1 and {DEFAULT_MAX_TARGET_CONTEXT_SOURCES}")
        if (
            type(max_total_source_bytes) is not int
            or not 1 <= max_total_source_bytes <= DEFAULT_MAX_TARGET_CONTEXT_BYTES
        ):
            raise ValueError(
                "max_total_source_bytes must be between 1 and "
                f"{DEFAULT_MAX_TARGET_CONTEXT_BYTES}"
            )
        self._index = index
        self._max_sources = max_sources
        self._max_bytes = max_total_source_bytes

    def resolve(
        self,
        target: TargetIdentity,
        selections: Sequence[TargetContextSourceSelection],
    ) -> TargetContext:
        """Build a bounded context for explicitly selected, exact-revision sources."""
        if not isinstance(target, TargetIdentity):
            raise TypeError("target must be a validated TargetIdentity")
        if isinstance(selections, (str, bytes)) or not isinstance(selections, Sequence):
            raise TypeError("selections must be a sequence of TargetContextSourceSelection values")
        if len(selections) > self._max_sources:
            raise TargetContextResolutionError("source selection count exceeds the configured limit")

        selected_documents: list[IndexedDocument] = []
        seen_document_ids: set[str] = set()
        total_bytes = 0
        for selection in selections:
            if not isinstance(selection, TargetContextSourceSelection):
                raise TypeError("every selection must be a TargetContextSourceSelection")
            if selection.target_id != target.target_id:
                raise TargetContextResolutionError("source selection belongs to a different target ID")
            if selection.document_id in seen_document_ids:
                raise TargetContextResolutionError("source selection contains a duplicate document ID")
            seen_document_ids.add(selection.document_id)
            try:
                document = self._index.get(selection.document_id)
            except DocumentIndexError as error:
                raise TargetContextResolutionError("selected source is not present in the document index") from error
            if document.metadata.revision != selection.expected_revision:
                raise TargetContextResolutionError("selected source revision does not match its revision lock")
            total_bytes += document.size_bytes
            if total_bytes > self._max_bytes:
                raise TargetContextResolutionError("aggregate source bytes exceed the configured limit")
            selected_documents.append(document)

        sources: list[TargetContextSource] = []
        verified_bytes = 0
        for document in selected_documents:
            remaining_bytes = self._max_bytes - verified_bytes
            try:
                content = self._index.read_content(
                    document.document_id,
                    max_bytes=max(1, remaining_bytes),
                )
            except DocumentIndexError as error:
                raise TargetContextResolutionError(
                    "selected source no longer matches its indexed content identity"
                ) from error
            verified_bytes += len(content)
            sources.append(_source_record(document))

        sources.sort(key=lambda item: (item.relative_path, item.revision, item.document_id))
        target_context_identity = TargetContextIdentity(
            target_id=target.target_id,
            kind=target.kind,
            vendor=target.vendor,
            model=target.model,
        )
        fact_provenance = ContextFactProvenance(
            classification="declared",
            asserted_by="caller",
        )
        target_facts = ContextFactLedger.from_facts(
            tuple(
                ContextFact.create(f"target.{name}", value, fact_provenance)
                for name, value in (
                    ("target_id", target_context_identity.target_id),
                    ("kind", target_context_identity.kind),
                    ("vendor", target_context_identity.vendor),
                    ("model", target_context_identity.model),
                )
                if value not in (None, "")
            )
        )
        unknowns = _unknowns(target_context_identity)
        context_id = _context_id(target_context_identity, tuple(sources), target_facts)
        try:
            return TargetContext(
                context_id=context_id,
                target=target_context_identity,
                sources=tuple(sources),
                verified_source_bytes=verified_bytes,
                facts=target_facts,
                unknowns=unknowns,
            )
        except ValidationError as error:
            raise TargetContextResolutionError("resolved context exceeds the output contract bounds") from error


def _context_id(
    target: TargetContextIdentity,
    sources: Sequence[TargetContextSource],
    facts: ContextFactLedger,
) -> str:
    identity_payload = {
        "facts": facts.model_dump(mode="json"),
        "sources": [item.model_dump(mode="json") for item in sources],
        "target": target.model_dump(mode="json"),
    }
    return hashlib.sha256(
        json.dumps(identity_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _source_record(document: IndexedDocument) -> TargetContextSource:
    suffix = PurePosixPath(document.relative_path).suffix.lower().lstrip(".") or "unknown"
    return TargetContextSource(
        document_id=document.document_id,
        content_sha256=document.content_sha256,
        relative_path=document.relative_path,
        format_hint=suffix[:64],
        revision=document.metadata.revision,
        provenance=document.metadata.provenance,
        license_id=document.metadata.license_id,
        size_bytes=document.size_bytes,
    )


def _unknowns(target: TargetContextIdentity) -> tuple[TargetContextUnknown, ...]:
    unknowns = [
        TargetContextUnknown(field=f"target.{field}", reason="not_declared")
        for field, value in (("vendor", target.vendor), ("model", target.model))
        if not value
    ]
    unknowns.extend(
        TargetContextUnknown(field=field, reason="source_content_not_interpreted")
        for field in _UNKNOWN_HARDWARE_FIELDS
    )
    unknowns.append(
        TargetContextUnknown(
            field="source_contents.semantic_facts",
            reason="source_content_not_interpreted",
        )
    )
    return tuple(sorted(unknowns, key=lambda item: item.field))
