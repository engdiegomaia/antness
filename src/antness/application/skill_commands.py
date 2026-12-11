"""List, search, inspect, install and update SDK-bundled Agent Skills (DEX-08).

Installation reuses the ownership-aware engine from :mod:`antness.application.adoption`:
user-owned or edited files are preserved, managed files are tracked in
``.antness/install-manifest.json``, and bundled scripts are never executed.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath
from typing import Any

from antness import __version__
from antness.application import adoption
from antness.application.harness_management import (
    MANIFEST_PATH,
    HarnessManagementError,
    _current_file,
    _load_manifest,
)
from antness.application.skill_catalog import BundledSkill, bundled_skills, files_for

MAX_QUERY = 200
_TOP_LEVEL_KEY = re.compile(r"^[A-Za-z][\w-]*:")


class SkillCommandError(ValueError):
    """A skill request is invalid or cannot be applied safely."""


def _root(project: Path) -> Path:
    try:
        root = project.expanduser().resolve(strict=True)
    except OSError as error:
        raise SkillCommandError(f"project directory cannot be resolved: {error}") from error
    if not root.is_dir():
        raise SkillCommandError("project path must be an existing directory")
    return root


def _manifest(root: Path) -> dict[str, Any]:
    try:
        return _load_manifest(root, root / MANIFEST_PATH)
    except HarnessManagementError as error:
        raise SkillCommandError(str(error)) from error


def _digest(files: dict[PurePosixPath, bytes]) -> str:
    hasher = hashlib.sha256()
    for path in sorted(files):
        hasher.update(path.as_posix().encode("utf-8") + b"\0" + files[path] + b"\0")
    return "sha256:" + hasher.hexdigest()


def _description(skill_md: bytes) -> str:
    lines = skill_md.decode("utf-8", errors="replace").split("\n")
    collected: list[str] = []
    inside = False
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if _TOP_LEVEL_KEY.match(line):
            inside = line.startswith("description:")
            if inside:
                collected.append(line.split(":", 1)[1].strip().removeprefix(">-").strip())
        elif inside:
            collected.append(line.strip())
    return " ".join(part for part in collected if part)


def _install_state(root: Path, manifest: dict[str, Any], files: dict[PurePosixPath, bytes]) -> str:
    states: list[str] = []
    for path, content in files.items():
        current, _ = _current_file(root / path, limit=adoption.MAX_MANAGED_BYTES)
        wanted = "sha256:" + hashlib.sha256(content).hexdigest()
        entry = manifest["files"].get(path.as_posix())
        installed = entry.get("installed") if isinstance(entry, dict) else None
        if current == "missing":
            states.append("missing")
        elif current == wanted:
            states.append("current")
        elif installed == current:
            states.append("outdated")
        else:
            states.append("modified")
    if all(state == "missing" for state in states):
        return "not_installed"
    if all(state == "current" for state in states):
        return "installed"
    if "modified" in states:
        return "modified"
    return "outdated"


def _summary(root: Path, manifest: dict[str, Any], skill: BundledSkill) -> dict[str, Any]:
    files = files_for(skill)
    return {
        "name": skill.name,
        "scope": skill.scope,
        "load_when": skill.load_when,
        "digest": _digest(files),
        "installed": _install_state(root, manifest, files),
    }


def _find(name: str) -> BundledSkill:
    for skill in bundled_skills():
        if skill.name == name:
            return skill
    raise SkillCommandError(f"unknown skill: {name}")


def list_skills(project: Path) -> dict[str, Any]:
    root = _root(project)
    manifest = _manifest(root)
    skills = [_summary(root, manifest, skill) for skill in bundled_skills()]
    return {"status": "ok", "sdk_version": __version__, "skills": skills, "validated_on": "host"}


def search_skills(project: Path, query: str) -> dict[str, Any]:
    needle = query.strip().lower()
    if not needle or len(needle) > MAX_QUERY:
        raise SkillCommandError(f"query must be 1-{MAX_QUERY} non-blank characters")
    root = _root(project)
    manifest = _manifest(root)
    matches = []
    for skill in bundled_skills():
        skill_md = files_for(skill)[PurePosixPath(".ai/skills", skill.scope, skill.name, "SKILL.md")]
        haystack = " ".join((skill.name, skill.load_when, _description(skill_md))).lower()
        if needle in haystack:
            matches.append(_summary(root, manifest, skill))
    return {"status": "ok", "query": query.strip(), "skills": matches, "validated_on": "host"}


def inspect_skill(project: Path, name: str) -> dict[str, Any]:
    skill = _find(name)
    root = _root(project)
    files = files_for(skill)
    prefix = PurePosixPath(".ai/skills", skill.scope, skill.name)
    relative = sorted(path.relative_to(prefix).as_posix() for path in files)
    detail = {
        **_summary(root, _manifest(root), skill),
        "description": _description(files[prefix / "SKILL.md"]),
        "files": relative,
        "references": [path for path in relative if path.startswith("references/")],
        "scripts": [path for path in relative if path.startswith("scripts/")],
        "install_path": prefix.as_posix(),
        "license": "unknown",
        "sdk_version": __version__,
    }
    return {"status": "ok", "skill": detail, "validated_on": "host"}


def _managed_apply(
    root: Path, desired: dict[str, bytes], *, dry_run: bool, action: str
) -> dict[str, Any]:
    manifest = _manifest(root)
    try:
        operations = adoption._plan(root, manifest, desired, include_diff=False)
    except HarnessManagementError as error:
        raise SkillCommandError(str(error)) from error
    conflicts = [item["path"] for item in operations if item["action"] == "conflict"]
    result: dict[str, Any] = {
        "status": "conflict" if conflicts else "ok",
        "action": action,
        "dry_run": dry_run,
        "operations": operations,
        "conflicts": conflicts,
        "preserved": [item["path"] for item in operations if item["action"] == "preserve"],
        "mutations": [],
        "backups": [],
        "scripts_executed": False,
        "validated_on": "host",
    }
    if conflicts or dry_run:
        return result
    try:
        result.update(adoption._apply(root, manifest, desired, operations))
    except (HarnessManagementError, adoption.AdoptionError) as error:
        raise SkillCommandError(str(error)) from error
    return result


def install_skill(project: Path, name: str, *, dry_run: bool) -> dict[str, Any]:
    skill = _find(name)
    root = _root(project)
    desired = {path.as_posix(): content for path, content in files_for(skill).items()}
    result = _managed_apply(root, desired, dry_run=dry_run, action="install")
    result["skill"] = skill.name
    return result


def update_skills(project: Path, *, dry_run: bool) -> dict[str, Any]:
    root = _root(project)
    managed = set(_manifest(root)["files"])
    desired: dict[str, bytes] = {}
    updated: list[str] = []
    for skill in bundled_skills():
        files = {path.as_posix(): content for path, content in files_for(skill).items()}
        if managed & set(files):
            desired.update(files)
            updated.append(skill.name)
    result = _managed_apply(root, desired, dry_run=dry_run, action="update")
    result["skills"] = updated
    return result
