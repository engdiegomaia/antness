"""Persistent local FTS5 search over parsed, hash-identified documents."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from antness.context.documents import IndexedDocument
from antness.context.parsers import ParsedDocument
from antness.core.models import ContractModel
from antness.runtime.process import redact_text

SCHEMA_VERSION = 1
DEFAULT_MAX_DOCUMENTS = 10_000
DEFAULT_MAX_TEXT_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_TOTAL_TEXT_BYTES = 256 * 1024 * 1024
DEFAULT_BUSY_TIMEOUT_MS = 5_000
DEFAULT_MAX_QUERY_BYTES = 512
MAX_QUERY_TERMS = 32
DEFAULT_MAX_RESULTS = 20
MAX_RESULTS = 100
_SHA256_PATTERN = r"^[a-f0-9]{64}$"
_TARGET_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


def _is_private_group(gid: int) -> bool:
    """Return True when ``gid`` is the caller's own group and nobody else belongs to it.

    On systems with user-private groups the default umask is 002, so every directory a
    user creates is group-writable. That grants nothing to anyone else only when the group
    is the caller's effective group, has no supplementary members, and is no other
    account's primary group.
    """
    if gid != os.getegid():
        return False
    try:
        import grp
        import pwd

        if grp.getgrgid(gid).gr_mem:
            return False
        return not any(
            entry.pw_gid == gid and entry.pw_uid != os.geteuid() for entry in pwd.getpwall()
        )
    except (ImportError, KeyError, OSError):
        return False


class DocumentSearchError(RuntimeError):
    """Persistent document search could not safely complete."""


class DocumentSearchVersionError(DocumentSearchError):
    """The search database schema is newer or has no supported migration."""


class DocumentSearchUnavailableError(DocumentSearchError):
    """SQLite was built without the required FTS5 module."""


class DocumentSearchValidationError(DocumentSearchError):
    """A document, query, or filter violates the bounded search contract."""


class SearchResult(ContractModel):
    """One deterministic search hit tied to a stable content-derived reference."""

    document_id: str = Field(pattern=_SHA256_PATTERN)
    reference: str = Field(min_length=1, max_length=96)
    relative_path: str = Field(min_length=1, max_length=2048)
    content_sha256: str = Field(pattern=_SHA256_PATTERN)
    text_sha256: str = Field(pattern=_SHA256_PATTERN)
    parser_id: str = Field(min_length=1, max_length=128)
    media_type: str = Field(min_length=1, max_length=64)
    revision: str = Field(min_length=1, max_length=128)
    provenance: str = Field(min_length=1, max_length=256)
    license_id: str = Field(min_length=1, max_length=128)
    target_ids: tuple[str, ...]
    excerpt: str = Field(max_length=2048)
    score: float

    @model_validator(mode="after")
    def validate_stable_reference(self) -> Self:
        if self.reference != f"sha256:{self.document_id}":
            raise ValueError("reference must be derived from document_id")
        return self


class SQLiteDocumentSearch:
    """Store bounded parsed text in a dedicated local FTS5 database.

    This database is isolated from EvidenceStore operation records. It never reads
    source files itself: callers must provide a parsed record tied to an indexed
    document and explicit stable target IDs when a document applies to targets.
    """

    __slots__ = (
        "_busy_timeout_ms",
        "_max_documents",
        "_max_text_bytes",
        "_max_total_text_bytes",
        "_path",
    )

    def __init__(
        self,
        path: str | Path,
        *,
        max_documents: int = DEFAULT_MAX_DOCUMENTS,
        max_text_bytes: int = DEFAULT_MAX_TEXT_BYTES,
        max_total_text_bytes: int = DEFAULT_MAX_TOTAL_TEXT_BYTES,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        if not isinstance(path, (str, Path)) or not str(path) or str(path) == ":memory:":
            raise ValueError("search requires an explicit persistent database path")
        for name, value, maximum in (
            ("max_documents", max_documents, DEFAULT_MAX_DOCUMENTS),
            ("max_text_bytes", max_text_bytes, DEFAULT_MAX_TEXT_BYTES),
            ("max_total_text_bytes", max_total_text_bytes, 1024 * 1024 * 1024),
            ("busy_timeout_ms", busy_timeout_ms, 60_000),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be between 1 and {maximum}")
        self._path = Path(path).expanduser().absolute()
        self._max_documents = max_documents
        self._max_text_bytes = max_text_bytes
        self._max_total_text_bytes = max_total_text_bytes
        self._busy_timeout_ms = busy_timeout_ms
        try:
            self._prepare_database_file()
            with closing(self._connect()) as connection:
                self._migrate(connection)
                self._check_integrity(connection)
        except DocumentSearchError:
            raise
        except sqlite3.DatabaseError as error:
            if "fts5" in str(error).lower() or "no such module" in str(error).lower():
                raise DocumentSearchUnavailableError(
                    "SQLite FTS5 is required for local document search"
                ) from error
            raise DocumentSearchError(f"search database could not be opened safely: {error}") from error
        except OSError as error:
            raise DocumentSearchError(f"search database is unavailable: {error}") from error

    @property
    def path(self) -> Path:
        """Return the explicit local database path."""
        return self._path

    def index_document(
        self,
        document: IndexedDocument,
        parsed: ParsedDocument,
        *,
        target_ids: Sequence[str] = (),
    ) -> None:
        """Atomically upsert parser output and replace its exact target associations."""
        if not isinstance(document, IndexedDocument):
            raise TypeError("document must be a validated IndexedDocument")
        if not isinstance(parsed, ParsedDocument):
            raise TypeError("parsed must be a validated ParsedDocument")
        identity = {
            "content_sha256": document.content_sha256,
            "metadata": document.metadata.model_dump(mode="json"),
            "relative_path": document.relative_path,
            "size_bytes": document.size_bytes,
        }
        expected_document_id = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if document.document_id != expected_document_id:
            raise DocumentSearchValidationError("document identity does not match its canonical metadata")
        if parsed.document_id != document.document_id:
            raise DocumentSearchValidationError("parsed document identity does not match its index record")
        if parsed.input_size_bytes != document.size_bytes:
            raise DocumentSearchValidationError("parsed input size does not match its index record")
        encoded_text = parsed.text.encode("utf-8")
        if len(encoded_text) > self._max_text_bytes:
            raise DocumentSearchValidationError("parsed text exceeds the configured search size limit")
        if hashlib.sha256(encoded_text).hexdigest() != parsed.text_sha256:
            raise DocumentSearchValidationError("parsed text does not match its recorded hash")
        normalized_targets = self._validate_targets(target_ids)

        with closing(self._connect()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                exists = connection.execute(
                    "SELECT text_size_bytes FROM documents WHERE document_id = ?",
                    (document.document_id,),
                ).fetchone()
                previous_text_size = int(exists["text_size_bytes"]) if exists is not None else 0
                if exists is None:
                    count = int(connection.execute("SELECT count(*) FROM documents").fetchone()[0])
                    if count >= self._max_documents:
                        raise DocumentSearchValidationError(
                            "search database has reached its configured document limit"
                        )
                current_text_size = int(
                    connection.execute("SELECT coalesce(sum(text_size_bytes), 0) FROM documents")
                    .fetchone()[0]
                )
                if current_text_size - previous_text_size + len(encoded_text) > self._max_total_text_bytes:
                    raise DocumentSearchValidationError(
                        "search database has reached its configured total text limit"
                    )
                connection.execute(
                    "DELETE FROM document_search_fts WHERE document_id = ?",
                    (document.document_id,),
                )
                connection.execute(
                    """INSERT INTO documents(
                         document_id, relative_path, content_sha256, text_sha256, parser_id,
                         media_type, revision, provenance, license_id, text_size_bytes
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(document_id) DO UPDATE SET
                         relative_path=excluded.relative_path,
                         content_sha256=excluded.content_sha256,
                         text_sha256=excluded.text_sha256,
                         parser_id=excluded.parser_id,
                         media_type=excluded.media_type,
                         revision=excluded.revision,
                         provenance=excluded.provenance,
                         license_id=excluded.license_id,
                         text_size_bytes=excluded.text_size_bytes""",
                    (
                        document.document_id,
                        document.relative_path,
                        document.content_sha256,
                        parsed.text_sha256,
                        parsed.parser_id,
                        parsed.media_type,
                        document.metadata.revision,
                        document.metadata.provenance,
                        document.metadata.license_id,
                        len(encoded_text),
                    ),
                )
                connection.execute(
                    """INSERT INTO document_search_fts(document_id, relative_path, text)
                       VALUES (?, ?, ?)""",
                    (document.document_id, document.relative_path, parsed.text),
                )
                connection.execute(
                    "DELETE FROM document_targets WHERE document_id = ?", (document.document_id,)
                )
                connection.executemany(
                    "INSERT INTO document_targets(document_id, target_id) VALUES (?, ?)",
                    ((document.document_id, target_id) for target_id in normalized_targets),
                )
                connection.commit()
            except DocumentSearchError:
                connection.rollback()
                raise
            except sqlite3.DatabaseError as error:
                connection.rollback()
                raise DocumentSearchError(f"search document could not be indexed: {error}") from error

    def remove_document(self, document_id: str) -> bool:
        """Remove one stable document reference and its search/target rows."""
        if not isinstance(document_id, str) or re.fullmatch(_SHA256_PATTERN, document_id) is None:
            raise DocumentSearchValidationError("document_id must be a SHA-256 identity")
        with closing(self._connect()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "DELETE FROM document_search_fts WHERE document_id = ?", (document_id,)
                )
                cursor = connection.execute(
                    "DELETE FROM documents WHERE document_id = ?", (document_id,)
                )
                connection.commit()
                return cursor.rowcount > 0
            except sqlite3.DatabaseError as error:
                connection.rollback()
                raise DocumentSearchError(f"search document could not be removed: {error}") from error

    def search(
        self,
        query: str,
        *,
        target_ids: Sequence[str] = (),
        limit: int = DEFAULT_MAX_RESULTS,
        revisions: Sequence[str] = (),
        document_ids: Sequence[str] = (),
    ) -> tuple[SearchResult, ...]:
        """Search literal terms, optionally requiring an exact linked target ID.

        Terms are ANDed after quoting, so caller text cannot inject FTS operators
        or SQL. Target filters match any exact stable ID in the supplied sequence;
        revision and document filters match exact declared values.
        """
        expression = self._query_expression(query)
        normalized_targets = self._validate_targets(target_ids)
        revision_filter = self._validate_exact_values(revisions, r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,127}$")
        document_filter = self._validate_exact_values(document_ids, _SHA256_PATTERN)
        if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
            raise DocumentSearchValidationError(f"limit must be between 1 and {MAX_RESULTS}")
        where = "document_search_fts MATCH ?"
        parameters: list[str | int] = [expression]
        if normalized_targets:
            placeholders = ", ".join("?" for _ in normalized_targets)
            where += (
                " AND EXISTS (SELECT 1 FROM document_targets dt "
                "WHERE dt.document_id = d.document_id AND dt.target_id IN ("
                + placeholders
                + "))"
            )
            parameters.extend(normalized_targets)
        for column, values in (("d.revision", revision_filter), ("d.document_id", document_filter)):
            if values:
                where += f" AND {column} IN (" + ", ".join("?" for _ in values) + ")"
                parameters.extend(values)
        parameters.append(limit)
        statement = f"""SELECT
                d.document_id, d.relative_path, d.content_sha256, d.text_sha256,
                d.parser_id, d.media_type, d.revision, d.provenance, d.license_id,
                snippet(document_search_fts, 2, '', '', ' … ', 16) AS excerpt,
                bm25(document_search_fts) AS score
            FROM document_search_fts
            JOIN documents d ON d.document_id = document_search_fts.document_id
            WHERE {where}
            ORDER BY score ASC, d.document_id ASC
            LIMIT ?"""
        with closing(self._connect()) as connection:
            try:
                rows = connection.execute(statement, parameters).fetchall()
                document_ids = tuple(str(row["document_id"]) for row in rows)
                targets_by_document: dict[str, list[str]] = {
                    document_id: [] for document_id in document_ids
                }
                if document_ids:
                    placeholders = ", ".join("?" for _ in document_ids)
                    target_rows = connection.execute(
                        "SELECT document_id, target_id FROM document_targets "
                        f"WHERE document_id IN ({placeholders}) ORDER BY document_id, target_id",
                        document_ids,
                    ).fetchall()
                    for target_row in target_rows:
                        targets_by_document[str(target_row["document_id"])].append(
                            str(target_row["target_id"])
                        )
            except sqlite3.DatabaseError as error:
                raise DocumentSearchError(f"document search failed: {error}") from error
        return tuple(
            SearchResult(
                document_id=str(row["document_id"]),
                reference=f"sha256:{row['document_id']}",
                relative_path=str(row["relative_path"]),
                content_sha256=str(row["content_sha256"]),
                text_sha256=str(row["text_sha256"]),
                parser_id=str(row["parser_id"]),
                media_type=str(row["media_type"]),
                revision=str(row["revision"]),
                provenance=str(row["provenance"]),
                license_id=str(row["license_id"]),
                target_ids=tuple(targets_by_document[str(row["document_id"])]),
                excerpt=self._bound_excerpt(redact_text(str(row["excerpt"]))),
                score=float(row["score"]),
            )
            for row in rows
        )

    def document_text(self, document_id: str) -> str | None:
        """Return the stored parsed text of one document, or None when absent."""
        if not isinstance(document_id, str) or re.fullmatch(_SHA256_PATTERN, document_id) is None:
            raise DocumentSearchValidationError("document_id must be a SHA-256 identity")
        with closing(self._connect()) as connection:
            try:
                row = connection.execute(
                    "SELECT text FROM document_search_fts WHERE document_id = ?", (document_id,)
                ).fetchone()
            except sqlite3.DatabaseError as error:
                raise DocumentSearchError(f"document text could not be read: {error}") from error
        return None if row is None else str(row["text"])

    def list_document_ids(self) -> tuple[str, ...]:
        """Return every stored document identity in deterministic order."""
        with closing(self._connect()) as connection:
            try:
                rows = connection.execute(
                    "SELECT document_id FROM documents ORDER BY document_id"
                ).fetchall()
            except sqlite3.DatabaseError as error:
                raise DocumentSearchError(f"document identities could not be listed: {error}") from error
        return tuple(str(row["document_id"]) for row in rows)

    @staticmethod
    def _validate_exact_values(values: Sequence[str], pattern: str) -> tuple[str, ...]:
        if isinstance(values, (str, bytes)) or len(values) > 32:
            raise DocumentSearchValidationError("filters must be a sequence of at most 32 values")
        for value in values:
            if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
                raise DocumentSearchValidationError("filter value is not a valid exact identifier")
        return tuple(dict.fromkeys(values))

    @staticmethod
    def _query_expression(query: str) -> str:
        if not isinstance(query, str):
            raise DocumentSearchValidationError("query must be text")
        try:
            encoded_size = len(query.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise DocumentSearchValidationError("query must be valid UTF-8 text") from error
        if not 1 <= encoded_size <= DEFAULT_MAX_QUERY_BYTES:
            raise DocumentSearchValidationError(
                f"query must contain between 1 and {DEFAULT_MAX_QUERY_BYTES} UTF-8 bytes"
            )
        terms = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
        if not terms:
            raise DocumentSearchValidationError("query must contain at least one searchable term")
        if len(terms) > MAX_QUERY_TERMS:
            raise DocumentSearchValidationError(f"query exceeds {MAX_QUERY_TERMS} terms")
        return " AND ".join(f'"{term}"' for term in terms)

    @staticmethod
    def _bound_excerpt(value: str) -> str:
        encoded = value.encode("utf-8")
        if len(encoded) <= 2048:
            return value
        return encoded[:2045].decode("utf-8", errors="ignore") + "…"

    def _connect(self) -> sqlite3.Connection:
        self._verify_database_path()
        connection = sqlite3.connect(
            self._path,
            timeout=self._busy_timeout_ms / 1000,
            isolation_level=None,
        )
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
            connection.execute("PRAGMA synchronous = FULL")
            return connection
        except sqlite3.DatabaseError:
            connection.close()
            raise

    def _prepare_database_file(self) -> None:
        self._create_private_directories()
        try:
            self._path = self._path.parent.resolve(strict=True) / self._path.name
        except OSError as error:
            raise DocumentSearchError(f"cannot resolve search database directory: {error}") from error
        if os.name != "posix" or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "geteuid"):
            raise DocumentSearchError("safe no-follow search database access is unavailable on this platform")
        self._verify_directory_chain()
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW
        try:
            descriptor = os.open(self._path, flags, 0o600)
        except FileExistsError:
            try:
                metadata = self._path.lstat()
            except OSError as error:
                raise DocumentSearchError(f"cannot inspect search database path: {error}") from error
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                raise DocumentSearchError("search database path must be a regular non-symlink file")
            if metadata.st_nlink != 1:
                raise DocumentSearchError("search database file must not have additional hard links")
            if metadata.st_mode & stat.S_ISVTX and metadata.st_uid != os.geteuid():
                raise DocumentSearchError("sticky search database parent requires an owned database file")
            if os.name == "posix":
                os.chmod(self._path, 0o600, follow_symlinks=False)
            else:
                os.chmod(self._path, stat.S_IREAD | stat.S_IWRITE)
            return
        except OSError as error:
            raise DocumentSearchError(f"cannot create search database safely: {error}") from error
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            elif os.name == "posix":
                raise DocumentSearchError("cannot restrict search database permissions on this platform")
            else:
                os.chmod(self._path, stat.S_IREAD | stat.S_IWRITE)
        finally:
            os.close(descriptor)
        self._verify_database_path()

    def _verify_directory_chain(self) -> list[os.stat_result]:
        directories = list(reversed((self._path.parent, *self._path.parent.parents)))
        metadata_by_directory: list[os.stat_result] = []
        private_boundary_found = False
        for index, directory in enumerate(directories):
            try:
                metadata = directory.lstat()
            except OSError as error:
                raise DocumentSearchError(f"cannot inspect search database directory: {error}") from error
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise DocumentSearchError("search database directory chain must contain real directories")
            if (
                metadata.st_mode & stat.S_IWGRP
                and not metadata.st_mode & stat.S_IWOTH
                and metadata.st_uid == os.geteuid()
                and _is_private_group(metadata.st_gid)
            ):
                pass  # user-private group (umask 002): group write grants no one else access
            elif metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                if not metadata.st_mode & stat.S_ISVTX:
                    raise DocumentSearchError(
                        "search database directory chain must not contain group/world writable directories"
                    )
                if index + 1 < len(directories):
                    child_owner = directories[index + 1].lstat().st_uid
                else:
                    try:
                        child_owner = self._path.lstat().st_uid
                    except FileNotFoundError:
                        child_owner = os.geteuid()
                if child_owner not in {0, os.geteuid()}:
                    raise DocumentSearchError(
                        "sticky search database ancestors require a trusted child owner"
                    )
            elif (
                directory != Path(directory.anchor)
                and not private_boundary_found
                and metadata.st_uid != os.geteuid()
                and metadata.st_mode & stat.S_IWUSR
            ):
                raise DocumentSearchError("search database ancestor is writable by an untrusted owner")
            metadata_by_directory.append(metadata)
            if metadata.st_uid == os.geteuid() and metadata.st_mode & 0o077 == 0:
                private_boundary_found = True
        return metadata_by_directory

    def _create_private_directories(self) -> None:
        if os.name != "posix":
            raise DocumentSearchError("safe search database directory creation is unavailable on this platform")
        current = Path(self._path.anchor)
        for part in self._path.parent.parts[1:]:
            current = current / part
            try:
                current.lstat()
            except FileNotFoundError:
                try:
                    current.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                except OSError as error:
                    raise DocumentSearchError(
                        f"cannot create private search database directory: {error}"
                    ) from error
            except OSError as error:
                raise DocumentSearchError(f"cannot inspect search database directory: {error}") from error
            try:
                metadata = current.lstat()
            except OSError as error:
                raise DocumentSearchError(f"cannot inspect search database directory: {error}") from error
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise DocumentSearchError("search database directory chain must contain real directories")

    def _verify_database_path(self) -> None:
        self._verify_directory_chain()
        try:
            database = self._path.lstat()
        except OSError as error:
            raise DocumentSearchError(f"cannot inspect search database file: {error}") from error
        if stat.S_ISLNK(database.st_mode) or not stat.S_ISREG(database.st_mode):
            raise DocumentSearchError("search database path must be a regular non-symlink file")
        if database.st_nlink != 1:
            raise DocumentSearchError("search database file must not have additional hard links")
        if self._path.parent.stat().st_mode & stat.S_ISVTX and database.st_uid != os.geteuid():
            raise DocumentSearchError("sticky search database parent requires an owned database file")

    def _migrate(self, connection: sqlite3.Connection) -> None:
        try:
            connection.execute("BEGIN EXCLUSIVE")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                connection.rollback()
                raise DocumentSearchVersionError(
                    f"search schema {version} is newer than supported schema {SCHEMA_VERSION}"
                )
            if version == SCHEMA_VERSION:
                connection.commit()
                return
            if version != 0:
                connection.rollback()
                raise DocumentSearchVersionError(
                    f"no migration path is registered from search schema {version}"
                )
            statements = (
                """CREATE TABLE documents(
                    document_id TEXT PRIMARY KEY CHECK(length(document_id) = 64),
                    relative_path TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL CHECK(length(content_sha256) = 64),
                    text_sha256 TEXT NOT NULL CHECK(length(text_sha256) = 64),
                    parser_id TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    revision TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    license_id TEXT NOT NULL,
                    text_size_bytes INTEGER NOT NULL CHECK(text_size_bytes >= 0)
                )""",
                """CREATE TABLE document_targets(
                    document_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    PRIMARY KEY(document_id, target_id),
                    FOREIGN KEY(document_id) REFERENCES documents(document_id) ON DELETE CASCADE
                )""",
                "CREATE INDEX idx_document_targets_target ON document_targets(target_id, document_id)",
                """CREATE VIRTUAL TABLE document_search_fts USING fts5(
                    document_id UNINDEXED, relative_path, text, tokenize='unicode61'
                )""",
            )
            for statement in statements:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.commit()
        except DocumentSearchError:
            raise
        except sqlite3.DatabaseError as error:
            connection.rollback()
            if "fts5" in str(error).lower() or "no such module" in str(error).lower():
                raise DocumentSearchUnavailableError(
                    "SQLite FTS5 is required for local document search"
                ) from error
            raise DocumentSearchError(f"search schema migration failed: {error}") from error

    @staticmethod
    def _check_integrity(connection: sqlite3.Connection) -> None:
        try:
            integrity_rows = connection.execute("PRAGMA quick_check").fetchall()
            foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
            schema = {
                str(row["name"]): (str(row["type"]), str(row["sql"] or ""))
                for row in connection.execute(
                    "SELECT name, type, sql FROM sqlite_master "
                    "WHERE name IN ('documents', 'document_targets', 'document_search_fts')"
                ).fetchall()
            }
            connection.execute("SELECT document_id FROM document_search_fts LIMIT 0")
        except sqlite3.DatabaseError as error:
            if "fts5" in str(error).lower() or "no such module" in str(error).lower():
                raise DocumentSearchUnavailableError(
                    "SQLite FTS5 is required for local document search"
                ) from error
            raise DocumentSearchError(f"search database integrity check failed: {error}") from error
        expected_tables = {"documents": "table", "document_targets": "table"}
        if (
            not integrity_rows
            or any(row[0] != "ok" for row in integrity_rows)
            or foreign_key_error is not None
            or any(schema.get(name, (None, ""))[0] != kind for name, kind in expected_tables.items())
            or schema.get("document_search_fts", (None, ""))[0] != "table"
            or "using fts5" not in schema.get("document_search_fts", (None, ""))[1].lower()
        ):
            raise DocumentSearchError("search database integrity check reported corruption")

    @staticmethod
    def _validate_targets(target_ids: Sequence[str]) -> tuple[str, ...]:
        if isinstance(target_ids, (str, bytes)) or not isinstance(target_ids, Sequence):
            raise DocumentSearchValidationError("target_ids must be a sequence of stable target IDs")
        if len(target_ids) > 128:
            raise DocumentSearchValidationError("target_ids exceeds the supported filter count")
        targets: set[str] = set()
        for target_id in target_ids:
            if not isinstance(target_id, str) or _TARGET_ID_PATTERN.fullmatch(target_id) is None:
                raise DocumentSearchValidationError("target_ids contains an invalid stable target ID")
            targets.add(target_id)
        return tuple(sorted(targets))
