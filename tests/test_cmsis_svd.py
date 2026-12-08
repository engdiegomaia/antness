"""Host contract tests for bounded CMSIS-SVD semantic inspection."""

from __future__ import annotations

from pathlib import Path

import pytest

from antness.context import CmsisSvdError, CmsisSvdParser, DocumentIndex, DocumentSourceMetadata


def index_svd(tmp_path: Path, content: bytes, *, name: str = "device.svd") -> tuple[DocumentIndex, str]:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    index = DocumentIndex(tmp_path)
    record = index.index(
        name,
        metadata=DocumentSourceMetadata(
            revision="vendor-pack-r3",
            provenance="workspace:cmsis-packs/vendor/device.svd",
            license_id="vendor-license-1",
        ),
    )
    return index, record.document_id


def test_parser_inspects_semantics_and_preserves_indexed_provenance(tmp_path: Path) -> None:
    content = b"""<?xml version='1.0'?>
<device xmlns='urn:arm:cmsis-svd'>
  <name>ExampleMCU</name><size>32</size><access>read-write</access>
  <peripherals><peripheral><name>TIMER</name><description>Timer block</description>
    <baseAddress>0x40000000</baseAddress><dim>2</dim><dimIncrement>0x1000</dimIncrement>
    <registers><cluster><name>CHANNELS</name><addressOffset>0x100</addressOffset>
      <cluster><name>CAPTURE</name><addressOffset>0x20</addressOffset><register>
        <name>CTRL</name><addressOffset>0x4</addressOffset>
        <fields>
          <field><name>ENABLE</name><bitOffset>0</bitOffset><bitWidth>1</bitWidth></field>
          <field><name>MODE</name><lsb>4</lsb><msb>6</msb><access>read-only</access></field>
          <field><name>FLAGS</name><bitRange>[15:8]</bitRange></field>
        </fields>
      </register></cluster>
    </cluster></registers>
  </peripheral></peripherals>
</device>"""
    index, document_id = index_svd(tmp_path, content)

    result = CmsisSvdParser(index).parse(document_id)

    peripheral = result.peripherals[0]
    register = peripheral.registers[0]
    assert result.name == "ExampleMCU"
    assert result.source.document_id == document_id
    assert result.source.content_sha256 == index.get(document_id).content_sha256
    assert result.source.relative_path == "device.svd"
    assert result.source.revision == "vendor-pack-r3"
    assert result.source.provenance == "workspace:cmsis-packs/vendor/device.svd"
    assert result.source.license_id == "vendor-license-1"
    assert peripheral.name == "TIMER"
    assert peripheral.array_count == 2
    assert peripheral.array_increment_bytes == 0x1000
    assert register.name == "CHANNELS.CAPTURE.CTRL"
    assert register.address_offset == 0x124
    assert register.address == 0x40000124
    assert register.size_bits == 32
    assert register.access == "read-write"
    assert [(field.name, field.bit_offset, field.bit_width) for field in register.fields] == [
        ("ENABLE", 0, 1),
        ("MODE", 4, 3),
        ("FLAGS", 8, 8),
    ]
    assert register.fields[0].access == "read-write"
    assert register.fields[1].access == "read-only"


def test_register_and_field_arrays_are_retained_without_expansion(tmp_path: Path) -> None:
    content = b"""<device><name>ArrayMCU</name><size>16</size><peripherals>
      <peripheral><name>GPIO</name><baseAddress>0x5000</baseAddress><registers>
        <register><name>PIN%s</name><addressOffset>0x10</addressOffset><dim>4</dim>
          <dimIncrement>4</dimIncrement><fields><field><name>BIT%s</name>
          <bitOffset>0</bitOffset><bitWidth>1</bitWidth><dim>8</dim>
          <dimIncrement>2</dimIncrement></field></fields></register>
      </registers></peripheral></peripherals></device>"""
    index, document_id = index_svd(tmp_path, content)

    result = CmsisSvdParser(index).parse(document_id)
    register = result.peripherals[0].registers[0]

    assert len(result.peripherals[0].registers) == 1
    assert (register.array_count, register.array_increment_bytes) == (4, 4)
    assert (register.fields[0].array_count, register.fields[0].array_increment_bits) == (8, 2)


