"""Bounded text and XML extraction for selected local engineering documents."""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal, Protocol

from pydantic import ConfigDict, Field, field_validator

from antness.context.documents import DocumentIndex, DocumentSizeLimitError, IndexedDocument
from antness.core.models import ContractModel
from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessResult, ProcessStatus

DEFAULT_MAX_PARSE_INPUT_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_PARSE_OUTPUT_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_XML_ELEMENTS = 100_000
DEFAULT_MAX_XML_DEPTH = 64
_SOURCE_EXTENSIONS = frozenset(
    {".c", ".cc", ".cpp", ".dts", ".dtsi", ".go", ".h", ".hpp", ".json", ".md", ".py", ".rs", ".rst", ".txt", ".yaml", ".yml"}
)
_XML_EXTENSIONS = frozenset({".svd", ".xml"})
_POPPLER_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d{1,3}$")


class DocumentParseError(ValueError):
    """A selected document is malformed or violates parser resource limits."""


class UnsupportedDocumentTypeError(DocumentParseError):
    """No parser adapter is registered for the selected document extension."""


class PdfParserUnavailableError(DocumentParseError):
    """No explicitly configured PDF parser is available for the document."""


class PdfParserConfigurationError(DocumentParseError):
    """The configured Poppler executable does not match its pinned version."""


class _ProcessRunner(Protocol):
    def execute(self, request: ProcessRequest) -> ProcessResult: ...


class ParsedDocument(ContractModel):
    """Bounded extracted text tied to one exact indexed document identity."""

    model_config = ConfigDict(str_strip_whitespace=False)

    document_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    parser_id: str = Field(min_length=1, max_length=128)
    media_type: Literal["text/plain", "application/xml"]
    text: str = Field(max_length=DEFAULT_MAX_PARSE_OUTPUT_BYTES)
    text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    input_size_bytes: int = Field(ge=0, le=DEFAULT_MAX_PARSE_INPUT_BYTES)

    @field_validator("text")
    @classmethod
    def validate_encoded_output_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > DEFAULT_MAX_PARSE_OUTPUT_BYTES:
            raise ValueError("parsed text exceeds the 4 MiB output limit")
        return value


