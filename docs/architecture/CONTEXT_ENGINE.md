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
that changes during the read. The index does not parse or execute documents, fetch remote
sources, write source files, or establish hardware facts. Parsing and durable search belong
to later context tasks.
