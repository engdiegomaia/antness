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

## CTX-04 CMSIS-SVD semantic inspection

`CmsisSvdParser` reads only an indexed `.svd` file through `DocumentIndex.read_content()`;
the current bytes must still match the indexed SHA-256. The result contains immutable
device, peripheral, register, and field records. Each device result carries the indexed
document ID and content hash together with the caller-declared relative path, revision,
provenance, and license identifier. These source declarations are preserved, not verified
against a vendor catalog.

The parser reports peripheral base addresses, register absolute addresses (including
nested cluster offsets), effective register size and access where stated by the device,
peripheral, cluster, or register, and field offsets/widths from the CMSIS-SVD `bitOffset` plus
`bitWidth`, `lsb` plus `msb`, or `bitRange` encodings. Peripheral, register, and field
arrays are represented by their declared count and increment without expanding entries.
The register list uses qualified cluster names. Addresses and field ranges come from the
selected document; they are not independently verified hardware facts.

Input is capped at 16 MiB, XML depth at 64, and XML elements at 100,000 by default.
DTD/entity declarations, malformed or non-UTF-8 XML, oversized arrays, invalid address
or bit-range values, and unresolved `derivedFrom` inheritance are rejected. Cluster
arrays are also rejected because this flattened result does not expand cluster address
strides. The parser is a semantic subset, not full XSD validation; unsupported SVD
constructs are not interpreted as inherited or expanded facts. CMSIS-SVD defines
register offsets relative to their enclosing peripheral/cluster and the field range
encodings described above; see the [peripheral reference](https://arm-software.github.io/CMSIS_5/SVD/html/elem_peripherals.html)
and [register/field reference](https://arm-software.github.io/CMSIS_5/SVD/html/elem_registers.html).

## CTX-05 ELF metadata inspection

`ElfParser` inspects an explicitly indexed file whose bytes begin with the ELF magic.
It supports ELF32 and ELF64 headers in little- or big-endian order and returns the raw
object type, machine number, entry point, flags, OS ABI identifiers, program-header
metadata, section-header metadata, and section names when a valid string table exists.
Extended section/program-header counts are read from section header zero. File-backed
section and segment ranges, table sizes, string offsets, and declared entry counts are
validated before use. The result carries the exact indexed document ID, SHA-256, path,
revision, provenance, license identifier, and file size.

The default input limit is 16 MiB, with at most 65,536 sections and 32,768 program
headers. The parser does not execute, load, decompress, or interpret section contents;
it does not decode symbols, relocations, dynamic-linking state, DWARF, or machine
instructions. ELF metadata is static artifact evidence, not proof of runtime load
addresses or behavior. Malformed headers, unsupported class/byte order, inconsistent
counts, out-of-file ranges, invalid section-name references, and changed indexed bytes
are rejected. The layout and distinction between section and program-header tables
follow the [ELF ABI header](https://gabi.xinuos.com/elf/02-eheader.html),
[section](https://gabi.xinuos.com/elf/03-sheader.html), and
[program-loading](https://gabi.xinuos.com/elf/08-pheader.html) definitions.

## CTX-06 DWARF debug and source-line inspection

`DwarfParser` accepts the same indexed ELF document identity and provenance as
`ElfParser`. It reports the names, sizes, and compression state of recognized
`.debug_*`/`.zdebug_*` sections, and decodes uncompressed `.debug_line` tables for
DWARF versions 2 through 5 into directory/file indexes and address/line rows. DWARF 5
string paths may use bounded `.debug_line_str` or `.debug_str` references. Line-table
units, input bytes, directory/file entries, strings, forms, and emitted rows are bounded;
malformed unit/header/opcode lengths, unsupported forms, invalid indexes, compressed
line/string sections, and out-of-range string references fail closed.

For DWARF v2–v4, callers must pass `legacy_address_size` from the corresponding
compilation-unit metadata because those line headers do not declare address width and
ELF class alone does not establish it for every ABI. DWARF v5 line tables declare their
address width directly; segmented line addresses are unsupported.

This is a line-table subset, not a general DWARF reader: `.debug_info` and other debug
sections are inventoried but not decoded; relocations are not applied; source files are
never opened; and the ELF is never executed or loaded. In particular, addresses from
relocatable objects remain raw line-program addresses and are not runtime or linked
addresses. The supported line-header and state-machine layout follows the
[DWARF 5 standard](https://dwarfstd.org/doc/DWARF5.pdf); versions 2–4 use their legacy
file and directory tables as specified by those versions. Directory and file entries
share one aggregate per-input budget across all line units.

## CTX-07 Device Tree declarations

`DeviceTreeParser` accepts explicitly indexed `.dtb` and `.dtbo` blobs in FDT versions
16 and 17. It validates the big-endian header, exact indexed total size, block ranges,
reservation terminator, structure tokens, padding, node/property order, and string
offsets. Results preserve indexed provenance and expose node paths, declared
parent/child edges, property byte length/SHA-256/hex, unique `phandle` or
`linux,phandle` declarations, and resolvable scalar `interrupt-parent` references.
Bounds cover input bytes, node count, property count, reservations, and tree depth.
Other property encodings remain opaque; the parser does not infer bindings, bus
addresses, cell formats, or additional references.

The output represents declarations in one indexed blob. It does not merge overlays,
read DTS includes, validate schema bindings, access a live tree, or claim that a
declared node or relationship reflects physical wiring. The binary layout follows the
[Flattened Devicetree format](https://devicetree-specification.readthedocs.io/en/stable/flattened-format.html);
the node hierarchy, property values, and phandle declarations follow the
[Devicetree structure and conventions](https://devicetree-specification.readthedocs.io/en/stable/devicetree-basics.html).

## CTX-08 target context inventory

`TargetContextResolver` builds a bounded source inventory for one explicit
`TargetIdentity`. Each selected document must be associated by the caller with the exact
target ID and an expected revision that matches the index metadata. The resolver
re-reads selected bytes through `DocumentIndex` to verify their indexed hashes, within
a 256-source and 64 MiB aggregate limit. Output ordering and context IDs are
deterministic. The target's serial number is not copied into the context.

This step inventories source identity, provenance, license, revision, size, and file
format hint; it does not parse source contents or derive hardware facts. Unprovided
identity fields and hardware, boot, software, and build details are returned as
explicit unknowns. Caller associations and provenance remain assertions, and indexed
bytes are verified only at resolution time. No source is fetched, no live target is
queried, and no hardware is accessed.

## CTX-09 fact provenance

`ContextFact` binds a field path and canonical bounded JSON value to a deterministic
fact ID and `ContextFactProvenance`. The ledger distinguishes caller-declared claims,
parser-derived claims tied to a document ID/hash and parser ID, observations tied to an
observation ID and aware timestamp, inferences tied to an acyclic set of other fact
IDs and a derivation, and unverified claims with an explicit limitation. Fact values
are capped at 16 KiB with depth and node limits; ledgers are capped at 512 facts and
1 MiB of canonical serialized fact records.

These classifications describe reported origins; the contracts do not prove that a
caller is authenticated, a parser executed, an observation happened on physical
hardware, or a derivation is correct. `TargetContextResolver` marks only the supplied
target identity fields as declared by the caller. It does not relabel parsed document
declarations as observations or infer physical wiring.

## CTX-10 MCP context retrieval

The MCP server can expose `context_search` when its caller supplies an existing
`SQLiteDocumentSearch` for the selected project's dedicated
`.antness/state/context-search.sqlite3` database. The server rejects an index outside
that project-local path. Without an explicitly supplied search index, only the fixed
project inspection tools are registered.

Every search requires one exact stable target ID. Query input is limited to 512 UTF-8
bytes and 32 literal terms; callers can request at most 20 results. Each result carries
bounded metadata and a redacted excerpt of at most 2 KiB, never a full document. MCP
evidence stores only the result digest and byte count, not the query or excerpts. The
tool is registered as a fixed R0 local operation and does not access a target or perform
hardware operations.

An embedded MCP host can enable retrieval with:

```python
search = SQLiteDocumentSearch(project_root / ".antness" / "state" / "context-search.sqlite3")
server = create_server(project_root, context_search=search)
```

Index creation and updates remain caller-controlled through the local context APIs.
