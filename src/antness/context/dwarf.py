"""Bounded DWARF debug-section and line-table inspection for indexed ELF files."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Literal, cast

from pydantic import Field

from antness.context.documents import DocumentIndex, DocumentSizeLimitError
from antness.context.elf import ElfFile, ElfParser, ElfSection, ElfSourceProvenance
from antness.core.models import ContractModel

DEFAULT_MAX_DWARF_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_DWARF_UNITS = 4096
DEFAULT_MAX_DWARF_FILES = 10_000
DEFAULT_MAX_DWARF_ROWS = 100_000
DEFAULT_MAX_DWARF_SECTIONS = 256
MAX_DWARF_STRING_BYTES = 4096
_SHF_COMPRESSED = 0x800
_SHT_NOBITS = 8
_DW_LNCT_PATH = 1
_DW_LNCT_DIRECTORY_INDEX = 2
_DW_FORM_DATA16 = 0x1E
_DW_FORM_STRING = 0x08
_DW_FORM_STRP = 0x0E
_DW_FORM_LINE_STRP = 0x1F
_DW_FORM_IMPLICIT_CONST = 0x21


class DwarfParseError(ValueError):
    """Indexed DWARF data is malformed or outside the supported bounded subset."""


class DwarfDebugSection(ContractModel):
    """Metadata for one recognized debug section; contents are not exposed."""

    name: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=0, le=DEFAULT_MAX_DWARF_BYTES)
    compressed: bool


class DwarfLineFile(ContractModel):
    """One source path declared by a line table; the path is never opened."""

    index: int = Field(ge=0, le=DEFAULT_MAX_DWARF_FILES)
    path: str = Field(min_length=1, max_length=MAX_DWARF_STRING_BYTES)
    directory_index: int = Field(ge=0, le=DEFAULT_MAX_DWARF_FILES)


class DwarfLineRow(ContractModel):
    """One decoded line-program row with an index into its table's file tuple."""

    address: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    file_index: int = Field(ge=0, le=DEFAULT_MAX_DWARF_FILES)
    line: int = Field(ge=-(1 << 63), le=(1 << 63) - 1)
    column: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    end_sequence: bool = False


class DwarfLineTable(ContractModel):
    """One compilation-unit line table and its bounded source-address rows."""

    section_offset: int = Field(ge=0, le=DEFAULT_MAX_DWARF_BYTES)
    version: Literal[2, 3, 4, 5]
    address_size: Literal[1, 2, 4, 8]
    directories: tuple[str, ...] = Field(max_length=DEFAULT_MAX_DWARF_FILES)
    files: tuple[DwarfLineFile, ...] = Field(max_length=DEFAULT_MAX_DWARF_FILES)
    rows: tuple[DwarfLineRow, ...] = Field(max_length=DEFAULT_MAX_DWARF_ROWS)


class DwarfInfo(ContractModel):
    """Debug-section inventory and supported line mappings tied to ELF provenance."""

    parser_id: Literal["dwarf-line-v1"] = "dwarf-line-v1"
    elf: ElfSourceProvenance
    elf_class: Literal[32, 64]
    byte_order: Literal["little", "big"]
    debug_sections: tuple[DwarfDebugSection, ...] = Field(max_length=DEFAULT_MAX_DWARF_SECTIONS)
    line_tables: tuple[DwarfLineTable, ...] = Field(max_length=DEFAULT_MAX_DWARF_UNITS)
    relocations_applied: Literal[False] = False


