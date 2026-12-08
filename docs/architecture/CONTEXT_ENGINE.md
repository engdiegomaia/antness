# Context engine boundaries

## CTX-01 document metadata index

`antness.context.DocumentIndex` hashes caller-selected regular files below an explicit
local root and keeps an in-memory metadata index. Callers must provide a revision, a
provenance reference, and a single license identifier; Antness does not infer or verify
those declarations. Document identity is deterministic across repeated indexing of the
same path, content, and metadata, while a new revision or changed content receives a new
identity.

File access is descriptor-relative and rejects symlinks, non-regular files, path escapes,
and documents larger than the configured byte limit. Hashing is bounded and detects a file
that changes during the read. read_content() repeats the safe open and verifies the indexed
hash before returning bytes to a parser.

## CTX-02 bounded parser adapters

DocumentParser supports strict UTF-8 text extraction for selected source extensions and
labeled text extraction from XML/SVD. Input is capped at 16 MiB, XML depth at 64, XML
elements at 100,000, and extracted UTF-8 output at 4 MiB by default. DTD and entity
declarations, malformed XML, invalid UTF-8, NUL-containing source, hash changes, and
unsupported extensions are rejected. These adapters extract text; they do not execute
source code or claim semantic hardware facts.

XML input must be strict UTF-8 before declaration checks, so alternate encodings cannot
bypass the DTD/entity rejection. PDF extraction is opt-in through PopplerPdfTextParser.
The caller must provide an executable path and exact expected Poppler version. The adapter
verifies that version for each parse, stages only the indexed bytes in a private temporary
directory, uses fixed pdftotext arguments, and bounds process time, input, and output
through ProcessExecutor.
Extracted stdout is captured verbatim for document integrity; output callbacks and
diagnostic stderr remain redacted.
The process runner is not an OS sandbox, so the configured Poppler executable must be
trusted. A PDF is not parsed when no adapter is configured.

All parser outputs retain the indexed document ID and a SHA-256 of extracted text. Durable
search remains the responsibility of CTX-03.
