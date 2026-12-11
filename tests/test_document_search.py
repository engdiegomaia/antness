"""Host tests for persistent FTS5 storage and stable document associations."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from pathlib import Path

import pytest

from antness.context import (
    DocumentIndex,
    DocumentParser,
    DocumentSearchError,
    DocumentSearchValidationError,
    DocumentSourceMetadata,
    IndexedDocument,
    ParsedDocument,
    SQLiteDocumentSearch,
)
from antness.context.search import DEFAULT_MAX_TEXT_BYTES


def indexed_document(
    tmp_path: Path, name: str = "manual.md", content: bytes = b"SPI controller reference"
) -> tuple[IndexedDocument, ParsedDocument]:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    index = DocumentIndex(tmp_path)
    document = index.index(
        name,
        metadata=DocumentSourceMetadata(
            revision="rev-1", provenance="workspace:docs", license_id="MIT"
        ),
    )
    parsed = DocumentParser(index).parse(document.document_id)
    return document, parsed


def test_search_store_creates_private_fts5_schema_and_isolates_records(tmp_path: Path) -> None:
    database = tmp_path / "state" / "context-search.sqlite3"

    search = SQLiteDocumentSearch(database)

    assert search.path == database
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert "documents" in tables
    assert "document_targets" in tables
    assert "document_search_fts" in tables


def test_upsert_persists_stable_document_identity_and_exact_target_ids(tmp_path: Path) -> None:
    document, parsed = indexed_document(tmp_path)
    database = tmp_path / "search.sqlite3"
    search = SQLiteDocumentSearch(database)

    search.index_document(document, parsed, target_ids=("board-main", "board-rev-b"))
    search.index_document(document, parsed, target_ids=("board-rev-b", "board-main"))

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT document_id, target_id FROM document_targets ORDER BY target_id"
        ).fetchall()
        stored = connection.execute(
            "SELECT text_sha256, parser_id, relative_path FROM documents"
        ).fetchone()
    assert rows == [(document.document_id, "board-main"), (document.document_id, "board-rev-b")]
    assert stored == (parsed.text_sha256, parsed.parser_id, "manual.md")


def test_upsert_rejects_identity_hash_size_and_target_contract_mismatches(tmp_path: Path) -> None:
    document, parsed = indexed_document(tmp_path)
    search = SQLiteDocumentSearch(tmp_path / "search.sqlite3")
    wrong_text = parsed.model_copy(update={"text_sha256": "0" * 64})
    wrong_id = parsed.model_copy(update={"document_id": "f" * 64})
    wrong_size = parsed.model_copy(update={"input_size_bytes": parsed.input_size_bytes + 1})

    with pytest.raises(DocumentSearchValidationError, match="hash"):
        search.index_document(document, wrong_text)
    with pytest.raises(DocumentSearchValidationError, match="identity"):
        search.index_document(document, wrong_id)
    with pytest.raises(DocumentSearchValidationError, match="size"):
        search.index_document(document, wrong_size)
    with pytest.raises(DocumentSearchValidationError, match="stable target ID"):
        search.index_document(document, parsed, target_ids=("bad target",))

    forged = document.model_copy(update={"relative_path": "changed/path.md"})
    with pytest.raises(DocumentSearchValidationError, match="canonical metadata"):
        search.index_document(forged, parsed)


def test_upsert_enforces_text_and_document_count_limits(tmp_path: Path) -> None:
    doc_a, parsed_a = indexed_document(tmp_path, "a.md", b"one")
    doc_b, parsed_b = indexed_document(tmp_path, "b.md", b"two")
    text_limited = SQLiteDocumentSearch(
        tmp_path / "text-limit.sqlite3", max_text_bytes=1
    )
    with pytest.raises(DocumentSearchValidationError, match="text exceeds"):
        text_limited.index_document(doc_a, parsed_a)

    count_limited = SQLiteDocumentSearch(tmp_path / "count-limit.sqlite3", max_documents=1)
    count_limited.index_document(doc_a, parsed_a)
    with pytest.raises(DocumentSearchValidationError, match="document limit"):
        count_limited.index_document(doc_b, parsed_b)

    total_limited = SQLiteDocumentSearch(
        tmp_path / "total-limit.sqlite3", max_total_text_bytes=5
    )
    total_limited.index_document(doc_a, parsed_a)
    with pytest.raises(DocumentSearchValidationError, match="total text limit"):
        total_limited.index_document(doc_b, parsed_b)


def test_upsert_replaces_associations_and_remove_is_idempotent(tmp_path: Path) -> None:
    document, parsed = indexed_document(tmp_path)
    search = SQLiteDocumentSearch(tmp_path / "search.sqlite3")

    search.index_document(document, parsed, target_ids=("board-a", "board-b"))
    search.index_document(document, parsed, target_ids=("board-b",))
    with sqlite3.connect(search.path) as connection:
        targets = connection.execute(
            "SELECT target_id FROM document_targets WHERE document_id = ?", (document.document_id,)
        ).fetchall()

    assert targets == [("board-b",)]
    assert search.remove_document(document.document_id)
    assert search.search("SPI") == ()
    assert not search.remove_document(document.document_id)


def test_search_database_rejects_symlink_and_in_memory_database(tmp_path: Path) -> None:
    real = tmp_path / "real.sqlite3"
    real.touch()
    link = tmp_path / "link.sqlite3"
    link.symlink_to(real)

    with pytest.raises(ValueError, match="persistent"):
        SQLiteDocumentSearch(":memory:")
    with pytest.raises(DocumentSearchError, match="non-symlink"):
        SQLiteDocumentSearch(link)

    hard_link = tmp_path / "hard-link.sqlite3"
    hard_link.hardlink_to(real)
    with pytest.raises(DocumentSearchError, match="hard links"):
        SQLiteDocumentSearch(hard_link)


def test_search_database_rechecks_symlink_and_rejects_writable_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate a shared group; a user-private group is covered separately below.
    monkeypatch.setattr("antness.context.search._is_private_group", lambda _gid: False)
    database = tmp_path / "search.sqlite3"
    search = SQLiteDocumentSearch(database)
    replacement = tmp_path / "replacement.sqlite3"
    replacement.touch()
    database.unlink()
    database.symlink_to(replacement)

    with pytest.raises(DocumentSearchError, match="non-symlink"):
        search.search("content")

    writable_parent = tmp_path / "writable"
    writable_parent.mkdir(mode=0o700)
    mode = stat.S_IMODE(writable_parent.stat().st_mode)
    try:
        writable_parent.chmod(mode | stat.S_IWGRP)
        with pytest.raises(DocumentSearchError, match="group/world writable"):
            SQLiteDocumentSearch(writable_parent / "search.sqlite3")
    finally:
        writable_parent.chmod(mode)

    unsafe_ancestor = tmp_path / "unsafe-ancestor"
    unsafe_ancestor.mkdir(mode=0o700)
    nested = unsafe_ancestor / "private-child"
    nested.mkdir(mode=0o700)
    ancestor_mode = stat.S_IMODE(unsafe_ancestor.stat().st_mode)
    try:
        unsafe_ancestor.chmod(ancestor_mode | stat.S_IWGRP)
        with pytest.raises(DocumentSearchError, match="directory chain"):
            SQLiteDocumentSearch(nested / "search.sqlite3")
    finally:
        unsafe_ancestor.chmod(ancestor_mode)


def test_search_database_accepts_group_writable_user_private_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("antness.context.search._is_private_group", lambda _gid: True)
    parent = tmp_path / "umask-002"
    parent.mkdir(mode=0o700)
    parent.chmod(0o770)

    SQLiteDocumentSearch(parent / "search.sqlite3")

    parent.chmod(0o777)
    with pytest.raises(DocumentSearchError, match="group/world writable"):
        SQLiteDocumentSearch(parent / "other.sqlite3")
    parent.chmod(0o700)


def test_private_group_requires_the_callers_own_group() -> None:
    from antness.context.search import _is_private_group

    assert _is_private_group(os.getegid() + 12345) is False


def test_search_database_rejects_newer_or_incomplete_schema(tmp_path: Path) -> None:
    newer = tmp_path / "newer.sqlite3"
    with sqlite3.connect(newer) as connection:
        connection.execute("PRAGMA user_version = 2")
    with pytest.raises(DocumentSearchError, match="newer than supported"):
        SQLiteDocumentSearch(newer)

    incomplete = tmp_path / "incomplete.sqlite3"
    with sqlite3.connect(incomplete) as connection:
        connection.execute("PRAGMA user_version = 1")
        connection.execute("CREATE TABLE documents(document_id TEXT PRIMARY KEY)")
    with pytest.raises(DocumentSearchError, match="integrity"):
        SQLiteDocumentSearch(incomplete)


def test_search_input_size_hash_baseline_is_independent_of_database_identity(tmp_path: Path) -> None:
    document, parsed = indexed_document(tmp_path)
    search = SQLiteDocumentSearch(tmp_path / "search.sqlite3")
    search.index_document(document, parsed)

    with sqlite3.connect(search.path) as connection:
        values = connection.execute(
            "SELECT content_sha256, text_sha256 FROM documents WHERE document_id = ?",
            (document.document_id,),
        ).fetchone()
    assert values == (document.content_sha256, hashlib.sha256(parsed.text.encode()).hexdigest())
    assert DEFAULT_MAX_TEXT_BYTES == 4 * 1024 * 1024


def test_search_returns_stable_references_and_exact_target_filtered_hits(tmp_path: Path) -> None:
    doc_a, parsed_a = indexed_document(
        tmp_path, "boards/alpha.md", b"SPI controller reset behavior"
    )
    doc_b, parsed_b = indexed_document(
        tmp_path, "boards/beta.md", b"SPI controller clock configuration"
    )
    database = tmp_path / "search.sqlite3"
    search = SQLiteDocumentSearch(database)
    search.index_document(doc_a, parsed_a, target_ids=("board-alpha",))
    search.index_document(doc_b, parsed_b, target_ids=("board-beta",))

    all_hits = search.search("SPI controller")
    alpha_hits = search.search("SPI", target_ids=("board-alpha",))
    prefix_miss = search.search("SPI", target_ids=("board-alpha-rev2",))
    multiple_targets = search.search("SPI", target_ids=("board-alpha", "board-beta"))
    limited_hits = search.search("SPI", limit=1)
    reopened_hits = SQLiteDocumentSearch(database).search("SPI controller")

    assert {hit.document_id for hit in all_hits} == {doc_a.document_id, doc_b.document_id}
    assert all(hit.reference == f"sha256:{hit.document_id}" for hit in all_hits)
    assert all(hit.target_ids for hit in all_hits)
    assert [hit.document_id for hit in alpha_hits] == [doc_a.document_id]
    assert prefix_miss == ()
    assert {hit.document_id for hit in multiple_targets} == {doc_a.document_id, doc_b.document_id}
    assert len(limited_hits) == 1
    assert [(hit.document_id, hit.reference) for hit in reopened_hits] == [
        (hit.document_id, hit.reference) for hit in all_hits
    ]


def test_search_treats_query_as_bounded_literal_terms_not_fts_syntax(tmp_path: Path) -> None:
    document, parsed = indexed_document(
        tmp_path, content=b"SPI AND controller; password=private-value"
    )
    search = SQLiteDocumentSearch(tmp_path / "search.sqlite3")
    search.index_document(document, parsed)

    literal_hits = search.search('SPI "AND" controller')
    credential_hits = search.search("password")

    assert [hit.document_id for hit in literal_hits] == [document.document_id]
    assert [hit.document_id for hit in credential_hits] == [document.document_id]
    assert "private-value" not in credential_hits[0].excerpt
    assert "[REDACTED]" in credential_hits[0].excerpt
    assert search.search("SPI'; DROP TABLE documents; --") == ()
    assert [hit.document_id for hit in search.search("SPI")]


def test_search_bounds_excerpts_with_long_neighboring_tokens(tmp_path: Path) -> None:
    document, parsed = indexed_document(
        tmp_path, content=("x" * 4096 + " SPI controller").encode("utf-8")
    )
    search = SQLiteDocumentSearch(tmp_path / "search.sqlite3")
    search.index_document(document, parsed)

    hits = search.search("SPI controller")

    assert len(hits) == 1
    assert len(hits[0].excerpt) <= 2048


@pytest.mark.parametrize(
    ("query", "kwargs"),
    [
        ("  \n", {}),
        ("x" * 513, {}),
        (" ".join(["word"] * 33), {}),
        ("valid", {"limit": 0}),
        ("valid", {"limit": 101}),
        ("valid", {"target_ids": ("bad target",)}),
        ("valid", {"target_ids": tuple(f"board-{index}" for index in range(129))}),
    ],
)
def test_search_rejects_unbounded_or_invalid_query_controls(
    tmp_path: Path, query: str, kwargs: dict[str, object]
) -> None:
    search = SQLiteDocumentSearch(tmp_path / "search.sqlite3")

    with pytest.raises(DocumentSearchValidationError):
        search.search(query, **kwargs)  # type: ignore[arg-type]