class _Reader:
    __slots__ = ("data", "endian", "limit", "position")

    def __init__(self, data: bytes, endian: str, *, position: int = 0, limit: int | None = None) -> None:
        self.data = data
        self.endian = endian
        self.limit = len(data) if limit is None else limit
        self.position = position
        if position < 0 or self.limit < position or self.limit > len(data):
            raise DwarfParseError("DWARF reader bounds are invalid")

    def read(self, size: int) -> bytes:
        if type(size) is not int or size < 0 or size > self.limit - self.position:
            raise DwarfParseError("DWARF value extends beyond its bounded section")
        start = self.position
        self.position += size
        return self.data[start : self.position]

    def uint(self, size: int) -> int:
        return int.from_bytes(self.read(size), "little" if self.endian == "<" else "big")

    def sint(self, size: int) -> int:
        return int.from_bytes(self.read(size), "little" if self.endian == "<" else "big", signed=True)

    def uleb(self) -> int:
        value = 0
        shift = 0
        for _ in range(10):
            byte = self.uint(1)
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                if value > 0xFFFF_FFFF_FFFF_FFFF:
                    raise DwarfParseError("DWARF ULEB128 exceeds 64 bits")
                return value
            shift += 7
        raise DwarfParseError("DWARF ULEB128 is overlong")

    def sleb(self) -> int:
        value = 0
        shift = 0
        for _ in range(10):
            byte = self.uint(1)
            value |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                if byte & 0x40:
                    value -= 1 << shift
                if not -(1 << 63) <= value < (1 << 63):
                    raise DwarfParseError("DWARF SLEB128 exceeds 64 bits")
                return value
        raise DwarfParseError("DWARF SLEB128 is overlong")

    def cstring(self) -> str:
        end_limit = min(self.limit, self.position + MAX_DWARF_STRING_BYTES + 1)
        end = self.data.find(b"\x00", self.position, end_limit)
        if end < 0:
            raise DwarfParseError("DWARF string is unterminated or exceeds the string limit")
        raw = self.data[self.position : end]
        self.position = end + 1
        try:
            return raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise DwarfParseError("DWARF path string is not valid UTF-8") from error


