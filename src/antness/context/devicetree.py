"""Bounded inspection of indexed Flattened Device Tree blobs."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal, cast

from pydantic import Field, ValidationError

from antness.context.documents import DocumentIndex, DocumentSizeLimitError, IndexedDocument
from antness.core.models import ContractModel

DEFAULT_MAX_DTB_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_DTB_NODES = 100_000
DEFAULT_MAX_DTB_PROPERTIES = 200_000
DEFAULT_MAX_DTB_DEPTH = 64
DEFAULT_MAX_DTB_RESERVATIONS = 4096
DEFAULT_MAX_DTB_NAME_BYTES = 255
_FDT_MAGIC = 0xD00D_FEED
_FDT_BEGIN_NODE = 1
_FDT_END_NODE = 2
_FDT_PROP = 3
_FDT_NOP = 4
_FDT_END = 9
_PHANDLE_PROPERTY_NAMES = ("phandle", "linux,phandle")


class DeviceTreeParseError(ValueError):
    """Indexed FDT/DTB data is malformed or outside the supported bounded subset."""


class DeviceTreeSourceProvenance(ContractModel):
    """Caller-declared source metadata bound to indexed DTB bytes."""

    document_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    relative_path: str = Field(min_length=1, max_length=2048)
    revision: str = Field(min_length=1, max_length=128)
    provenance: str = Field(min_length=1, max_length=256)
    license_id: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=0, le=DEFAULT_MAX_DTB_BYTES)


class DeviceTreeProperty(ContractModel):
    """Exact property bytes represented as bounded hex and a content digest."""

    name: str = Field(min_length=1, max_length=DEFAULT_MAX_DTB_NAME_BYTES)
    length_bytes: int = Field(ge=0, le=DEFAULT_MAX_DTB_BYTES)
    value_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    value_hex: str = Field(max_length=DEFAULT_MAX_DTB_BYTES * 2)


class DeviceTreeNode(ContractModel):
    """One declared node and its explicit parent/child indexes."""

    path: str = Field(min_length=1, max_length=16_384)
    name: str = Field(min_length=1, max_length=DEFAULT_MAX_DTB_NAME_BYTES)
    parent_path: str | None = Field(default=None, max_length=16_384)
    children: tuple[str, ...] = Field(max_length=DEFAULT_MAX_DTB_NODES)
    phandle: int | None = Field(default=None, ge=1, le=0xFFFF_FFFE)
    properties: tuple[DeviceTreeProperty, ...] = Field(max_length=DEFAULT_MAX_DTB_PROPERTIES)


class DeviceTreeRelationship(ContractModel):
    """A declared tree edge or a property-backed phandle reference."""

    relationship_type: Literal["parent_child", "phandle_reference"]
    source_path: str = Field(min_length=1, max_length=16_384)
    target_path: str | None = Field(default=None, max_length=16_384)
    property_name: str | None = Field(default=None, max_length=DEFAULT_MAX_DTB_NAME_BYTES)
    phandle: int | None = Field(default=None, ge=0, le=0xFFFF_FFFF)


class DeviceTreeInfo(ContractModel):
    """Bounded DTB declarations; relationships do not assert physical wiring."""

    parser_id: Literal["fdt-declarations-v1"] = "fdt-declarations-v1"
    source: DeviceTreeSourceProvenance
    fdt_version: Literal[16, 17]
    total_size_bytes: int = Field(ge=40, le=DEFAULT_MAX_DTB_BYTES)
    reservation_count: int = Field(ge=0, le=DEFAULT_MAX_DTB_RESERVATIONS)
    nodes: tuple[DeviceTreeNode, ...] = Field(max_length=DEFAULT_MAX_DTB_NODES)
    relationships: tuple[DeviceTreeRelationship, ...] = Field(max_length=300_000)


@dataclass(frozen=True, slots=True)
class _Property:
    name: str
    value: bytes


@dataclass(slots=True)
class _Node:
    name: str
    path: str
    parent_path: str | None
    children: list[str] = field(default_factory=list)
    properties: list[_Property] = field(default_factory=list)
    property_names: set[str] = field(default_factory=set)
    child_names: set[str] = field(default_factory=set)
    has_children: bool = False


class _Reader:
    __slots__ = ("data", "limit", "position")

    def __init__(self, data: bytes, *, position: int, limit: int) -> None:
        if position < 0 or limit < position or limit > len(data):
            raise DeviceTreeParseError("FDT reader bounds are invalid")
        self.data = data
        self.position = position
        self.limit = limit

    def read(self, size: int) -> bytes:
        if type(size) is not int or size < 0 or size > self.limit - self.position:
            raise DeviceTreeParseError("FDT value extends beyond its bounded block")
        start = self.position
        self.position += size
        return self.data[start : self.position]

    def u32(self) -> int:
        return int.from_bytes(self.read(4), "big")

    def cstring(self, *, max_bytes: int, label: str) -> str:
        end_limit = min(self.limit, self.position + max_bytes + 1)
        end = self.data.find(b"\x00", self.position, end_limit)
        if end < 0:
            raise DeviceTreeParseError(f"FDT {label} is unterminated or exceeds its size limit")
        raw = self.data[self.position : end]
        self.position = end + 1
        try:
            return raw.decode("ascii", errors="strict")
        except UnicodeDecodeError as error:
            raise DeviceTreeParseError(f"FDT {label} is not ASCII") from error

    def align4(self) -> None:
        aligned = (self.position + 3) & ~3
        padding = self.read(aligned - self.position)
        if any(padding):
            raise DeviceTreeParseError("FDT alignment padding must contain zero bytes")


class DeviceTreeParser:
    """Inspect FDT v16-v17 node and property declarations from indexed local bytes.

    The parser never loads a tree into firmware, executes data, reads a source file, or
    claims that declared relationships describe verified physical wiring. Unknown
    property encodings remain opaque byte strings.
    """

    __slots__ = ("_index", "_max_bytes", "_max_depth", "_max_nodes", "_max_properties")

    def __init__(
        self,
        index: DocumentIndex,
        *,
        max_input_bytes: int = DEFAULT_MAX_DTB_BYTES,
        max_nodes: int = DEFAULT_MAX_DTB_NODES,
        max_properties: int = DEFAULT_MAX_DTB_PROPERTIES,
        max_depth: int = DEFAULT_MAX_DTB_DEPTH,
    ) -> None:
        if not isinstance(index, DocumentIndex):
            raise TypeError("index must be a DocumentIndex")
        for name, value, maximum in (
            ("max_input_bytes", max_input_bytes, DEFAULT_MAX_DTB_BYTES),
            ("max_nodes", max_nodes, DEFAULT_MAX_DTB_NODES),
            ("max_properties", max_properties, DEFAULT_MAX_DTB_PROPERTIES),
            ("max_depth", max_depth, DEFAULT_MAX_DTB_DEPTH),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be between 1 and {maximum}")
        self._index = index
        self._max_bytes = max_input_bytes
        self._max_nodes = max_nodes
        self._max_properties = max_properties
        self._max_depth = max_depth

    def parse(self, document_id: str) -> DeviceTreeInfo:
        """Parse one indexed ``.dtb`` or ``.dtbo`` and preserve declared provenance."""
        document = self._index.get(document_id)
        if PurePosixPath(document.relative_path).suffix.lower() not in {".dtb", ".dtbo"}:
            raise DeviceTreeParseError("FDT parser requires an indexed .dtb or .dtbo document")
        if document.size_bytes > self._max_bytes:
            raise DeviceTreeParseError("DTB exceeds the configured input size limit")
        try:
            content = self._index.read_content(document_id, max_bytes=self._max_bytes)
        except DocumentSizeLimitError as error:
            raise DeviceTreeParseError("DTB exceeds the configured input size limit") from error
        if len(content) != document.size_bytes or len(content) > self._max_bytes:
            raise DeviceTreeParseError("DTB exceeds the configured input size limit")
        version, total_size, reservation_count, strings, structure_start, structure_end = (
            self._read_header_and_blocks(content)
        )
        nodes = self._read_structure(
            content, structure_start, structure_end, strings, version=version
        )
        return self._build_result(
            document,
            nodes,
            version=version,
            total_size=total_size,
            reservation_count=reservation_count,
        )

    def _read_header_and_blocks(
        self, content: bytes
    ) -> tuple[int, int, int, bytes, int, int]:
        if len(content) < 28:
            raise DeviceTreeParseError("DTB header is truncated")
        magic, total_size, structure_offset, strings_offset, reservation_offset = (
            int.from_bytes(content[offset : offset + 4], "big") for offset in range(0, 20, 4)
        )
        version = int.from_bytes(content[20:24], "big")
        last_compatible_version = int.from_bytes(content[24:28], "big")
        if magic != _FDT_MAGIC:
            raise DeviceTreeParseError("document does not contain an FDT header")
        if version not in (16, 17) or last_compatible_version > version or last_compatible_version > 17:
            raise DeviceTreeParseError("FDT version or compatibility level is unsupported")
        header_size = 36 if version == 16 else 40
        if len(content) < header_size:
            raise DeviceTreeParseError("DTB header is truncated")
        strings_size = int.from_bytes(content[32:36], "big")
        structure_size = int.from_bytes(content[36:40], "big") if version == 17 else None
        if total_size < 40 or total_size != len(content) or total_size > self._max_bytes:
            raise DeviceTreeParseError("FDT total size does not match the indexed input size")
        if (
            structure_offset < header_size
            or strings_offset < header_size
            or reservation_offset < header_size
        ):
            raise DeviceTreeParseError("FDT block offset overlaps its header")
        if structure_offset % 4 or reservation_offset % 8:
            raise DeviceTreeParseError("FDT structure or reservation block is misaligned")
        if version == 17:
            assert structure_size is not None
            structure_end = structure_offset + structure_size
            if structure_size == 0 or structure_end > total_size:
                raise DeviceTreeParseError("FDT structure block is outside the declared total size")
        else:
            if strings_offset <= structure_offset:
                raise DeviceTreeParseError("FDT v16 structure block boundary cannot be determined")
            structure_end = strings_offset
        strings_end = strings_offset + strings_size
        if strings_end > total_size:
            raise DeviceTreeParseError("FDT strings block is outside the declared total size")
        if strings_offset < structure_end and strings_end > structure_offset:
            raise DeviceTreeParseError("FDT structure and strings blocks overlap")
        if version == 17 and strings_offset == structure_offset:
            raise DeviceTreeParseError("FDT structure and strings blocks overlap")
        reservation_count, reservation_end = self._read_reservations(
            content, reservation_offset, total_size
        )
        for start, end, label in (
            (structure_offset, structure_end, "structure"),
            (strings_offset, strings_end, "strings"),
            (reservation_offset, reservation_end, "reservation"),
        ):
            if start < 40 or end > total_size or end < start:
                raise DeviceTreeParseError(f"FDT {label} block is outside the total size")
        if _overlap(reservation_offset, reservation_end, structure_offset, structure_end):
            raise DeviceTreeParseError("FDT reservation and structure blocks overlap")
        if _overlap(reservation_offset, reservation_end, strings_offset, strings_end):
            raise DeviceTreeParseError("FDT reservation and strings blocks overlap")
        strings = content[strings_offset:strings_end]
        return version, total_size, reservation_count, strings, structure_offset, structure_end

    def _read_reservations(self, content: bytes, offset: int, total_size: int) -> tuple[int, int]:
        reader = _Reader(content, position=offset, limit=total_size)
        count = 0
        while True:
            address = int.from_bytes(reader.read(8), "big")
            size = int.from_bytes(reader.read(8), "big")
            if address == 0 and size == 0:
                return count, reader.position
            count += 1
            if count > DEFAULT_MAX_DTB_RESERVATIONS:
                raise DeviceTreeParseError("FDT reservation count exceeds the configured limit")

    def _read_structure(
        self, content: bytes, start: int, end: int, strings: bytes, *, version: int
    ) -> list[_Node]:
        reader = _Reader(content, position=start, limit=end)
        stack: list[_Node] = []
        nodes: list[_Node] = []
        paths: set[str] = set()
        property_count = 0
        root_seen = False
        root_closed = False
        tree_ended = False
        while reader.position < end:
            token = reader.u32()
            if token == _FDT_BEGIN_NODE:
                if root_closed:
                    raise DeviceTreeParseError("FDT node appears after the root node closed")
                name = reader.cstring(max_bytes=DEFAULT_MAX_DTB_NAME_BYTES, label="node name")
                reader.align4()
                if not stack:
                    if root_seen or name:
                        raise DeviceTreeParseError("FDT must contain exactly one unnamed root node")
                    path = "/"
                    parent_path = None
                    root_seen = True
                else:
                    if not name or "/" in name:
                        raise DeviceTreeParseError("FDT child node name is invalid")
                    if len(stack) >= self._max_depth:
                        raise DeviceTreeParseError("FDT node depth exceeds the configured limit")
                    parent = stack[-1]
                    if name in parent.child_names:
                        raise DeviceTreeParseError("FDT contains duplicate sibling node names")
                    parent.has_children = True
                    path = f"{parent.path.rstrip('/')}/{name}"
                    parent_path = parent.path
                    parent.child_names.add(name)
                    parent.children.append(path)
                if path in paths:
                    raise DeviceTreeParseError("FDT contains duplicate node paths")
                paths.add(path)
                if len(nodes) >= self._max_nodes:
                    raise DeviceTreeParseError("FDT node count exceeds the configured limit")
                node = _Node(name=name or "/", path=path, parent_path=parent_path)
                nodes.append(node)
                stack.append(node)
            elif token == _FDT_END_NODE:
                if not stack:
                    raise DeviceTreeParseError("FDT end-node token has no open node")
                stack.pop()
                if not stack:
                    root_closed = True
            elif token == _FDT_PROP:
                if not stack or root_closed:
                    raise DeviceTreeParseError("FDT property token is outside an open node")
                value_size = reader.u32()
                name_offset = reader.u32()
                name = _string_at(strings, name_offset)
                node = stack[-1]
                if node.has_children:
                    raise DeviceTreeParseError("FDT properties must precede child nodes")
                if name in node.property_names:
                    raise DeviceTreeParseError("FDT node contains a duplicate property name")
                value = reader.read(value_size)
                reader.align4()
                property_count += 1
                if property_count > self._max_properties:
                    raise DeviceTreeParseError("FDT property count exceeds the configured limit")
                node.property_names.add(name)
                node.properties.append(_Property(name=name, value=value))
            elif token == _FDT_NOP:
                continue
            elif token == _FDT_END:
                if not root_seen or not root_closed or stack:
                    raise DeviceTreeParseError("FDT end token appears before the root node is complete")
                tree_ended = True
                trailing = reader.read(reader.limit - reader.position)
                if (version == 17 and trailing) or any(trailing):
                    raise DeviceTreeParseError("FDT structure has nonzero data after its end token")
                break
            else:
                raise DeviceTreeParseError(f"FDT structure contains unknown token {token}")
        if not tree_ended:
            raise DeviceTreeParseError("FDT structure block has no end token")
        return nodes

    def _build_result(
        self,
        document: IndexedDocument,
        builders: list[_Node],
        *,
        version: int,
        total_size: int,
        reservation_count: int,
    ) -> DeviceTreeInfo:
        phandles: dict[int, str] = {}
        node_phandles: dict[str, int] = {}
        for node in builders:
            values = {
                item.name: item.value
                for item in node.properties
                if item.name in _PHANDLE_PROPERTY_NAMES
            }
            if not values:
                continue
            if any(len(value) != 4 for value in values.values()):
                raise DeviceTreeParseError("FDT phandle declarations must contain one 32-bit cell")
            numbers = {int.from_bytes(value, "big") for value in values.values()}
            if len(numbers) != 1:
                raise DeviceTreeParseError("FDT phandle aliases declare different values")
            phandle = numbers.pop()
            if phandle in (0, 0xFFFF_FFFF):
                raise DeviceTreeParseError("FDT node declares a reserved phandle value")
            if phandle in phandles:
                raise DeviceTreeParseError("FDT phandle value is declared by multiple nodes")
            phandles[phandle] = node.path
            node_phandles[node.path] = phandle

        nodes: list[DeviceTreeNode] = []
        relationships: list[DeviceTreeRelationship] = []
        for node in builders:
            properties = tuple(
                DeviceTreeProperty(
                    name=item.name,
                    length_bytes=len(item.value),
                    value_sha256=hashlib.sha256(item.value).hexdigest(),
                    value_hex=item.value.hex(),
                )
                for item in node.properties
            )
            nodes.append(
                DeviceTreeNode(
                    path=node.path,
                    name=node.name,
                    parent_path=node.parent_path,
                    children=tuple(node.children),
                    phandle=node_phandles.get(node.path),
                    properties=properties,
                )
            )
            if node.parent_path is not None:
                relationships.append(
                    DeviceTreeRelationship(
                        relationship_type="parent_child",
                        source_path=node.parent_path,
                        target_path=node.path,
                    )
                )
            for item in node.properties:
                if item.name != "interrupt-parent":
                    continue
                if len(item.value) != 4:
                    raise DeviceTreeParseError("FDT interrupt-parent must contain one 32-bit phandle")
                number = int.from_bytes(item.value, "big")
                relationships.append(
                    DeviceTreeRelationship(
                        relationship_type="phandle_reference",
                        source_path=node.path,
                        target_path=phandles.get(number),
                        property_name=item.name,
                        phandle=number,
                    )
                )
        try:
            return DeviceTreeInfo(
                source=DeviceTreeSourceProvenance(
                    document_id=document.document_id,
                    content_sha256=document.content_sha256,
                    relative_path=document.relative_path,
                    revision=document.metadata.revision,
                    provenance=document.metadata.provenance,
                    license_id=document.metadata.license_id,
                    size_bytes=document.size_bytes,
                ),
                fdt_version=cast(Literal[16, 17], version),
                total_size_bytes=total_size,
                reservation_count=reservation_count,
                nodes=tuple(nodes),
                relationships=tuple(relationships),
            )
        except ValidationError as error:
            raise DeviceTreeParseError("FDT declarations exceed the result contract bounds") from error


def _string_at(strings: bytes, offset: int) -> str:
    if type(offset) is not int or offset < 0 or offset >= len(strings):
        raise DeviceTreeParseError("FDT property name offset is outside the strings block")
    reader = _Reader(strings, position=offset, limit=len(strings))
    return reader.cstring(max_bytes=DEFAULT_MAX_DTB_NAME_BYTES, label="property name")


def _overlap(first_start: int, first_end: int, second_start: int, second_end: int) -> bool:
    return first_start < second_end and second_start < first_end
