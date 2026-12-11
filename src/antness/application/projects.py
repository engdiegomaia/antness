"""Project discovery, configuration validation, initialization, and diagnostics."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import ValidationError

from antness.application.guidance import build_guidance_files
from antness.application.policy import classify_local_operation
from antness.application.profiles import resolve_profiles
from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.config.models import ConfigurationLayers

VALIDATION_LEVELS = {"host", "simulator", "target_build", "hardware"}


def validate_config(config: Any) -> list[str]:
    """Validate a project document through the versioned configuration models."""
    if not isinstance(config, dict):
        return ["configuration: expected an object"]
    try:
        ConfigurationLayers.model_validate({"project": config})
    except ValidationError as error:
        messages: list[str] = []
        for item in error.errors(include_input=False, include_context=False):
            path = ""
            for part in item["loc"]:
                path += f"[{part}]" if isinstance(part, int) else ("." if path else "") + str(part)
            messages.append(f"{path or 'configuration'}: {item['msg']}")
        return sorted(messages)
    return []


def detect(root: Path) -> dict[str, Any]:
    """Detect project tracks and known framework markers without running tools."""
    checks = {
        "mcu": any((root / path).exists() for path in ("west.yml", "prj.conf", "sdkconfig", "FreeRTOSConfig.h", "platformio.ini")),
        "linux": any((root / path).exists() for path in ("conf/local.conf", "bblayers.conf", "buildroot", "Android.bp")),
    }
    framework_markers = {
        "zephyr": ("west.yml", "prj.conf"),
        "esp-idf": ("sdkconfig", "idf_component.yml"),
        "yocto": ("conf/local.conf", "bblayers.conf"),
        "buildroot": ("buildroot",),
    }
    frameworks = [name for name, paths in framework_markers.items() if any((root / path).exists() for path in paths)]
    return {"tracks": [track for track, found in checks.items() if found], "frameworks": frameworks}


def _create_files_safely(
    root: Path,
    files: dict[PurePosixPath, bytes],
) -> tuple[str | None, str | None]:
    """Create a project file set exclusively with descriptor-relative no-follow access."""
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    directory_flag = getattr(os, "O_DIRECTORY", 0)
    required_functions = (os.open, os.mkdir, os.unlink, os.rmdir)
    if (
        not no_follow
        or not directory_flag
        or any(function not in os.supports_dir_fd for function in required_functions)
    ):
        return (
            next(iter(files)).as_posix(),
            "safe descriptor-relative file creation is unavailable on this platform",
        )

    directory_flags = os.O_RDONLY | directory_flag | no_follow
    created_files: list[tuple[int, str]] = []
    created_directories: list[tuple[int, str]] = []
    current_file = next(iter(files))
    try:
        root_fd = os.open(root, directory_flags)
    except OSError as error:
        return current_file.as_posix(), str(error)

    rollback_errors: list[str] = []

    def rollback() -> None:
        for parent_fd, name in reversed(created_files):
            try:
                os.unlink(name, dir_fd=parent_fd)
            except OSError as error:
                rollback_errors.append(f"could not remove {name}: {error}")
        for parent_fd, name in reversed(created_directories):
            try:
                os.rmdir(name, dir_fd=parent_fd)
            except OSError as error:
                rollback_errors.append(f"could not remove directory {name}: {error}")

    try:
        for relative_path, content in files.items():
            current_file = relative_path
            if relative_path.is_absolute() or any(
                part in {"", ".", ".."} for part in relative_path.parts
            ):
                raise OSError("generated project path is not a safe relative path")
            parent_fd = os.dup(root_fd)
            try:
                for component in relative_path.parts[:-1]:
                    rollback_parent_fd = os.dup(parent_fd)
                    try:
                        os.mkdir(component, 0o755, dir_fd=parent_fd)
                    except FileExistsError:
                        os.close(rollback_parent_fd)
                    except BaseException:
                        os.close(rollback_parent_fd)
                        raise
                    else:
                        created_directories.append((rollback_parent_fd, component))
                    next_fd = os.open(component, directory_flags, dir_fd=parent_fd)
                    os.close(parent_fd)
                    parent_fd = next_fd
                rollback_parent_fd = os.dup(parent_fd)
                try:
                    file_fd = os.open(
                        relative_path.parts[-1],
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | no_follow,
                        0o644,
                        dir_fd=parent_fd,
                    )
                except BaseException:
                    os.close(rollback_parent_fd)
                    raise
                created_files.append((rollback_parent_fd, relative_path.parts[-1]))
                try:
                    remaining = memoryview(content)
                    while remaining:
                        written = os.write(file_fd, remaining)
                        if written <= 0:
                            raise OSError("generated file write made no progress")
                        remaining = remaining[written:]
                finally:
                    os.close(file_fd)
            finally:
                os.close(parent_fd)
    except FileExistsError:
        rollback()
        reason = "generated file already exists; existing project content was preserved"
        if rollback_errors:
            reason += "; rollback incomplete: " + "; ".join(rollback_errors)
        return current_file.as_posix(), reason
    except OSError as error:
        rollback()
        reason = str(error)
        if rollback_errors:
            reason += "; rollback incomplete: " + "; ".join(rollback_errors)
        return current_file.as_posix(), reason
    finally:
        for parent_fd, _ in created_files + created_directories:
            os.close(parent_fd)
        os.close(root_fd)

    return None, None


def inspect_project(root: Path) -> dict[str, Any]:
    """Return project facts and the validated configuration when present."""
    result: dict[str, Any] = {"project": root.name, **detect(root)}
    config_path = root / ".antness" / "project.json"
    if config_path.is_file() or config_path.is_symlink():
        try:
            loaded = load_configuration_layers(root)
            result["configuration"] = loaded.layers.project.model_dump(mode="json", exclude_none=True)
        except (ConfigurationLoadError, OSError) as exc:
            result["configuration_error"] = str(exc)
    if "configuration" in result:
        result["configuration_errors"] = []
    elif "configuration_error" in result:
        result["configuration_errors"] = [result["configuration_error"]]
    else:
        result["configuration_errors"] = [".antness/project.json is missing"]
    return result


def initialize_project(
    root: Path,
    *,
    apply: bool = False,
    track: str | None = None,
    profiles: list[str] | None = None,
) -> dict[str, Any]:
    """Propose project configuration and agent guidance, optionally creating both.

    Raises ``ProfileError`` for unknown or conflicting profiles.
    """
    classification = classify_local_operation("project.initialize", {"apply": apply})
    detected = detect(root)
    selected_tracks = [track] if track in {"mcu", "linux"} else detected["tracks"]
    resolved = resolve_profiles(profiles) if profiles else None
    if resolved is not None:
        explicit = [track] if track in {"mcu", "linux"} else []
        selected_tracks = sorted({*resolved["tracks"], *explicit})
    proposed = {
        "schema_version": 1,
        "project": {"name": root.name},
        "tracks": {item: {} for item in selected_tracks},
        "evidence": {"directory": ".antness/results"},
    }
    generated_guidance = build_guidance_files(
        root.name,
        selected_tracks,
        detected["frameworks"],
        resolved["skills"] if resolved else None,
    )
    files = {
        PurePosixPath(".antness/project.json"): (
            json.dumps(proposed, indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8"),
        **generated_guidance,
    }
    result: dict[str, Any] = {
        "project": root.name,
        **detected,
        "proposed_configuration": proposed,
        "selected_tracks": selected_tracks,
        "planned_files": [path.as_posix() for path in files],
        "risk": classification.risk.value,
        "policy_revision": classification.policy_revision,
    }
    if not apply:
        return result
    try:
        root = root.resolve(strict=True)
    except OSError as error:
        result["conflict"] = str(root)
        result["conflict_reason"] = f"project directory cannot be resolved: {error}"
        return result
    if not root.is_dir():
        result["conflict"] = str(root)
        result["conflict_reason"] = "project path must be an existing directory"
        return result

    conflict, reason = _create_files_safely(root, files)
    if conflict is not None:
        result["conflict"] = str(root / conflict)
        result["conflict_reason"] = reason
        return result
    result["created"] = str(root / ".antness/project.json")
    result["created_files"] = [str(root / path) for path in files]
    return result


def diagnose_project(root: Path) -> dict[str, Any]:
    """Inspect project markers, local tools, and current configuration."""
    result = inspect_project(root)
    result["tools"] = {
        name: shutil.which(name)
        for name in ("python3", "west", "idf.py", "bitbake", "cmake", "pytest")
    }
    errors = result["configuration_errors"]
    if errors == [".antness/project.json is missing"]:
        errors = []
    result["configuration_errors"] = errors
    result["status"] = "ok" if result["tracks"] and not errors else "incomplete"
    return result