@pytest.mark.parametrize(
    "content",
    [
        b"<!DOCTYPE device [<!ENTITY x 'bad'>]><device><name>&x;</name></device>",
        b"<!ENTITY x 'bad'><device/>",
        b"<device><name>broken</device>",
        "<device><name>non-ascii-µ</name></device>".encode("utf-16"),
    ],
)
def test_parser_rejects_unsafe_or_malformed_xml(tmp_path: Path, content: bytes) -> None:
    index, document_id = index_svd(tmp_path, content)

    with pytest.raises(CmsisSvdError):
        CmsisSvdParser(index).parse(document_id)


def test_parser_rejects_unresolved_inheritance_and_missing_required_semantics(tmp_path: Path) -> None:
    inherited = b"""<device><name>Example</name><peripherals><peripheral derivedFrom='Base'>
      <name>Timer</name><baseAddress>0x4000</baseAddress></peripheral></peripherals></device>"""
    missing_address = b"""<device><name>Example</name><peripherals><peripheral>
      <name>Timer</name></peripheral></peripherals></device>"""
    inherited_index, inherited_id = index_svd(tmp_path, inherited, name="derived.svd")
    missing_index, missing_id = index_svd(tmp_path, missing_address, name="missing.svd")

    with pytest.raises(CmsisSvdError, match="derivedFrom"):
        CmsisSvdParser(inherited_index).parse(inherited_id)
    with pytest.raises(CmsisSvdError, match="baseAddress"):
        CmsisSvdParser(missing_index).parse(missing_id)


def test_parser_rejects_cluster_arrays_instead_of_flattening_them(tmp_path: Path) -> None:
    content = b"""<device><name>Example</name><peripherals><peripheral>
      <name>Timer</name><baseAddress>0x4000</baseAddress><registers><cluster>
      <name>CHANNEL</name><addressOffset>0x20</addressOffset><dim>4</dim>
      <dimIncrement>0x10</dimIncrement><register><name>CTRL</name>
      <addressOffset>0</addressOffset></register></cluster></registers>
      </peripheral></peripherals></device>"""
    index, document_id = index_svd(tmp_path, content)

    with pytest.raises(CmsisSvdError, match="cluster arrays"):
        CmsisSvdParser(index).parse(document_id)


def test_parser_rejects_cluster_increment_without_dimension(tmp_path: Path) -> None:
    content = b"""<device><name>Example</name><peripherals><peripheral>
      <name>Timer</name><baseAddress>0x4000</baseAddress><registers><cluster>
      <name>CHANNEL</name><addressOffset>0x20</addressOffset><dimIncrement>4</dimIncrement>
      </cluster></registers></peripheral></peripherals></device>"""
    index, document_id = index_svd(tmp_path, content)

    with pytest.raises(CmsisSvdError, match="requires dim"):
        CmsisSvdParser(index).parse(document_id)


def test_cluster_size_and_access_override_outer_register_defaults(tmp_path: Path) -> None:
    content = b"""<device><name>Example</name><size>8</size><access>read-only</access>
      <peripherals><peripheral><name>Timer</name><baseAddress>0x4000</baseAddress>
      <registers><cluster><name>CHANNEL</name><addressOffset>0x20</addressOffset>
      <size>16</size><access>write-only</access><register><name>CTRL</name>
      <addressOffset>0</addressOffset><fields><field><name>ENABLE</name>
      <bitOffset>0</bitOffset><bitWidth>1</bitWidth></field></fields>
      </register></cluster></registers></peripheral></peripherals></device>"""
    index, document_id = index_svd(tmp_path, content)

    register = CmsisSvdParser(index).parse(document_id).peripherals[0].registers[0]

    assert register.size_bits == 16
    assert register.access == "write-only"
    assert register.fields[0].access == "write-only"


