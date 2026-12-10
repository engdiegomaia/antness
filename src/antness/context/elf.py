"""Bounded ELF metadata inspection for explicitly indexed local artifacts."""

from __future__ import annotations

import struct
from typing import Literal

from pydantic import Field

from antness.context.documents import DocumentIndex, DocumentSizeLimitError
from antness.core.models import ContractModel

DEFAULT_MAX_ELF_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_ELF_SECTIONS = 65_536
DEFAULT_MAX_ELF_PROGRAM_HEADERS = 32_768
ELF_MAGIC = b"\x7fELF"
_EI_CLASS = 4
_EI_DATA = 5
_EI_VERSION = 6
_ELF32 = 1
_ELF64 = 2
_ELFDATA2LSB = 1
_ELFDATA2MSB = 2
_SHN_UNDEF = 0
_SHN_XINDEX = 0xFFFF
_SHN_LORESERVE = 0xFF00
_PN_XNUM = 0xFFFF
_SHT_NULL = 0
_SHT_STRTAB = 3
_SHT_NOBITS = 8
_MAX_SECTION_NAME_BYTES = 4096


class ElfParseError(ValueError):
    """An indexed ELF artifact is malformed or violates inspection bounds."""


class ElfSourceProvenance(ContractModel):
    """Caller-declared source details bound to one indexed ELF content identity."""

    document_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    relative_path: str = Field(min_length=1, max_length=2048)
    revision: str = Field(min_length=1, max_length=128)
    provenance: str = Field(min_length=1, max_length=256)
    license_id: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=0, le=DEFAULT_MAX_ELF_BYTES)


class ElfSection(ContractModel):
    """One section header; section contents are not loaded or interpreted."""

    name: str | None = Field(default=None, max_length=_MAX_SECTION_NAME_BYTES)
    section_type: int = Field(ge=0, le=0xFFFF_FFFF)
    flags: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    address: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    offset: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    size_bytes: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    link: int = Field(ge=0, le=0xFFFF_FFFF)
    info: int = Field(ge=0, le=0xFFFF_FFFF)
    alignment: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    entry_size: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)


class ElfProgramHeader(ContractModel):
    """One segment/program-header descriptor without loading segment bytes."""

    segment_type: int = Field(ge=0, le=0xFFFF_FFFF)
    flags: int = Field(ge=0, le=0xFFFF_FFFF)
    offset: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    virtual_address: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    physical_address: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    file_size: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    memory_size: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    alignment: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)


class ElfFile(ContractModel):
    """Static ELF identity and bounded table metadata tied to indexed provenance."""

    parser_id: Literal["elf-metadata-v1"] = "elf-metadata-v1"
    elf_class: Literal[32, 64]
    byte_order: Literal["little", "big"]
    os_abi: int = Field(ge=0, le=255)
    abi_version: int = Field(ge=0, le=255)
    object_type: int = Field(ge=0, le=0xFFFF)
    machine: int = Field(ge=0, le=0xFFFF)
    entry_point: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    flags: int = Field(ge=0, le=0xFFFF_FFFF)
    source: ElfSourceProvenance
    sections: tuple[ElfSection, ...] = Field(max_length=DEFAULT_MAX_ELF_SECTIONS)
    program_headers: tuple[ElfProgramHeader, ...] = Field(max_length=DEFAULT_MAX_ELF_PROGRAM_HEADERS)


