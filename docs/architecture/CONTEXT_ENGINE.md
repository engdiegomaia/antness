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
search is provided by `antness.context.SQLiteDocumentSearch`.

## CTX-03 persistent local search

`SQLiteDocumentSearch` uses a separate explicit SQLite database with FTS5, mode-0600
database files, a protected parent directory, and a versioned schema. POSIX no-follow
access is required; platforms where it cannot be verified fail closed. It stores only
parsed text tied to a validated
`IndexedDocument`/`ParsedDocument` pair; it never reads source paths. Each result uses the
content-derived document ID and `sha256:<document_id>` as stable references, carries the
source/parser hashes and declared provenance/license fields, and includes exact associated
target IDs. A supplied target filter matches only documents linked to one of those exact
IDs; without a filter, all indexed documents may match.

Queries are bounded plain text, tokenized and quoted before FTS5 matching, with all terms
required. SQL values are bound parameters. Result count, document count, per-document text,
aggregate indexed text, target associations, and query size are capped. Search excerpts
use the shared credential redactor. The database does not infer hardware compatibility or
validate caller-declared target associations; it does not fetch external sources or write
to document files. SQLite builds without FTS5 fail closed.
