"""Bounded provenance records for hardware-context facts."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from antness.core.models import ContractModel

DEFAULT_MAX_CONTEXT_FACTS = 512
DEFAULT_MAX_CONTEXT_FACT_BYTES = 16 * 1024
DEFAULT_MAX_CONTEXT_LEDGER_BYTES = 1024 * 1024
_SHA256_PATTERN = r"^[a-f0-9]{64}$"
_IDENTIFIER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_FACT_PATH_PATTERN = r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$"


class ContextFactProvenance(ContractModel):
    """Declared origin and limits for one context claim.

    These fields describe caller-reported provenance. They do not attest that a
    parser, observer, or derivation actually ran.
    """

    classification: Literal["declared", "parsed", "observed", "inferred", "unverified"]
    asserted_by: str | None = Field(default=None, min_length=1, max_length=128)
    source_document_id: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    source_content_sha256: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    parser_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    observation_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    observed_at: AwareDatetime | None = None
    derivation: str | None = Field(default=None, min_length=1, max_length=2048)
    basis_fact_ids: tuple[Annotated[str, Field(pattern=_SHA256_PATTERN)], ...] = Field(
        default=(), max_length=32
    )
    limitations: str | None = Field(default=None, min_length=1, max_length=2048)

    @model_validator(mode="after")
    def validate_classification(self) -> Self:
        has_document = self.source_document_id is not None
        has_hash = self.source_content_sha256 is not None
        if has_document != has_hash:
            raise ValueError("source document ID and content hash must be supplied together")
        if self.parser_id is not None and not has_document:
            raise ValueError("parser provenance requires a source document ID and content hash")
        if len(set(self.basis_fact_ids)) != len(self.basis_fact_ids):
            raise ValueError("basis fact IDs must be unique")

        if self.classification == "declared":
            if self.asserted_by is None:
                raise ValueError("declared facts require asserted_by")
            if any((self.parser_id, self.observation_id, self.observed_at, self.derivation)) or self.basis_fact_ids:
                raise ValueError("declared facts cannot include observation or inference metadata")
        elif self.classification == "parsed":
            if not (has_document and self.parser_id):
                raise ValueError("parsed facts require source identity and parser ID")
            if any((self.asserted_by, self.observation_id, self.observed_at, self.derivation)) or self.basis_fact_ids:
                raise ValueError("parsed facts cannot include declaration, observation, or inference metadata")
        elif self.classification == "observed":
            if self.observation_id is None or self.observed_at is None:
                raise ValueError("observed facts require observation ID and timestamp")
            if any((self.asserted_by, self.derivation)) or self.basis_fact_ids:
                raise ValueError("observed facts cannot include declaration or inference metadata")
        elif self.classification == "inferred":
            if self.derivation is None or not self.basis_fact_ids:
                raise ValueError("inferred facts require a derivation and basis fact IDs")
            if any((self.asserted_by, self.observation_id, self.observed_at, self.parser_id)):
                raise ValueError("inferred facts cannot include direct declaration, parser, or observation metadata")
        elif self.classification == "unverified" and self.limitations is None:
            raise ValueError("unverified facts require a limitations description")
        return self


class ContextFact(ContractModel):
    """One bounded fact value with deterministic identity and explicit provenance."""

    fact_id: str = Field(pattern=_SHA256_PATTERN)
    field_path: str = Field(min_length=1, max_length=256, pattern=_FACT_PATH_PATTERN)
    value_json: str = Field(min_length=1, max_length=DEFAULT_MAX_CONTEXT_FACT_BYTES)
    value_sha256: str = Field(pattern=_SHA256_PATTERN)
    provenance: ContextFactProvenance

    @classmethod
    def create(cls, field_path: str, value: object, provenance: ContextFactProvenance) -> Self:
        """Create a fact from a JSON-compatible value with canonical serialization."""
        if not isinstance(provenance, ContextFactProvenance):
            raise TypeError("provenance must be a validated ContextFactProvenance")
        _validate_json_value(value)
        try:
            encoded = json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError) as error:
            raise ValueError("fact value must be finite JSON data") from error
        encoded_size = len(encoded.encode("utf-8"))
        if encoded_size > DEFAULT_MAX_CONTEXT_FACT_BYTES:
            raise ValueError("fact value exceeds the configured byte limit")
        value_sha256 = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        fact_id = _fact_id(field_path, value_sha256, provenance)
        return cls(
            fact_id=fact_id,
            field_path=field_path,
            value_json=encoded,
            value_sha256=value_sha256,
            provenance=provenance,
        )

    @model_validator(mode="after")
    def validate_canonical_value_and_identity(self) -> Self:
        if len(self.value_json.encode("utf-8")) > DEFAULT_MAX_CONTEXT_FACT_BYTES:
            raise ValueError("fact value exceeds the configured byte limit")
        try:
            decoded = json.loads(self.value_json, parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, RecursionError, ValueError) as error:
            raise ValueError("fact value_json must contain valid finite JSON") from error
        _validate_json_value(decoded)
        encoded = json.dumps(
            decoded,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        if encoded != self.value_json:
            raise ValueError("fact value_json must use canonical JSON encoding")
        if hashlib.sha256(encoded.encode("utf-8")).hexdigest() != self.value_sha256:
            raise ValueError("fact value hash does not match its canonical value")
        if _fact_id(self.field_path, self.value_sha256, self.provenance) != self.fact_id:
            raise ValueError("fact ID does not match its canonical claim identity")
        return self


class ContextFactLedger(ContractModel):
    """Deterministic, bounded set of context facts with closed inference references."""

    facts: tuple[ContextFact, ...] = Field(default=(), max_length=DEFAULT_MAX_CONTEXT_FACTS)

    @classmethod
    def from_facts(cls, facts: Sequence[ContextFact]) -> Self:
        """Build a canonical ledger, sorting facts by their deterministic IDs."""
        if isinstance(facts, (str, bytes)) or not isinstance(facts, Sequence):
            raise TypeError("facts must be a sequence of ContextFact values")
        if len(facts) > DEFAULT_MAX_CONTEXT_FACTS:
            raise ValueError("fact ledger exceeds the configured fact count limit")
        if any(not isinstance(fact, ContextFact) for fact in facts):
            raise TypeError("every ledger entry must be a ContextFact")
        return cls(facts=tuple(sorted(facts, key=lambda fact: fact.fact_id)))

    @model_validator(mode="after")
    def validate_bounded_closed_graph(self) -> Self:
        _validate_fact_ledger(self.facts)
        return self


def _fact_id(field_path: str, value_sha256: str, provenance: ContextFactProvenance) -> str:
    payload = {
        "field_path": field_path,
        "provenance": provenance.model_dump(mode="json"),
        "value_sha256": value_sha256,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _validate_fact_ledger(facts: tuple[ContextFact, ...]) -> None:
    total_bytes = sum(
        len(
            json.dumps(
                fact.model_dump(mode="json"),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        for fact in facts
    )
    if total_bytes > DEFAULT_MAX_CONTEXT_LEDGER_BYTES:
        raise ValueError("fact ledger exceeds the aggregate serialized byte limit")
    fact_by_id = {fact.fact_id: fact for fact in facts}
    if len(fact_by_id) != len(facts):
        raise ValueError("fact ledger contains duplicate fact IDs")
    if tuple(sorted(fact_by_id)) != tuple(fact.fact_id for fact in facts):
        raise ValueError("fact ledger entries must be sorted by fact ID")

    graph: dict[str, tuple[str, ...]] = {}
    for fact in facts:
        if fact.provenance.classification != "inferred":
            continue
        missing = set(fact.provenance.basis_fact_ids) - fact_by_id.keys()
        if missing:
            raise ValueError("inferred fact references a fact outside this ledger")
        graph[fact.fact_id] = fact.provenance.basis_fact_ids

    visit_state: dict[str, int] = {}

    def visit(fact_id: str) -> None:
        state = visit_state.get(fact_id, 0)
        if state == 1:
            raise ValueError("inferred fact references contain a cycle")
        if state == 2:
            return
        visit_state[fact_id] = 1
        for basis_id in graph.get(fact_id, ()):
            visit(basis_id)
        visit_state[fact_id] = 2

    for fact_id in graph:
        visit(fact_id)


def _validate_json_value(value: Any, *, max_depth: int = 8, max_nodes: int = 512) -> None:
    nodes = 0

    def visit(item: Any, depth: int) -> None:
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("fact value contains too many JSON values")
        if depth > max_depth:
            raise ValueError("fact value exceeds the maximum JSON nesting depth")
        if item is None or type(item) in (str, int, bool):
            return
        if type(item) is float:
            if not math.isfinite(item):
                raise ValueError("fact value numbers must be finite")
            return
        if isinstance(item, (list, tuple)):
            for child in item:
                visit(child, depth + 1)
            return
        if isinstance(item, Mapping):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise TypeError("fact value object keys must be strings")
                visit(key, depth + 1)
                visit(child, depth + 1)
            return
        raise ValueError("fact values must contain only JSON-compatible data")

    visit(value, 0)


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON number is not supported: {value}")
