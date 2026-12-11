#!/usr/bin/env python3
"""Install Antness harness sources without replacing unmanaged project files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

_SDK_SOURCE = str(Path(__file__).resolve().parents[1] / "src")
if _SDK_SOURCE not in sys.path:
    sys.path.insert(0, _SDK_SOURCE)

from antness.application.guidance import build_guidance_files  # noqa: E402

MANIFEST_NAME = ".antness-install-manifest.json"
TARGET_MANIFEST = Path(".antness") / "install-manifest.json"
InstallEntry = tuple[Path | bytes, Path, str]


class InstallError(Exception):
    """An installation could not be planned or applied safely."""


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 128), b""):
            hasher.update(block)
    return hasher.hexdigest()


def fingerprint(path: Path) -> str:
    if path.is_symlink():
        return "symlink:" + os.readlink(path)
    if path.is_file():
        return "sha256:" + digest(path)
    if path.exists():
        return "directory"
    return "missing"


def resolves_within(root: Path, path: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
    except ValueError:
        return False
    return True


def add_tree(
    entries: list[InstallEntry], source: Path, destination_root: Path, relative: Path
) -> None:
    if source.is_symlink():
        raise InstallError(f"refusing symlink in Antness source tree: {source}")
    if not source.exists():
        return
    if source.is_file():
        entries.append((source, destination_root / relative, "source"))
        return
    for item in sorted(source.rglob("*")):
        if item.is_symlink():
            raise InstallError(f"refusing symlink in Antness source tree: {item}")
        if item.is_file():
            entries.append((item, destination_root / relative / item.relative_to(source), "source"))


def selected_tracks(track: str) -> list[str]:
    return {"mcu": ["mcu"], "linux": ["linux-embedded"], "both": ["mcu", "linux-embedded"]}[track]


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InstallError(f"Cannot read managed-file manifest {path}: {exc}") from exc
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data["schema_version"] != 1
        or not isinstance(data.get("files"), dict)
    ):
        raise InstallError(f"Unsupported managed-file manifest: {path}")
    return data


def canonical_source(source: Path | bytes, mode: str) -> str:
    if isinstance(source, bytes):
        return "generated:sha256:" + hashlib.sha256(source).hexdigest()
    return str(source.resolve()) if mode == "link" else "sha256:" + digest(source)


def make_plan(
    root: Path, entries: list[InstallEntry], mode: str, manifest_path: Path
) -> tuple[list[dict[str, Any]], list[str]]:
    manifest = load_manifest(root / manifest_path)
    managed = manifest["files"]
    operations: list[dict[str, Any]] = []
    conflicts: list[str] = []
    if not resolves_within(root, root / manifest_path):
        conflicts.append(f"{root / manifest_path}: manifest path escapes install root")
    for source, destination, entry_kind in entries:
        if isinstance(source, Path) and source.is_symlink():
            raise InstallError(f"refusing symlink in Antness source tree: {source}")
        relative = destination.relative_to(root)
        key = relative.as_posix()
        operation_mode = mode if entry_kind == "source" else "copy"
        source_id = canonical_source(source, operation_mode)
        if isinstance(source, bytes):
            desired = "sha256:" + hashlib.sha256(source).hexdigest()
        else:
            desired = (
                "symlink:" + str(source.resolve())
                if operation_mode == "link"
                else "sha256:" + digest(source)
            )
        current = fingerprint(destination)
        previous = managed.get(key)
        if current == "missing":
            action = "create"
        elif current == desired:
            action = "unchanged"
        elif previous and previous.get("installed") == current:
            action = "update"
        else:
            action = "conflict"
            conflicts.append(f"{destination}: exists and is not an unchanged Antness-managed file")
        if not resolves_within(root, destination.parent):
            conflicts.append(f"{destination}: parent symlink escapes install root {root}")
            action = "conflict"
        operations.append(
            {
                "source": source,
                "destination": destination,
                "relative": key,
                "mode": operation_mode,
                "action": action,
                "source_id": source_id,
                "desired": desired,
            }
        )
    if any(operation["action"] == "update" for operation in operations):
        backup_path = root / ".antness" / "backups"
        if not resolves_within(root, backup_path):
            conflicts.append(f"{backup_path}: backup path escapes install root")
    return operations, conflicts


def apply_plan(
    root: Path,
    operations: list[dict[str, Any]],
    manifest_path: Path,
    backup_label: str,
    rollback: list[tuple[Path, Path | None]],
) -> None:
    manifest_file = root / manifest_path
    old_manifest = load_manifest(manifest_file)
    managed = dict(old_manifest["files"])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_root = root / ".antness" / "backups" / f"{stamp}-{backup_label}"
    if any(operation["action"] == "update" for operation in operations) and not resolves_within(
        root, backup_root
    ):
        raise InstallError(f"backup path escapes install root: {backup_root}")
    changed = False
    for operation in operations:
        if operation["action"] == "unchanged":
            continue
        destination: Path = operation["destination"]
        source: Path | bytes = operation["source"]
        # The planner preflights every destination. Recheck immediately before each
        # write as a guard against accidental path changes during a multi-file install.
        # The target must not be concurrently modified by another process.
        if not resolves_within(root, destination.parent):
            raise InstallError(f"destination parent escapes install root: {destination.parent}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not resolves_within(root, destination.parent):
            raise InstallError(f"destination parent escapes install root: {destination.parent}")
        backup: Path | None = None
        if destination.exists() or destination.is_symlink():
            backup = backup_root / operation["relative"]
            if not resolves_within(root, backup.parent):
                raise InstallError(f"backup destination escapes install root: {backup.parent}")
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not resolves_within(root, backup.parent):
                raise InstallError(f"backup destination escapes install root: {backup.parent}")
            if destination.is_symlink():
                backup.symlink_to(os.readlink(destination))
            elif destination.is_file():
                shutil.copy2(destination, backup)
            else:
                raise InstallError(f"Refusing to replace non-file destination {destination}")
        rollback.append((destination, backup))
        fd, temporary_name = tempfile.mkstemp(prefix=".antness-install-", dir=destination.parent)
        os.close(fd)
        temporary = Path(temporary_name)
        try:
            temporary.unlink()
            if operation["mode"] == "link":
                assert isinstance(source, Path)
                temporary.symlink_to(source.resolve())
            elif isinstance(source, bytes):
                temporary.write_bytes(source)
                temporary.chmod(0o644)
            else:
                shutil.copy2(source, temporary)
            if not resolves_within(root, destination.parent):
                raise InstallError(f"destination parent escapes install root: {destination.parent}")
            os.replace(temporary, destination)
        except OSError as error:
            temporary.unlink(missing_ok=True)
            if operation["mode"] == "link":
                raise InstallError(
                    f"cannot create symlink {destination}: {error}; retry with --mode copy"
                ) from error
            raise
        managed[operation["relative"]] = {
            "source": operation["source_id"],
            "mode": operation["mode"],
            "installed": fingerprint(destination),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        changed = True
    if changed or not manifest_file.exists():
        if not resolves_within(root, manifest_file.parent):
            raise InstallError(f"manifest parent escapes install root: {manifest_file.parent}")
        manifest_file.parent.mkdir(parents=True, exist_ok=True)
        if not resolves_within(root, manifest_file.parent):
            raise InstallError(f"manifest parent escapes install root: {manifest_file.parent}")
        new_manifest = {"schema_version": 1, "files": managed}
        fd, temporary_name = tempfile.mkstemp(prefix=".antness-manifest-", dir=manifest_file.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(new_manifest, stream, indent=2)
                stream.write("\n")
            previous = None
            if manifest_file.exists():
                previous = backup_root / manifest_path
                previous.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(manifest_file, previous)
            rollback.append((manifest_file, previous))
            os.replace(temporary_name, manifest_file)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)


def rollback_changes(changes: list[tuple[Path, Path | None]]) -> None:
    for destination, backup in reversed(changes):
        if backup is None:
            if destination.is_file() or destination.is_symlink():
                destination.unlink(missing_ok=True)
        elif backup.is_symlink():
            destination.unlink(missing_ok=True)
            destination.symlink_to(os.readlink(backup))
        elif backup.is_file():
            temporary = destination.with_name(destination.name + ".rollback")
            shutil.copy2(backup, temporary)
            os.replace(temporary, destination)


def uninstall_plan(root: Path, manifest_path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Plan removal of unchanged files recorded by one Antness ownership manifest."""
    root = root.resolve()
    manifest_file = root / manifest_path
    if manifest_file.is_symlink():
        raise InstallError(f"refusing symlinked ownership manifest: {manifest_file}")
    if not resolves_within(root, manifest_file):
        raise InstallError(f"manifest path escapes install root: {manifest_file}")
    manifest = load_manifest(manifest_file)
    operations: list[dict[str, Any]] = []
    conflicts: list[str] = []
    for relative, record in manifest["files"].items():
        if not isinstance(relative, str):
            raise InstallError(f"invalid managed path in manifest: {manifest_file}")
        path = PurePosixPath(relative)
        if (
            not relative
            or "\\" in relative
            or not path.parts
            or any(":" in part for part in path.parts)
            or path.is_absolute()
            or path.as_posix() != relative
            or any(part in {"", ".", ".."} for part in path.parts)
        ):
            raise InstallError(f"unsafe managed path in manifest: {relative!r}")
        if not isinstance(record, dict) or not isinstance(record.get("installed"), str):
            raise InstallError(f"invalid ownership record for managed path: {relative}")
        installed = record["installed"]
        valid_hash = (
            installed.startswith("sha256:")
            and len(installed) == 71
            and all(char in "0123456789abcdef" for char in installed[7:])
        )
        valid_link = installed.startswith("symlink:") and len(installed) > len("symlink:")
        if not (valid_hash or valid_link):
            raise InstallError(f"invalid installed fingerprint for managed path: {relative}")

        destination = root.joinpath(*path.parts)
        if not resolves_within(root, destination.parent):
            raise InstallError(f"managed path parent escapes install root: {relative}")
        current = fingerprint(destination)
        if current == "missing":
            action = "missing"
        elif current == installed and (destination.is_symlink() or destination.is_file()):
            action = "remove"
        else:
            action = "preserve"
            conflicts.append(f"{destination}: managed file was changed; preserving it")
        operations.append(
            {
                "action": action,
                "destination": destination,
                "relative": relative,
                "installed": installed,
            }
        )
    return operations, conflicts


