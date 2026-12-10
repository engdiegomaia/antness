"""Project discovery, configuration validation, initialization, and diagnostics."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from antness.application.policy import classify_local_operation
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


def _confined_config_directory(root: Path) -> Path | None:
    """Create or resolve `.antness` only when it remains inside the workspace."""
    config_dir = root / ".antness"
    try:
        if not config_dir.exists() and not config_dir.is_symlink():
            config_dir.mkdir()
        resolved = config_dir.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    return resolved if resolved.is_dir() else None


def _write_new_project_config(config_dir: Path, document: dict[str, Any]) -> bool:
    """Create project.json exclusively, refusing to follow a final-component symlink."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    directory_flag = getattr(os, "O_DIRECTORY", 0)
    if no_follow and directory_flag and os.open in os.supports_dir_fd:
        directory_fd = os.open(config_dir, os.O_RDONLY | directory_flag | no_follow)
        try:
            file_fd = os.open("project.json", flags | no_follow, 0o666, dir_fd=directory_fd)
            try:
                with os.fdopen(file_fd, "w", encoding="utf-8") as stream:
                    json.dump(document, stream, indent=2)
                    stream.write("\n")
            except BaseException:
                try:
                    os.unlink("project.json", dir_fd=directory_fd)
                except OSError:
                    pass
                raise
        finally:
            os.close(directory_fd)
        return True

    raise OSError("safe descriptor-relative project creation is unavailable on this platform")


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


def initialize_project(root: Path, *, apply: bool = False) -> dict[str, Any]:
    """Propose a minimal configuration, optionally writing it without overwrite."""
    classification = classify_local_operation("project.initialize", {"apply": apply})
    detected = detect(root)
    proposed = {
        "schema_version": 1,
        "project": {"name": root.name},
        "tracks": {track: {} for track in detected["tracks"]},
        "evidence": {"directory": ".antness/results"},
    }
    result: dict[str, Any] = {
        "project": root.name,
        **detected,
        "proposed_configuration": proposed,
        "risk": classification.risk.value,
        "policy_revision": classification.policy_revision,
    }
    if not apply:
        return result
    root = root.resolve()
    config_dir = _confined_config_directory(root)
    if config_dir is None:
        result["conflict"] = str(root / ".antness")
        return result
    config_path = config_dir / "project.json"
    if config_path.exists() or config_path.is_symlink():
        result["conflict"] = str(config_path)
        return result
    try:
        created = _write_new_project_config(config_dir, proposed)
    except OSError as error:
        result["conflict"] = str(config_path)
        result["conflict_reason"] = str(error)
        return result
    if not created:
        result["conflict"] = str(config_path)
        return result
    result["created"] = str(config_path)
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