class PopplerPdfTextParser:
    """Extract PDF text with an explicitly version-pinned Poppler executable.

    The shared process runner bounds time and output, but is not an OS sandbox.
    Only configure an executable whose version and provenance are trusted.
    """

    __slots__ = (
        "_executable",
        "_executor",
        "_expected_version",
        "_max_input_bytes",
        "_max_output_bytes",
        "_timeout_seconds",
    )

    def __init__(
        self,
        executable: str | Path,
        *,
        expected_version: str,
        executor: _ProcessRunner | None = None,
        max_input_bytes: int = DEFAULT_MAX_PARSE_INPUT_BYTES,
        max_output_bytes: int = DEFAULT_MAX_PARSE_OUTPUT_BYTES,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not isinstance(expected_version, str) or not _POPPLER_VERSION_PATTERN.fullmatch(
            expected_version
        ):
            raise ValueError("expected_version must be an exact numeric Poppler version")
        if type(max_input_bytes) is not int or not 1 <= max_input_bytes <= DEFAULT_MAX_PARSE_INPUT_BYTES:
            raise ValueError(f"max_input_bytes must be between 1 and {DEFAULT_MAX_PARSE_INPUT_BYTES}")
        if type(max_output_bytes) is not int or not 1 <= max_output_bytes <= DEFAULT_MAX_PARSE_OUTPUT_BYTES:
            raise ValueError(f"max_output_bytes must be between 1 and {DEFAULT_MAX_PARSE_OUTPUT_BYTES}")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 120
        ):
            raise ValueError("timeout_seconds must be in (0, 120]")
        try:
            resolved = Path(executable).resolve(strict=True)
            metadata = resolved.stat()
        except (OSError, TypeError, ValueError) as error:
            raise PdfParserConfigurationError("configured pdftotext executable is unavailable") from error
        if not stat.S_ISREG(metadata.st_mode) or not os.access(resolved, os.X_OK):
            raise PdfParserConfigurationError(
                "configured pdftotext path must be an executable regular file"
            )
        self._executable = resolved
        self._expected_version = expected_version
        self._executor = executor or ProcessExecutor()
        self._max_input_bytes = max_input_bytes
        self._max_output_bytes = max_output_bytes
        self._timeout_seconds = float(timeout_seconds)

    @property
    def parser_id(self) -> str:
        """Return the stable parser name including the configured tool version."""
        return f"poppler-pdftotext-{self._expected_version}"

    def parse(self, content: bytes, *, max_output_bytes: int | None = None) -> str:
        """Extract UTF-8 text from one bounded PDF byte snapshot."""
        if not isinstance(content, bytes):
            raise TypeError("PDF content must be immutable bytes")
        if max_output_bytes is not None and (
            type(max_output_bytes) is not int or max_output_bytes < 1
        ):
            raise ValueError("max_output_bytes must be a positive integer or None")
        output_limit = (
            self._max_output_bytes
            if max_output_bytes is None
            else min(self._max_output_bytes, max_output_bytes)
        )
        if len(content) > self._max_input_bytes:
            raise DocumentParseError("PDF exceeds the parser input size limit")
        if b"%PDF-" not in content[:1024]:
            raise DocumentParseError("input does not contain a PDF header")
        with tempfile.TemporaryDirectory(prefix="antness-pdf-") as directory:
            root = Path(directory)
            input_path = root / "document.pdf"
            self._write_private_input(input_path, content)
            self._verify_version(root)
            result = self._executor.execute(
                ProcessRequest(
                    argv=(str(self._executable), "-enc", "UTF-8", str(input_path), "-"),
                    cwd=root,
                    timeout_seconds=self._timeout_seconds,
                    environment={"LC_ALL": "C", "LANG": "C"},
                    inherit_environment=False,
                    max_output_bytes=output_limit,
                    capture_stdout_verbatim=True,
                )
            )
            if result.status != ProcessStatus.SUCCESS or result.exit_code != 0:
                raise DocumentParseError("pdftotext failed to parse the indexed PDF")
            if result.stdout_truncated or result.stderr_truncated:
                raise DocumentParseError("pdftotext output exceeds the configured size limit")
            if len(result.stdout.encode("utf-8")) > output_limit:
                raise DocumentParseError("pdftotext output exceeds the configured size limit")
            return result.stdout

    def _verify_version(self, cwd: Path) -> None:
        result = self._executor.execute(
            ProcessRequest(
                argv=(str(self._executable), "-v"),
                cwd=cwd,
                timeout_seconds=min(self._timeout_seconds, 10.0),
                environment={"LC_ALL": "C", "LANG": "C"},
                inherit_environment=False,
                max_output_bytes=4096,
            )
        )
        if result.status != ProcessStatus.SUCCESS or result.exit_code != 0:
            raise PdfParserConfigurationError("could not verify configured pdftotext version")
        if result.stdout_truncated or result.stderr_truncated:
            raise PdfParserConfigurationError("pdftotext version output exceeded its size limit")
        match = re.search(
            r"\bpdftotext\s+version\s+(\d+\.\d+\.\d{1,3})\b",
            result.stdout + result.stderr,
        )
        if match is None or match.group(1) != self._expected_version:
            actual = match.group(1) if match is not None else "unknown"
            raise PdfParserConfigurationError(
                f"configured pdftotext version {actual} does not match expected {self._expected_version}"
            )

    @staticmethod
    def _write_private_input(path: Path, content: bytes) -> None:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        try:
            view = memoryview(content)
            while view:
                written = os.write(descriptor, view)
                if written <= 0:
                    raise DocumentParseError("could not stage the bounded PDF input")
                view = view[written:]
        finally:
            os.close(descriptor)


