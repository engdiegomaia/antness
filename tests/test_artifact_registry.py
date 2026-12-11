"""Host-only tests for confined artifact identity and integrity verification."""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from antness.core.models import TargetIdentity
from antness.evidence.artifacts import (
    ArtifactIdentityError,
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ArtifactRegistry,
    ArtifactSafetyError,
)


def target() -> TargetIdentity:
    return TargetIdentity(target_id="board-42", kind="board", vendor="Example", model="Board")


def register(registry: ArtifactRegistry, path: str = "build/firmware.bin"):
    return registry.register(
        path,
        artifact_type="bin",
        producing_operation_id="op_build_42",
        target=target(),
        toolchain="arm-none-eabi-gcc 14.2",
        build_configuration_sha256="b" * 64,
    )


def test_registration_records_content_identity_and_provenance(tmp_path: Path) -> None:
    content = b"firmware image\x00\x01"
    artifact_path = tmp_path / "build" / "firmware.bin"
    artifact_path.parent.mkdir()
    artifact_path.write_bytes(content)
    registry = ArtifactRegistry(tmp_path)

    artifact = register(registry)

    assert artifact.path == "build/firmware.bin"
    assert artifact.artifact_type == "bin"
    assert artifact.size_bytes == len(content)
    assert artifact.sha256 == hashlib.sha256(content).hexdigest()
    assert artifact.producing_operation_id == "op_build_42"
    assert artifact.target == target()
    assert artifact.toolchain == "arm-none-eabi-gcc 14.2"
    assert artifact.build_configuration_sha256 == "b" * 64
    assert registry.get("build/firmware.bin") == artifact
    assert registry.verify_sha256(artifact.sha256, target=target()) == artifact


@pytest.mark.parametrize("path", ["../outside.bin", "/absolute.bin", "", ".", "build\\firmware.bin"])
def test_registration_rejects_non_relative_or_non_portable_paths(tmp_path: Path, path: str) -> None:
    registry = ArtifactRegistry(tmp_path)
    with pytest.raises(ArtifactSafetyError):
        registry.register(
            path,
            artifact_type="bin",
            producing_operation_id="op_build_42",
            target=target(),
        )


def test_registration_rejects_symlink_escape_and_final_symlink(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "firmware.bin").write_bytes(b"outside")
    registry = ArtifactRegistry(tmp_path)
    try:
        (tmp_path / "escape").symlink_to(outside, target_is_directory=True)
        (tmp_path / "firmware-link.bin").symlink_to(outside / "firmware.bin")
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"symlinks unavailable: {error}")

    with pytest.raises(ArtifactSafetyError):
        register(registry, "escape/firmware.bin")
    with pytest.raises(ArtifactSafetyError):
        register(registry, "firmware-link.bin")


def test_verification_detects_byte_substitution(tmp_path: Path) -> None:
    artifact_path = tmp_path / "build" / "firmware.bin"
    artifact_path.parent.mkdir()
    artifact_path.write_bytes(b"approved")
    registry = ArtifactRegistry(tmp_path)
    artifact = register(registry)

    artifact_path.write_bytes(b"substituted")

    with pytest.raises(ArtifactIntegrityError, match="changed"):
        registry.get(artifact.path)
    with pytest.raises(ArtifactIntegrityError, match="changed"):
        registry.verify_sha256(artifact.sha256, target=artifact.target)


def test_path_identity_cannot_be_reassigned_to_different_bytes(tmp_path: Path) -> None:
    artifact_path = tmp_path / "build" / "firmware.bin"
    artifact_path.parent.mkdir()
    artifact_path.write_bytes(b"first")
    registry = ArtifactRegistry(tmp_path)
    register(registry)
    artifact_path.write_bytes(b"second")

    with pytest.raises(ArtifactIdentityError, match="already registered"):
        register(registry)