def apply_uninstall_plan(
    root: Path,
    manifest_path: Path,
    operations: list[dict[str, Any]],
    rollback: list[tuple[Path, Path | None]],
) -> None:
    """Remove planned unchanged files, backing them up and updating ownership atomically."""
    root = root.resolve()
    manifest_file = root / manifest_path
    if manifest_file.is_symlink():
        raise InstallError(f"refusing symlinked ownership manifest: {manifest_file}")
    manifest = load_manifest(manifest_file)
    managed = dict(manifest["files"])
    removable = [operation for operation in operations if operation["action"] == "remove"]
    stale = [operation for operation in operations if operation["action"] == "missing"]
    if not removable and not stale:
        return

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_root = root / ".antness" / "backups" / f"{stamp}-uninstall"
    if removable and not resolves_within(root, backup_root):
        raise InstallError(f"backup path escapes install root: {backup_root}")

    for operation in removable:
        destination: Path = operation["destination"]
        if not resolves_within(root, destination.parent):
            raise InstallError(f"managed path parent escapes install root: {destination.parent}")
        if fingerprint(destination) != operation["installed"]:
            raise InstallError(f"managed file changed after uninstall planning: {destination}")
        backup = backup_root / operation["relative"]
        if not resolves_within(root, backup.parent):
            raise InstallError(f"backup destination escapes install root: {backup.parent}")
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not resolves_within(root, backup.parent):
            raise InstallError(f"backup destination escapes install root: {backup.parent}")
        if destination.is_symlink():
            backup.symlink_to(os.readlink(destination))
        elif destination.is_file():
            shutil.copy2(destination, backup)
        else:
            raise InstallError(f"Refusing to remove non-file destination {destination}")
        rollback.append((destination, backup))
        destination.unlink()
        managed.pop(operation["relative"], None)

    for operation in stale:
        managed.pop(operation["relative"], None)

    if not resolves_within(root, manifest_file.parent):
        raise InstallError(f"manifest parent escapes install root: {manifest_file.parent}")
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    if not resolves_within(root, manifest_file.parent):
        raise InstallError(f"manifest parent escapes install root: {manifest_file.parent}")
    temporary_name = ""
    try:
        fd, temporary_name = tempfile.mkstemp(prefix=".antness-manifest-", dir=manifest_file.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"schema_version": 1, "files": managed}, stream, indent=2)
            stream.write("\n")
        previous = backup_root / manifest_path
        if not resolves_within(root, previous.parent):
            raise InstallError(f"backup destination escapes install root: {previous.parent}")
        previous.parent.mkdir(parents=True, exist_ok=True)
        if not resolves_within(root, previous.parent):
            raise InstallError(f"backup destination escapes install root: {previous.parent}")
        shutil.copy2(manifest_file, previous)
        rollback.append((manifest_file, previous))
        os.replace(temporary_name, manifest_file)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def collect(
    source: Path, target: Path, track: str, user: bool
) -> list[tuple[Path, list[InstallEntry], Path, str]]:
    tracks = selected_tracks(track)
    guidance = build_guidance_files(target.name, tracks, [])
    project_entries: list[InstallEntry] = [
        (content, target / relative, "generated")
        for relative, content in guidance.items()
        if relative != Path("AGENTS.md") or not (target / relative).exists()
    ]
    if track != "linux":
        for source_rel in ("mcu/tools", "shared/runtime"):
            add_tree(project_entries, source / source_rel, target, Path(source_rel))
    plans = [(target, project_entries, TARGET_MANIFEST, "project")]
    if user:
        print(
            "Global harness files are no longer bundled; project guidance is generated "
            "inside the target directory."
        )
    return plans


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--track", choices=("mcu", "linux", "both"), default="both")
    parser.add_argument("--mode", choices=("copy", "link"), default="link")
    parser.add_argument("--user", action="store_true")
    parser.add_argument(
        "--dry-run", action="store_true", help="show actions without changing files"
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="remove unchanged files owned by the install manifest",
    )
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1]
    target = args.target.expanduser().resolve()
    if target.exists() and not target.is_dir():
        raise InstallError(f"target exists and is not a directory: {target}")
    if target == source or source in target.parents:
        raise InstallError(
            "target must differ from and not be inside the Antness source repository"
        )
    if args.uninstall:
        manifests = [(target, TARGET_MANIFEST)]
        if args.user:
            user_root = (
                Path(os.environ.get("AI_CONFIG_DIR", Path.home() / ".ai")).expanduser().resolve()
            )
            user_manifest = user_root / MANIFEST_NAME
            if user_manifest.exists():
                manifests.append((user_root, Path(MANIFEST_NAME)))
        prepared_uninstall: list[tuple[Path, Path, list[dict[str, Any]]]] = []
        uninstall_conflicts: list[str] = []
        for root, manifest in manifests:
            operations, errors = uninstall_plan(root, manifest)
            prepared_uninstall.append((root, manifest, operations))
            uninstall_conflicts.extend(errors)
            print(f"Uninstall root: {root}")
            for operation in operations:
                print(f"  {operation['action']:9} {operation['destination']}")
        if uninstall_conflicts:
            print("Modified managed files were preserved; no files were removed:", file=sys.stderr)
            for conflict in uninstall_conflicts:
                print(f"  - {conflict}", file=sys.stderr)
            return 2
        if args.dry_run:
            print("Dry run complete; no files were changed.")
            return 0
        uninstall_changes: list[tuple[Path, Path | None]] = []
        try:
            for root, manifest, operations in prepared_uninstall:
                apply_uninstall_plan(root, manifest, operations, uninstall_changes)
        except Exception as exc:  # noqa: BLE001 -- restore all prior removals on failure.
            rollback_changes(uninstall_changes)
            print(
                f"Uninstallation failed and prior changes were rolled back: {exc}", file=sys.stderr
            )
            return 1
        print("Uninstallation complete. Modified and unmanaged files were preserved.")
        return 0

    plans = collect(source, target, args.track, args.user)
    prepared: list[tuple[Path, list[dict[str, Any]], Path, str]] = []
    conflicts: list[str] = []
    for root, entries, manifest, label in plans:
        operations, errors = make_plan(root, entries, args.mode, manifest)
        prepared.append((root, operations, manifest, label))
        conflicts.extend(errors)
        print(f"Install root: {root} (mode={args.mode})")
        for operation in operations:
            print(f"  {operation['action']:9} {operation['destination']}")
    if conflicts:
        print("Conflicts detected; no files were changed:", file=sys.stderr)
        for conflict in conflicts:
            print(f"  - {conflict}", file=sys.stderr)
        return 2
    if args.dry_run:
        print("Dry run complete; no files were changed.")
        return 0
    changes: list[tuple[Path, Path | None]] = []
    try:
        for root, operations, manifest, label in prepared:
            apply_plan(root, operations, manifest, label, changes)
    except Exception as exc:  # noqa: BLE001 -- rollback must cover unexpected apply failures.
        rollback_changes(changes)
        print(f"Installation failed and prior changes were rolled back: {exc}", file=sys.stderr)
        return 1
    print("Installation complete. Existing user files were preserved.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except InstallError as error:
        print(f"antness installer: {error}", file=sys.stderr)
        raise SystemExit(2)
