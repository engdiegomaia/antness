"""Host contract tests for bounded ELF metadata inspection."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from antness.context import DocumentIndex, DocumentSourceMetadata, ElfParseError, ElfParser


def metadata() -> DocumentSourceMetadata:
    return DocumentSourceMetadata(revision="build-42", provenance="workspace:out/firmware.elf", license_id="MIT")


def pack_elf64(*, endian: str = "<", extended: bool = False, malformed_segment: bool = False) -> bytes:
    prefix = "<" if endian == "<" else ">"
    ident = bytearray(b"\x7fELF") + bytearray((2, 1 if endian == "<" else 2, 1, 0, 0))
    ident.extend(b"\x00" * (16 - len(ident)))
    header_size = 64
    program_offset = header_size
    program_entry_size = 56
    program_count = 0xFFFF if extended else 1
    section_entry_size = 64
    section_count = 0 if extended else 3
    section_names_index = 0xFFFF if extended else 2
    program = struct.pack(
        prefix + "IIQQQQQQ",
        1,
        5,
        0,
        0x1000,
        0,
        128 if malformed_segment else 64,
        64,
        0x1000,
    )
    names = b"\x00.text\x00.shstrtab\x00"
    data_offset = header_size + program_entry_size
    text = b"bounded text section"
    names_offset = data_offset + len(text)
    section_offset = names_offset + len(names)
    section_zero = (0, 0, 0, 0, 0, 3 if extended else 0, 2 if extended else 0, 1 if extended else 0, 0, 0)
    text_section = (1, 1, 6, 0x1000, data_offset, len(text), 0, 0, 16, 0)
    names_section = (7, 3, 0, 0, names_offset, len(names), 0, 0, 1, 0)
    sections = b"".join(
        struct.pack(prefix + "IIQQQQIIQQ", *item)
        for item in (section_zero, text_section, names_section)
    )
    header = struct.pack(
        prefix + "16sHHIQQQIHHHHHH",
        bytes(ident),
        2,
        183,
        1,
        0x1000,
        program_offset,
        section_offset,
        0,
        header_size,
        program_entry_size,
        program_count,
        section_entry_size,
        section_count,
        section_names_index,
    )
    return header + program + text + names + sections


def pack_elf32_big_endian() -> bytes:
    ident = b"\x7fELF" + bytes((1, 2, 1, 3, 1)) + bytes(7)
    return struct.pack(">16sHHIIIIIHHHHHH", ident, 1, 40, 1, 0, 0, 0, 0, 52, 0, 0, 0, 0, 0)


def index_elf(tmp_path: Path, content: bytes, name: str = "firmware.elf") -> tuple[DocumentIndex, str]:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    index = DocumentIndex(tmp_path)
    return index, index.index(name, metadata=metadata()).document_id


def test_parser_reads_elf64_little_endian_sections_segments_and_provenance(tmp_path: Path) -> None:
    index, document_id = index_elf(tmp_path, pack_elf64())

    result = ElfParser(index).parse(document_id)

    assert (result.elf_class, result.byte_order) == (64, "little")
    assert (result.object_type, result.machine, result.entry_point) == (2, 183, 0x1000)
    assert [section.name for section in result.sections] == ["", ".text", ".shstrtab"]
    assert result.sections[1].address == 0x1000
    assert result.sections[1].size_bytes == len(b"bounded text section")
    assert len(result.program_headers) == 1
    assert result.program_headers[0].segment_type == 1
    assert result.program_headers[0].virtual_address == 0x1000
    assert result.source.document_id == document_id
    assert result.source.content_sha256 == index.get(document_id).content_sha256
    assert result.source.relative_path == "firmware.elf"
    assert result.source.revision == "build-42"
    assert result.source.provenance == "workspace:out/firmware.elf"
    assert result.source.license_id == "MIT"


@pytest.mark.parametrize(("endian", "byte_order"), [("<", "little"), (">", "big")])
def test_parser_supports_extended_table_counts_and_byte_orders(
    tmp_path: Path, endian: str, byte_order: str
) -> None:
    index, document_id = index_elf(tmp_path, pack_elf64(endian=endian, extended=True))

    result = ElfParser(index).parse(document_id)

    assert result.byte_order == byte_order
    assert len(result.sections) == 3
    assert result.sections[1].name == ".text"
    assert len(result.program_headers) == 1


def test_parser_supports_elf32_big_endian_without_optional_tables(tmp_path: Path) -> None:
    index, document_id = index_elf(tmp_path, pack_elf32_big_endian(), name="object.o")

    result = ElfParser(index).parse(document_id)

    assert result.elf_class == 32
    assert result.byte_order == "big"
    assert result.os_abi == 3
    assert result.object_type == 1
    assert result.machine == 40
    assert result.sections == ()
    assert result.program_headers == ()


@pytest.mark.parametrize(
    "content",
    [
        b"not an ELF",
        b"\x7fELF\x00" + bytes(64),
        b"\x7fELF\x02\x00" + bytes(64),
        b"\x7fELF\x02\x01\x00" + bytes(64),
        pack_elf64()[:32],
    ],
)
def test_parser_rejects_invalid_identification_and_truncated_headers(tmp_path: Path, content: bytes) -> None:
    index, document_id = index_elf(tmp_path, content)

    with pytest.raises(ElfParseError):
        ElfParser(index).parse(document_id)


def test_parser_rejects_table_bounds_bad_names_and_invalid_segments(tmp_path: Path) -> None:
    table_bounds = bytearray(pack_elf64())
    struct.pack_into("<Q", table_bounds, 40, 0xFFFF_FFFF_FFFF_FFF0)
    bad_names = bytearray(pack_elf64())
    section_offset = struct.unpack_from("<Q", bad_names, 40)[0]
    struct.pack_into("<I", bad_names, section_offset + 64, 0xFFFF_FFFF)
    invalid_segment = pack_elf64(malformed_segment=True)
    cases = [
        (bytes(table_bounds), "section-header table"),
        (bytes(bad_names), "section name offset"),
        (invalid_segment, "file size exceeds memory size"),
    ]
    for index, (content, message) in enumerate(cases):
        fixture, document_id = index_elf(tmp_path, content, name=f"bad-{index}.elf")
        with pytest.raises(ElfParseError, match=message):
            ElfParser(fixture).parse(document_id)


def test_parser_rejects_oversized_tables_and_input(tmp_path: Path) -> None:
    count_index, count_id = index_elf(tmp_path, pack_elf64(), name="count.elf")
    input_index, input_id = index_elf(tmp_path, pack_elf64(), name="input.elf")

    with pytest.raises(ElfParseError, match="section count"):
        ElfParser(count_index, max_sections=2).parse(count_id)
    with pytest.raises(ElfParseError, match="input size"):
        ElfParser(input_index, max_input_bytes=32).parse(input_id)


def test_parser_rejects_changed_indexed_bytes(tmp_path: Path) -> None:
    index, document_id = index_elf(tmp_path, pack_elf64())
    (tmp_path / "firmware.elf").write_bytes(pack_elf64() + b"changed")

    with pytest.raises(ValueError, match="differ"):
        ElfParser(index).parse(document_id)