def test_registration_rejects_non_regular_and_oversized_files(tmp_path: Path) -> None:
    registry = ArtifactRegistry(tmp_path, max_artifact_bytes=3)
    (tmp_path / "large.bin").write_bytes(b"four")
    (tmp_path / "directory").mkdir()

    with pytest.raises(ArtifactSafetyError, match="size limit"):
        registry.register(
            "large.bin",
            artifact_type="bin",
            producing_operation_id="op_build_42",
        )
    with pytest.raises(ArtifactSafetyError, match="regular file"):
        registry.register(
            "directory",
            artifact_type="bin",
            producing_operation_id="op_build_42",
        )


def test_hash_and_target_must_identify_exactly_one_registered_file(tmp_path: Path) -> None:
    content = b"same image"
    (tmp_path / "first.bin").write_bytes(content)
    (tmp_path / "second.bin").write_bytes(content)
    registry = ArtifactRegistry(tmp_path)
    metadata = {
        "artifact_type": "bin",
        "producing_operation_id": "op_build_42",
        "target": target(),
    }
    first = registry.register("first.bin", **metadata)
    registry.register("second.bin", **metadata)

    with pytest.raises(ArtifactIdentityError, match="multiple"):
        registry.verify_sha256(first.sha256, target=target())


def test_open_verified_returns_sealed_snapshot_not_a_replaceable_path(tmp_path: Path) -> None:
    if not hasattr(os, "memfd_create"):
        pytest.skip("sealed memory files are unavailable on this host")
    content = b"approved artifact bytes"
    artifact_path = tmp_path / "firmware.bin"
    artifact_path.write_bytes(content)
    registry = ArtifactRegistry(tmp_path)
    artifact = registry.register(
        "firmware.bin",
        artifact_type="bin",
        producing_operation_id="op_build_42",
        target=target(),
    )

    with registry.open_verified(artifact.sha256, target=target()) as verified:
        assert verified.artifact == artifact
        artifact_path.write_bytes(b"replacement at original path")
        verified.seek(0)
        assert verified.read(len(content)) == content
        with pytest.raises(OSError):
            os.write(verified.fileno(), b"mutation")


def test_open_verified_uses_linux_seal_abi_when_python_omits_constants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if sys.platform != "linux" or not hasattr(os, "memfd_create"):
        pytest.skip("Linux sealed memory files are unavailable on this host")
    import fcntl

    for name in ("F_SEAL_WRITE", "F_SEAL_GROW", "F_SEAL_SHRINK", "F_SEAL_SEAL", "F_ADD_SEALS"):
        monkeypatch.delattr(fcntl, name, raising=False)

    (tmp_path / "firmware.bin").write_bytes(b"approved artifact bytes")
    registry = ArtifactRegistry(tmp_path)
    artifact = registry.register(
        "firmware.bin",
        artifact_type="bin",
        producing_operation_id="op_build_42",
        target=target(),
    )

    with registry.open_verified(artifact.sha256, target=target()) as verified:
        assert verified.read(len(b"approved artifact bytes")) == b"approved artifact bytes"


def test_open_verified_fails_if_snapshot_write_makes_no_progress(tmp_path: Path) -> None:
    if not hasattr(os, "memfd_create"):
        pytest.skip("sealed memory files are unavailable on this host")
    (tmp_path / "firmware.bin").write_bytes(b"approved bytes")
    registry = ArtifactRegistry(tmp_path)
    artifact = register(registry, "firmware.bin")

    with (
        patch("antness.evidence.artifacts.os.write", return_value=0),
        pytest.raises(ArtifactSafetyError, match="could not complete"),
    ):
        registry.open_verified(artifact.sha256, target=target())


def test_unregistered_or_ambiguous_hashes_fail_closed(tmp_path: Path) -> None:
    artifact_path = tmp_path / "build" / "firmware.bin"
    artifact_path.parent.mkdir()
    artifact_path.write_bytes(b"same bytes")
    registry = ArtifactRegistry(tmp_path)
    artifact = register(registry)

    with pytest.raises(ArtifactNotFoundError):
        registry.verify_sha256("a" * 64, target=target())
    with pytest.raises(ArtifactNotFoundError):
        registry.verify_sha256(artifact.sha256, target=TargetIdentity(target_id="board-other", kind="board"))
