"""Host contract tests for bounded local technical-document indexing."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from antness.context import (
    DocumentIndex,
    DocumentNotFoundError,
    DocumentSafetyError,
    DocumentSourceMetadata,
)


def metadata(
    *, revision: str = "rev-1", provenance: str = "workspace:docs", license_id: str = "MIT"
) -> DocumentSourceMetadata:
    return DocumentSourceMetadata(revision=revision, provenance=provenance, license_id=license_id)


def test_index_captures_explicit_metadata_and_content_hash(tmp_path: Path) -> None:
    contents = b"register map reference\n"
    (tmp_path / "reference.md").write_bytes(contents)
    index = DocumentIndex(tmp_path)

    document = index.index("reference.md", metadata=metadata())

    assert document.relative_path == "reference.md"
    assert document.content_sha256 == hashlib.sha256(contents).hexdigest()
    assert document.size_bytes == len(contents)
    assert document.metadata == metadata()
    assert index.get(document.document_id) == document
    assert index.list_documents() == (document,)


def test_index_identity_is_deterministic_and_revisions_remain_distinct(tmp_path: Path) -> None:
    (tmp_path / "manual.pdf").write_bytes(b"pdf bytes are not parsed")
    index = DocumentIndex(tmp_path)

    first = index.index("manual.pdf", metadata=metadata())
    repeated = index.index("manual.pdf", metadata=metadata())
    revision = index.index("manual.pdf", metadata=metadata(revision="rev-2"))

    assert repeated == first
    assert revision.document_id != first.document_id
    assert revision.content_sha256 == first.content_sha256
    assert [item.metadata.revision for item in index.list_documents()] == ["rev-1", "rev-2"]


@pytest.mark.parametrize("path", ["../outside.md", "/absolute.md", "", ".", "a\\b.md", "C:/docs/a.md"])
def test_index_rejects_non_relative_or_nonportable_paths(tmp_path: Path, path: str) -> None:
    index = DocumentIndex(tmp_path)
    with pytest.raises(DocumentSafetyError):
        index.index(path, metadata=metadata())


def test_index_rejects_symlinked_file_and_parent(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "manual.md").write_text("outside", encoding="utf-8")
    index = DocumentIndex(tmp_path)
    try:
        (tmp_path / "linked.md").symlink_to(outside / "manual.md")
        (tmp_path / "linked-dir").symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"symlinks unavailable: {error}")

    with pytest.raises(DocumentSafetyError):
        index.index("linked.md", metadata=metadata())
    with pytest.raises(DocumentSafetyError):
        index.index("linked-dir/manual.md", metadata=metadata())


def test_index_rejects_directories_oversize_and_missing_files(tmp_path: Path) -> None:
    (tmp_path / "directory").mkdir()
    (tmp_path / "large.md").write_bytes(b"1234")
    index = DocumentIndex(tmp_path, max_document_bytes=3)

    with pytest.raises(DocumentSafetyError, match="regular file"):
        index.index("directory", metadata=metadata())
    with pytest.raises(DocumentSafetyError, match="size limit"):
        index.index("large.md", metadata=metadata())
    with pytest.raises(DocumentNotFoundError):
        index.index("missing.md", metadata=metadata())
    with pytest.raises(DocumentNotFoundError):
        index.get("0" * 64)


def test_index_requires_explicit_valid_source_metadata(tmp_path: Path) -> None:
    (tmp_path / "manual.md").write_text("text", encoding="utf-8")
    index = DocumentIndex(tmp_path)

    with pytest.raises(ValidationError):
        DocumentSourceMetadata(revision="", provenance="workspace:docs", license_id="MIT")
    with pytest.raises(ValidationError):
        DocumentSourceMetadata(revision="rev-1", provenance="workspace:docs", license_id="")
    with pytest.raises(TypeError, match="validated DocumentSourceMetadata"):
        index.index(
            "manual.md",
            metadata=cast(
                Any,
                {"revision": "rev-1", "provenance": "workspace", "license_id": "MIT"},
            ),
        )


def test_index_enforces_record_capacity_and_immutable_configuration(tmp_path: Path) -> None:
    (tmp_path / "one.md").write_text("one", encoding="utf-8")
    (tmp_path / "two.md").write_text("two", encoding="utf-8")
    index = DocumentIndex(tmp_path, max_documents=1)
    index.index("one.md", metadata=metadata())
    with pytest.raises(DocumentSafetyError, match="record limit"):
        index.index("two.md", metadata=metadata())
    with pytest.raises(AttributeError, match="immutable"):
        index._max_documents = 2
