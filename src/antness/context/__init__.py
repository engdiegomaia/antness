"""Local, source-grounded technical context indexing."""

from antness.context.documents import (
    DocumentIndex,
    DocumentIndexError,
    DocumentIntegrityError,
    DocumentNotFoundError,
    DocumentSafetyError,
    DocumentSizeLimitError,
    DocumentSourceMetadata,
    IndexedDocument,
)
from antness.context.parsers import (
    DocumentParseError,
    DocumentParser,
    ParsedDocument,
    PdfParserConfigurationError,
    PdfParserUnavailableError,
    PopplerPdfTextParser,
    UnsupportedDocumentTypeError,
)
from antness.context.search import (
    DocumentSearchError,
    DocumentSearchUnavailableError,
    DocumentSearchValidationError,
    DocumentSearchVersionError,
    SearchResult,
    SQLiteDocumentSearch,
)
from antness.context.svd import (
    CmsisSvdError,
    CmsisSvdParser,
    SvdDevice,
    SvdField,
    SvdPeripheral,
    SvdRegister,
    SvdSourceProvenance,
)

__all__ = [
    "CmsisSvdError",
    "CmsisSvdParser",
    "DocumentIndex",
    "DocumentIndexError",
    "DocumentIntegrityError",
    "DocumentNotFoundError",
    "DocumentParseError",
    "DocumentParser",
    "DocumentSafetyError",
    "DocumentSearchError",
    "DocumentSearchUnavailableError",
    "DocumentSearchValidationError",
    "DocumentSearchVersionError",
    "DocumentSizeLimitError",
    "DocumentSourceMetadata",
    "IndexedDocument",
    "ParsedDocument",
    "PdfParserConfigurationError",
    "PdfParserUnavailableError",
    "PopplerPdfTextParser",
    "SQLiteDocumentSearch",
    "SearchResult",
    "SvdDevice",
    "SvdField",
    "SvdPeripheral",
    "SvdRegister",
    "SvdSourceProvenance",
    "UnsupportedDocumentTypeError",
]
