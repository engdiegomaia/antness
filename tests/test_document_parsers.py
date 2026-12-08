"""Host tests for indexed source and hardware XML parser adapters."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from antness.context import (
    DocumentIndex,
    DocumentIntegrityError,
    DocumentParseError,
    DocumentParser,
    DocumentSourceMetadata,
    PdfParserConfigurationError,
    PdfParserUnavailableError,
    PopplerPdfTextParser,
    UnsupportedDocumentTypeError,
)
from antness.runtime.process import ProcessRequest, ProcessResult, ProcessStatus


def metadata() -> DocumentSourceMetadata:
    return DocumentSourceMetadata(revision="rev-1", provenance="workspace:docs", license_id="MIT")


def index_file(tmp_path: Path, name: str, content: bytes, **limits: int) -> tuple[DocumentIndex, str]:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    index = DocumentIndex(tmp_path, **limits)
    return index, index.index(name, metadata=metadata()).document_id


def test_source_parser_returns_stable_content_hash(tmp_path: Path) -> None:
    content = b"void reset_controller(void);\n"
    index, document_id = index_file(tmp_path, "include/controller.h", content)

    parsed = DocumentParser(index).parse(document_id)

    assert parsed.document_id == document_id
    assert parsed.parser_id == "utf8-source-v1"
    assert parsed.text == content.decode()
    assert parsed.text_sha256 == hashlib.sha256(content).hexdigest()
    assert parsed.input_size_bytes == len(content)


def test_xml_parser_extracts_labeled_hardware_document_text(tmp_path: Path) -> None:
    content = b'<device><name>Example</name><register><name>CTRL</name><offset>0x10</offset></register></device>'
    index, document_id = index_file(tmp_path, "soc/example.svd", content)

    parsed = DocumentParser(index).parse(document_id)

    assert parsed.parser_id == "bounded-xml-text-v1"
    assert parsed.media_type == "application/xml"
    assert "name Example" in parsed.text
    assert "name CTRL" in parsed.text
    assert "offset 0x10" in parsed.text


def test_parser_detects_file_changed_after_indexing(tmp_path: Path) -> None:
    index, document_id = index_file(tmp_path, "manual.md", b"before")
    (tmp_path / "manual.md").write_bytes(b"after!")

    with pytest.raises(DocumentIntegrityError, match="differ"):
        DocumentParser(index).parse(document_id)


def test_source_parser_rejects_invalid_utf8_and_nul(tmp_path: Path) -> None:
    invalid_index, invalid_id = index_file(tmp_path, "bad.py", b"\xff")
    nul_index, nul_id = index_file(tmp_path, "nul.c", b"x\x00y")

    with pytest.raises(DocumentParseError, match="UTF-8"):
        DocumentParser(invalid_index).parse(invalid_id)
    with pytest.raises(DocumentParseError, match="NUL"):
        DocumentParser(nul_index).parse(nul_id)


@pytest.mark.parametrize(
    "content",
    [
        b'<!DOCTYPE device [<!ENTITY data "expanded">]><device>&data;</device>',
        b'<!ENTITY data "external"><device/>',
        b"<device><register></device>",
        '<!DOCTYPE device [<!ENTITY data "expanded">]><device>&data;</device>'.encode(
            "utf-16"
        ),
    ],
)
def test_xml_parser_rejects_entities_and_malformed_documents(tmp_path: Path, content: bytes) -> None:
    index, document_id = index_file(tmp_path, "bad.xml", content)
    with pytest.raises(DocumentParseError):
        DocumentParser(index).parse(document_id)


def test_xml_parser_requires_utf8_before_checking_declarations(tmp_path: Path) -> None:
    content = '<device>Example</device>'.encode("utf-16")
    index, document_id = index_file(tmp_path, "utf16.xml", content)

    with pytest.raises(DocumentParseError, match="UTF-8"):
        DocumentParser(index).parse(document_id)


def test_xml_parser_enforces_depth_and_element_limits(tmp_path: Path) -> None:
    depth_index, depth_id = index_file(tmp_path, "deep.xml", b"<a><b><c/></b></a>")
    count_index, count_id = index_file(tmp_path, "wide.xml", b"<a><b/><c/></a>")

    with pytest.raises(DocumentParseError, match="depth"):
        DocumentParser(depth_index, max_xml_depth=2).parse(depth_id)
    with pytest.raises(DocumentParseError, match="element-count"):
        DocumentParser(count_index, max_xml_elements=2).parse(count_id)


def test_parser_enforces_input_and_output_limits_and_supported_types(tmp_path: Path) -> None:
    input_index, input_id = index_file(tmp_path, "large.md", b"12345")
    output_index, output_id = index_file(tmp_path, "large.py", b"long text")
    unsupported_index, unsupported_id = index_file(tmp_path, "firmware.bin", b"bytes")

    with pytest.raises(DocumentParseError, match="input size"):
        DocumentParser(input_index, max_input_bytes=4).parse(input_id)
    with pytest.raises(DocumentParseError, match="output size"):
        DocumentParser(output_index, max_output_bytes=4).parse(output_id)
    with pytest.raises(UnsupportedDocumentTypeError):
        DocumentParser(unsupported_index).parse(unsupported_id)


def test_parser_read_limit_applies_when_file_grows_after_indexing(tmp_path: Path) -> None:
    index, document_id = index_file(tmp_path, "growing.md", b"1234", max_document_bytes=64)
    (tmp_path / "growing.md").write_bytes(b"123456")

    with pytest.raises(DocumentParseError, match="input size"):
        DocumentParser(index, max_input_bytes=5).parse(document_id)


class FakePdfProcessRunner:
    def __init__(
        self,
        *,
        version: str = "24.02.0",
        text: str = "extracted fixture text",
        parse_status: ProcessStatus = ProcessStatus.SUCCESS,
        truncated: bool = False,
    ) -> None:
        self.version = version
        self.text = text
        self.parse_status = parse_status
        self.truncated = truncated
        self.requests: list[ProcessRequest] = []

    def execute(self, request: ProcessRequest) -> ProcessResult:
        self.requests.append(request)
        if request.argv[-1] == "-v":
            return ProcessResult(
                argv=tuple(request.argv),
                status=ProcessStatus.SUCCESS,
                returncode=0,
                exit_code=0,
                stdout="",
                stderr=f"pdftotext version {self.version}",
                duration_ms=0,
            )
        staged_pdf = Path(request.argv[-2])
        assert staged_pdf.read_bytes().startswith(b"%PDF-")
        return ProcessResult(
            argv=tuple(request.argv),
            status=self.parse_status,
            returncode=0 if self.parse_status == ProcessStatus.SUCCESS else 1,
            exit_code=0 if self.parse_status == ProcessStatus.SUCCESS else 1,
            stdout=self.text,
            stderr="",
            duration_ms=0,
            stdout_truncated=self.truncated,
        )


def make_pdf_text_parser(
    executor: FakePdfProcessRunner, *, max_output_bytes: int = 1024, max_input_bytes: int = 1024
) -> PopplerPdfTextParser:
    return PopplerPdfTextParser(
        Path("/usr/bin/env"),
        expected_version="24.02.0",
        executor=executor,
        max_input_bytes=max_input_bytes,
        max_output_bytes=max_output_bytes,
        timeout_seconds=5,
    )


def test_pdf_adapter_uses_pinned_version_fixed_argv_and_process_limits() -> None:
    executor = FakePdfProcessRunner()
    parser = make_pdf_text_parser(executor, max_output_bytes=128)

    text = parser.parse(b"%PDF-1.4\nminimal bytes\n")

    assert text == "extracted fixture text"
    assert len(executor.requests) == 2
    version_request, parse_request = executor.requests
    assert version_request.argv[-1] == "-v"
    assert parse_request.argv[1:3] == ("-enc", "UTF-8")
    assert parse_request.argv[-1] == "-"
    assert parse_request.timeout_seconds == 5
    assert parse_request.max_output_bytes == 128
    assert not parse_request.inherit_environment

    parser.parse(b"%PDF-1.4\nminimal bytes\n", max_output_bytes=64)
    assert executor.requests[-1].max_output_bytes == 64


def test_pdf_adapter_rejects_wrong_version_input_output_and_process_failures() -> None:
    wrong_version = FakePdfProcessRunner(version="23.11.0")
    with pytest.raises(PdfParserConfigurationError, match="does not match expected"):
        make_pdf_text_parser(wrong_version).parse(b"%PDF-1.4\nfixture\n")
    assert len(wrong_version.requests) == 1

    limited = FakePdfProcessRunner()
    with pytest.raises(DocumentParseError, match="input size"):
        make_pdf_text_parser(limited, max_input_bytes=8).parse(b"%PDF-1.4\nlong input")
    assert limited.requests == []

    truncated = FakePdfProcessRunner(truncated=True)
    with pytest.raises(DocumentParseError, match="size limit"):
        make_pdf_text_parser(truncated).parse(b"%PDF-1.4\nfixture\n")

    failed = FakePdfProcessRunner(parse_status=ProcessStatus.FAILED)
    with pytest.raises(DocumentParseError, match="failed to parse"):
        make_pdf_text_parser(failed).parse(b"%PDF-1.4\nfixture\n")


def test_document_parser_requires_explicit_pdf_adapter(tmp_path: Path) -> None:
    index, document_id = index_file(tmp_path, "manual.pdf", b"%PDF-1.4\nfixture\n")
    with pytest.raises(PdfParserUnavailableError):
        DocumentParser(index).parse(document_id)


def _minimal_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


def test_poppler_adapter_extracts_fixture_when_local_binary_is_available() -> None:
    executable = shutil.which("pdftotext")
    if executable is None:
        pytest.skip("pdftotext is not installed on this host")
    version_result = subprocess.run(
        [executable, "-v"], capture_output=True, text=True, check=True, timeout=5
    )
    match = re.search(
        r"\bpdftotext\s+version\s+(\d+\.\d+\.\d{1,3})\b",
        version_result.stdout + version_result.stderr,
    )
    if match is None:
        pytest.skip("host pdftotext version is not recognizable")
    parser = PopplerPdfTextParser(executable, expected_version=match.group(1))

    text = parser.parse(_minimal_pdf("Antness PDF parser fixture"))
    assert "Antness PDF parser fixture" in text


def test_pdf_document_adapter_records_parser_version_and_text_hash(tmp_path: Path) -> None:
    content = _minimal_pdf("Indexed PDF text")
    index, document_id = index_file(tmp_path, "reference.pdf", content)
    executor = FakePdfProcessRunner(text="Indexed PDF text")
    pdf_parser = make_pdf_text_parser(executor)

    parsed = DocumentParser(index, pdf_parser=pdf_parser, max_output_bytes=64).parse(document_id)

    assert parsed.parser_id == "poppler-pdftotext-24.02.0"
    assert parsed.text == "Indexed PDF text"
    assert parsed.text_sha256 == hashlib.sha256(parsed.text.encode()).hexdigest()
    assert executor.requests[-1].max_output_bytes == 64
