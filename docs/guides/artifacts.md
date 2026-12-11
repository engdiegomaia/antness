# Artifacts: list, inspect, validate

```bash
antness artifact list                      # scans build/, out/, dist/, _build/, deploy/, images/
                                           # and tracks.linux.yocto.artifact_directory
antness artifact inspect A-1a2b3c4d5e6f    # or a project-relative path
antness artifact validate A-1a2b3c4d5e6f --expect-sha256 <authorized digest>
```

`list` and `inspect` record each artifact's SHA-256 in `.antness/state/artifacts.json`
the first time they see it. `validate` hashes the file again and reports `intact`,
`modified` or `missing`. With `--expect-sha256`, it also reports whether the bytes match
the digest that was authorized. Use this before any protected operation that consumes the
file.

| Format | Inspected |
|---|---|
| ELF (`.elf`, `.axf`) | architecture, class, byte order, entry point, sections, memory usage (text, rodata, data, bss, flash and RAM estimates), the largest symbols, toolchain from `.comment`, DWARF sections and line tables |
| Intel HEX | data bytes, contiguous address ranges, start address, checksum errors per line |
| GNU ld map | memory regions (origin and length), output section sizes |
| DTB / DTBO | FDT header (size, version, whether the declared size matches the file) plus model, compatible and overlay flag when the tree parses |
| Images (`.wic`, `.img`, `.ext4`, compressed) | container format from the header only; the image is not mounted or decompressed |
| Raw `.bin` | size and digest only; the architecture is unknown |
| Container images | references from compose files, and whether each one is pinned by digest |

Antness reads artifacts. It never executes, loads or mounts them.

**Compatibility is never inferred from a file name.** It is reported as `unknown`
unless the parsed architecture, such as the ELF machine, can be compared with a
`target_facts.<target>.architecture` you declared. Even then, the status is
`matches_declared` or `mismatch_declared`: a comparison with a declaration, not a check
on the target.

`producing_operation` links to an evidence record only when a recorded result names the
file. Otherwise it is `unknown`. `source_revision` is the current checkout, not
necessarily the revision that produced the artifact.
