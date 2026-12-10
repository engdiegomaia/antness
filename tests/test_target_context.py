"""Host contract tests for bounded target-context resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from antness.context import (
    ContextFact,
    ContextFactLedger,
    ContextFactProvenance,
    DocumentIndex,
    DocumentSourceMetadata,
    TargetContextResolutionError,
    TargetContextResolver,
    TargetContextSourceSelection,
)
from antness.core.models import TargetIdentity


def make_index(
    tmp_path: Path, files: tuple[tuple[str, bytes, str], ...]
) -> tuple[DocumentIndex, tuple[TargetContextSourceSelection, ...]]:
    index = DocumentIndex(tmp_path)
    selections: list[TargetContextSourceSelection] = []
    for filename, content, revision in files:
        (tmp_path / filename).write_bytes(content)
        document = index.index(
            filename,
            metadata=DocumentSourceMetadata(
                revision=revision,
                provenance=f"workspace:{filename}",
                license_id="MIT",
            ),
        )
        selections.append(
            TargetContextSourceSelection(
                target_id="board-1",
                document_id=document.document_id,
                expected_revision=revision,
            )
        )
    return index, tuple(selections)


def target() -> TargetIdentity:
    return TargetIdentity(
        target_id="board-1",
        kind="board",
        vendor="Example",
        model="Board A",
        serial_number="SERIAL-DO-NOT-EXPOSE",
    )


def test_resolver_builds_deterministic_revision_locked_context_without_serial(
    tmp_path: Path,
) -> None:
    index, selections = make_index(
        tmp_path,
        (
            ("board.dtb", b"declared-tree", "board-r3"),
            ("controller.svd", b"declared-registers", "chip-r8"),
        ),
    )
    resolver = TargetContextResolver(index)

    first = resolver.resolve(target(), selections)
    second = resolver.resolve(target(), tuple(reversed(selections)))

    assert first.context_id == second.context_id
    assert first.target.target_id == "board-1"
    assert first.target.vendor == "Example"
    assert "serial_number" not in first.target.model_dump()
    assert "SERIAL-DO-NOT-EXPOSE" not in first.model_dump_json()
    assert first.verified_source_bytes == len(b"declared-tree") + len(b"declared-registers")
    assert [source.relative_path for source in first.sources] == ["board.dtb", "controller.svd"]
    assert [source.revision for source in first.sources] == ["board-r3", "chip-r8"]
    assert first.revision_policy == "exact_declared_revision"
    assert {fact.field_path for fact in first.facts.facts} == {
        "target.kind",
        "target.model",
        "target.target_id",
        "target.vendor",
    }
    assert all(fact.provenance.classification == "declared" for fact in first.facts.facts)
    assert all(fact.provenance.asserted_by == "caller" for fact in first.facts.facts)
    assert any(
        item.field == "hardware.soc" and item.reason == "source_content_not_interpreted"
        for item in first.unknowns
    )


def test_resolver_reports_missing_target_identity_as_unknown(tmp_path: Path) -> None:
    index = DocumentIndex(tmp_path)
    anonymous = TargetIdentity(target_id="board-unknown", kind="board")

    result = TargetContextResolver(index).resolve(anonymous, ())

    assert {item.field for item in result.unknowns} >= {"target.vendor", "target.model"}
    assert result.sources == ()
    assert result.verified_source_bytes == 0


def test_resolver_rejects_target_revision_and_duplicate_mismatches(tmp_path: Path) -> None:
    index, selections = make_index(tmp_path, (("board.dtb", b"tree", "board-r3"),))
    resolver = TargetContextResolver(index)
    source = selections[0]

    with pytest.raises(TargetContextResolutionError, match="different target"):
        resolver.resolve(
            target(),
            (source.model_copy(update={"target_id": "other-board"}),),
        )
    with pytest.raises(TargetContextResolutionError, match="revision lock"):
        resolver.resolve(
            target(),
            (source.model_copy(update={"expected_revision": "board-r2"}),),
        )
    with pytest.raises(TargetContextResolutionError, match="duplicate document"):
        resolver.resolve(target(), (source, source))


def test_resolver_rejects_modified_indexed_bytes(tmp_path: Path) -> None:
    index, selections = make_index(tmp_path, (("board.dtb", b"tree", "board-r3"),))
    (tmp_path / "board.dtb").write_bytes(b"changed")

    with pytest.raises(TargetContextResolutionError, match="indexed content identity"):
        TargetContextResolver(index).resolve(target(), selections)


def test_resolver_enforces_source_and_aggregate_byte_budgets(tmp_path: Path) -> None:
    index, selections = make_index(
        tmp_path,
        (("first.txt", b"1234", "r1"), ("second.txt", b"5678", "r2")),
    )

    with pytest.raises(TargetContextResolutionError, match="selection count"):
        TargetContextResolver(index, max_sources=1).resolve(target(), selections)
    with pytest.raises(TargetContextResolutionError, match="aggregate source bytes"):
        TargetContextResolver(index, max_total_source_bytes=7).resolve(target(), selections)
    with pytest.raises(ValueError, match="max_total_source_bytes"):
        TargetContextResolver(index, max_total_source_bytes=0)


def test_resolver_requires_explicit_selection_contracts(tmp_path: Path) -> None:
    index = DocumentIndex(tmp_path)
    resolver = TargetContextResolver(index)

    with pytest.raises(TypeError, match="sequence"):
        resolver.resolve(target(), "not-a-selection-list")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="TargetContextSourceSelection"):
        resolver.resolve(target(), (object(),))  # type: ignore[arg-type]


def test_context_rejects_fact_provenance_outside_selected_source_identity(tmp_path: Path) -> None:
    index, selections = make_index(tmp_path, (("board.dtb", b"tree", "board-r3"),))
    context = TargetContextResolver(index).resolve(target(), selections)
    parsed_fact = ContextFact.create(
        "hardware.soc",
        "example-soc",
        ContextFactProvenance(
            classification="parsed",
            source_document_id=context.sources[0].document_id,
            source_content_sha256="f" * 64,
            parser_id="device-tree-v1",
        ),
    )

    with pytest.raises(ValueError, match="content hash differs"):
        type(context).model_validate(
            {
                **context.model_dump(mode="python"),
                "facts": ContextFactLedger.from_facts((parsed_fact,)),
            }
        )

    unselected_fact = ContextFact.create(
        "hardware.soc",
        "other-soc",
        ContextFactProvenance(
            classification="parsed",
            source_document_id="e" * 64,
            source_content_sha256="f" * 64,
            parser_id="device-tree-v1",
        ),
    )
    with pytest.raises(ValueError, match="outside this target context"):
        type(context).model_validate(
            {
                **context.model_dump(mode="python"),
                "facts": ContextFactLedger.from_facts((unselected_fact,)),
            }
        )


def test_context_identity_binds_target_facts_and_full_fact_ledger(tmp_path: Path) -> None:
    index, selections = make_index(tmp_path, ())
    context = TargetContextResolver(index).resolve(target(), selections)
    declared = ContextFactProvenance(classification="declared", asserted_by="caller")
    conflicting_target_fact = ContextFact.create("target.vendor", "Other Vendor", declared)

    with pytest.raises(ValueError, match="differs from the selected target"):
        type(context).model_validate(
            {
                **context.model_dump(mode="python"),
                "facts": ContextFactLedger.from_facts(
                    tuple(
                        fact
                        for fact in context.facts.facts
                        if fact.field_path != "target.vendor"
                    )
                    + (conflicting_target_fact,)
                ),
            }
        )

    additional_fact = ContextFact.create("hardware.soc", "example-soc", declared)
    with pytest.raises(ValueError, match="context ID does not match"):
        type(context).model_validate(
            {
                **context.model_dump(mode="python"),
                "facts": ContextFactLedger.from_facts(
                    (*context.facts.facts, additional_fact)
                ),
            }
        )
