"""Confined, bounded artifact registration and content-integrity verification."""
from __future__ import annotations

import hashlib
import os
import stat
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from threading import RLock
from types import MappingProxyType
from typing import Self

from antness.core.models import Artifact, TargetIdentity

DEFAULT_MAX_ARTIFACT_BYTES = 1_073_741_824
DEFAULT_MAX_ARTIFACTS = 10_000
_CHUNK_SIZE = 1024 * 1024


class ArtifactRegistryError(ValueError):
    """Artifact identity cannot be established safely."""


class ArtifactSafetyError(ArtifactRegistryError):
    """A path or file operation violates the registry's safety boundary."""


class ArtifactNotFoundError(ArtifactRegistryError):
    """No registered artifact matches the requested identity."""


class ArtifactIdentityError(ArtifactRegistryError):
    """Artifact path/hash identity is missing, ambiguous, or reassigned."""


class ArtifactIntegrityError(ArtifactRegistryError):
    """Artifact bytes no longer match the registered identity."""


class VerifiedArtifact:
    """Sealed descriptor containing the exact bytes verified for one artifact."""

    __slots__ = ("_closed", "_fd", "artifact")

    def __init__(self, artifact: Artifact, file_descriptor: int) -> None:
        self.artifact = artifact
        self._fd = file_descriptor
        self._closed = False

    def fileno(self) -> int:
        self._ensure_open()
        return self._fd

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        self._ensure_open()
        return os.lseek(self._fd, offset, whence)

    def read(self, size: int = -1) -> bytes:
        self._ensure_open()
        if type(size) is not int or size < 0 or size > _CHUNK_SIZE:
            raise ValueError(f"verified artifact reads must be between 0 and {_CHUNK_SIZE} bytes")
        return os.read(self._fd, size)

    def close(self) -> None:
        if not self._closed:
            try:
                os.close(self._fd)
            finally:
                object.__setattr__(self, "_closed", True)

    def __enter__(self) -> Self:
        self._ensure_open()
        return self

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise ValueError("verified artifact is closed")

    def __setattr__(self, name: str, value: object) -> None:
        if hasattr(self, name):
            raise AttributeError("verified artifact handle is immutable")
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        raise AttributeError("verified artifact handle is immutable")


