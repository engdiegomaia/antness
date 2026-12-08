"""Host contract tests for bounded context fact provenance."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from antness.context import ContextFact, ContextFactLedger, ContextFactProvenance
from antness.context.provenance import _validate_fact_ledger

SOURCE_ID = "a" * 64
SOURCE_HASH = "b" * 64
OBSERVED_AT = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def test_fact_ledger_distinguishes_all_provenance_classes() -> None:
    declared = ContextFact.create(
        "target.kind",
        "board",
        ContextFactProvenance(classification="declared", asserted_by="caller"),
    )
    parsed = ContextFact.create(
        "hardware.soc",
        "example-soc",
        ContextFactProvenance(
            classification="parsed",
            source_document_id=SOURCE_ID,
            source_content_sha256=SOURCE_HASH,
            parser_id="device-tree-v1",
        ),
    )
    observed = ContextFact.create(
        "target.temperature_c",
        42.5,
        ContextFactProvenance(
            classification="observed",
            observation_id="observation-7",
            observed_at=OBSERVED_AT,
        ),
    )
    inferred = ContextFact.create(
        "hardware.family",
        "example-family",
        ContextFactProvenance(
            classification="inferred",
            derivation="Mapped the parsed SoC identifier through a caller-provided catalog.",
            basis_fact_ids=(parsed.fact_id,),
        ),
    )
    unverified = ContextFact.create(
        "boot.chain",
        ["rom", "bootloader", "kernel"],
        ContextFactProvenance(
            classification="unverified",
            source_document_id=SOURCE_ID,
            source_content_sha256=SOURCE_HASH,
            limitations="The document was indexed but not reviewed against a device observation.",
        ),
    )

    ledger = ContextFactLedger.from_facts((unverified, inferred, observed, parsed, declared))

    assert [fact.fact_id for fact in ledger.facts] == sorted(fact.fact_id for fact in ledger.facts)
    assert {fact.provenance.classification for fact in ledger.facts} == {
        "declared",
        "parsed",
        "observed",
        "inferred",
        "unverified",
    }
    assert ledger.facts == ContextFactLedger.from_facts(tuple(reversed(ledger.facts))).facts
    assert ContextFact.model_validate_json(parsed.model_dump_json()) == parsed


@pytest.mark.parametrize(
    "values",
    [
        {"classification": "declared"},
        {"classification": "parsed", "parser_id": "svd-v1"},
        {"classification": "observed", "observation_id": "obs-1"},
        {"classification": "inferred", "derivation": "computed"},
        {"classification": "unverified"},
        {
            "classification": "parsed",
            "source_document_id": SOURCE_ID,
            "parser_id": "svd-v1",
        },
    ],
)
def test_provenance_rejects_incomplete_or_inconsistent_records(values: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ContextFactProvenance.model_validate(values)


def test_fact_values_are_canonical_hashed_and_bounded() -> None:
    provenance = ContextFactProvenance(classification="declared", asserted_by="config")
    fact = ContextFact.create("hardware.memory_bytes", {"ram": 1024, "flash": 4096}, provenance)

    assert fact.value_json == '{"flash":4096,"ram":1024}'
    assert ContextFact.create(
        "hardware.memory_bytes", {"flash": 4096, "ram": 1024}, provenance
    ).fact_id == fact.fact_id
    with pytest.raises(ValueError, match="JSON encoding"):
        ContextFact.model_validate(
            {
                **fact.model_dump(),
                "value_json": '{ "flash":4096,"ram":1024}',
            }
        )
    with pytest.raises(ValueError, match="finite"):
        ContextFact.create("measurement.value", float("nan"), provenance)
    with pytest.raises(ValueError, match="byte limit"):
        ContextFact.create("notes.value", "x" * 20_000, provenance)


def test_inferred_facts_require_closed_acyclic_ledger_references() -> None:
    source = ContextFact.create(
        "hardware.soc",
        "example-soc",
        ContextFactProvenance(
            classification="parsed",
            source_document_id=SOURCE_ID,
            source_content_sha256=SOURCE_HASH,
            parser_id="device-tree-v1",
        ),
    )
    derived = ContextFact.create(
        "hardware.family",
        "example-family",
        ContextFactProvenance(
            classification="inferred",
            derivation="map SoC to family",
            basis_fact_ids=(source.fact_id,),
        ),
    )

    assert len(ContextFactLedger.from_facts((derived, source)).facts) == 2
    with pytest.raises(ValueError, match="outside this ledger"):
        ContextFactLedger.from_facts((derived,))
    with pytest.raises(ValueError, match="pattern"):
        ContextFactProvenance(
            classification="inferred",
            derivation="invalid basis identifier",
            basis_fact_ids=("not-a-fact-id",),
        )

    cycle_a = ContextFact.model_construct(
        fact_id="1" * 64,
        field_path="test.a",
        value_json="null",
        value_sha256="2" * 64,
        provenance=ContextFactProvenance(
            classification="inferred",
            derivation="cycle fixture",
            basis_fact_ids=("3" * 64,),
        ),
    )
    cycle_b = ContextFact.model_construct(
        fact_id="3" * 64,
        field_path="test.b",
        value_json="null",
        value_sha256="2" * 64,
        provenance=ContextFactProvenance(
            classification="inferred",
            derivation="cycle fixture",
            basis_fact_ids=("1" * 64,),
        ),
    )
    with pytest.raises(ValueError, match="cycle"):
        _validate_fact_ledger(tuple(sorted((cycle_a, cycle_b), key=lambda item: item.fact_id)))


def test_fact_value_depth_and_node_count_are_bounded() -> None:
    provenance = ContextFactProvenance(classification="declared", asserted_by="caller")
    nested: object = "leaf"
    for _ in range(10):
        nested = [nested]
    with pytest.raises(ValueError, match="nesting depth"):
        ContextFact.create("test.deep", nested, provenance)
    with pytest.raises(ValueError, match="too many"):
        ContextFact.create("test.wide", [0] * 600, provenance)


def test_fact_ledger_aggregate_limit_includes_provenance_metadata() -> None:
    facts = tuple(
        ContextFact.create(
            f"test.fact_{index}",
            index,
            ContextFactProvenance(
                classification="unverified",
                limitations="x" * 2048,
            ),
        )
        for index in range(512)
    )

    with pytest.raises(ValueError, match="aggregate serialized byte limit"):
        ContextFactLedger.from_facts(facts)


def test_fact_ledger_checks_count_before_iterating_oversized_sequence() -> None:
    class OversizedFacts(list[ContextFact]):
        def __len__(self) -> int:
            return 513

        def __iter__(self) -> Iterator[ContextFact]:
            raise AssertionError("oversized facts must be rejected before iteration")

    oversized = OversizedFacts()

    with pytest.raises(ValueError, match="fact count limit"):
        ContextFactLedger.from_facts(oversized)