class ElfParser:
    """Inspect ELF32/ELF64 metadata from hash-verified indexed bytes.

    This parser does not execute, load, decompress, or analyze instructions from an
    ELF file. Table and string reads are bounded by the indexed file size and explicit
    entry-count limits. Extended ELF table counts are supported through section zero.
    """

    __slots__ = ("_index", "_max_bytes", "_max_program_headers", "_max_sections")

    def __init__(
        self,
        index: DocumentIndex,
        *,
        max_input_bytes: int = DEFAULT_MAX_ELF_BYTES,
        max_sections: int = DEFAULT_MAX_ELF_SECTIONS,
        max_program_headers: int = DEFAULT_MAX_ELF_PROGRAM_HEADERS,
    ) -> None:
        if not isinstance(index, DocumentIndex):
            raise TypeError("index must be a DocumentIndex")
        for name, value, maximum in (
            ("max_input_bytes", max_input_bytes, DEFAULT_MAX_ELF_BYTES),
            ("max_sections", max_sections, DEFAULT_MAX_ELF_SECTIONS),
            ("max_program_headers", max_program_headers, DEFAULT_MAX_ELF_PROGRAM_HEADERS),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be between 1 and {maximum}")
        self._index = index
        self._max_bytes = max_input_bytes
        self._max_sections = max_sections
        self._max_program_headers = max_program_headers

    def parse(self, document_id: str) -> ElfFile:
        """Parse bounded ELF identity, program headers, sections, and provenance."""
        document = self._index.get(document_id)
        if document.size_bytes > self._max_bytes:
            raise ElfParseError("ELF document exceeds the configured input size limit")
        try:
            content = self._index.read_content(document_id, max_bytes=self._max_bytes)
        except DocumentSizeLimitError as error:
            raise ElfParseError("ELF document exceeds the configured input size limit") from error
        if len(content) != document.size_bytes or len(content) > self._max_bytes:
            raise ElfParseError("ELF document exceeds the configured input size limit")
        if len(content) < 16 or content[:4] != ELF_MAGIC:
            raise ElfParseError("document does not contain an ELF identification header")
        elf_class = content[_EI_CLASS]
        data_encoding = content[_EI_DATA]
        if elf_class not in (_ELF32, _ELF64):
            raise ElfParseError("ELF class is unsupported")
        if data_encoding not in (_ELFDATA2LSB, _ELFDATA2MSB):
            raise ElfParseError("ELF byte order is unsupported")
        if content[_EI_VERSION] != 1:
            raise ElfParseError("ELF identification version is unsupported")
        endian = "<" if data_encoding == _ELFDATA2LSB else ">"
        byte_order: Literal["little", "big"] = "little" if endian == "<" else "big"
        class_bits: Literal[32, 64] = 32 if elf_class == _ELF32 else 64
        header_format = endian + ("HHIIIIIHHHHHH" if elf_class == _ELF32 else "HHIQQQIHHHHHH")
        header_size = 16 + struct.calcsize(header_format)
        self._require_range(len(content), 0, header_size, "ELF header")
        (
            object_type,
            machine,
            version,
            entry_point,
            program_offset,
            section_offset,
            flags,
            declared_header_size,
            program_entry_size,
            program_count_raw,
            section_entry_size,
            section_count_raw,
            section_names_raw,
        ) = struct.unpack_from(header_format, content, 16)
        if version != 1:
            raise ElfParseError("ELF header version is unsupported")
        if declared_header_size != header_size:
            raise ElfParseError("ELF header size does not match its class")
        section_format = endian + ("IIIIIIIIII" if elf_class == _ELF32 else "IIQQQQIIQQ")
        section_size = struct.calcsize(section_format)
        program_format = endian + ("IIIIIIII" if elf_class == _ELF32 else "IIQQQQQQ")
        program_size = struct.calcsize(program_format)
        section_zero: tuple[int, ...] | None = None
        needs_section_zero = (
            (section_count_raw == 0 and section_offset != 0)
            or section_names_raw == _SHN_XINDEX
            or program_count_raw == _PN_XNUM
        )
        if needs_section_zero:
            if section_offset == 0 or section_entry_size < section_size:
                raise ElfParseError("ELF extended table counts require a valid section header zero")
            self._require_range(len(content), section_offset, section_entry_size, "section header zero")
            section_zero = struct.unpack_from(section_format, content, section_offset)
        section_count = section_count_raw
        if section_count_raw == 0 and section_offset != 0:
            assert section_zero is not None
            section_count = section_zero[5]
        section_names_index = section_names_raw
        if section_names_raw == _SHN_XINDEX:
            assert section_zero is not None
            section_names_index = section_zero[6]
        program_count = program_count_raw
        if program_count_raw == _PN_XNUM:
            assert section_zero is not None
            program_count = section_zero[7]
        if section_count > self._max_sections:
            raise ElfParseError("ELF section count exceeds the configured limit")
        if program_count > self._max_program_headers:
            raise ElfParseError("ELF program-header count exceeds the configured limit")
        if section_count and section_offset == 0:
            raise ElfParseError("ELF section count is nonzero but section table offset is zero")
        if program_count and program_offset == 0:
            raise ElfParseError("ELF program-header count is nonzero but table offset is zero")
        if section_count and section_entry_size < section_size:
            raise ElfParseError("ELF section-header entry size is smaller than its class requires")
        if program_count and program_entry_size < program_size:
            raise ElfParseError("ELF program-header entry size is smaller than its class requires")
        self._require_table_range(
            len(content), section_offset, section_entry_size, section_count, "section-header table"
        )
        self._require_table_range(
            len(content), program_offset, program_entry_size, program_count, "program-header table"
        )
        raw_sections = tuple(
            struct.unpack_from(section_format, content, section_offset + index * section_entry_size)
            for index in range(section_count)
        )
        sections = self._name_sections(content, raw_sections, section_names_index)
        program_headers = self._parse_program_headers(
            content, program_offset, program_entry_size, program_count, program_format
        )
        source = ElfSourceProvenance(
            document_id=document.document_id,
            content_sha256=document.content_sha256,
            relative_path=document.relative_path,
            revision=document.metadata.revision,
            provenance=document.metadata.provenance,
            license_id=document.metadata.license_id,
            size_bytes=document.size_bytes,
        )
        return ElfFile(
            elf_class=class_bits,
            byte_order=byte_order,
            os_abi=content[7],
            abi_version=content[8],
            object_type=object_type,
            machine=machine,
            entry_point=entry_point,
            flags=flags,
            source=source,
            sections=sections,
            program_headers=program_headers,
        )

    def _name_sections(
        self,
        content: bytes,
        raw_sections: tuple[tuple[int, ...], ...],
        names_index: int,
    ) -> tuple[ElfSection, ...]:
        if names_index == _SHN_UNDEF:
            string_table = None
        else:
            if names_index >= len(raw_sections):
                raise ElfParseError("ELF section-name table index is out of range")
            name_table_header = raw_sections[names_index]
            if name_table_header[1] != _SHT_STRTAB:
                raise ElfParseError("ELF section-name table does not reference a string table")
            string_table = self._section_content(content, name_table_header, "section-name string table")
        sections: list[ElfSection] = []
        for values in raw_sections:
            (
                name_offset,
                section_type,
                flags,
                address,
                offset,
                size,
                link,
                info,
                alignment,
                entry_size,
            ) = values
            if section_type != _SHT_NOBITS:
                self._require_range(len(content), offset, size, "section contents")
            name = None if string_table is None else self._read_string(string_table, name_offset)
            sections.append(
                ElfSection(
                    name=name,
                    section_type=section_type,
                    flags=flags,
                    address=address,
                    offset=offset,
                    size_bytes=size,
                    link=link,
                    info=info,
                    alignment=alignment,
                    entry_size=entry_size,
                )
            )
        return tuple(sections)

    def _parse_program_headers(
        self,
        content: bytes,
        offset: int,
        entry_size: int,
        count: int,
        program_format: str,
    ) -> tuple[ElfProgramHeader, ...]:
        headers: list[ElfProgramHeader] = []
        for index in range(count):
            values = struct.unpack_from(program_format, content, offset + index * entry_size)
            if program_format.endswith("IIIIIIII"):
                segment_type, file_offset, virtual, physical, file_size, memory_size, flags, alignment = values
            else:
                segment_type, flags, file_offset, virtual, physical, file_size, memory_size, alignment = values
            if segment_type != 0:
                self._require_range(len(content), file_offset, file_size, "program segment")
            if segment_type == 1 and file_size > memory_size:
                raise ElfParseError("ELF loadable segment file size exceeds memory size")
            if (
                segment_type == 1
                and alignment not in (0, 1)
                and (alignment & (alignment - 1) or virtual % alignment != file_offset % alignment)
            ):
                raise ElfParseError("ELF loadable segment alignment is invalid")
            headers.append(
                ElfProgramHeader(
                    segment_type=segment_type,
                    flags=flags,
                    offset=file_offset,
                    virtual_address=virtual,
                    physical_address=physical,
                    file_size=file_size,
                    memory_size=memory_size,
                    alignment=alignment,
                )
            )
        return tuple(headers)

    def _section_content(self, content: bytes, header: tuple[int, ...], label: str) -> bytes:
        offset, size = header[4], header[5]
        self._require_range(len(content), offset, size, label)
        return content[offset : offset + size]

    @staticmethod
    def _read_string(table: bytes, offset: int) -> str:
        if offset == 0:
            return ""
        if offset >= len(table):
            raise ElfParseError("ELF section name offset is outside its string table")
        end_limit = min(len(table), offset + _MAX_SECTION_NAME_BYTES + 1)
        end = table.find(b"\x00", offset, end_limit)
        if end < 0:
            raise ElfParseError("ELF section name is not NUL-terminated within the size limit")
        try:
            return table[offset:end].decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise ElfParseError("ELF section name is not valid UTF-8") from error

    @staticmethod
    def _require_range(file_size: int, offset: int, size: int, label: str) -> None:
        if offset < 0 or size < 0 or offset > file_size or size > file_size - offset:
            raise ElfParseError(f"ELF {label} lies outside the indexed file")

    @classmethod
    def _require_table_range(
        cls, file_size: int, offset: int, entry_size: int, count: int, label: str
    ) -> None:
        total_size = entry_size * count
        cls._require_range(file_size, offset, total_size, label)
