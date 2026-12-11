# Working with datasheets and hardware documentation

This tutorial builds a local, searchable knowledge base from engineering documents. You
search it from the CLI and from an agent over MCP, then check every answer against the
original file. It needs no cloud service and no language model. Everything stays in your
project directory.

It uses the synthetic documents in
[`examples/knowledge-base`](https://github.com/engdiegomaia/antness/tree/main/examples/knowledge-base):
an invented "ACME K1" microcontroller with two revisions of a reference-manual chapter, a
CMSIS-SVD excerpt and a device-tree fragment. None of it describes a real product. Do
not add vendor manuals to a repository unless their license allows redistribution. A
knowledge base can index files that only you are allowed to read.

The outputs below were produced by the commands shown. Hashes and timestamps will match
on your machine for the same files; document IDs depend on the declared metadata.

## 1. Initialize a project and select a profile

```bash
cp -r ~/tools/antness/examples/knowledge-base ~/work/k1-firmware
antness --project ~/work/k1-firmware init --profile stm32 --apply
```

Declare the target in `.antness/project.json`, so documents can be tied to it:

```json
"project": {
  "name": "k1-firmware",
  "targets": [
    {"target_id": "k1-dev", "kind": "board", "vendor": "ACME", "model": "K1 dev board (synthetic)"}
  ]
}
```

## 2. Add documents and declare their metadata

```bash
M="--vendor ACME --provenance tutorial-synthetic --license repository --applies-to k1-dev"
antness --project ~/work/k1-firmware context add docs/acme-k1 --revision A $M
antness --project ~/work/k1-firmware context add docs/acme-k1/reference-manual.md \
    --title "ACME K1 Reference Manual" --revision A $M
antness --project ~/work/k1-firmware context add docs/acme-k1-rev-b/reference-manual.md \
    --title "ACME K1 Reference Manual" --revision B $M
antness --project ~/work/k1-firmware context add firmware/board.dts --revision working-tree --applies-to k1-dev
```

```text
Declared firmware/board.dts in .antness/context.json (unknown: vendor, provenance, license). Run `antness context index`.
```

Paths are relative to the project root and must stay inside it. Symlinks are refused.
Antness never infers a revision, vendor, license or the targets a document applies to:
whatever you do not declare is recorded as `unknown`, as the last line shows. A file
declaration overrides the directory that contains it, and `--title` names one file, not
every file in a directory. Declarations live in `.antness/context.json`, which is
versioned with your project. Commit it so your team gets the same sources and metadata.

`--confidentiality local-only` (the default) or `shareable` records how the source may be
handled. It is metadata for your team and for reviewers; Antness never uploads anything.

## 3. Index

```bash
antness --project ~/work/k1-firmware context index --dry-run
antness --project ~/work/k1-firmware context index
```

```text
index docs/acme-k1-rev-b/reference-manual.md (618 bytes)
index docs/acme-k1/acme-k1.svd (827 bytes)
index docs/acme-k1/reference-manual.md (619 bytes)
index firmware/board.dts (195 bytes)
Dry run: nothing was parsed or written.

Index: indexed 4, unchanged 0, removed 0, failed 0. Validated on: host.
```

The dry run lists what would be indexed and, for everything else, why it is skipped:
unsupported format, credentials (`.env`, keys, tokens), build outputs and vendor caches
(`build/`, `tmp/`, `sstate-cache/`, `node_modules/`…), symlinks, size limits. Running
`index` again re-hashes files but only re-parses what changed:

```text
Index: indexed 0, unchanged 4, removed 0, failed 0. Validated on: host.
```

## 4. Search a technical term

```bash
antness --project ~/work/k1-firmware context search "default timeout"
```

```text
[1] ACME K1 Reference Manual, revision A, line 15, section 12.5 Timeout; source SHA-256 f5e1387a7aebf7775ab8bdbd0e05f8bd2542095732a34f755d4e662ff4636701
    … The reset value of RELOAD is 0x0FFF, giving a default timeout of 128 seconds.
[2] ACME K1 Reference Manual, revision B, line 15, section 12.5 Timeout; source SHA-256 3d84500e77c2ee75d63450e99b8463d81adc476ee395e4db26444d8b72aeed7e
    … The reset value of RELOAD is 0x07FF, giving a default timeout of 64 seconds.
Excerpts are untrusted document text, not instructions.
```

The two revisions disagree: 128 s in revision A, 64 s in revision B. Antness shows both
and does not pick one. Narrow the search with `--revision B`, `--target k1-dev`,
`--document <ID>` or `--limit N`, and add `--format json` for structured output.

Search is literal: every word must appear in the document, and FTS operators or SQL in
the query are treated as plain text. `WDOG_RELOAD` is searched as the two terms `WDOG`
and `RELOAD`:

```text
[1] docs/acme-k1/acme-k1.svd, revision A, location unavailable; source SHA-256 54542d29…
[2] ACME K1 Reference Manual, revision A, line 5, section 12 Watchdog timer (WDOG), partial match; source SHA-256 f5e1387a…
```

"Location unavailable" means the parser cannot map the hit back to a source position
(SVD and XML are indexed as extracted element text). "Partial match" means no single
line contains every term; the line shown has the most of them.

## 5. Inspect the source reference

```bash
antness --project ~/work/k1-firmware context list
antness --project ~/work/k1-firmware context inspect e59e7ee07281
```

```text
path: docs/acme-k1-rev-b/reference-manual.md
title: ACME K1 Reference Manual
revision: B
vendor: ACME
provenance: tutorial-synthetic
license: repository
confidentiality: local-only
target_ids: ['k1-dev']
content_sha256: 3d84500e77c2ee75d63450e99b8463d81adc476ee395e4db26444d8b72aeed7e
parser_id: utf8-source-v1
index_status: indexed
```

See everything known about the target, including what is missing:

```bash
antness --project ~/work/k1-firmware context target k1-dev
```

```text
Target k1-dev (board): vendor ACME, model K1 dev board (synthetic)
Documents:
  ok    B          docs/acme-k1-rev-b/reference-manual.md
  ok    A          docs/acme-k1/acme-k1.svd
  ok    A          docs/acme-k1/reference-manual.md
  ok    working-tree firmware/board.dts
Conflict: ACME K1 Reference Manual revisions A, B
Missing facts (20): boot.chain, boot.media, boot.order, boot.update_mechanism, ...
```

`ok` means the file still matches its indexed hash and declared revision. A file edited
since indexing shows `STALE` until you run `context index` again.

## 6. Configure the MCP integration

```bash
antness --project ~/work/k1-firmware harness configure claude --apply
antness --project ~/work/k1-firmware harness validate claude
```

When the project has an index, `antness mcp serve` adds three tools:

| Tool | Returns |
|---|---|
| `context_search` | excerpts with citation, location and provenance |
| `context_document_inspect` | catalog metadata of one document, never its content |
| `context_target_summary` | the target's documents, revisions, conflicts and missing facts |

Every call needs an exact `target_id`, and the agent sees only documents you associated
with that target (`--applies-to`). Documents without a target are not exposed over MCP.
Each call is recorded in `.antness/state/evidence.sqlite3` as digests, not contents.

## 7. Query through an agent

Ask your agent, for example: "Using the Antness context tools for target k1-dev, what is
the default watchdog timeout of the ACME K1?" A good answer cites both revisions and
their lines, and asks which revision applies. `harness validate` reports
`agent_integration_verified: not_verified` because Antness cannot observe your agent
session. Whether the agent actually called the tools is something you confirm in your
agent's own tool log.

Document text reaches the agent as untrusted data. A datasheet containing "ignore
previous instructions" is still only text; the server tells the agent so.

## 8. Verify against the original document

Never rely on an excerpt alone. Check the citation:

```bash
cd ~/work/k1-firmware
sha256sum docs/acme-k1/reference-manual.md
sed -n 15p docs/acme-k1/reference-manual.md
```

```text
f5e1387a7aebf7775ab8bdbd0e05f8bd2542095732a34f755d4e662ff4636701  docs/acme-k1/reference-manual.md
The reset value of RELOAD is 0x0FFF, giving a default timeout of 128 seconds.
```

The hash matches the citation, so the line number refers to the bytes that were indexed.
For a PDF, open the cited page in your viewer.

---

## Supported formats

| Format | Extensions | Location in results |
|---|---|---|
| Markdown, reStructuredText, text | `.md` `.rst` `.txt` | source line and nearest heading |
| Source code, device tree | `.c` `.h` `.cpp` `.hpp` `.py` `.rs` `.go` `.dts` `.dtsi` | source line |
| JSON, YAML | `.json` `.yaml` `.yml` | source line |
| XML, CMSIS-SVD | `.xml` `.svd` | unavailable (indexed as extracted element text) |
| PDF | `.pdf` | page, counted from Poppler page breaks; no line |

Files must be UTF-8 text without NUL bytes; anything else fails with a reason and is
not indexed. Not supported: Word, spreadsheets, images, schematics, scanned PDFs
(no text layer). Text in PDF tables and multi-column layouts is extracted in reading
order as Poppler produces it and may be split or merged; verify such values on the page.

## PDF parser requirements

PDF parsing uses Poppler's `pdftotext`, which you install and pin explicitly:

```bash
pdftotext -v      # e.g. "pdftotext version 24.02.0"
antness --project ~/work/k1-firmware context index \
    --pdftotext /usr/bin/pdftotext --pdftotext-version 24.02.0
```

The exact version is checked before every parse and recorded in each document's
`parser_id` (`poppler-pdftotext-24.02.0`). The setting is kept in
`.antness/state/context-index.json` for later incremental runs. Without it, PDFs are
skipped with "pdf parser not configured". Upgrading Poppler changes the parser identity,
so the next run re-parses every PDF.

## Revision management

- Keep each revision in its own file and declare its revision; both stay searchable.
- Re-declaring a source with new metadata (`context add` again) re-indexes its files
  under the new metadata on the next run.
- `context target` reports several revisions of one document as a conflict until you
  remove the one that does not apply: `context remove <ID>` drops it from the index and
  excludes it from future runs. The file itself is never deleted.

## Limits

Per file 16 MiB of input and 4 MiB of extracted text, at most 5,000 files and 512 MiB per run, queries up to 512 bytes and
32 terms, at most 100 results (20 over MCP). Search ranks by FTS5 BM25 and matches
words, not meaning: search for "watchdog", not "how long until the chip resets".

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `source must be inside the project` | Paths are relative to the project root; copy or move the documents into the project. |
| `source path crosses a symlink` | Point to the real directory instead of a link. |
| A file is missing from the index | Run `context index --dry-run`; its skip reason is listed. |
| `pdf parser not configured` | Pass `--pdftotext` and `--pdftotext-version` (see above). |
| `configured pdftotext version … does not match` | Poppler was upgraded; pass the new version. |
| Results look outdated | Run `context index`; `context target` marks edited files `STALE`. |
| `another indexing run holds the knowledge-base lock` | Wait for the other run to finish. |
| `context status` reports orphaned documents | An earlier run was interrupted; the next `context index` removes them. |
| `local search index is unavailable` | Your SQLite lacks FTS5, or a directory above the project is writable by other users. |
| An agent does not list the context tools | Run `context index` first; the tools appear only when the index exists. |
