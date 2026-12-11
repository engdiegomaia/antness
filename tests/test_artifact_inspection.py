"""DEX-37: artifact inspection and validation (host; artifacts are never executed)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from antness.application import artifact_inspection as ai

needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not installed")


def _hex_line(address: int, rtype: int, data: bytes) -> str:
    raw = bytes([len(data)]) + address.to_bytes(2, "big") + bytes([rtype]) + data
    return ":" + (raw + bytes([(-sum(raw)) & 0xFF])).hex().upper()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness/project.json").write_text(json.dumps({
        "schema_version": 1, "project": {"name": "fw"}, "tracks": {"mcu": {}},
        "targets": [{"target_id": "b1", "kind": "board"}],
        "target_facts": {"b1": {"architecture": "arm"}}}))
    (tmp_path / "build").mkdir()
    return tmp_path


@needs_gcc
def test_elf_inspection_reports_sections_symbols_debug_and_never_executes(project: Path) -> None:
    source = project / "m.c"
    source.write_text("int big[64];\nint main(void){return big[0];}\n")
    subprocess.run(["gcc", "-g", "-o", str(project / "build/app.elf"), str(source)], check=True)
    marker = project / "ran"
    listed = ai.list_artifacts(project)
    artifact_id = next(a["artifact_id"] for a in listed["artifacts"] if a["kind"] == "elf")

    result = ai.inspect_artifact(project, artifact_id)

    details = result["details"]
    assert details["architecture"] in {"x86_64", "aarch64"}
    assert details["memory_usage"]["bss"] >= 256
    assert any(s["name"] == "big" for s in details["symbols"]["largest"])
    assert ".debug_info" in details["debug_information"]["sections"]
    assert result["executed"] is False and not marker.exists()
    # Declared target is arm: a host ELF must not be reported as compatible.
    assert result["target_compatibility"]["status"] == "mismatch_declared"


def test_intel_hex_ranges_start_and_checksums(project: Path) -> None:
    lines = [_hex_line(0, 4, b"\x08\x00"), _hex_line(0x0000, 0, bytes(16)), _hex_line(0x0010, 0, bytes(8)),
             _hex_line(0, 5, (0x08000101).to_bytes(4, "big")), ":00000001FF"]
    (project / "build/fw.hex").write_text("\n".join(lines) + "\n")
    result = ai.inspect_artifact(project, "build/fw.hex")["details"]
    assert result["data_bytes"] == 24 and result["valid"]
    assert result["address_ranges"] == [["0x8000000", "0x8000018"]]
    assert result["start_address"] == "0x8000101"

    (project / "build/bad.hex").write_text(lines[1][:-2] + "00\n")
    assert ai.inspect_artifact(project, "build/bad.hex")["details"]["checksum_errors"] == [1]


def test_raw_binary_has_unknown_compatibility_whatever_its_name(project: Path) -> None:
    (project / "build/stm32f4-arm-firmware.bin").write_bytes(b"\x00" * 64)
    result = ai.inspect_artifact(project, "build/stm32f4-arm-firmware.bin")
    assert result["target_compatibility"]["status"] == "unknown"


def test_map_file_regions_and_sections(project: Path) -> None:
    (project / "build/app.map").write_text(
        "Memory Configuration\n\nName             Origin             Length             Attributes\n"
        "FLASH            0x08000000         0x00100000         xr\nRAM              0x20000000         0x00020000         xrw\n"
        "\nLinker script and memory map\n\n.text           0x08000000     0x1a2c\n.bss            0x20000000      0x400\n")
    details = ai.inspect_artifact(project, "build/app.map")["details"]
    assert [r["name"] for r in details["memory_regions"]] == ["FLASH", "RAM"]
    assert {s["section"]: s["size_bytes"] for s in details["output_sections"]} == {".text": 0x1A2C, ".bss": 0x400}


def test_modified_artifact_and_authorized_digest(project: Path) -> None:
    firmware = project / "build/fw.bin"
    firmware.write_bytes(b"\x01" * 32)
    artifact_id = ai.list_artifacts(project)["artifacts"][0]["artifact_id"]
    authorized = ai.validate_artifact(project, artifact_id)["recorded_sha256"]

    assert ai.validate_artifact(project, artifact_id, expected_sha256=authorized)["status"] == "ok"
    firmware.write_bytes(b"\x02" * 32)
    changed = ai.validate_artifact(project, artifact_id, expected_sha256=authorized)
    assert changed["integrity"] == "modified" and changed["authorized_digest_match"] is False
    firmware.unlink()
    assert ai.validate_artifact(project, artifact_id)["integrity"] == "missing"


def test_container_references_and_image_headers(project: Path) -> None:
    (project / "docker-compose.yml").write_text(
        "services:\n  app:\n    image: registry.example/app:1.2\n  db:\n    image: postgres@sha256:" + "a" * 64 + "\n")
    (project / "build/rootfs.ext4").write_bytes(bytes(1080) + b"\x53\xef" + bytes(100))
    listed = ai.list_artifacts(project)
    assert {i["pinned_by_digest"] for i in listed["container_images"]} == {True, False}
    ext4 = next(a for a in listed["artifacts"] if a["path"].endswith(".ext4"))
    assert ai.inspect_artifact(project, ext4["artifact_id"])["details"]["container_format"] == "ext-filesystem"


@pytest.mark.skipif(shutil.which("dtc") is None, reason="dtc not installed")
def test_dtb_header_and_model(project: Path) -> None:
    (project / "b.dts").write_text('/dts-v1/;\n/ { model = "Demo"; compatible = "acme,demo"; };\n')
    subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(project / "build/b.dtb"), str(project / "b.dts")],
                   check=True, capture_output=True)
    details = ai.inspect_artifact(project, "build/b.dtb")["details"]
    assert details["valid"] and details["size_matches"]


def test_unknown_artifact_and_path_escape(project: Path) -> None:
    with pytest.raises(ai.ArtifactError):
        ai.inspect_artifact(project, "A-000000000000")
    with pytest.raises(ai.ArtifactError):
        ai.inspect_artifact(project, "../../etc/passwd")
    with pytest.raises(ai.ArtifactError, match="no recorded digest"):
        ai.validate_artifact(project, "A-000000000000")
