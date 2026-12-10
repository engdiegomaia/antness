"""Ownership-aware management of generated harness pointer files."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.guidance import COPILOT_POINTER, GEMINI_POINTER

MANIFEST_PATH = Path(".antness/install-manifest.json")
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_ADAPTER_BYTES = 128 * 1024
_POINTERS: dict[str, bytes] = {
    "GEMINI.md": GEMINI_POINTER.encode("utf-8"),
    ".github/copilot-instructions.md": COPILOT_POINTER.encode("utf-8"),
}


class HarnessManagementError(ValueError):
    """A harness adapter manifest or managed path is unsafe or invalid."""


def manage_harnesses(project_root: Path, action: str) -> dict[str, Any]:
    """Preview, diff, inspect, update, or uninstall generated instruction pointers."""
    if action not in {"preview", "diff", "manifest", "update", "uninstall"}:
        raise HarnessManagementError(f"unsupported harness action: {action}")
    root = project_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise HarnessManagementError("project path must be an existing directory")
    manifest_path = root / MANIFEST_PATH
    manifest = _load_manifest(root, manifest_path)
    if action == "manifest":
        return {
            "status": "ok",
            "action": action,
            "manifest_path": MANIFEST_PATH.as_posix(),
            "manifest": manifest,
            "validated_on": "host",
        }

    plans = _plan(root, manifest, include_diff=action == "diff")
    if action in {"preview", "diff"}:
        conflicts = [plan["path"] for plan in plans if plan["action"] == "conflict"]
        return {
            "status": "conflict" if conflicts else "ok",
            "action": action,
            "operations": plans,
            "conflicts": conflicts,
            "mutations": [],
            "validated_on": "host",
        }
    if action == "update":
        return _update(root, manifest_path, manifest, plans)
    return _uninstall(root, manifest_path, manifest)


def _plan(root: Path, manifest: dict[str, Any], *, include_diff: bool) -> list[dict[str, Any]]:
    managed = manifest["files"]
    plans: list[dict[str, Any]] = []
    for relative, content in _POINTERS.items():
        destination = root / relative
        _check_path(root, destination)
        current, old_content = _current_file(destination)
        desired = "sha256:" + hashlib.sha256(content).hexdigest()
        previous = managed.get(relative)
        if current == "missing":
            operation = "create"
        elif current == desired:
            operation = (
                "unchanged"
                if isinstance(previous, dict) and previous.get("installed") == current
                else "adopt"
            )
        elif not current.startswith("sha256:"):
            operation = "conflict"
        elif isinstance(previous, dict) and previous.get("installed") == current:
            operation = "update"
        else:
            operation = "conflict"
        item: dict[str, Any] = {"path": relative, "action": operation}
        if include_diff and operation in {"create", "update", "conflict"}:
            item["diff"] = _unified_diff(relative, old_content, content)
        plans.append(item)
    return plans


def _unified_diff(relative: str, before: bytes | None, after: bytes) -> str:
    try:
        old_text = before.decode("utf-8") if before is not None else ""
        new_text = after.decode("utf-8")
    except UnicodeDecodeError:
        return f"Binary content at {relative}; textual diff omitted."
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{relative}" if before is not None else "/dev/null",
            tofile=f"b/{relative}",
        )
    )


def _update(
    root: Path,
    manifest_path: Path,
    manifest: dict[str, Any],
    plans: list[dict[str, Any]],
) -> dict[str, Any]:
    conflicts = [plan["path"] for plan in plans if plan["action"] == "conflict"]
    if conflicts:
        return {
            "status": "conflict",
            "action": "update",
            "operations": plans,
            "conflicts": conflicts,
            "mutations": [],
            "validated_on": "host",
        }

    files = dict(manifest["files"])
    old_contents: dict[Path, bytes | None] = {}
    old_manifest = _current_file(manifest_path)[1]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backups: list[str] = []
    mutations: list[str] = []
    manifest_changed = False
    try:
        for plan in plans:
            if plan["action"] == "unchanged":
                continue
            relative = plan["path"]
            destination = root / relative
            content = _POINTERS[relative]
            _check_path(root, destination)
            current, previous_content = _current_file(destination)
            if plan["action"] == "adopt":
                desired = "sha256:" + hashlib.sha256(content).hexdigest()
                if current != desired:
                    raise HarnessManagementError(
                        f"generated file changed during adoption: {relative}"
                    )
            else:
                if current != "missing":
                    if (
                        not isinstance(files.get(relative), dict)
                        or files[relative].get("installed") != current
                    ):
                        raise HarnessManagementError(
                            f"managed file changed during update: {relative}"
                        )
                    backup = root / ".antness" / "backups" / "generated-adapters" / stamp / relative
                    _check_path(root, backup)
                    _atomic_write(root, backup, previous_content or b"")
                    backups.append(backup.relative_to(root).as_posix())
                old_contents[destination] = previous_content
                _atomic_write(root, destination, content)
            files[relative] = {
                "source": "generated:antness-harness-pointer:v1",
                "mode": "copy",
                "installed": "sha256:" + hashlib.sha256(content).hexdigest(),
                "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            manifest_changed = True
            if plan["action"] != "adopt":
                mutations.append(relative)
        if manifest_changed or not manifest_path.exists():
            old_contents[manifest_path] = old_manifest
            _write_manifest(root, manifest_path, {"schema_version": 1, "files": files})
            mutations.append(MANIFEST_PATH.as_posix())
    except (OSError, HarnessManagementError):
        for destination, prior_content in reversed(list(old_contents.items())):
            if prior_content is None:
                destination.unlink(missing_ok=True)
            else:
                _atomic_write(root, destination, prior_content)
        raise
    return {
        "status": "ok",
        "action": "update",
        "operations": plans,
        "conflicts": [],
        "mutations": mutations,
        "backups": backups,
        "validated_on": "host",
    }


def _uninstall(root: Path, manifest_path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    files = dict(manifest["files"])
    plans: list[dict[str, str]] = []
    for relative in _POINTERS:
        previous = files.get(relative)
        if previous is None:
            plans.append({"path": relative, "action": "unmanaged"})
            continue
        if not isinstance(previous, dict) or not isinstance(previous.get("installed"), str):
            plans.append({"path": relative, "action": "conflict"})
            continue
        destination = root / relative
        _check_path(root, destination)
        current, _ = _current_file(destination)
        if current == "missing":
            plans.append({"path": relative, "action": "already-missing"})
        elif not current.startswith("sha256:"):
            plans.append({"path": relative, "action": "conflict"})
        elif current == previous["installed"]:
            plans.append({"path": relative, "action": "remove"})
        else:
            plans.append({"path": relative, "action": "conflict"})
    conflicts = [plan["path"] for plan in plans if plan["action"] == "conflict"]
    if conflicts:
        return {
            "status": "conflict",
            "action": "uninstall",
            "operations": plans,
            "conflicts": conflicts,
            "mutations": [],
            "validated_on": "host",
        }

    old_contents: dict[Path, bytes | None] = {}
    mutations: list[str] = []
    for plan in plans:
        if plan["action"] == "remove":
            destination = root / plan["path"]
            _check_path(root, destination)
            current, content = _current_file(destination)
            expected = files[plan["path"]]["installed"]
            if current != expected:
                raise HarnessManagementError(
                    f"managed file changed during uninstall: {plan['path']}"
                )
            old_contents[destination] = content
    for plan in plans:
        if plan["action"] in {"remove", "already-missing"}:
            files.pop(plan["path"], None)
    try:
        for plan in plans:
            if plan["action"] == "remove":
                destination = root / plan["path"]
                destination.unlink()
                mutations.append(plan["path"])
        if files != manifest["files"]:
            old_contents[manifest_path] = _current_file(manifest_path)[1]
            _write_manifest(root, manifest_path, {"schema_version": 1, "files": files})
            mutations.append(MANIFEST_PATH.as_posix())
    except (OSError, HarnessManagementError):
        for destination, prior_content in reversed(list(old_contents.items())):
            if prior_content is not None:
                _atomic_write(root, destination, prior_content)
        raise
    return {
        "status": "ok",
        "action": "uninstall",
        "operations": plans,
        "conflicts": [],
        "mutations": mutations,
        "validated_on": "host",
    }


def _load_manifest(root: Path, path: Path) -> dict[str, Any]:
    _check_path(root, path)
    current, content = _current_file(path, limit=MAX_MANIFEST_BYTES)
    if current == "missing":
        return {"schema_version": 1, "files": {}}
    if not current.startswith("sha256:") or content is None:
        raise HarnessManagementError("install manifest must be a regular non-symlink file")
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HarnessManagementError("install manifest is not valid UTF-8 JSON") from error
    if (
        not isinstance(document, dict)
        or document.get("schema_version") != 1
        or not isinstance(document.get("files"), dict)
    ):
        raise HarnessManagementError("unsupported or invalid install manifest")
    return document


def _current_file(path: Path, *, limit: int = MAX_ADAPTER_BYTES) -> tuple[str, bytes | None]:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return "missing", None
    if not stat.S_ISREG(metadata.st_mode):
        return "unsafe", None
    if metadata.st_size > limit:
        return "oversized", None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > limit:
            return "unsafe", None
        chunks: list[bytes] = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(descriptor, min(64 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) > limit:
            return "oversized", None
        return "sha256:" + hashlib.sha256(content).hexdigest(), content
    finally:
        os.close(descriptor)


def _check_path(root: Path, path: Path) -> None:
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise HarnessManagementError("managed path escapes the project directory") from error
    current = root
    for component in relative.parts[:-1]:
        current /= component
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(metadata.st_mode):
            raise HarnessManagementError(f"managed parent is not a real directory: {component}")


def _atomic_write(root: Path, path: Path, content: bytes) -> None:
    _check_path(root, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_path(root, path)
    descriptor, name = tempfile.mkstemp(prefix=".antness-managed-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
        temporary.chmod(0o644)
        _check_path(root, path)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_manifest(root: Path, path: Path, document: dict[str, Any]) -> None:
    content = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if len(content) > MAX_MANIFEST_BYTES:
        raise HarnessManagementError("install manifest exceeds the supported size")
    _atomic_write(root, path, content)
