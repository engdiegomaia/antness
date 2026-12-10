"""Host contract tests for bounded indexed FDT/DTB parsing."""

from __future__ import annotations

import struct
from collections.abc import Callable
from pathlib import Path

import pytest

from antness.context import (
    DeviceTreeParseError,
    DeviceTreeParser,
    DocumentIndex,
    DocumentSourceMetadata,
)

FDT_MAGIC = 0xD00D_FEED
type NodeFixture = tuple[str, tuple[tuple[str, bytes], ...], tuple[NodeFixture, ...]]


def pad4(value: bytes) -> bytes:
    return value + bytes((-len(value)) % 4)


def build_dtb(
    children: tuple[NodeFixture, ...] = (),
    *,
    root_properties: tuple[tuple[str, bytes], ...] = (),
    version: int = 17,
    reservations: tuple[tuple[int, int], ...] = (),
) -> bytes:
    strings = bytearray()
    name_offsets: dict[str, int] = {}

    def add_names(properties: tuple[tuple[str, bytes], ...]) -> None:
        for name, _ in properties:
            if name not in name_offsets:
                name_offsets[name] = len(strings)
                strings.extend(name.encode("ascii") + b"\x00")

    def encode_node(
        name: str,
        properties: tuple[tuple[str, bytes], ...],
        subnodes: tuple[NodeFixture, ...],
    ) -> bytes:
        add_names(properties)
        output = bytearray(struct.pack(">I", 1))
        output.extend(pad4(name.encode("ascii") + b"\x00"))
        for property_name, value in properties:
            output.extend(struct.pack(">III", 3, len(value), name_offsets[property_name]))
            output.extend(pad4(value))
        for child_name, child_properties, grandchildren in subnodes:
            output.extend(encode_node(child_name, child_properties, grandchildren))
        output.extend(struct.pack(">I", 2))
        return bytes(output)

    structure = encode_node("", root_properties, children) + struct.pack(">I", 9)
    reservation_block = b"".join(struct.pack(">QQ", address, size) for address, size in reservations)
    reservation_block += bytes(16)
    reserve_offset = 40
    structure_offset = reserve_offset + len(reservation_block)
    strings_offset = structure_offset + len(structure)
    total_size = strings_offset + len(strings)
    header_fields = (
        FDT_MAGIC,
        total_size,
        structure_offset,
        strings_offset,
        reserve_offset,
        version,
        min(version, 16),
        0,
        len(strings),
    )
    header = struct.pack(">9I", *header_fields)
    if version >= 17:
        header += struct.pack(">I", len(structure))
    else:
        header += bytes(4)  # Keep the reservation block 8-byte aligned after the v16 header.
    return header + reservation_block + structure + bytes(strings)


def index_dtb(tmp_path: Path, content: bytes, name: str = "board.dtb") -> tuple[DocumentIndex, str]:
    (tmp_path / name).write_bytes(content)
    index = DocumentIndex(tmp_path)
    record = index.index(
        name,
        metadata=DocumentSourceMetadata(
            revision="board-tree-3",
            provenance="workspace:build/board.dtb",
            license_id="MIT",
        ),
    )
    return index, record.document_id


@pytest.mark.parametrize("version", [16, 17])
def test_parser_extracts_nodes_properties_and_declared_relationships(
    tmp_path: Path, version: int
) -> None:
    content = build_dtb(
        (
            ("soc", (("compatible", b"simple-bus\x00"),), (
                ("interrupt-controller@0", (("phandle", struct.pack(">I", 7)),), ()),
                ("serial@1000", (("interrupt-parent", struct.pack(">I", 7)), ("status", b"okay\x00")), ()),
            )),
        ),
        root_properties=(("model", b"Acme Board\x00"),),
        version=version,
        reservations=((0x8000_0000, 0x1000),),
    )
    index, document_id = index_dtb(tmp_path, content)

    result = DeviceTreeParser(index).parse(document_id)

    assert result.fdt_version == version
    assert result.total_size_bytes == len(content)
    assert result.reservation_count == 1
    assert result.source.document_id == document_id
    assert result.source.revision == "board-tree-3"
    assert [item.path for item in result.nodes] == [
        "/",
        "/soc",
        "/soc/interrupt-controller@0",
        "/soc/serial@1000",
    ]
    serial = result.nodes[-1]
    assert serial.parent_path == "/soc"
    assert serial.properties[-1].value_hex == b"okay\x00".hex()
    assert serial.properties[-1].value_sha256
    assert serial.properties[-1].length_bytes == 5
    assert [item.relationship_type for item in result.relationships] == [
        "parent_child",
        "parent_child",
        "parent_child",
        "phandle_reference",
    ]
    assert result.relationships[-1].source_path == "/soc/serial@1000"
    assert result.relationships[-1].target_path == "/soc/interrupt-controller@0"
    assert result.relationships[-1].property_name == "interrupt-parent"


