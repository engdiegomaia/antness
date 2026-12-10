"""Bounded metadata indexing for caller-selected local technical documents."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from threading import RLock
from types import MappingProxyType
from typing import Self

from pydantic import Field, model_validator

from antness.core.models import ContractModel

DEFAULT_MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_DOCUMENTS = 10_000
_CHUNK_SIZE = 1024 * 1024
_METADATA_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,255}$"
_SHA256_PATTERN = r"^[a-f0-9]{64}$"


class DocumentIndexError(ValueError):
    """A document could not be represented or indexed safely."""


class DocumentSafetyError(DocumentIndexError):
    """A selected path or file violates document-index safety limits."""


class DocumentSizeLimitError(DocumentSafetyError):
    """A selected document exceeds a configured byte limit."""


class DocumentNotFoundError(DocumentIndexError):
    """A selected relative document path does not exist under the index root."""


class DocumentIntegrityError(DocumentIndexError):
    """A local file no longer matches its indexed content identity."""


class DocumentSourceMetadata(ContractModel):
    """Caller-declared source details; Antness does not infer licensing or revision."""

    revision: str = Field(min_length=1, max_length=128, pattern=_METADATA_PATTERN)
    provenance: str = Field(min_length=1, max_length=256, pattern=_METADATA_PATTERN)
    license_id: str = Field(min_length=1, max_length=128, pattern=_METADATA_PATTERN)


class IndexedDocument(ContractModel):
    """Immutable content identity and caller-declared document provenance."""

    document_id: str = Field(pattern=_SHA256_PATTERN)
    relative_path: str = Field(min_length=1, max_length=2048)
    content_sha256: str = Field(pattern=_SHA256_PATTERN)
    size_bytes: int = Field(ge=0)
    metadata: DocumentSourceMetadata

    @model_validator(mode="after")
    def validate_relative_path(self) -> Self:
        path = PurePosixPath(self.relative_path)
        if path.is_absolute() or ".." in path.parts or "\\" in self.relative_path:
            raise ValueError("relative_path must stay below the index root")
        return self


class DocumentIndex:
    """In-memory document metadata index rooted in one explicit local directory.

    The index hashes caller-selected regular files but never parses their contents,
    fetches external sources, or persists data. Descriptor-relative no-follow opens
    are used; unsupported platforms fail closed. Parser and search modules consume
    its verified identities without widening its file-access responsibilities.
    """

    __slots__ = ("_lock", "_max_document_bytes", "_max_documents", "_records", "_root")
    _lock: RLock
    _max_document_bytes: int
    _max_documents: int
    _records: Mapping[str, IndexedDocument]
    _root: Path

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("DocumentIndex configuration and state are immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("DocumentIndex configuration and state are immutable")

    def __init__(
        self,
        root: str | Path,
        *,
        max_document_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
        max_documents: int = DEFAULT_MAX_DOCUMENTS,
    ) -> None:
        for name, value in (
            ("max_document_bytes", max_document_bytes),
            ("max_documents", max_documents),
        ):
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        resolved_root = Path(root).resolve(strict=True)
        if not resolved_root.is_dir():
            raise DocumentSafetyError("document index root must be an existing directory")
        object.__setattr__(self, "_root", resolved_root)
        object.__setattr__(self, "_max_document_bytes", max_document_bytes)
        object.__setattr__(self, "_max_documents", max_documents)
        object.__setattr__(self, "_records", MappingProxyType({}))
        object.__setattr__(self, "_lock", RLock())

    def index(self, path: str | Path, *, metadata: DocumentSourceMetadata) -> IndexedDocument:
        """Hash one explicit relative path and register its declared metadata."""
        if not isinstance(metadata, DocumentSourceMetadata):
            raise TypeError("metadata must be a validated DocumentSourceMetadata")
        relative = self._relative_path(path)
        content_sha256, size_bytes = self._hash_file(relative)
        identity = {
            "content_sha256": content_sha256,
            "metadata": metadata.model_dump(mode="json"),
            "relative_path": relative.as_posix(),
            "size_bytes": size_bytes,
        }
        document_id = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        document = IndexedDocument(
            document_id=document_id,
            relative_path=relative.as_posix(),
            content_sha256=content_sha256,
            size_bytes=size_bytes,
            metadata=metadata,
        )
        with self._lock:
            records = dict(self._records)
            existing = records.get(document_id)
            if existing is not None:
                return existing
            if len(records) >= self._max_documents:
                raise DocumentSafetyError("document index has reached its configured record limit")
            records[document_id] = document
            object.__setattr__(self, "_records", MappingProxyType(records))
        return document

    def get(self, document_id: str) -> IndexedDocument:
        """Return one exact indexed record by its deterministic identity."""
        with self._lock:
            document = self._records.get(document_id)
        if document is None:
            raise DocumentNotFoundError("document identity is not present in this index")
        return document

    def read_content(self, document_id: str, *, max_bytes: int | None = None) -> bytes:
        """Read an indexed file only if current bytes still match its recorded hash."""
        if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 1):
            raise ValueError("max_bytes must be a positive integer or None")
        document = self.get(document_id)
        content = self._read_file(Path(document.relative_path), max_bytes=max_bytes)
        if (
            len(content) != document.size_bytes
            or hashlib.sha256(content).hexdigest() != document.content_sha256
        ):
            raise DocumentIntegrityError("document bytes differ from the indexed content identity")
        return content

    def list_documents(self) -> tuple[IndexedDocument, ...]:
        """Return a deterministic snapshot ordered by path, revision, and identity."""
        with self._lock:
            records = tuple(self._records.values())
        return tuple(
            sorted(records, key=lambda item: (item.relative_path, item.metadata.revision, item.document_id))
        )

    @staticmethod
    def _relative_path(path: str | Path) -> Path:
        try:
            raw = os.fspath(path)
        except TypeError as error:
            raise DocumentSafetyError("document path must be text") from error
        if not isinstance(raw, str) or not raw or "\x00" in raw or "\\" in raw or ":" in raw:
            raise DocumentSafetyError("document path must be non-empty portable relative text")
        relative = Path(raw)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise DocumentSafetyError("document path must stay below the index root")
        return Path(PurePosixPath(*relative.parts).as_posix())

    def _hash_file(self, relative: Path) -> tuple[str, int]:
        descriptor = self._open_file(relative)
        try:
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode):
                raise DocumentSafetyError("indexed document must be a regular file")
            if before.st_size > self._max_document_bytes:
                raise DocumentSizeLimitError("document exceeds the configured size limit")
            os.lseek(descriptor, 0, os.SEEK_SET)
            digest = hashlib.sha256()
            size = 0
            while chunk := os.read(descriptor, _CHUNK_SIZE):
                size += len(chunk)
                if size > self._max_document_bytes:
                    raise DocumentSizeLimitError("document exceeds the configured size limit")
                digest.update(chunk)
            after = os.fstat(descriptor)
            identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            if identity_before != identity_after or size != after.st_size:
                raise DocumentSafetyError("document changed while it was being hashed")
            return digest.hexdigest(), size
        finally:
            os.close(descriptor)

    def _read_file(self, relative: Path, *, max_bytes: int | None = None) -> bytes:
        descriptor = self._open_file(relative)
        try:
            read_limit = self._max_document_bytes if max_bytes is None else min(
                self._max_document_bytes, max_bytes
            )
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode):
                raise DocumentSafetyError("indexed document must be a regular file")
            if before.st_size > read_limit:
                raise DocumentSizeLimitError("document exceeds the configured read size limit")
            os.lseek(descriptor, 0, os.SEEK_SET)
            chunks: list[bytes] = []
            size = 0
            while chunk := os.read(descriptor, _CHUNK_SIZE):
                size += len(chunk)
                if size > read_limit:
                    raise DocumentSizeLimitError("document exceeds the configured read size limit")
                chunks.append(chunk)
            after = os.fstat(descriptor)
            identity_before = (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            )
            identity_after = (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            )
            if identity_before != identity_after or size != after.st_size:
                raise DocumentIntegrityError("document changed while it was being read")
            return b"".join(chunks)
        finally:
            os.close(descriptor)

    def _open_file(self, relative: Path) -> int:
        no_follow = getattr(os, "O_NOFOLLOW", 0)
        directory_flag = getattr(os, "O_DIRECTORY", 0)
        if not no_follow or not directory_flag or os.open not in os.supports_dir_fd:
            raise DocumentSafetyError("safe descriptor-relative document access is unavailable on this platform")
        directory_fd: int | None = None
        file_fd: int | None = None
        try:
            directory_fd = os.open(self._root, os.O_RDONLY | directory_flag | no_follow)
            for component in relative.parts[:-1]:
                next_fd = os.open(
                    component,
                    os.O_RDONLY | directory_flag | no_follow,
                    dir_fd=directory_fd,
                )
                os.close(directory_fd)
                directory_fd = next_fd
            file_fd = os.open(
                relative.parts[-1],
                os.O_RDONLY | no_follow | getattr(os, "O_NONBLOCK", 0),
                dir_fd=directory_fd,
            )
            result = file_fd
            file_fd = None
            return result
        except FileNotFoundError as error:
            raise DocumentNotFoundError(f"document {relative.as_posix()!r} does not exist") from error
        except DocumentIndexError:
            raise
        except OSError as error:
            raise DocumentSafetyError(f"cannot safely read document {relative.as_posix()!r}: {error}") from error
        finally:
            if file_fd is not None:
                os.close(file_fd)
            if directory_fd is not None:
                os.close(directory_fd)
