"""Ownership-aware adoption of Antness guidance into an existing project (DEX-07).

Every generated file is classified before anything is written:

``create``     missing; will be written and recorded as managed
``unchanged``  managed and identical to the generated content
``adopt``      unmanaged but identical; ownership is recorded, nothing is written
``update``     managed, unmodified since install, and the generated content changed
``preserve``   unmanaged and different: user-owned, never overwritten
``conflict``   managed but edited since install, or not a regular file: blocks apply

User-owned ``AGENTS.md``, harness pointers and ``.antness/project.json`` are never
rewritten. When ``AGENTS.md`` already exists, the generated guidance is written to
``.ai/ANTNESS.md`` and a one-line reference is suggested instead.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from antness.application.guidance import build_guidance_files
from antness.application.harness_management import (
    MANIFEST_PATH,
    HarnessManagementError,
    _atomic_write,
    _check_path,
    _current_file,
    _load_manifest,
    _unified_diff,
    _write_manifest,
)
from antness.application.policy import classify_local_operation
from antness.application.profiles import ProfileError, resolve_profiles
from antness.application.projects import detect

ACTIONS = ("preview", "diff", "apply", "uninstall")
SOURCE = "generated:antness-guidance:v1"
FRAGMENT = ".ai/ANTNESS.md"
CONFIG = ".antness/project.json"
MAX_MANAGED_BYTES = 2 * 1024 * 1024
_USER_OWNED_ROOTS = ("GEMINI.md", ".github/copilot-instructions.md")
_AGENT_CONFIGURATION = (
    "AGENTS.md", "CLAUDE.md", "CLAUDE.local.md", "GEMINI.md", ".cursorrules",
    ".github/copilot-instructions.md", ".claude/", ".codex/", ".cursor/", ".continue/",
    ".gemini/", ".ai/",
)


class AdoptionError(ValueError):
    """The project cannot be adopted safely."""


def adopt_project(
    root: Path,
    *,
    action: str = "preview",
    track: str | None = None,
    profiles: list[str] | None = None,
) -> dict[str, Any]:
    """Plan, apply, or remove Antness-managed guidance in an existing project."""
    if action not in ACTIONS:
        raise AdoptionError(f"unsupported adoption action: {action}")
    try:
        root = root.expanduser().resolve(strict=True)
    except OSError as error:
        raise AdoptionError(f"project directory cannot be resolved: {error}") from error
    if not root.is_dir():
        raise AdoptionError("project path must be an existing directory")
    classification = classify_local_operation("project.adopt", {"action": action})
    detected = detect(root)
    tracks = [track] if track in {"mcu", "linux"} else detected["tracks"]
    try:
        resolved = resolve_profiles(profiles) if profiles else None
    except ProfileError as error:
        raise AdoptionError(str(error)) from error
    if resolved is not None:
        tracks = sorted({*resolved["tracks"], *([track] if track in {"mcu", "linux"} else [])})
    try:
        manifest = _load_manifest(root, root / MANIFEST_PATH)
        desired = _desired_files(
            root, manifest, tracks, detected["frameworks"],
            resolved["skills"] if resolved else None,
        )
        if action == "uninstall":
            operations = _plan_uninstall(root, manifest)
        else:
            operations = _plan(root, manifest, desired, include_diff=action == "diff")
    except HarnessManagementError as error:
        raise AdoptionError(str(error)) from error
    conflicts = [item["path"] for item in operations if item["action"] == "conflict"]
    result: dict[str, Any] = {
        "status": "conflict" if conflicts else "ok",
        "action": action,
        "tracks": tracks,
        "profiles": resolved["profiles"] if resolved else [],
        "operations": operations,
        "summary": _summary(operations),
        "conflicts": conflicts,
        "inventory": _inventory(root, desired),
        "suggestions": _suggestions(root, desired),
        "mutations": [],
        "backups": [],
        "risk": classification.risk.value,
        "policy_revision": classification.policy_revision,
        "validated_on": "host",
    }
    if conflicts or action in {"preview", "diff"}:
        return result
    try:
        if action == "apply":
            result.update(_apply(root, manifest, desired, operations))
        else:
            result.update(_uninstall(root, manifest, operations))
    except HarnessManagementError as error:
        raise AdoptionError(str(error)) from error
    return result


def _desired_files(
    root: Path,
    manifest: dict[str, Any],
    tracks: list[str],
    frameworks: list[str],
    skill_names: list[str] | None = None,
) -> dict[str, bytes]:
    generated = build_guidance_files(root.name, tracks, frameworks, skill_names)
    desired = {path.as_posix(): content for path, content in generated.items()}
    agents_md = root / "AGENTS.md"
    user_owned = "AGENTS.md" not in manifest["files"] and (
        agents_md.exists() or agents_md.is_symlink()
    )
    if user_owned or FRAGMENT in manifest["files"]:
        desired[FRAGMENT] = desired["AGENTS.md"]
    proposed = {
        "schema_version": 1,
        "project": {"name": root.name},
        "tracks": {item: {} for item in tracks},
        "evidence": {"directory": ".antness/results"},
    }
    desired[CONFIG] = (json.dumps(proposed, indent=2) + "\n").encode("utf-8")
    return desired


def _digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _classify(relative: str, current: str, managed: Any, wanted: str) -> str:
    installed = managed.get("installed") if isinstance(managed, dict) else None
    if current == "missing":
        return "create"
    if not current.startswith("sha256:"):
        return "conflict"
    if relative == CONFIG or (installed is None and relative in ("AGENTS.md", *_USER_OWNED_ROOTS)):
        return "unchanged" if installed == current else "preserve"
    if current == wanted:
        return "unchanged" if installed == current else "adopt"
    if installed is None:
        return "preserve"
    return "update" if installed == current else "conflict"


def _plan(
    root: Path, manifest: dict[str, Any], desired: dict[str, bytes], *, include_diff: bool
) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for relative, content in desired.items():
        destination = root / relative
        _check_path(root, destination)
        current, before = _current_file(destination, limit=MAX_MANAGED_BYTES)
        action = _classify(relative, current, manifest["files"].get(relative), _digest(content))
        item: dict[str, Any] = {"path": relative, "action": action}
        if include_diff and action in {"create", "update", "conflict", "preserve"}:
            item["diff"] = _unified_diff(relative, before, content)
        operations.append(item)
    return operations


def _plan_uninstall(root: Path, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for relative, entry in sorted(manifest["files"].items()):
        if not isinstance(entry, dict) or entry.get("source") != SOURCE:
            continue
        destination = root / relative
        _check_path(root, destination)
        current, _ = _current_file(destination, limit=MAX_MANAGED_BYTES)
        if current == "missing":
            action = "already-missing"
        elif current == entry.get("installed"):
            action = "remove"
        else:
            action = "preserve"
        operations.append({"path": relative, "action": action})
    return operations


def _apply(
    root: Path, manifest: dict[str, Any], desired: dict[str, bytes], operations: list[dict[str, Any]]
) -> dict[str, Any]:
    files = dict(manifest["files"])
    manifest_path = root / MANIFEST_PATH
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    previous: dict[Path, bytes | None] = {}
    mutations: list[str] = []
    backups: list[str] = []
    try:
        for item in operations:
            relative, action = item["path"], item["action"]
            if action in {"unchanged", "preserve"}:
                continue
            content = desired[relative]
            destination = root / relative
            if action in {"create", "update"}:
                current, before = _current_file(destination, limit=MAX_MANAGED_BYTES)
                expected = "missing" if action == "create" else files[relative]["installed"]
                if current != expected:
                    raise AdoptionError(f"file changed during adoption: {relative}")
                if before is not None:
                    backup = root / ".antness/backups/adoption" / stamp / relative
                    _atomic_write(root, backup, before)
                    backups.append(backup.relative_to(root).as_posix())
                previous[destination] = before
                _atomic_write(root, destination, content)
                mutations.append(relative)
            if relative != CONFIG:
                files[relative] = {
                    "source": SOURCE,
                    "mode": "copy",
                    "installed": _digest(content),
                    "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                }
        if files != manifest["files"]:
            previous[manifest_path] = _current_file(manifest_path, limit=MAX_MANAGED_BYTES)[1]
            _write_manifest(root, manifest_path, {"schema_version": 1, "files": files})
            mutations.append(MANIFEST_PATH.as_posix())
    except (OSError, HarnessManagementError, AdoptionError):
        _restore(root, previous)
        raise
    return {"mutations": mutations, "backups": backups}


def _uninstall(
    root: Path, manifest: dict[str, Any], operations: list[dict[str, Any]]
) -> dict[str, Any]:
    files = dict(manifest["files"])
    previous: dict[Path, bytes | None] = {}
    mutations: list[str] = []
    try:
        for item in operations:
            relative = item["path"]
            if item["action"] == "remove":
                destination = root / relative
                current, before = _current_file(destination, limit=MAX_MANAGED_BYTES)
                if current != files[relative]["installed"]:
                    raise AdoptionError(f"file changed during removal: {relative}")
                previous[destination] = before
                destination.unlink()
                mutations.append(relative)
            if item["action"] in {"remove", "already-missing", "preserve"}:
                files.pop(relative, None)
        if files != manifest["files"]:
            manifest_path = root / MANIFEST_PATH
            previous[manifest_path] = _current_file(manifest_path, limit=MAX_MANAGED_BYTES)[1]
            _write_manifest(root, manifest_path, {"schema_version": 1, "files": files})
            mutations.append(MANIFEST_PATH.as_posix())
    except (OSError, HarnessManagementError, AdoptionError):
        _restore(root, previous)
        raise
    return {"mutations": mutations}


def _restore(root: Path, previous: dict[Path, bytes | None]) -> None:
    for destination, content in reversed(list(previous.items())):
        if content is None:
            destination.unlink(missing_ok=True)
        else:
            _atomic_write(root, destination, content)


def _summary(operations: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in operations:
        counts[item["action"]] = counts.get(item["action"], 0) + 1
    return dict(sorted(counts.items()))


def _inventory(root: Path, desired: dict[str, bytes]) -> dict[str, Any]:
    agent_configuration = [
        name for name in _AGENT_CONFIGURATION
        if (root / name.rstrip("/")).exists() or (root / name.rstrip("/")).is_symlink()
    ]
    bundled = {PurePosixPath(path).parts[2:4] for path in desired if path.startswith(".ai/skills/")}
    project_skills: list[str] = []
    catalog = root / ".ai/skills"
    if catalog.is_dir() and not catalog.is_symlink():
        for skill_md in sorted(catalog.glob("*/*/SKILL.md")):
            scope, name = skill_md.parent.parent.name, skill_md.parent.name
            if (scope, name) not in bundled:
                project_skills.append(f"{scope}/{name}")
    return {
        "agent_configuration": agent_configuration,
        "project_skills": project_skills,
        "vcs": "git" if (root / ".git").exists() else "none",
    }


def _suggestions(root: Path, desired: dict[str, bytes]) -> list[str]:
    if FRAGMENT not in desired:
        return []
    hint = (
        "AGENTS.md is user-owned and was not changed. To activate Antness guidance, add this "
        f"line to it: 'Read and follow {FRAGMENT} (generated by Antness).'"
    )
    return [hint]