class DwarfParser:
    """Inspect debug-section inventory and DWARF v2-v5 line mappings.

    Compressed sections, source files, instructions, symbols and relocations are never
    executed or opened. For relocatable ELF objects, returned addresses are encoded
    section values because relocation processing is deliberately not implemented.
    """

    __slots__ = (
        "_index",
        "_legacy_address_size",
        "_max_bytes",
        "_max_files",
        "_max_rows",
        "_max_units",
    )

    def __init__(
        self,
        index: DocumentIndex,
        *,
        max_input_bytes: int = DEFAULT_MAX_DWARF_BYTES,
        max_units: int = DEFAULT_MAX_DWARF_UNITS,
        max_files: int = DEFAULT_MAX_DWARF_FILES,
        max_rows: int = DEFAULT_MAX_DWARF_ROWS,
        legacy_address_size: int | None = None,
    ) -> None:
        if not isinstance(index, DocumentIndex):
            raise TypeError("index must be a DocumentIndex")
        for name, value, maximum in (
            ("max_input_bytes", max_input_bytes, DEFAULT_MAX_DWARF_BYTES),
            ("max_units", max_units, DEFAULT_MAX_DWARF_UNITS),
            ("max_files", max_files, DEFAULT_MAX_DWARF_FILES),
            ("max_rows", max_rows, DEFAULT_MAX_DWARF_ROWS),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be between 1 and {maximum}")
        if legacy_address_size is not None and (
            type(legacy_address_size) is not int or legacy_address_size not in (1, 2, 4, 8)
        ):
            raise ValueError("legacy_address_size must be one of 1, 2, 4, 8, or None")
        self._index = index
        self._legacy_address_size = legacy_address_size
        self._max_bytes = max_input_bytes
        self._max_units = max_units
        self._max_files = max_files
        self._max_rows = max_rows

    def parse(self, document_id: str) -> DwarfInfo:
        """Return DWARF section inventory and supported source line tables."""
        document = self._index.get(document_id)
        if document.size_bytes > self._max_bytes:
            raise DwarfParseError("ELF/DWARF input exceeds the configured size limit")
        try:
            elf_bytes = self._index.read_content(document_id, max_bytes=self._max_bytes)
        except DocumentSizeLimitError as error:
            raise DwarfParseError("ELF/DWARF input exceeds the configured size limit") from error
        if len(elf_bytes) != document.size_bytes or len(elf_bytes) > self._max_bytes:
            raise DwarfParseError("ELF/DWARF input exceeds the configured size limit")
        elf = ElfParser(self._index, max_input_bytes=self._max_bytes).parse(document_id)
        relevant_names = {
            ".debug_line",
            ".debug_line.dwo",
            ".zdebug_line",
            ".zdebug_line.dwo",
            ".debug_line_str",
            ".debug_str",
        }
        for name in relevant_names:
            if sum(section.name == name for section in elf.sections) > 1:
                raise DwarfParseError(f"ELF contains duplicate DWARF section {name}")
        sections = {section.name: section for section in elf.sections if section.name is not None}
        debug_items = [
            section
            for section in elf.sections
            if section.name is not None and (section.name.startswith(".debug_") or section.name.startswith(".zdebug_"))
        ]
        if len(debug_items) > DEFAULT_MAX_DWARF_SECTIONS:
            raise DwarfParseError("ELF contains too many DWARF/debug sections")
        inventory = tuple(
            DwarfDebugSection(
                name=section.name or "",
                size_bytes=section.size_bytes,
                compressed=(section.name or "").startswith(".zdebug_")
                or bool(section.flags & _SHF_COMPRESSED),
            )
            for section in debug_items
        )
        line_candidates = [
            section
            for section in elf.sections
            if section.name in {".debug_line", ".debug_line.dwo", ".zdebug_line", ".zdebug_line.dwo"}
        ]
        if len(line_candidates) > 1:
            raise DwarfParseError("ELF contains multiple DWARF line sections")
        line_section = line_candidates[0] if line_candidates else None
        tables: tuple[DwarfLineTable, ...] = ()
        if line_section is not None:
            if line_section.name is None:
                raise DwarfParseError("DWARF line section name is unavailable")
            if line_section.section_type == _SHT_NOBITS:
                raise DwarfParseError("DWARF line section has no file-backed contents")
            if line_section.name.startswith(".zdebug_") or line_section.flags & _SHF_COMPRESSED:
                raise DwarfParseError("compressed DWARF line sections are not supported")
            line_data = _slice(elf_bytes, line_section.offset, line_section.size_bytes, "DWARF line section")
            line_str_data = self._optional_section_bytes(elf_bytes, sections.get(".debug_line_str"))
            debug_str_data = self._optional_section_bytes(elf_bytes, sections.get(".debug_str"))
            tables = self._parse_line_section(line_data, elf, line_str_data, debug_str_data)
        return DwarfInfo(
            elf=elf.source,
            elf_class=elf.elf_class,
            byte_order=elf.byte_order,
            debug_sections=inventory,
            line_tables=tables,
        )

    def _optional_section_bytes(self, content: bytes, section: ElfSection | None) -> bytes | None:
        if section is None:
            return None
        name = section.name
        if name is None:
            raise DwarfParseError("DWARF string section name is unavailable")
        section_type = section.section_type
        offset = section.offset
        size = section.size_bytes
        flags = section.flags
        if section_type == _SHT_NOBITS:
            raise DwarfParseError(f"DWARF string section {name} is not file-backed")
        if flags & _SHF_COMPRESSED or name.startswith(".zdebug_"):
            raise DwarfParseError(f"compressed DWARF string section {name} is not supported")
        return _slice(content, offset, size, f"DWARF string section {name}")

    def _parse_line_section(
        self, data: bytes, elf: ElfFile, line_str: bytes | None, debug_str: bytes | None
    ) -> tuple[DwarfLineTable, ...]:
        endian = "<" if elf.byte_order == "little" else ">"
        reader = _Reader(data, endian)
        tables: list[DwarfLineTable] = []
        total_rows = 0
        total_path_entries = 0
        while reader.position < len(data):
            if len(tables) >= self._max_units:
                raise DwarfParseError("DWARF line-unit count exceeds the configured limit")
            unit_offset = reader.position
            initial_length = reader.uint(4)
            if initial_length == 0xFFFF_FFFF:
                offset_size = 8
                unit_length = reader.uint(8)
            elif initial_length >= 0xFFFF_FFF0:
                raise DwarfParseError("DWARF line unit uses a reserved initial length")
            else:
                offset_size = 4
                unit_length = initial_length
            unit_end = reader.position + unit_length
            if unit_end <= reader.position or unit_end > len(data):
                raise DwarfParseError("DWARF line unit extends beyond its section")
            unit = _Reader(data, endian, position=reader.position, limit=unit_end)
            version = unit.uint(2)
            if version not in (2, 3, 4, 5):
                raise DwarfParseError(f"DWARF line-table version {version} is unsupported")
            if version == 5:
                address_size = unit.uint(1)
                segment_selector_size = unit.uint(1)
                if segment_selector_size != 0:
                    raise DwarfParseError("segmented DWARF line addresses are not supported")
            else:
                if self._legacy_address_size is None:
                    raise DwarfParseError(
                        "DWARF v2-v4 line tables require an explicit legacy address size"
                    )
                address_size = self._legacy_address_size
            if address_size not in (1, 2, 4, 8):
                raise DwarfParseError("DWARF line address size is unsupported")
            header_length = unit.uint(offset_size)
            header_end = unit.position + header_length
            if header_end < unit.position or header_end > unit_end:
                raise DwarfParseError("DWARF line header extends beyond its unit")
            minimum_instruction_length = unit.uint(1)
            if version >= 4:
                maximum_operations = unit.uint(1)
            else:
                maximum_operations = 1
            default_is_stmt = unit.uint(1)
            line_base = unit.sint(1)
            line_range = unit.uint(1)
            opcode_base = unit.uint(1)
            if (
                minimum_instruction_length == 0
                or maximum_operations == 0
                or default_is_stmt not in (0, 1)
                or line_range == 0
                or opcode_base == 0
            ):
                raise DwarfParseError("DWARF line-table parameters contain a zero divisor or opcode base")
            standard_lengths = tuple(unit.uint(1) for _ in range(opcode_base - 1))
            if unit.position > header_end:
                raise DwarfParseError("DWARF line opcode table exceeds its header")
            if version == 5:
                directories, files = self._read_v5_file_tables(
                    unit,
                    header_end,
                    offset_size,
                    line_str,
                    debug_str,
                    entry_budget=self._max_files - total_path_entries,
                )
            else:
                directories, files = self._read_legacy_file_tables(
                    unit, header_end, entry_budget=self._max_files - total_path_entries
                )
            if unit.position != header_end:
                raise DwarfParseError("DWARF line header length does not match its tables")
            program = _Reader(data, endian, position=header_end, limit=unit_end)
            rows, extra_files = self._run_line_program(
                program,
                version=version,
                address_size=address_size,
                offset_size=offset_size,
                minimum_instruction_length=minimum_instruction_length,
                maximum_operations=maximum_operations,
                default_is_stmt=default_is_stmt,
                line_base=line_base,
                line_range=line_range,
                opcode_base=opcode_base,
                standard_lengths=standard_lengths,
                directories=directories,
                files=files,
                entry_budget=self._max_files - total_path_entries - len(directories) - len(files),
                row_budget=self._max_rows - total_rows,
            )
            all_files = (*files, *extra_files)
            total_rows += len(rows)
            total_path_entries += len(directories) + len(all_files)
            tables.append(
                DwarfLineTable(
                    section_offset=unit_offset,
                    version=cast(Literal[2, 3, 4, 5], version),
                    address_size=cast(Literal[1, 2, 4, 8], address_size),
                    directories=directories,
                    files=all_files,
                    rows=rows,
                )
            )
            reader.position = unit_end
        return tuple(tables)

    def _read_legacy_file_tables(
        self, reader: _Reader, header_end: int, *, entry_budget: int
    ) -> tuple[tuple[str, ...], tuple[DwarfLineFile, ...]]:
        directories: list[str] = []
        while reader.position < header_end:
            value = reader.cstring()
            if not value:
                break
            directories.append(value)
            if len(directories) > entry_budget:
                raise DwarfParseError("DWARF aggregate path-entry count exceeds the configured limit")
        files: list[DwarfLineFile] = []
        while reader.position < header_end:
            filename = reader.cstring()
            if not filename:
                break
            directory_index = reader.uleb()
            if directory_index > self._max_files:
                raise DwarfParseError("DWARF file directory index exceeds the configured limit")
            reader.uleb()  # modification time
            reader.uleb()  # file size
            index = len(files) + 1
            files.append(
                DwarfLineFile(
                    index=index,
                    path=_join_source_path(filename, directory_index, directories, version5=False),
                    directory_index=directory_index,
                )
            )
            if len(directories) + len(files) > entry_budget:
                raise DwarfParseError("DWARF aggregate path-entry count exceeds the configured limit")
        return tuple(directories), tuple(files)

    def _read_v5_file_tables(
        self,
        reader: _Reader,
        header_end: int,
        offset_size: int,
        line_str: bytes | None,
        debug_str: bytes | None,
        *,
        entry_budget: int,
    ) -> tuple[tuple[str, ...], tuple[DwarfLineFile, ...]]:
        directory_formats = self._read_form_descriptors(reader)
        directory_count = self._bounded_count(reader.uleb(), "DWARF directory", entry_budget)
        directories: list[str] = []
        for _ in range(directory_count):
            values = self._read_form_entry(reader, directory_formats, offset_size, line_str, debug_str)
            path = values.get(_DW_LNCT_PATH)
            if not isinstance(path, str):
                raise DwarfParseError("DWARF v5 directory entry has no supported path form")
            directories.append(path)
        file_formats = self._read_form_descriptors(reader)
        file_count = self._bounded_count(reader.uleb(), "DWARF file", entry_budget - directory_count)
        files: list[DwarfLineFile] = []
        for index in range(file_count):
            values = self._read_form_entry(reader, file_formats, offset_size, line_str, debug_str)
            filename = values.get(_DW_LNCT_PATH)
            if not isinstance(filename, str):
                raise DwarfParseError("DWARF v5 file entry has no supported path form")
            directory_index = values.get(_DW_LNCT_DIRECTORY_INDEX, 0)
            if (
                type(directory_index) is not int
                or directory_index < 0
                or directory_index > self._max_files
            ):
                raise DwarfParseError("DWARF v5 directory index is invalid")
            files.append(
                DwarfLineFile(
                    index=index,
                    path=_join_source_path(filename, directory_index, directories, version5=True),
                    directory_index=directory_index,
                )
            )
        if reader.position > header_end:
            raise DwarfParseError("DWARF v5 file tables exceed their header")
        return tuple(directories), tuple(files)

    def _read_form_descriptors(self, reader: _Reader) -> tuple[tuple[int, int, int | None], ...]:
        count = reader.uint(1)
        if count > 32:
            raise DwarfParseError("DWARF line-table form descriptor count exceeds the limit")
        formats: list[tuple[int, int, int | None]] = []
        for _ in range(count):
            content_type = reader.uleb()
            form = reader.uleb()
            implicit_value = reader.sleb() if form == _DW_FORM_IMPLICIT_CONST else None
            formats.append((content_type, form, implicit_value))
        return tuple(formats)

    def _read_form_entry(
        self,
        reader: _Reader,
        formats: tuple[tuple[int, int, int | None], ...],
        offset_size: int,
        line_str: bytes | None,
        debug_str: bytes | None,
    ) -> dict[int, int | str | bytes | None]:
        values: dict[int, int | str | bytes | None] = {}
        for content_type, form, implicit_value in formats:
            value = self._read_form(reader, form, implicit_value, offset_size, line_str, debug_str)
            values[content_type] = value
        return values

    def _read_form(
        self,
        reader: _Reader,
        form: int,
        implicit_value: int | None,
        offset_size: int,
        line_str: bytes | None,
        debug_str: bytes | None,
    ) -> int | str | bytes | None:
        if form == _DW_FORM_IMPLICIT_CONST:
            return implicit_value
        if form == _DW_FORM_STRING:
            return reader.cstring()
        if form == _DW_FORM_LINE_STRP:
            return self._read_string_offset(reader, offset_size, line_str, ".debug_line_str")
        if form == _DW_FORM_STRP:
            return self._read_string_offset(reader, offset_size, debug_str, ".debug_str")
        if form == 0x05:
            return reader.uint(2)
        if form == 0x06:
            return reader.uint(4)
        if form == 0x07:
            return reader.uint(8)
        if form == 0x0B:
            return reader.uint(1)
        if form == 0x0C:
            return reader.uint(1)
        if form == 0x0D:
            return reader.sleb()
        if form == 0x0F:
            return reader.uleb()
        if form == 0x17:
            return reader.uint(offset_size)
        if form == 0x19:
            return 1
        if form == _DW_FORM_DATA16:
            return reader.read(16)
        if form in (0x09, 0x18):
            length = reader.uleb()
            return self._read_block(reader, length)
        if form == 0x0A:
            return self._read_block(reader, reader.uint(1))
        if form == 0x03:
            return self._read_block(reader, reader.uint(2))
        if form == 0x04:
            return self._read_block(reader, reader.uint(4))
        raise DwarfParseError(f"DWARF line-table form 0x{form:x} is unsupported")

    @staticmethod
    def _read_string_offset(
        reader: _Reader, offset_size: int, section: bytes | None, section_name: str
    ) -> str:
        offset = reader.uint(offset_size)
        if section is None:
            raise DwarfParseError(f"DWARF string reference requires missing {section_name}")
        if offset >= len(section):
            raise DwarfParseError(f"DWARF string offset is outside {section_name}")
        string_reader = _Reader(section, reader.endian, position=offset)
        return string_reader.cstring()

    @staticmethod
    def _read_block(reader: _Reader, length: int) -> bytes:
        if length > MAX_DWARF_STRING_BYTES:
            raise DwarfParseError("DWARF line-table block exceeds the configured bound")
        return reader.read(length)

    def _run_line_program(
        self,
        reader: _Reader,
        *,
        version: int,
        address_size: int,
        offset_size: int,
        minimum_instruction_length: int,
        maximum_operations: int,
        default_is_stmt: int,
        line_base: int,
        line_range: int,
        opcode_base: int,
        standard_lengths: tuple[int, ...],
        directories: tuple[str, ...],
        files: tuple[DwarfLineFile, ...],
        entry_budget: int,
        row_budget: int,
    ) -> tuple[tuple[DwarfLineRow, ...], tuple[DwarfLineFile, ...]]:
        rows: list[DwarfLineRow] = []
        extra_files: list[DwarfLineFile] = []
        address = 0
        operation_index = 0
        file_index = 0 if version == 5 else 1
        line = 1
        column = 0
        is_stmt = bool(default_is_stmt)

        def emit(end_sequence: bool = False) -> None:
            nonlocal rows
            minimum = 0 if version == 5 else 1
            maximum = len(files) + len(extra_files) - (1 if version == 5 else 0)
            if file_index < minimum or file_index > maximum:
                raise DwarfParseError("DWARF line row references an invalid file-table index")
            if len(rows) >= row_budget:
                raise DwarfParseError("DWARF line-row count exceeds the configured limit")
            rows.append(
                DwarfLineRow(
                    address=address,
                    file_index=file_index,
                    line=line,
                    column=column,
                    end_sequence=end_sequence,
                )
            )

        while reader.position < reader.limit:
            opcode = reader.uint(1)
            if opcode == 0:
                length = reader.uleb()
                if length < 1 or length > reader.limit - reader.position:
                    raise DwarfParseError("DWARF extended opcode length is invalid")
                extended_end = reader.position + length
                extended_reader = _Reader(
                    reader.data, reader.endian, position=reader.position, limit=extended_end
                )
                extended = extended_reader.uint(1)
                if extended == 1:  # DW_LNE_end_sequence
                    if extended_reader.position != extended_end:
                        raise DwarfParseError("DWARF end-sequence opcode has unexpected operands")
                    emit(end_sequence=True)
                    address, operation_index, file_index, line, column, is_stmt = (
                        0,
                        0,
                        0 if version == 5 else 1,
                        1,
                        0,
                        bool(default_is_stmt),
                    )
                elif extended == 2:  # DW_LNE_set_address
                    address = extended_reader.uint(address_size)
                    if extended_reader.position != extended_end:
                        raise DwarfParseError("DWARF set-address opcode has unexpected operands")
                    operation_index = 0
                elif extended == 3 and version < 5:  # DW_LNE_define_file
                    filename = extended_reader.cstring()
                    directory_index = extended_reader.uleb()
                    extended_reader.uleb()
                    extended_reader.uleb()
                    if extended_reader.position != extended_end:
                        raise DwarfParseError("DWARF define-file opcode has unexpected operands")
                    index = len(files) + len(extra_files) + 1
                    extra_files.append(
                        DwarfLineFile(
                            index=index,
                            path=_join_source_path(filename, directory_index, directories, version5=False),
                            directory_index=directory_index,
                        )
                    )
                    if len(extra_files) > entry_budget:
                        raise DwarfParseError("DWARF aggregate path-entry count exceeds the configured limit")
                elif extended == 4:  # DW_LNE_set_discriminator
                    extended_reader.uleb()
                    if extended_reader.position != extended_end:
                        raise DwarfParseError("DWARF discriminator opcode has unexpected operands")
                if extended_reader.position > extended_end:
                    raise DwarfParseError("DWARF extended opcode exceeds its declared length")
                reader.position = extended_end
                continue
            if opcode < opcode_base:
                if opcode == 1:  # DW_LNS_copy
                    emit()
                elif opcode == 2:  # DW_LNS_advance_pc
                    operation_index, address = _advance_address(
                        address, operation_index, reader.uleb(), maximum_operations,
                        minimum_instruction_length, address_size,
                    )
                elif opcode == 3:  # DW_LNS_advance_line
                    line = _advance_line(line, reader.sleb())
                elif opcode == 4:  # DW_LNS_set_file
                    file_index = reader.uleb()
                elif opcode == 5:  # DW_LNS_set_column
                    column = reader.uleb()
                elif opcode == 6:  # DW_LNS_negate_stmt
                    is_stmt = not is_stmt
                elif opcode == 8:  # DW_LNS_const_add_pc
                    operation_advance = (255 - opcode_base) // line_range
                    operation_index, address = _advance_address(
                        address, operation_index, operation_advance, maximum_operations,
                        minimum_instruction_length, address_size,
                    )
                elif opcode == 9:  # DW_LNS_fixed_advance_pc
                    address += reader.uint(2)
                    operation_index = 0
                    if address >= 1 << (8 * address_size):
                        raise DwarfParseError("DWARF line address exceeds its declared width")
                elif opcode == 12:  # DW_LNS_set_isa
                    reader.uleb()
                else:
                    for _ in range(standard_lengths[opcode - 1]):
                        reader.uleb()
                continue
            adjusted_opcode = opcode - opcode_base
            operation_advance = adjusted_opcode // line_range
            operation_index, address = _advance_address(
                address, operation_index, operation_advance, maximum_operations,
                minimum_instruction_length, address_size,
            )
            line = _advance_line(line, line_base + adjusted_opcode % line_range)
            emit()
        return tuple(rows), tuple(extra_files)

    def _bounded_count(self, value: int, label: str, budget: int) -> int:
        if value > budget:
            raise DwarfParseError(f"DWARF {label} count exceeds the configured limit")
        return value


def _advance_address(
    address: int,
    operation_index: int,
    operation_advance: int,
    maximum_operations: int,
    minimum_instruction_length: int,
    address_size: int,
) -> tuple[int, int]:
    operations = operation_index + operation_advance
    address += minimum_instruction_length * (operations // maximum_operations)
    operation_index = operations % maximum_operations
    if address >= 1 << (8 * address_size):
        raise DwarfParseError("DWARF line address exceeds its declared width")
    return operation_index, address


def _advance_line(line: int, line_advance: int) -> int:
    result = line + line_advance
    if not -(1 << 63) <= result < (1 << 63):
        raise DwarfParseError("DWARF line number exceeds its signed 64-bit range")
    return result


def _join_source_path(
    filename: str, directory_index: int, directories: tuple[str, ...] | list[str], *, version5: bool
) -> str:
    path = PurePosixPath(filename)
    if path.is_absolute():
        combined = filename
    elif version5:
        if directory_index >= len(directories):
            raise DwarfParseError("DWARF v5 file references an invalid directory index")
        directory = directories[directory_index]
        combined = str(PurePosixPath(directory) / path) if directory else filename
    else:
        if directory_index > len(directories):
            raise DwarfParseError("DWARF file references an invalid directory index")
        directory = directories[directory_index - 1] if directory_index else ""
        combined = str(PurePosixPath(directory) / path) if directory else filename
    if len(combined.encode("utf-8")) > MAX_DWARF_STRING_BYTES:
        raise DwarfParseError("DWARF source path exceeds the configured string limit")
    return combined


def _slice(data: bytes, offset: int, size: int, label: str) -> bytes:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise DwarfParseError(f"{label} lies outside the indexed ELF file")
    return data[offset : offset + size]