class DocumentParser:
    """Parse selected source and hardware XML documents without executing them."""

    __slots__ = (
        "_index",
        "_max_input_bytes",
        "_max_output_bytes",
        "_max_xml_depth",
        "_max_xml_elements",
        "_pdf_parser",
    )

    def __init__(
        self,
        index: DocumentIndex,
        *,
        max_input_bytes: int = DEFAULT_MAX_PARSE_INPUT_BYTES,
        max_output_bytes: int = DEFAULT_MAX_PARSE_OUTPUT_BYTES,
        max_xml_elements: int = DEFAULT_MAX_XML_ELEMENTS,
        max_xml_depth: int = DEFAULT_MAX_XML_DEPTH,
        pdf_parser: PopplerPdfTextParser | None = None,
    ) -> None:
        if not isinstance(index, DocumentIndex):
            raise TypeError("index must be a DocumentIndex")
        for name, value, maximum in (
            ("max_input_bytes", max_input_bytes, DEFAULT_MAX_PARSE_INPUT_BYTES),
            ("max_output_bytes", max_output_bytes, DEFAULT_MAX_PARSE_OUTPUT_BYTES),
            ("max_xml_elements", max_xml_elements, DEFAULT_MAX_XML_ELEMENTS),
            ("max_xml_depth", max_xml_depth, DEFAULT_MAX_XML_DEPTH),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be between 1 and {maximum}")
        self._index = index
        self._max_input_bytes = max_input_bytes
        self._max_output_bytes = max_output_bytes
        self._max_xml_elements = max_xml_elements
        self._max_xml_depth = max_xml_depth
        if pdf_parser is not None and not isinstance(pdf_parser, PopplerPdfTextParser):
            raise TypeError("pdf_parser must be a configured PopplerPdfTextParser or None")
        self._pdf_parser = pdf_parser

    def parse(self, document_id: str) -> ParsedDocument:
        """Read and extract a supported document through its indexed identity."""
        document = self._index.get(document_id)
        suffix = self._suffix(document)
        if suffix not in _SOURCE_EXTENSIONS | _XML_EXTENSIONS | {".pdf"}:
            raise UnsupportedDocumentTypeError(
                f"no parser is registered for document extension {suffix or '<none>'!r}"
            )
        if suffix == ".pdf" and self._pdf_parser is None:
            raise PdfParserUnavailableError(
                "PDF parsing requires an explicit version-pinned Poppler adapter"
            )
        if document.size_bytes > self._max_input_bytes:
            raise DocumentParseError("document exceeds the parser input size limit")
        try:
            content = self._index.read_content(document_id, max_bytes=self._max_input_bytes)
        except DocumentSizeLimitError as error:
            raise DocumentParseError("document exceeds the parser input size limit") from error
        if len(content) > self._max_input_bytes:
            raise DocumentParseError("document exceeds the parser input size limit")
        if suffix in _SOURCE_EXTENSIONS:
            text = self._parse_source(content)
            parser_id = "utf8-source-v1"
            media_type: Literal["text/plain", "application/xml"] = "text/plain"
        elif suffix in _XML_EXTENSIONS:
            text = self._parse_xml(content)
            parser_id = "bounded-xml-text-v1"
            media_type = "application/xml"
        elif suffix == ".pdf":
            assert self._pdf_parser is not None
            text = self._pdf_parser.parse(content, max_output_bytes=self._max_output_bytes)
            parser_id = self._pdf_parser.parser_id
            media_type = "text/plain"
        else:
            raise UnsupportedDocumentTypeError(
                f"no parser is registered for document extension {suffix or '<none>'!r}"
            )
        text_size = len(text.encode("utf-8"))
        if text_size > self._max_output_bytes:
            raise DocumentParseError("parsed text exceeds the configured output size limit")
        return ParsedDocument(
            document_id=document.document_id,
            parser_id=parser_id,
            media_type=media_type,
            text=text,
            text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            input_size_bytes=len(content),
        )

    @staticmethod
    def _suffix(document: IndexedDocument) -> str:
        from pathlib import PurePosixPath

        return PurePosixPath(document.relative_path).suffix.lower()

    @staticmethod
    def _parse_source(content: bytes) -> str:
        if b"\x00" in content:
            raise DocumentParseError("source document contains NUL bytes")
        try:
            return content.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise DocumentParseError("source document is not valid UTF-8") from error

    def _parse_xml(self, content: bytes) -> str:
        try:
            decoded_content = content.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as error:
            raise DocumentParseError("XML document is not valid UTF-8") from error
        upper_content = decoded_content.upper()
        if "<!DOCTYPE" in upper_content or "<!ENTITY" in upper_content:
            raise DocumentParseError("XML document type and entity declarations are not supported")
        output: list[str] = []
        output_bytes = 0
        depth = 0
        element_count = 0
        try:
            parser = ET.iterparse(io.BytesIO(content), events=("start", "end"))
            for event, element in parser:
                if event == "start":
                    depth += 1
                    element_count += 1
                    if depth > self._max_xml_depth:
                        raise DocumentParseError("XML document exceeds the element-depth limit")
                    if element_count > self._max_xml_elements:
                        raise DocumentParseError("XML document exceeds the element-count limit")
                    continue
                tag = element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else "element"
                attributes = " ".join(
                    f"{key.rsplit('}', 1)[-1]}={value}" for key, value in sorted(element.attrib.items())
                )
                value = (element.text or "").strip()
                if value or attributes:
                    line = " ".join(part for part in (tag, attributes, value) if part)
                    encoded_size = len(line.encode("utf-8")) + (1 if output else 0)
                    output_bytes += encoded_size
                    if output_bytes > self._max_output_bytes:
                        raise DocumentParseError("parsed text exceeds the configured output size limit")
                    output.append(line)
                element.clear()
                depth -= 1
        except ET.ParseError as error:
            raise DocumentParseError("XML document is malformed") from error
        return "\n".join(output)