def test_parser_rejects_explicit_zero_register_size_even_with_inherited_size(tmp_path: Path) -> None:
    content = b"""<device><name>Example</name><size>32</size><peripherals><peripheral>
      <name>Timer</name><baseAddress>0x4000</baseAddress><registers><register>
      <name>CTRL</name><addressOffset>0</addressOffset><size>0</size>
      </register></registers></peripheral></peripherals></device>"""
    index, document_id = index_svd(tmp_path, content)

    with pytest.raises(ValueError, match="greater than or equal to 1"):
        CmsisSvdParser(index).parse(document_id)


@pytest.mark.parametrize(
    "field_xml",
    [
        "<field><name>BAD</name><bitOffset>4</bitOffset></field>",
        "<field><name>BAD</name><bitOffset>8</bitOffset><bitWidth>2</bitWidth></field>",
        "<field><name>BAD</name><bitRange>[2:4]</bitRange></field>",
        "<field><name>BAD</name><bitOffset>0</bitOffset><bitWidth>-1</bitWidth></field>",
    ],
)
def test_parser_rejects_invalid_field_ranges(tmp_path: Path, field_xml: str) -> None:
    content = (
        "<device><name>Example</name><size>8</size><peripherals><peripheral>"
        "<name>GPIO</name><baseAddress>0x10</baseAddress><registers><register>"
        "<name>CTRL</name><addressOffset>0</addressOffset><fields>"
        f"{field_xml}</fields></register></registers></peripheral></peripherals></device>"
    ).encode()
    index, document_id = index_svd(tmp_path, content)

    with pytest.raises((CmsisSvdError, ValueError)):
        CmsisSvdParser(index).parse(document_id)


def test_parser_enforces_size_depth_element_and_array_bounds(tmp_path: Path) -> None:
    content = b"<device><name>Example</name><peripherals><peripheral><name>T</name><baseAddress>0</baseAddress></peripheral></peripherals></device>"
    size_index, size_id = index_svd(tmp_path, content, name="size.svd")
    deep_index, deep_id = index_svd(tmp_path, content, name="depth.svd")
    count_index, count_id = index_svd(tmp_path, content, name="count.svd")
    array = b"""<device><name>Example</name><peripherals><peripheral><name>T</name>
      <baseAddress>0</baseAddress><dim>65537</dim><dimIncrement>1</dimIncrement>
      </peripheral></peripherals></device>"""
    array_index, array_id = index_svd(tmp_path, array, name="array.svd")

    with pytest.raises(CmsisSvdError, match="input size"):
        CmsisSvdParser(size_index, max_input_bytes=10).parse(size_id)
    with pytest.raises(CmsisSvdError, match="depth"):
        CmsisSvdParser(deep_index, max_xml_depth=2).parse(deep_id)
    with pytest.raises(CmsisSvdError, match="element-count"):
        CmsisSvdParser(count_index, max_xml_elements=2).parse(count_id)
    with pytest.raises(CmsisSvdError, match="dimension"):
        CmsisSvdParser(array_index).parse(array_id)


def test_parser_rejects_non_svd_extension_changed_snapshot_and_bad_addresses(tmp_path: Path) -> None:
    valid = b"<device><name>Example</name><peripherals><peripheral><name>T</name><baseAddress>0</baseAddress></peripheral></peripherals></device>"
    other_index, other_id = index_svd(tmp_path, valid, name="device.xml")
    changed_index, changed_id = index_svd(tmp_path, valid, name="changed.svd")
    bad_address = b"""<device><name>Example</name><peripherals><peripheral><name>T</name>
      <baseAddress>0xffffffffffffffff</baseAddress><registers><register>
      <name>R</name><addressOffset>1</addressOffset></register></registers>
      </peripheral></peripherals></device>"""
    address_index, address_id = index_svd(tmp_path, bad_address, name="address.svd")
    (tmp_path / "changed.svd").write_bytes(valid + b" ")

    with pytest.raises(CmsisSvdError, match=".svd"):
        CmsisSvdParser(other_index).parse(other_id)
    with pytest.raises(ValueError, match="differ"):
        CmsisSvdParser(changed_index).parse(changed_id)
    with pytest.raises(CmsisSvdError, match="64-bit"):
        CmsisSvdParser(address_index).parse(address_id)
