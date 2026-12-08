"""Bounded semantic inspection for caller-selected CMSIS-SVD documents."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from typing import Literal, Self

from pydantic import Field, model_validator

from antness.context.documents import DocumentIndex, DocumentSizeLimitError
from antness.core.models import ContractModel

DEFAULT_MAX_SVD_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_SVD_ELEMENTS = 100_000
DEFAULT_MAX_SVD_DEPTH = 64
MAX_SVD_ARRAY_ELEMENTS = 65_536
_ACCESS_VALUES = ("read-only", "write-only", "read-write", "writeOnce", "read-writeOnce")
_DECIMAL_INTEGER = re.compile(r"^[0-9]+$")
_HEX_INTEGER = re.compile(r"^0[xX][0-9a-fA-F]+$")
_BIT_RANGE = re.compile(r"^\[\s*([0-9]+)\s*:\s*([0-9]+)\s*\]$")


class CmsisSvdError(ValueError):
    """An indexed SVD document is malformed or outside the supported subset."""


class SvdSourceProvenance(ContractModel):
    """Caller-declared source details bound to the indexed SVD byte identity."""

    document_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    relative_path: str = Field(min_length=1, max_length=2048)
    revision: str = Field(min_length=1, max_length=128)
    provenance: str = Field(min_length=1, max_length=256)
    license_id: str = Field(min_length=1, max_length=128)


class SvdField(ContractModel):
    """One explicitly described register field; bit positions are zero-based."""

    name: str = Field(min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    bit_offset: int = Field(ge=0, le=1_000_000)
    bit_width: int = Field(ge=1, le=1_000_000)
    access: str | None = Field(default=None, max_length=32)
    array_count: int = Field(default=1, ge=1, le=MAX_SVD_ARRAY_ELEMENTS)
    array_increment_bits: int | None = Field(default=None, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def validate_access(self) -> Self:
        if self.access is not None and self.access not in _ACCESS_VALUES:
            raise ValueError("unsupported CMSIS-SVD access value")
        if self.array_count > 1 and self.array_increment_bits is None:
            raise ValueError("field arrays require dimIncrement")
        return self


class SvdRegister(ContractModel):
    """One register with an absolute address and its explicit fields."""

    name: str = Field(min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    address: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    address_offset: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    size_bits: int | None = Field(default=None, ge=1, le=1_000_000)
    access: str | None = Field(default=None, max_length=32)
    array_count: int = Field(default=1, ge=1, le=MAX_SVD_ARRAY_ELEMENTS)
    array_increment_bytes: int | None = Field(default=None, ge=1, le=0xFFFF_FFFF_FFFF_FFFF)
    fields: tuple[SvdField, ...] = ()

    @model_validator(mode="after")
    def validate_register(self) -> Self:
        if self.access is not None and self.access not in _ACCESS_VALUES:
            raise ValueError("unsupported CMSIS-SVD access value")
        if self.array_count > 1 and self.array_increment_bytes is None:
            raise ValueError("register arrays require dimIncrement")
        if self.size_bits is not None:
            for field in self.fields:
                final_bit = field.bit_offset + field.bit_width
                if field.array_count > 1 and field.array_increment_bits is not None:
                    final_bit += (field.array_count - 1) * field.array_increment_bits
                if final_bit > self.size_bits:
                    raise ValueError("field bit range exceeds the effective register size")
        return self


class SvdPeripheral(ContractModel):
    """One peripheral; arrays are represented as a bounded shape, not expanded."""

    name: str = Field(min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    base_address: int = Field(ge=0, le=0xFFFF_FFFF_FFFF_FFFF)
    array_count: int = Field(default=1, ge=1, le=MAX_SVD_ARRAY_ELEMENTS)
    array_increment_bytes: int | None = Field(default=None, ge=1, le=0xFFFF_FFFF_FFFF_FFFF)
    registers: tuple[SvdRegister, ...] = ()

    @model_validator(mode="after")
    def validate_array(self) -> Self:
        if self.array_count > 1 and self.array_increment_bytes is None:
            raise ValueError("peripheral arrays require dimIncrement")
        return self


class SvdDevice(ContractModel):
    """Bounded SVD device view with source provenance and semantic register data."""

    name: str = Field(min_length=1, max_length=256)
    parser_id: Literal["cmsis-svd-semantic-v1"] = "cmsis-svd-semantic-v1"
    source: SvdSourceProvenance
    peripherals: tuple[SvdPeripheral, ...] = Field(min_length=1, max_length=DEFAULT_MAX_SVD_ELEMENTS)


class CmsisSvdParser:
    """Inspect indexed CMSIS-SVD peripherals, registers, and fields without execution.

    This implements a deliberately bounded semantic subset. Arrays are retained as
    dimensions instead of expanded. ``derivedFrom`` is rejected because resolving
    its inheritance graph is outside this parser's contract.
    """

    __slots__ = ("_index", "_max_bytes", "_max_depth", "_max_elements")

    def __init__(
        self,
        index: DocumentIndex,
        *,
        max_input_bytes: int = DEFAULT_MAX_SVD_BYTES,
        max_xml_elements: int = DEFAULT_MAX_SVD_ELEMENTS,
        max_xml_depth: int = DEFAULT_MAX_SVD_DEPTH,
    ) -> None:
        if not isinstance(index, DocumentIndex):
            raise TypeError("index must be a DocumentIndex")
        for name, value, maximum in (
            ("max_input_bytes", max_input_bytes, DEFAULT_MAX_SVD_BYTES),
            ("max_xml_elements", max_xml_elements, DEFAULT_MAX_SVD_ELEMENTS),
            ("max_xml_depth", max_xml_depth, DEFAULT_MAX_SVD_DEPTH),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be between 1 and {maximum}")
        self._index = index
        self._max_bytes = max_input_bytes
        self._max_elements = max_xml_elements
        self._max_depth = max_xml_depth

    def parse(self, document_id: str) -> SvdDevice:
        """Parse a hash-verified indexed ``.svd`` file and preserve its provenance."""
        document = self._index.get(document_id)
        if not document.relative_path.lower().endswith(".svd"):
            raise CmsisSvdError("CMSIS-SVD parser requires an indexed .svd document")
        if document.size_bytes > self._max_bytes:
            raise CmsisSvdError("SVD document exceeds the configured input size limit")
        try:
            content = self._index.read_content(document_id, max_bytes=self._max_bytes)
        except DocumentSizeLimitError as error:
            raise CmsisSvdError("SVD document exceeds the configured input size limit") from error
        if len(content) != document.size_bytes or len(content) > self._max_bytes:
            raise CmsisSvdError("SVD document exceeds the configured input size limit")
        try:
            decoded = content.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as error:
            raise CmsisSvdError("SVD document is not valid UTF-8") from error
        upper = decoded.upper()
        if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
            raise CmsisSvdError("SVD document type and entity declarations are not supported")
        root = self._parse_bounded_xml(content)
        if _local_name(root.tag) != "device":
            raise CmsisSvdError("CMSIS-SVD root element must be device")
        self._reject_derived_from(root)
        name = _required_text(root, "name", "device")
        device_size = _optional_integer(root, "size")
        device_access = _optional_text(root, "access")
        peripherals_node = _optional_child(root, "peripherals")
        if peripherals_node is None:
            raise CmsisSvdError("SVD device must define peripherals")
        peripheral_nodes = [node for node in peripherals_node if _local_name(node.tag) == "peripheral"]
        if not peripheral_nodes:
            raise CmsisSvdError("SVD device must define at least one peripheral")
        peripherals = tuple(
            self._parse_peripheral(node, device_size=device_size, device_access=device_access)
            for node in peripheral_nodes
        )
        if len({peripheral.name for peripheral in peripherals}) != len(peripherals):
            raise CmsisSvdError("SVD peripheral names must be unique")
        source = SvdSourceProvenance(
            document_id=document.document_id,
            content_sha256=document.content_sha256,
            relative_path=document.relative_path,
            revision=document.metadata.revision,
            provenance=document.metadata.provenance,
            license_id=document.metadata.license_id,
        )
        return SvdDevice(name=name, source=source, peripherals=peripherals)

    def _parse_bounded_xml(self, content: bytes) -> ET.Element:
        depth = 0
        element_count = 0
        root: ET.Element | None = None
        try:
            parser = ET.iterparse(io.BytesIO(content), events=("start", "end"))
            for event, element in parser:
                if event == "start":
                    depth += 1
                    element_count += 1
                    if depth > self._max_depth:
                        raise CmsisSvdError("SVD XML exceeds the configured depth limit")
                    if element_count > self._max_elements:
                        raise CmsisSvdError("SVD XML exceeds the configured element-count limit")
                    if root is None:
                        root = element
                    continue
                depth -= 1
        except ET.ParseError as error:
            raise CmsisSvdError("SVD XML is malformed") from error
        if root is None:
            raise CmsisSvdError("SVD XML is empty")
        return root

    def _parse_peripheral(
        self, node: ET.Element, *, device_size: int | None, device_access: str | None
    ) -> SvdPeripheral:
        name = _required_text(node, "name", "peripheral")
        base_address = _required_integer(node, "baseAddress", f"peripheral {name}")
        count, increment = _array_shape(node, "bytes")
        size = _optional_integer(node, "size")
        if size is None:
            size = device_size
        access = _optional_text(node, "access")
        if access is None:
            access = device_access
        registers_node = _optional_child(node, "registers")
        registers: list[SvdRegister] = []
        if registers_node is not None:
            registers.extend(
                self._parse_register_tree(
                    registers_node,
                    peripheral_base=base_address,
                    parent_offset=0,
                    inherited_size=size,
                    inherited_access=access,
                    cluster_path=(),
                )
            )
        if len({register.name for register in registers}) != len(registers):
            raise CmsisSvdError(f"register names must be unique in peripheral {name}")
        return SvdPeripheral(
            name=name,
            description=_optional_text(node, "description"),
            base_address=base_address,
            array_count=count,
            array_increment_bytes=increment,
            registers=tuple(registers),
        )

    def _parse_register_tree(
        self,
        container: ET.Element,
        *,
        peripheral_base: int,
        parent_offset: int,
        inherited_size: int | None,
        inherited_access: str | None,
        cluster_path: tuple[str, ...],
    ) -> list[SvdRegister]:
        registers: list[SvdRegister] = []
        for child in container:
            kind = _local_name(child.tag)
            if kind == "cluster":
                cluster_count, _ = _array_shape(child, "bytes")
                if cluster_count > 1:
                    raise CmsisSvdError("SVD cluster arrays are not supported by this parser")
                cluster_name = _required_text(child, "name", "cluster")
                cluster_offset = _required_integer(child, "addressOffset", f"cluster {cluster_name}")
                cluster_size = _optional_integer(child, "size")
                if cluster_size is None:
                    cluster_size = inherited_size
                cluster_access = _optional_text(child, "access")
                if cluster_access is None:
                    cluster_access = inherited_access
                registers.extend(
                    self._parse_register_tree(
                        child,
                        peripheral_base=peripheral_base,
                        parent_offset=parent_offset + cluster_offset,
                        inherited_size=cluster_size,
                        inherited_access=cluster_access,
                        cluster_path=(*cluster_path, cluster_name),
                    )
                )
            elif kind == "register":
                registers.append(
                    self._parse_register(
                        child,
                        peripheral_base=peripheral_base,
                        parent_offset=parent_offset,
                        inherited_size=inherited_size,
                        inherited_access=inherited_access,
                        cluster_path=cluster_path,
                    )
                )
        return registers

    def _parse_register(
        self,
        node: ET.Element,
        *,
        peripheral_base: int,
        parent_offset: int,
        inherited_size: int | None,
        inherited_access: str | None,
        cluster_path: tuple[str, ...],
    ) -> SvdRegister:
        name = _required_text(node, "name", "register")
        offset = _required_integer(node, "addressOffset", f"register {name}") + parent_offset
        address = peripheral_base + offset
        if address > 0xFFFF_FFFF_FFFF_FFFF:
            raise CmsisSvdError("computed register address exceeds the 64-bit address range")
        count, increment = _array_shape(node, "bytes")
        size = _optional_integer(node, "size")
        if size is None:
            size = inherited_size
        access = _optional_text(node, "access") or inherited_access
        fields_node = _optional_child(node, "fields")
        fields = tuple(
            self._parse_field(field, inherited_access=access)
            for field in (() if fields_node is None else fields_node)
            if _local_name(field.tag) == "field"
        )
        qualified_name = ".".join((*cluster_path, name))
        return SvdRegister(
            name=qualified_name,
            description=_optional_text(node, "description"),
            address=address,
            address_offset=offset,
            size_bits=size,
            access=access,
            array_count=count,
            array_increment_bytes=increment,
            fields=fields,
        )

    @staticmethod
    def _parse_field(node: ET.Element, *, inherited_access: str | None) -> SvdField:
        name = _required_text(node, "name", "field")
        bit_offset = _optional_integer(node, "bitOffset")
        lsb = _optional_integer(node, "lsb")
        bit_range = _optional_text(node, "bitRange")
        if sum(value is not None for value in (bit_offset, lsb, bit_range)) != 1:
            raise CmsisSvdError(f"field {name} must define exactly one bit-range encoding")
        if bit_offset is not None:
            offset = bit_offset
            width = _required_integer(node, "bitWidth", f"field {name}")
        elif lsb is not None:
            offset = lsb
            msb = _required_integer(node, "msb", f"field {name}")
            if msb < offset:
                raise CmsisSvdError(f"field {name} has msb below lsb")
            width = msb - offset + 1
        else:
            match = _BIT_RANGE.fullmatch(bit_range or "")
            if match is None:
                raise CmsisSvdError(f"field {name} has an invalid bitRange")
            msb, offset = (int(part) for part in match.groups())
            if msb < offset:
                raise CmsisSvdError(f"field {name} has msb below lsb")
            width = msb - offset + 1
        count, increment = _array_shape(node, "bits")
        if count > 1 and increment is None:
            raise CmsisSvdError(f"field array {name} requires dimIncrement")
        return SvdField(
            name=name,
            description=_optional_text(node, "description"),
            bit_offset=offset,
            bit_width=width,
            access=_optional_text(node, "access") or inherited_access,
            array_count=count,
            array_increment_bits=increment,
        )

    @staticmethod
    def _reject_derived_from(root: ET.Element) -> None:
        for element in root.iter():
            if "derivedFrom" in element.attrib:
                raise CmsisSvdError("SVD derivedFrom inheritance is not supported by this parser")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _optional_child(parent: ET.Element, name: str) -> ET.Element | None:
    matches = [child for child in parent if _local_name(child.tag) == name]
    if len(matches) > 1:
        raise CmsisSvdError(f"SVD element {name} occurs more than once in one scope")
    return matches[0] if matches else None


def _required_text(parent: ET.Element, name: str, scope: str) -> str:
    value = _optional_text(parent, name)
    if value is None:
        raise CmsisSvdError(f"{scope} is missing required {name}")
    return value


def _optional_text(parent: ET.Element, name: str) -> str | None:
    child = _optional_child(parent, name)
    if child is None or child.text is None:
        return None
    value = child.text.strip()
    return value or None


def _required_integer(parent: ET.Element, name: str, scope: str) -> int:
    value = _optional_integer(parent, name)
    if value is None:
        raise CmsisSvdError(f"{scope} is missing required {name}")
    return value


def _optional_integer(parent: ET.Element, name: str) -> int | None:
    value = _optional_text(parent, name)
    if value is None:
        return None
    if _HEX_INTEGER.fullmatch(value):
        return int(value, 16)
    if _DECIMAL_INTEGER.fullmatch(value):
        return int(value, 10)
    raise CmsisSvdError(f"SVD {name} must be an unsigned decimal or hexadecimal integer")


def _array_shape(node: ET.Element, unit: Literal["bytes", "bits"]) -> tuple[int, int | None]:
    count = _optional_integer(node, "dim")
    increment = _optional_integer(node, "dimIncrement")
    if count is None:
        if increment is not None:
            raise CmsisSvdError("SVD dimIncrement requires dim")
        return 1, None
    if not 1 <= count <= MAX_SVD_ARRAY_ELEMENTS:
        raise CmsisSvdError("SVD array dimension exceeds the configured limit")
    if count > 1 and increment is None:
        raise CmsisSvdError("SVD array with more than one element requires dimIncrement")
    if increment is not None and increment < 1:
        raise CmsisSvdError(f"SVD array {unit} increment must be positive")
    return count, increment
