#!/usr/bin/env python3
"""Import Agent Skills from an embedded-skills checkout into the SDK skill catalog.

    python3 scripts/import_embedded_skills.py [--source DIR] [--check | --list]

The manifest (scripts/embedded-skills.json) maps every upstream skill to an Antness
scope. Each imported skill is copied verbatim, with `track: <scope>` added to its
frontmatter and, where the manifest says so, a shortened description that fits the
1024-character Agent Skills limit. Only skills named in the manifest are touched.

--check compares without writing and exits 1 on drift, unmapped or missing skills.
--list prints the mapping. Applying records the source commit in the manifest.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "scripts/embedded-skills.json"
DEFAULT_CATALOG = ROOT / "src/antness/skill_catalog"
DEFAULT_SOURCE = ROOT.parent / "embedded-skills/skills"
SCOPES = frozenset({"shared", "mcu", "linux-embedded"})
MAX_DESCRIPTION = 1024
_TOP_LEVEL_KEY = re.compile(r"^[A-Za-z][\w-]*:")


class ImportErrorDetail(Exception):
    """The source or manifest cannot be imported as-is."""


@dataclass
class Report:
    changed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    check: bool = False

    @property
    def ok(self) -> bool:
        drift = bool(self.changed) if self.check else False
        return not (drift or self.unmapped or self.missing)


def _split_frontmatter(text: str, name: str) -> tuple[list[str], str]:
    if not text.startswith("---\n"):
        raise ImportErrorDetail(f"{name}: SKILL.md has no YAML frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ImportErrorDetail(f"{name}: SKILL.md frontmatter is not closed")
    return text[4:end].split("\n"), text[end + 5 :]


def _without_key(lines: list[str], key: str) -> list[str]:
    """Drop a top-level key and its indented continuation lines."""
    kept: list[str] = []
    skipping = False
    for line in lines:
        if _TOP_LEVEL_KEY.match(line):
            skipping = line.startswith(f"{key}:")
        if not skipping:
            kept.append(line)
    return kept


def _description_length(lines: list[str]) -> int:
    collected: list[str] = []
    inside = False
    for line in lines:
        if _TOP_LEVEL_KEY.match(line):
            inside = line.startswith("description:")
            if inside:
                collected.append(line.split(":", 1)[1].strip().removeprefix(">-").strip())
        elif inside:
            collected.append(line.strip())
    return len(" ".join(part for part in collected if part))


def render_skill(text: str, name: str, entry: dict[str, object]) -> str:
    lines, body = _split_frontmatter(text, name)
    lines = _without_key(lines, "track")
    override = entry.get("description_override")
    if override is not None:
        if not isinstance(override, list) or not all(isinstance(x, str) for x in override):
            raise ImportErrorDetail(f"{name}: description_override must be a list of lines")
        lines = _without_key(lines, "description")
        lines.extend(["description: >-", *(f"  {line}" for line in override)])
    if _description_length(lines) > MAX_DESCRIPTION:
        raise ImportErrorDetail(
            f"{name}: description exceeds {MAX_DESCRIPTION} characters; "
            "add a description_override to the manifest"
        )
    lines.append(f"track: {entry['scope']}")
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def _expected_files(source_dir: Path, name: str, entry: dict[str, object]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(source_dir.rglob("*")):
        if path.is_symlink():
            raise ImportErrorDetail(f"{name}: symlinks are not imported ({path.name})")
        if not path.is_file():
            continue
        relative = path.relative_to(source_dir).as_posix()
        data = path.read_bytes()
        if relative == "SKILL.md":
            data = render_skill(data.decode("utf-8"), name, entry).encode("utf-8")
        files[relative] = data
    if "SKILL.md" not in files:
        raise ImportErrorDetail(f"{name}: SKILL.md not found in source")
    return files


def _current_files(directory: Path) -> dict[str, bytes]:
    if not directory.is_dir():
        return {}
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def _write_tree(destination: Path, files: dict[str, bytes]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{destination.name}-", dir=destination.parent))
    try:
        for relative, data in files.items():
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if destination.exists():
            shutil.rmtree(destination)
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def load_manifest(path: Path) -> dict[str, dict[str, object]]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    skills = manifest.get("skills")
    if not isinstance(skills, dict) or not skills:
        raise ImportErrorDetail("manifest has no skills mapping")
    for name, entry in skills.items():
        if not isinstance(entry, dict) or entry.get("scope") not in SCOPES:
            raise ImportErrorDetail(f"{name}: scope must be one of {', '.join(sorted(SCOPES))}")
    return skills


def run(source: Path, catalog: Path, manifest_path: Path, *, check: bool) -> Report:
    skills = load_manifest(manifest_path)
    if not source.is_dir():
        raise ImportErrorDetail(f"source directory not found: {source}")
    upstream = sorted(p.parent.name for p in source.glob("*/SKILL.md"))
    report = Report(check=check)
    report.unmapped = [name for name in upstream if name not in skills]
    report.missing = sorted(name for name in skills if name not in upstream)

    for name in sorted(set(skills) & set(upstream)):
        entry = skills[name]
        destination = catalog / str(entry["scope"]) / name
        expected = _expected_files(source / name, name, entry)
        if expected == _current_files(destination):
            report.unchanged.append(name)
            continue
        report.changed.append(name)
        if not check:
            _write_tree(destination, expected)
    return report


def _source_commit(source: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def _record_commit(manifest_path: Path, commit: str | None) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("source", {}).get("commit") == commit:
        return
    manifest.setdefault("source", {})["commit"] = commit
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", type=Path,
                        default=Path(os.environ.get("EMBEDDED_SKILLS_DIR", DEFAULT_SOURCE)))
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="report drift; write nothing")
    mode.add_argument("--list", action="store_true", help="print the skill-to-scope mapping")
    args = parser.parse_args(argv)

    try:
        if args.list:
            for name, entry in sorted(load_manifest(args.manifest).items()):
                print(f"{entry['scope']:<15} {name}")
            return 0
        report = run(args.source, args.catalog, args.manifest, check=args.check)
    except (ImportErrorDetail, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    verb = "differs" if args.check else "updated"
    for name in report.changed:
        print(f"{verb:<10} {name}")
    for name in report.unchanged:
        print(f"{'current':<10} {name}")
    for name in report.unmapped:
        print(f"{'unmapped':<10} {name}  (add it to {args.manifest.name})")
    for name in report.missing:
        print(f"{'missing':<10} {name}  (in manifest, not in source)")
    if not args.check and not report.unmapped and not report.missing:
        _record_commit(args.manifest, _source_commit(args.source))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
