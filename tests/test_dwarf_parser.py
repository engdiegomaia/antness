"""Host contract tests for bounded DWARF section and line-table inspection."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from antness.context import DocumentIndex, DocumentSourceMetadata, DwarfParseError, DwarfParser


def uleb(value: int) -> bytes:
    encoded = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        encoded.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(encoded)


def line_unit(
    version: int,
    *,
    unsupported_form: bool = False,
    string_form: int = 8,
    directory_index: int = 0,
) -> bytes:
    opcodes = b"\x01\x02\x04\x03\x01\x01\x00\x01\x01"
    line_header = b"\x01" + (b"\x01" if version >= 4 else b"") + b"\x01\xfb\x0e\x0d" + bytes(12)
    if version < 5:
        header = line_header
        header += b"/src\x00\x00"
        header += b"main.c\x00" + uleb(1) + uleb(0) + uleb(123) + b"\x00"
        body = struct.pack("<H", version) + struct.pack("<I", len(header)) + header + opcodes
    else:
        header = line_header
        header += bytes((1, 1, string_form)) + uleb(1)
        header += b"/src\x00" if string_form == 8 else struct.pack("<I", 0)
        if unsupported_form:
            header += bytes((1, 1, 0x1A)) + uleb(1) + uleb(0)
        else:
            header += bytes((2, 1, string_form, 2, 0x0F)) + uleb(1)
            header += b"main.c\x00" if string_form == 8 else struct.pack("<I", 5)
            header += uleb(directory_index)
        program = b"\x00" + uleb(9) + b"\x02" + struct.pack("<Q", 0x1000) + opcodes
        body = (
            struct.pack("<HBBI", version, 8, 0, len(header))
            + header
            + program
        )
    return struct.pack("<I", len(body)) + body


def elf64_with_sections(
    sections: tuple[tuple[str, bytes, int], ...], *, big_endian: bool = False
) -> bytes:
    endian = ">" if big_endian else "<"
    data_encoding = 2 if big_endian else 1
    section_names = bytearray(b"\x00")
    name_offsets: dict[str, int] = {}
    for name, _, _ in sections:
        name_offsets[name] = len(section_names)
        section_names.extend(name.encode() + b"\x00")
    name_offsets[".shstrtab"] = len(section_names)
    section_names.extend(b".shstrtab\x00")
    payloads: list[tuple[int, bytes]] = []
    current = 64
    section_headers: list[tuple[int, ...]] = [(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)]
    for name, payload, flags in sections:
        payloads.append((current, payload))
        section_headers.append(
            (name_offsets[name], 1, flags, 0, current, len(payload), 0, 0, 1, 0)
        )
        current += len(payload)
    names_offset = current
    payloads.append((names_offset, bytes(section_names)))
    section_headers.append(
        (name_offsets[".shstrtab"], 3, 0, 0, names_offset, len(section_names), 0, 0, 1, 0)
    )
    section_offset = names_offset + len(section_names)
    section_data = b"".join(
        struct.pack(endian + "IIQQQQIIQQ", *header) for header in section_headers
    )
    content = bytearray(section_offset + len(section_data))
    ident = b"\x7fELF" + bytes((2, data_encoding, 1, 0, 0)) + bytes(7)
    content[:64] = struct.pack(
        endian + "16sHHIQQQIHHHHHH",
        ident,
        1,
        183,
        1,
        0,
        0,
        section_offset,
        0,
        64,
        0,
        0,
        64,
        len(section_headers),
        len(section_headers) - 1,
    )
    for offset, payload in payloads:
        content[offset : offset + len(payload)] = payload
    content[section_offset:] = section_data
    return bytes(content)


def index_elf(tmp_path: Path, content: bytes, name: str = "firmware.elf") -> tuple[DocumentIndex, str]:
    path = tmp_path / name
    path.write_bytes(content)
    index = DocumentIndex(tmp_path)
    record = index.index(
        name,
        metadata=DocumentSourceMetadata(
            revision="debug-build-7", provenance="workspace:build/firmware.elf", license_id="MIT"
        ),
    )
    return index, record.document_id


@pytest.mark.parametrize("version", [2, 3, 4, 5])
def test_parser_extracts_versioned_line_rows_and_source_paths(tmp_path: Path, version: int) -> None:
    content = elf64_with_sections(((".debug_line", line_unit(version), 0),))
    index, document_id = index_elf(tmp_path, content)

    parser = DwarfParser(index, legacy_address_size=8) if version < 5 else DwarfParser(index)
    result = parser.parse(document_id)

    table = result.line_tables[0]
    assert table.version == version
    assert table.address_size == 8
    assert [item.path for item in table.files] == ["/src/main.c"]
    file_index = 0 if version == 5 else 1
    assert [(row.address, row.file_index, row.line, row.end_sequence) for row in table.rows] == [
        (0x1000 if version == 5 else 0, file_index, 1, False),
        (0x1004 if version == 5 else 4, file_index, 2, False),
        (0x1004 if version == 5 else 4, file_index, 2, True),
    ]
    assert result.elf.document_id == document_id
    assert result.elf.revision == "debug-build-7"
    assert result.relocations_applied is False
    assert result.debug_sections[0].name == ".debug_line"


def test_parser_reads_dwarf5_line_string_forms_and_big_endian(tmp_path: Path) -> None:
    # DW_FORM_line_strp (0x1f) resolves through .debug_line_str in the ELF byte order.
    endian = ">"
    header = b"\x01\x01\x01\xfb\x0e\x0d" + bytes(12)
    header += bytes((1, 1, 0x1F)) + uleb(1) + struct.pack(endian + "I", 0)
    header += bytes((2, 1, 0x1F, 2, 0x0F)) + uleb(1) + struct.pack(endian + "I", 9) + uleb(0)
    program = b"\x00" + uleb(9) + b"\x02" + struct.pack(endian + "Q", 0x2000) + b"\x01\x00\x01\x01"
    body = struct.pack(endian + "HBBI", 5, 8, 0, len(header)) + header + program
    line = struct.pack(endian + "I", len(body)) + body
    elf = elf64_with_sections(
        ((".debug_line", line, 0), (".debug_line_str", b"/opt/src\x00main.c\x00", 0)),
        big_endian=True,
    )
    index, document_id = index_elf(tmp_path, elf)

    result = DwarfParser(index).parse(document_id)

    assert result.byte_order == "big"
    assert result.line_tables[0].files[0].path == "/opt/src/main.c"
    assert result.line_tables[0].rows[0].address == 0x2000


def test_parser_reads_dwarf5_debug_string_form(tmp_path: Path) -> None:
    content = elf64_with_sections(
        (
            (".debug_line", line_unit(5, string_form=0x0E), 0),
            (".debug_str", b"/src\x00main.c\x00", 0),
        )
    )
    index, document_id = index_elf(tmp_path, content)

    result = DwarfParser(index).parse(document_id)

    assert result.line_tables[0].files[0].path == "/src/main.c"


def test_parser_requires_explicit_legacy_address_size(tmp_path: Path) -> None:
    index, document_id = index_elf(
        tmp_path, elf64_with_sections(((".debug_line", line_unit(4), 0),))
    )

    with pytest.raises(DwarfParseError, match="explicit legacy address size"):
        DwarfParser(index).parse(document_id)


def test_parser_rejects_invalid_dwarf5_directory_index(tmp_path: Path) -> None:
    content = elf64_with_sections(
        ((".debug_line", line_unit(5, directory_index=1), 0),)
    )
    index, document_id = index_elf(tmp_path, content)

    with pytest.raises(DwarfParseError, match="invalid directory index"):
        DwarfParser(index).parse(document_id)


def test_parser_enforces_aggregate_path_entry_budget(tmp_path: Path) -> None:
    content = elf64_with_sections(
        ((".debug_line", line_unit(4) + line_unit(4), 0),)
    )
    index, document_id = index_elf(tmp_path, content)

    with pytest.raises(DwarfParseError, match="count exceeds"):
        DwarfParser(index, max_files=3, legacy_address_size=8).parse(document_id)


def test_parser_rejects_duplicate_string_sections(tmp_path: Path) -> None:
    content = elf64_with_sections(
        (
            (".debug_line", line_unit(5), 0),
            (".debug_str", b"first\x00", 0),
            (".debug_str", b"second\x00", 0),
        )
    )
    index, document_id = index_elf(tmp_path, content)

    with pytest.raises(DwarfParseError, match="duplicate DWARF section .debug_str"):
        DwarfParser(index).parse(document_id)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"\x00\x00\x00\x00", "unit extends"),
        (line_unit(5, unsupported_form=True), "form 0x1a is unsupported"),
    ],
)
def test_parser_rejects_malformed_units_and_unsupported_forms(
    tmp_path: Path, content: bytes, message: str
) -> None:
    index, document_id = index_elf(
        tmp_path, elf64_with_sections(((".debug_line", content, 0),))
    )

    with pytest.raises(DwarfParseError, match=message):
        DwarfParser(index).parse(document_id)


def test_parser_rejects_compressed_line_sections_and_row_overflow(tmp_path: Path) -> None:
    compressed_index, compressed_id = index_elf(
        tmp_path, elf64_with_sections(((".debug_line", line_unit(4), 0x800),)), "compressed.elf"
    )
    rows_index, rows_id = index_elf(
        tmp_path, elf64_with_sections(((".debug_line", line_unit(4), 0),)), "rows.elf"
    )

    with pytest.raises(DwarfParseError, match="compressed"):
        DwarfParser(compressed_index).parse(compressed_id)

    zdebug_index, zdebug_id = index_elf(
        tmp_path,
        elf64_with_sections(((".zdebug_line", b"compressed", 0),)),
        "zdebug.elf",
    )
    with pytest.raises(DwarfParseError, match="compressed"):
        DwarfParser(zdebug_index).parse(zdebug_id)

    with pytest.raises(DwarfParseError, match="row count"):
        DwarfParser(rows_index, max_rows=2, legacy_address_size=8).parse(rows_id)


def test_parser_reports_debug_sections_without_line_tables_and_rejects_changed_bytes(
    tmp_path: Path,
) -> None:
    no_line = elf64_with_sections(((".debug_info", b"metadata", 0),))
    index, document_id = index_elf(tmp_path, no_line, "inventory.elf")
    no_debug_index, no_debug_id = index_elf(tmp_path, elf64_with_sections(()), "plain.elf")
    changed_index, changed_id = index_elf(
        tmp_path, elf64_with_sections(((".debug_line", line_unit(4), 0),)), "changed.elf"
    )
    (tmp_path / "changed.elf").write_bytes(elf64_with_sections(()))

    result = DwarfParser(index).parse(document_id)
    empty = DwarfParser(no_debug_index).parse(no_debug_id)

    assert [section.name for section in result.debug_sections] == [".debug_info"]
    assert result.line_tables == ()
    assert empty.debug_sections == ()
    with pytest.raises(ValueError, match="differ"):
        DwarfParser(changed_index).parse(changed_id)


def test_parser_enforces_input_and_unit_count_bounds(tmp_path: Path) -> None:
    content = elf64_with_sections(((".debug_line", line_unit(4) + line_unit(4), 0),))
    index, document_id = index_elf(tmp_path, content)

    with pytest.raises(DwarfParseError, match="size limit"):
        DwarfParser(index, max_input_bytes=64).parse(document_id)
    with pytest.raises(DwarfParseError, match="unit count"):
        DwarfParser(index, max_units=1, legacy_address_size=8).parse(document_id)