def test_parser_preserves_unresolved_phandle_reference_without_wiring_claim(tmp_path: Path) -> None:
    content = build_dtb(
        (("consumer", (("interrupt-parent", struct.pack(">I", 123)),), ()),)
    )
    index, document_id = index_dtb(tmp_path, content)

    result = DeviceTreeParser(index).parse(document_id)

    assert result.relationships[0].relationship_type == "parent_child"
    reference = result.relationships[1]
    assert reference.relationship_type == "phandle_reference"
    assert reference.target_path is None
    assert reference.phandle == 123


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (lambda blob: b"BAD!" + blob[4:], "FDT header"),
        (lambda blob: blob[:4] + struct.pack(">I", len(blob) + 1) + blob[8:], "total size"),
        (lambda blob: blob + b"padding", "total size"),
        (lambda blob: blob[:12] + struct.pack(">I", 39) + blob[16:], "block offset"),
    ],
)
def test_parser_rejects_invalid_headers(
    tmp_path: Path, mutator: Callable[[bytes], bytes], message: str
) -> None:
    index, document_id = index_dtb(tmp_path, mutator(build_dtb()))

    with pytest.raises(DeviceTreeParseError, match=message):
        DeviceTreeParser(index).parse(document_id)


def test_parser_rejects_duplicate_properties_nodes_and_phandles(tmp_path: Path) -> None:
    cases = (
        build_dtb(root_properties=(("model", b"one\x00"), ("model", b"two\x00"))),
        build_dtb((
            ("duplicate", (), ()),
            ("duplicate", (), ()),
        )),
        build_dtb((
            ("first", (("phandle", struct.pack(">I", 4)),), ()),
            ("second", (("linux,phandle", struct.pack(">I", 4)),), ()),
        )),
    )
    for number, content in enumerate(cases):
        index, document_id = index_dtb(tmp_path, content, f"invalid-{number}.dtb")
        with pytest.raises(DeviceTreeParseError):
            DeviceTreeParser(index).parse(document_id)


def test_parser_enforces_node_property_depth_and_input_limits(tmp_path: Path) -> None:
    content = build_dtb(
        (("child", (("status", b"okay\x00"),), ()),),
        root_properties=(("model", b"Acme\x00"),),
    )
    index, document_id = index_dtb(tmp_path, content)

    with pytest.raises(DeviceTreeParseError, match="node count"):
        DeviceTreeParser(index, max_nodes=1).parse(document_id)
    with pytest.raises(DeviceTreeParseError, match="node depth"):
        DeviceTreeParser(index, max_depth=1).parse(document_id)
    with pytest.raises(DeviceTreeParseError, match="property count"):
        DeviceTreeParser(index, max_properties=1).parse(document_id)
    with pytest.raises(DeviceTreeParseError, match="size limit"):
        DeviceTreeParser(index, max_input_bytes=40).parse(document_id)
    with pytest.raises(ValueError, match="max_depth"):
        DeviceTreeParser(index, max_depth=0)


def test_parser_rejects_changed_indexed_bytes_and_non_dtb_suffix(tmp_path: Path) -> None:
    index, document_id = index_dtb(tmp_path, build_dtb(), "tree.dtbo")
    assert DeviceTreeParser(index).parse(document_id).nodes[0].path == "/"
    (tmp_path / "tree.dtbo").write_bytes(build_dtb(root_properties=(("model", b"changed\x00"),)))

    with pytest.raises(ValueError, match="differ"):
        DeviceTreeParser(index).parse(document_id)

    txt_index, txt_id = index_dtb(tmp_path, build_dtb(), "tree.txt")
    with pytest.raises(DeviceTreeParseError, match=".dtb or .dtbo"):
        DeviceTreeParser(txt_index).parse(txt_id)