class ArtifactRegistry:
    """In-memory artifact index rooted in one project directory.

    File access uses descriptor-relative, no-follow opens. Platforms without that support
    fail closed. CORE-09 will provide durable storage for the returned artifact records.
    """

    __slots__ = ("_lock", "_max_artifact_bytes", "_max_artifacts", "_records", "_root")
    _lock: RLock
    _max_artifact_bytes: int
    _max_artifacts: int
    _records: Mapping[str, Artifact]
    _root: Path

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("ArtifactRegistry configuration is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("ArtifactRegistry configuration is immutable")

    def __init__(
        self,
        project_root: Path,
        *,
        max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
        max_artifacts: int = DEFAULT_MAX_ARTIFACTS,
    ) -> None:
        root = Path(project_root).resolve(strict=True)
        if not root.is_dir():
            raise ArtifactSafetyError("artifact registry root must be an existing directory")
        if type(max_artifact_bytes) is not int or max_artifact_bytes < 1:
            raise ValueError("max_artifact_bytes must be a positive integer")
        if type(max_artifacts) is not int or max_artifacts < 1:
            raise ValueError("max_artifacts must be a positive integer")
        object.__setattr__(self, "_root", root)
        object.__setattr__(self, "_max_artifact_bytes", max_artifact_bytes)
        object.__setattr__(self, "_max_artifacts", max_artifacts)
        object.__setattr__(self, "_records", MappingProxyType({}))
        object.__setattr__(self, "_lock", RLock())

    def register(
        self,
        path: str | Path,
        *,
        artifact_type: str,
        producing_operation_id: str,
        target: TargetIdentity | None = None,
        toolchain: str | None = None,
        build_configuration_sha256: str | None = None,
    ) -> Artifact:
        """Hash and register a regular file below the project root."""
        relative = self._relative_path(path)
        sha256, size = self._hash_path(relative)
        created_at = datetime.now(UTC)
        artifact = Artifact(
            path=relative.as_posix(),
            artifact_type=artifact_type,
            size_bytes=size,
            sha256=sha256,
            producing_operation_id=producing_operation_id,
            target=target,
            created_at=created_at,
            toolchain=toolchain,
            build_configuration_sha256=build_configuration_sha256,
        )
        with self._lock:
            records = dict(self._records)
            existing = records.get(artifact.path)
            if existing is not None:
                if self._same_identity(existing, artifact):
                    return existing
                raise ArtifactIdentityError(
                    f"artifact path {artifact.path!r} is already registered with different identity"
                )
            if len(records) >= self._max_artifacts:
                raise ArtifactIdentityError("artifact registry is full")
            records[artifact.path] = artifact
            object.__setattr__(self, "_records", MappingProxyType(records))
        return artifact

    def get(self, path: str | Path, *, expected_sha256: str | None = None) -> Artifact:
        """Return a registered artifact only after rehashing its current bytes."""
        relative = self._relative_path(path)
        key = relative.as_posix()
        with self._lock:
            artifact = self._records.get(key)
        if artifact is None:
            raise ArtifactNotFoundError(f"artifact path {key!r} is not registered")
        if expected_sha256 is not None and expected_sha256 != artifact.sha256:
            raise ArtifactIdentityError("requested artifact hash differs from registered hash")
        try:
            current_hash, current_size = self._hash_path(relative)
        except ArtifactNotFoundError as error:
            raise ArtifactIntegrityError("registered artifact is missing") from error
        if current_hash != artifact.sha256 or current_size != artifact.size_bytes:
            raise ArtifactIntegrityError("registered artifact bytes or size changed")
        return artifact

    def verify_sha256(self, sha256: str, *, target: TargetIdentity) -> Artifact:
        """Resolve one registered hash/target pair and verify the file again."""
        if not isinstance(sha256, str) or len(sha256) != 64 or any(
            character not in "0123456789abcdef" for character in sha256
        ):
            raise ArtifactIdentityError("artifact hash must be a lowercase SHA-256 digest")
        if not isinstance(target, TargetIdentity):
            raise ArtifactIdentityError("artifact verification requires a validated target")
        with self._lock:
            matches = [
                artifact
                for artifact in self._records.values()
                if artifact.sha256 == sha256 and artifact.target == target
            ]
        if not matches:
            raise ArtifactNotFoundError("no registered artifact matches this hash and target")
        if len(matches) != 1:
            raise ArtifactIdentityError("artifact hash and target identify multiple registered files")
        artifact = self.get(matches[0].path, expected_sha256=sha256)
        if artifact.target != target:
            raise ArtifactIdentityError("artifact target differs from the requested target")
        return artifact

    def open_verified(self, sha256: str, *, target: TargetIdentity) -> VerifiedArtifact:
        """Return a sealed snapshot so later path replacement cannot alter backend bytes."""
        artifact = self.verify_sha256(sha256, target=target)
        create_memfd = getattr(os, "memfd_create", None)
        if create_memfd is None:
            raise ArtifactSafetyError("sealed artifact snapshots are unavailable on this platform")
        try:
            import fcntl
        except ImportError as error:
            raise ArtifactSafetyError("sealed artifact snapshots are unavailable on this platform") from error

        seal_names = ("F_SEAL_WRITE", "F_SEAL_GROW", "F_SEAL_SHRINK", "F_SEAL_SEAL", "F_ADD_SEALS")
        if sys.platform == "linux":
            # These Linux UAPI values are stable even when Python was built against
            # older headers that omit the optional fcntl module names.
            fallback_seals = {
                "F_SEAL_SEAL": 0x0001,
                "F_SEAL_SHRINK": 0x0002,
                "F_SEAL_GROW": 0x0004,
                "F_SEAL_WRITE": 0x0008,
                "F_ADD_SEALS": 1033,
            }
            seal_values = {
                name: getattr(fcntl, name, fallback_seals[name]) for name in seal_names
            }
        else:
            seal_values = {
                name: getattr(fcntl, name) for name in seal_names if hasattr(fcntl, name)
            }
        if len(seal_values) != len(seal_names):
            raise ArtifactSafetyError("required file seals are unavailable on this platform")
        snapshot_fd = create_memfd(
            f"antness-artifact-{artifact.sha256[:16]}",
            flags=getattr(os, "MFD_CLOEXEC", 0) | getattr(os, "MFD_ALLOW_SEALING", 0),
        )
        source_fd: int | None = None
        verified = False
        try:
            source_fd = self._open_file(self._relative_path(artifact.path))
            current_hash, current_size = self._hash_descriptor(source_fd, copy_to=snapshot_fd)
            if current_hash != artifact.sha256 or current_size != artifact.size_bytes:
                raise ArtifactIntegrityError("registered artifact changed before snapshot creation")
            seals = (
                seal_values["F_SEAL_WRITE"]
                | seal_values["F_SEAL_GROW"]
                | seal_values["F_SEAL_SHRINK"]
                | seal_values["F_SEAL_SEAL"]
            )
            fcntl.fcntl(snapshot_fd, seal_values["F_ADD_SEALS"], seals)
            os.lseek(snapshot_fd, 0, os.SEEK_SET)
            snapshot = VerifiedArtifact(artifact, snapshot_fd)
            verified = True
            return snapshot
        except OSError as error:
            raise ArtifactSafetyError(f"cannot create sealed artifact snapshot: {error}") from error
        except ArtifactRegistryError:
            raise
        finally:
            if source_fd is not None:
                os.close(source_fd)
            if not verified:
                try:
                    os.close(snapshot_fd)
                except OSError:
                    pass

    @staticmethod
    def _same_identity(left: Artifact, right: Artifact) -> bool:
        return left.model_dump(mode="json", exclude={"created_at"}) == right.model_dump(
            mode="json", exclude={"created_at"}
        )

    @staticmethod
    def _relative_path(path: str | Path) -> Path:
        try:
            raw = os.fspath(path)
        except TypeError as error:
            raise ArtifactSafetyError("artifact path must be text") from error
        if not isinstance(raw, str) or not raw or "\x00" in raw or "\\" in raw or ":" in raw:
            raise ArtifactSafetyError("artifact path must be non-empty portable relative text")
        relative = Path(raw)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ArtifactSafetyError("artifact path must stay below the project root")
        normalized = PurePosixPath(*relative.parts)
        return Path(normalized.as_posix())

    def _hash_path(self, relative: Path) -> tuple[str, int]:
        file_fd = self._open_file(relative)
        try:
            return self._hash_descriptor(file_fd)
        finally:
            os.close(file_fd)

    def _open_file(self, relative: Path) -> int:
        no_follow = getattr(os, "O_NOFOLLOW", 0)
        directory_flag = getattr(os, "O_DIRECTORY", 0)
        if not no_follow or not directory_flag or os.open not in os.supports_dir_fd:
            raise ArtifactSafetyError(
                "safe descriptor-relative artifact access is unavailable on this platform"
            )

        directory_fd: int | None = None
        file_fd: int | None = None
        try:
            directory_fd = os.open(
                self._root,
                os.O_RDONLY | directory_flag | no_follow,
            )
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
            raise ArtifactNotFoundError(f"artifact {relative.as_posix()!r} does not exist") from error
        except ArtifactRegistryError:
            raise
        except OSError as error:
            raise ArtifactSafetyError(f"cannot safely read artifact {relative.as_posix()!r}: {error}") from error
        finally:
            if file_fd is not None:
                os.close(file_fd)
            if directory_fd is not None:
                os.close(directory_fd)

    def _hash_descriptor(self, file_fd: int, *, copy_to: int | None = None) -> tuple[str, int]:
        before = os.fstat(file_fd)
        if not stat.S_ISREG(before.st_mode):
            raise ArtifactSafetyError("artifact must be a regular file")
        if before.st_size > self._max_artifact_bytes:
            raise ArtifactSafetyError("artifact exceeds configured size limit")
        os.lseek(file_fd, 0, os.SEEK_SET)
        digest = hashlib.sha256()
        size = 0
        while chunk := os.read(file_fd, _CHUNK_SIZE):
            size += len(chunk)
            if size > self._max_artifact_bytes:
                raise ArtifactSafetyError("artifact exceeds configured size limit")
            digest.update(chunk)
            if copy_to is not None:
                view = memoryview(chunk)
                while view:
                    written = os.write(copy_to, view)
                    if written <= 0:
                        raise ArtifactSafetyError("could not complete the verified artifact snapshot")
                    view = view[written:]
        after = os.fstat(file_fd)
        identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
        identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
        if identity_before != identity_after or size != after.st_size:
            raise ArtifactIntegrityError("artifact changed while it was being hashed")
        return digest.hexdigest(), size
