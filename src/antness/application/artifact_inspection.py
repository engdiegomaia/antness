"""Artifact listing, inspection and validation (DEX-37).

Artifacts are only read, never executed or loaded: ELF and DWARF go through the
bounded ``context.elf`` and ``context.dwarf`` parsers, while Intel HEX, GNU ld map files,
flattened device trees and image headers are parsed here. Compatibility is never
inferred from a file name. It is reported as ``unknown`` unless a parsed property, such
as the ELF machine, can be compared with a user-declared target architecture, and even
then it stays a comparison with a declaration.

The digest of each listed or inspected artifact is recorded in
``.antness/state/artifacts.json``. ``validate`` re-hashes the file, reports
``intact``, ``modified`` or ``missing``, and optionally checks an expected
(authorized) digest.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write

_MANIFEST = ".antness/state/artifacts.json"
_SEARCH_DIRS = ("build", "out", "dist", "_build", "deploy", "images")
_TYPES = {".elf": "elf", ".axf": "elf", ".bin": "bin", ".hex": "hex", ".ihex": "hex", ".map": "map",
          ".dtb": "dtb", ".dtbo": "dtbo", ".wic": "image", ".img": "image", ".ext4": "image",
          ".gz": "image", ".bz2": "image", ".zst": "image", ".xz": "image", ".tar": "image"}
_MAX_FILES = 2000
_MAX_SYMBOLS = 50_000
_EM = {3: "x86", 8: "mips", 20: "powerpc", 40: "arm", 62: "x86_64", 94: "xtensa", 183: "aarch64", 243: "riscv"}
_ARCH_ALIASES = {"arm": {"arm", "armv7", "armv7l", "armhf", "cortex-m", "armv7-m", "armv8-m"},
                 "aarch64": {"aarch64", "arm64", "armv8", "armv8-a"}, "x86_64": {"x86_64", "amd64"},
                 "riscv": {"riscv", "riscv32", "riscv64"}, "xtensa": {"xtensa"}}
_SHF_WRITE, _SHF_ALLOC, _SHF_EXEC = 0x1, 0x2, 0x4
_SHT_NOBITS, _SHT_SYMTAB = 8, 2


class ArtifactError(ValueError):
    """Unknown artifact or unreadable input."""


def _artifact_id(relative: str) -> str:
    return "A-" + hashlib.sha256(relative.encode()).hexdigest()[:12]


def _kind(path: Path) -> str | None:
    return _TYPES.get(path.suffix.lower())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_manifest(root: Path) -> dict[str, Any]:
    path = root / _MANIFEST
    return dict(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else {}


def _record(root: Path, entries: list[dict[str, Any]]) -> None:
    manifest = _load_manifest(root)
    for entry in entries:
        manifest.setdefault(entry["artifact_id"], {"path": entry["path"], "sha256": entry["sha256"],
                                                   "size_bytes": entry["size_bytes"],
                                                   "recorded_at": datetime.now(UTC).isoformat(timespec="seconds")})
    _atomic_write(root, root / _MANIFEST, (json.dumps(manifest, indent=2) + "\n").encode())


def _candidates(root: Path, extra: list[Path]) -> list[Path]:
    found: list[Path] = []
    for base in [root / d for d in _SEARCH_DIRS] + extra:
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if len(found) >= _MAX_FILES:
                return found
            if path.is_file() and not path.is_symlink() and _kind(path) and "CMakeFiles" not in path.parts:
                found.append(path)
    return found


def _configured_dirs(root: Path) -> list[Path]:
    try:
        config = json.loads((root / ".antness/project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    yocto = ((config.get("tracks") or {}).get("linux") or {}).get("yocto") or {}
    directory = yocto.get("artifact_directory")
    return [root / directory] if isinstance(directory, str) else []


def _container_refs(root: Path) -> list[dict[str, Any]]:
    refs = []
    for compose in [*root.glob("docker-compose*.y*ml"), *root.glob("compose*.y*ml")]:
        for match in re.finditer(r"^\s*image:\s*['\"]?([^'\"\s#]+)", compose.read_text(errors="replace"), re.MULTILINE):
            ref = match.group(1)
            refs.append({"artifact_id": "I-" + hashlib.sha256(ref.encode()).hexdigest()[:12],
                         "path": ref, "kind": "container-image", "source": compose.name,
                         "pinned_by_digest": "@sha256:" in ref})
    return refs


def list_artifacts(project: Path) -> dict[str, Any]:
    root = project.expanduser().resolve()
    entries = []
    for path in _candidates(root, _configured_dirs(root)):
        relative = path.relative_to(root).as_posix()
        entries.append({"artifact_id": _artifact_id(relative), "path": relative, "kind": _kind(path),
                        "size_bytes": path.stat().st_size, "sha256": _sha256(path)})
    _record(root, entries)
    return {"artifacts": entries, "container_images": _container_refs(root), "manifest": _MANIFEST,
            "truncated": len(entries) >= _MAX_FILES, "validated_on": "host"}


def _resolve(root: Path, artifact_id: str) -> Path:
    manifest = _load_manifest(root)
    if artifact_id in manifest:
        return root / str(manifest[artifact_id]["path"])
    candidate = (root / artifact_id).resolve()
    if candidate.is_file() and root in candidate.parents:
        return candidate
    raise ArtifactError(f"unknown artifact {artifact_id!r}; run `antness artifact list` first or pass a path")


# --- format parsers ------------------------------------------------------------------

def _elf(path: Path) -> dict[str, Any]:
    from antness.context.documents import DocumentIndex, DocumentSourceMetadata
    from antness.context.elf import ElfParser

    index = DocumentIndex(path.parent)
    document = index.index(path.name, metadata=DocumentSourceMetadata(
        revision="unknown", provenance="artifact-inspection", license_id="unknown"))
    elf = ElfParser(index).parse(document.document_id)
    content = path.read_bytes()
    sections = [{"name": s.name, "address": hex(s.address), "size_bytes": s.size_bytes,
                 "alloc": bool(s.flags & _SHF_ALLOC), "write": bool(s.flags & _SHF_WRITE),
                 "exec": bool(s.flags & _SHF_EXEC)} for s in elf.sections if s.name]
    usage = {"text": 0, "rodata": 0, "data": 0, "bss": 0}
    for s in elf.sections:
        if not s.flags & _SHF_ALLOC:
            continue
        if s.section_type == _SHT_NOBITS:
            usage["bss"] += s.size_bytes
        elif s.flags & _SHF_EXEC:
            usage["text"] += s.size_bytes
        elif s.flags & _SHF_WRITE:
            usage["data"] += s.size_bytes
        else:
            usage["rodata"] += s.size_bytes
    usage["flash_estimate"] = usage["text"] + usage["rodata"] + usage["data"]
    usage["ram_estimate"] = usage["data"] + usage["bss"]
    comment = next((s for s in elf.sections if s.name == ".comment"), None)
    toolchain = sorted({t.decode(errors="replace") for t in content[comment.offset:comment.offset
                        + comment.size_bytes].split(b"\0") if t}) if comment else []
    debug = sorted(s.name for s in elf.sections if s.name and s.name.startswith((".debug_", ".zdebug_")))
    line_tables: int | str = "not parsed"
    if ".debug_line" in debug:
        try:
            from antness.context.dwarf import DwarfParser

            line_tables = len(DwarfParser(index).parse(document.document_id).line_tables)
        except Exception as error:  # noqa: BLE001 - DWARF subset is bounded; report, do not fail
            line_tables = f"unsupported: {error}"
    return {"architecture": _EM.get(elf.machine, f"em_{elf.machine}"), "elf_class": elf.elf_class,
            "byte_order": elf.byte_order, "entry_point": hex(elf.entry_point), "object_type": elf.object_type,
            "sections": sections, "memory_usage": usage, "symbols": _symbols(content, elf),
            "toolchain": toolchain, "debug_information": {"sections": debug, "line_tables": line_tables}}


def _symbols(content: bytes, elf: Any) -> dict[str, Any]:
    symtab = next((s for s in elf.sections if s.section_type == _SHT_SYMTAB), None)
    if symtab is None or symtab.entry_size == 0:
        return {"count": 0, "largest": [], "note": "no .symtab (stripped)"}
    strtab = elf.sections[symtab.link]
    names = content[strtab.offset:strtab.offset + strtab.size_bytes]
    endian = "<" if elf.byte_order == "little" else ">"
    fmt = endian + ("IIIBBH" if elf.elf_class == 32 else "IBBHQQ")
    count = min(symtab.size_bytes // symtab.entry_size, _MAX_SYMBOLS)
    symbols = []
    for i in range(count):
        raw = content[symtab.offset + i * symtab.entry_size: symtab.offset + i * symtab.entry_size
                      + struct.calcsize(fmt)]
        if len(raw) < struct.calcsize(fmt):
            break
        if elf.elf_class == 32:
            name_off, value, size, _info, _other, _shndx = struct.unpack(fmt, raw)
        else:
            name_off, _info, _other, _shndx, value, size = struct.unpack(fmt, raw)
        if size:
            end = names.find(b"\0", name_off)
            symbols.append((size, names[name_off:end].decode(errors="replace"), value))
    symbols.sort(reverse=True)
    return {"count": count, "largest": [{"name": n, "size_bytes": s, "address": hex(v)} for s, n, v in symbols[:15]]}


def _hex(path: Path) -> dict[str, Any]:
    ranges: list[list[int]] = []
    base, data_bytes, start, bad = 0, 0, None, []
    for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            raw = bytes.fromhex(line[1:])
        except ValueError:
            bad.append(number)
            continue
        if not line.startswith(":") or len(raw) < 5 or len(raw) != raw[0] + 5 or sum(raw) & 0xFF:
            bad.append(number)
            continue
        length, address, rtype, payload = raw[0], int.from_bytes(raw[1:3], "big"), raw[3], raw[4:-1]
        if rtype == 0:
            absolute = base + address
            if ranges and ranges[-1][1] == absolute:
                ranges[-1][1] += length
            else:
                ranges.append([absolute, absolute + length])
            data_bytes += length
        elif rtype == 2:
            base = int.from_bytes(payload, "big") << 4
        elif rtype == 4:
            base = int.from_bytes(payload, "big") << 16
        elif rtype in {3, 5}:
            start = int.from_bytes(payload, "big")
    return {"data_bytes": data_bytes, "address_ranges": [[hex(a), hex(b)] for a, b in ranges[:64]],
            "start_address": hex(start) if start is not None else None, "checksum_errors": bad[:20],
            "valid": not bad}


def _map(path: Path) -> dict[str, Any]:
    text = path.read_text(errors="replace")
    regions = [{"name": m.group(1), "origin": m.group(2), "length": m.group(3)} for m in re.finditer(
        r"^(\S+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)(?:\s+\S+)?\s*$",
        text.split("Linker script and memory map")[0], re.MULTILINE) if m.group(1) != "Name"]
    outputs = [{"section": m.group(1), "address": m.group(2), "size_bytes": int(m.group(3), 16)}
               for m in re.finditer(r"^(\.[\w.]+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)", text, re.MULTILINE)][:64]
    return {"memory_regions": regions, "output_sections": outputs,
            "note": "GNU ld map; memory usage per region needs the linker's --print-memory-usage output"}


def _fdt(path: Path) -> dict[str, Any]:
    header = path.read_bytes()[:40]
    if len(header) < 40 or header[:4] != b"\xd0\x0d\xfe\xed":
        return {"valid": False, "error": "missing FDT magic"}
    _magic, total, *_rest, version, last_comp = struct.unpack(">IIIIIII", header[:28])
    details: dict[str, Any] = {"valid": True, "total_size": total, "version": version,
                               "last_compatible_version": last_comp, "size_matches": total == path.stat().st_size}
    try:
        from antness.application.devicetree_tools import inspect_tree

        summary = inspect_tree(path, origin="build-output")
        details.update(model=summary.get("model"), compatible=summary.get("compatible"),
                       overlay=summary.get("overlay"))
    except Exception as error:  # noqa: BLE001 - header facts remain useful without the tree view
        details["tree"] = f"not parsed: {error}"
    return details


def _image(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        head = handle.read(1100)
    kind = ("gzip" if head[:2] == b"\x1f\x8b" else "bzip2" if head[:3] == b"BZh"
            else "zstd" if head[:4] == b"\x28\xb5\x2f\xfd" else "xz" if head[:6] == b"\xfd7zXZ\x00"
            else "gpt-disk" if head[512:520] == b"EFI PART" else "mbr-disk" if head[510:512] == b"\x55\xaa"
            else "ext-filesystem" if head[1080:1082] == b"\x53\xef" else "tar" if head[257:262] == b"ustar"
            else "unknown")
    return {"container_format": kind, "note": "header only; the image is not mounted or decompressed"}


_PARSERS = {"elf": _elf, "hex": _hex, "map": _map, "dtb": _fdt, "dtbo": _fdt, "image": _image}


def _declared_architecture(root: Path) -> str | None:
    try:
        config = json.loads((root / ".antness/project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for facts in (config.get("target_facts") or {}).values():
        if isinstance(facts, dict) and facts.get("architecture"):
            return str(facts["architecture"]).lower()
    return None


def _compatibility(root: Path, details: dict[str, Any]) -> dict[str, Any]:
    arch = details.get("architecture")
    declared = _declared_architecture(root)
    if not arch or not declared:
        return {"status": "unknown", "reason": "no parsed architecture or no declared target architecture"}
    match = declared in _ARCH_ALIASES.get(arch, {arch})
    return {"status": "matches_declared" if match else "mismatch_declared", "artifact_architecture": arch,
            "declared_architecture": declared, "note": "compared with a user-declared fact, not verified on target"}


def _producer(root: Path, relative: str) -> str | None:
    from antness.application.evidence_index import collect

    for record in collect(root):
        if relative in json.dumps(record.details, default=str):
            return record.evidence_id
    return None


def _revision(root: Path) -> dict[str, Any]:
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return {"commit": None}
    return {"commit": head.stdout.strip() or None,
            "note": "current checkout; not necessarily the revision that produced the artifact"}


def inspect_artifact(project: Path, artifact_id: str) -> dict[str, Any]:
    root = project.expanduser().resolve()
    path = _resolve(root, artifact_id)
    relative = path.relative_to(root).as_posix()
    kind = _kind(path) or "bin"
    entry = {"artifact_id": _artifact_id(relative), "path": relative, "kind": kind,
             "size_bytes": path.stat().st_size, "sha256": _sha256(path)}
    _record(root, [entry])
    parser = _PARSERS.get(kind)
    try:
        details = parser(path) if parser else {"note": "raw binary: no format metadata; architecture unknown"}
    except Exception as error:  # noqa: BLE001 - a malformed artifact is a finding, not a crash
        details = {"error": f"{type(error).__name__}: {error}"}
    return {**entry, "details": details, "target_compatibility": _compatibility(root, details),
            "producing_operation": _producer(root, relative), "source_revision": _revision(root),
            "executed": False, "validated_on": "host"}


def validate_artifact(project: Path, artifact_id: str, *, expected_sha256: str | None = None) -> dict[str, Any]:
    root = project.expanduser().resolve()
    manifest = _load_manifest(root)
    recorded = manifest.get(artifact_id)
    if recorded is None:
        raise ArtifactError(f"{artifact_id} has no recorded digest; inspect or list it first")
    path = root / recorded["path"]
    if not path.is_file():
        integrity, current = "missing", None
    else:
        current = _sha256(path)
        integrity = "intact" if current == recorded["sha256"] else "modified"
    result: dict[str, Any] = {"artifact_id": artifact_id, "path": recorded["path"], "integrity": integrity,
                              "recorded_sha256": recorded["sha256"], "current_sha256": current,
                              "recorded_at": recorded["recorded_at"], "validated_on": "host"}
    if expected_sha256 is not None:
        result["authorized_digest_match"] = current == expected_sha256.lower()
    result["status"] = "ok" if integrity == "intact" and result.get("authorized_digest_match", True) else "failed"
    return result
