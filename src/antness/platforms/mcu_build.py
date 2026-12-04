"""Evidence-based MCU build-system detection and selection."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SUPPORTED_BACKENDS = frozenset({"west", "idf", "cmake", "make", "nuttx"})
_BACKEND_ALIASES = {
    "zephyr": "west",
    "esp-idf": "idf",
    "esp_idf": "idf",
    "stm32cube": "stm32",
    "stm32-cube": "stm32",
}
_MAX_BUILD_FILE_BYTES = 1_000_000
_MAX_ROOT_ENTRIES = 512


@dataclass(frozen=True, slots=True)
class MCUBuildDetection:
    """Build-system candidates and the repository evidence that supports them."""

    workspace: Path
    candidates: tuple[str, ...]
    evidence: tuple[str, ...]
    project_families: tuple[str, ...] = ()

    @property
    def selected_backend(self) -> str | None:
        """Return the unique candidate, or None when absent or ambiguous."""
        return self.candidates[0] if len(self.candidates) == 1 else None

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1

    def to_details(self) -> dict[str, Any]:
        return {
            "workspace": str(self.workspace),
            "backend": self.selected_backend,
            "candidates": list(self.candidates),
            "project_families": list(self.project_families),
            "ambiguous": self.ambiguous,
            "evidence": list(self.evidence),
        }


def detect_mcu_build_systems(workspace: str | Path) -> MCUBuildDetection:
    """Detect build systems from safe, concrete project markers.

    Specific Zephyr and ESP-IDF markers take precedence over their generic CMake
    entrypoints. Independent build systems remain separate candidates so a mixed
    workspace cannot be silently routed based on marker ordering.
    """
    root = Path(workspace).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("MCU build detection workspace must be a directory")

    evidence: list[str] = []
    specific: set[str] = set()
    generic: set[str] = set()
    project_families: set[str] = set()

    ioc_files, ioc_scan_bounded = _root_project_files(root, ".ioc")
    if ioc_files:
        project_families.add("stm32")
        evidence.append("STM32Cube .ioc project file(s): " + ", ".join(ioc_files))
    elif not ioc_scan_bounded:
        evidence.append("root entry limit reached; STM32Cube project files were not classified")

    for relative in (
        "FreeRTOSConfig.h",
        "include/FreeRTOSConfig.h",
        "config/FreeRTOSConfig.h",
        "Core/Inc/FreeRTOSConfig.h",
    ):
        marker = root / relative
        if _safe_file(root, marker):
            project_families.add("freertos")
            evidence.append(f"{relative} FreeRTOS configuration marker")
            break

    if _safe_directory(root, ".west"):
        specific.add("west")
        evidence.append(".west/ workspace directory")
    marker = root / "west.yml"
    if _safe_file(root, marker):
        specific.add("west")
        evidence.append("west.yml manifest")

    for relative in ("sdkconfig", "sdkconfig.defaults", "main/idf_component.yml", "idf_component.yml"):
        marker = root / relative
        if _safe_file(root, marker):
            specific.add("idf")
            evidence.append(f"{relative} ESP-IDF marker")

    for relative in ("CMakeLists.txt", "main/CMakeLists.txt"):
        cmake = root / relative
        content = _read_build_file(root, cmake)
        if content is None:
            continue
        syntax = _strip_cmake_bracket_content(content)
        if re.search(r"(?im)^\s*find_package\s*\(\s*Zephyr(?:\s|\)|$)", syntax):
            specific.add("west")
            evidence.append(f"{relative} calls find_package(Zephyr)")
        is_idf_component = re.search(
            r"(?im)^\s*idf_component_register\s*\(",
            syntax,
        )
        includes_idf_project = re.search(
            r"(?im)^\s*include\s*\(\s*[\"']?\$ENV\{IDF_PATH\}",
            syntax,
        )
        if is_idf_component or includes_idf_project:
            specific.add("idf")
            evidence.append(f"{relative} contains ESP-IDF build declarations")
        if relative == "CMakeLists.txt":
            generic.add("cmake")
            evidence.append("CMakeLists.txt build entrypoint")

    if (
        _safe_file(root, root / "tools" / "configure.sh")
        or _safe_file(root, root / "nuttx" / "tools" / "configure.sh")
        or (_safe_directory(root, "nuttx") and _safe_directory(root, "apps"))
    ):
        specific.add("nuttx")
        project_families.add("nuttx")
        evidence.append("NuttX tools/configure.sh or nuttx/ plus apps/ markers")

    if _safe_file(root, root / "Makefile"):
        generic.add("make")
        evidence.append("Makefile build entrypoint")

    if specific:
        independent_generic = generic - {"cmake"}
        if "nuttx" in specific:
            independent_generic.discard("make")
        candidates = specific | independent_generic
    else:
        candidates = generic
    return MCUBuildDetection(
        workspace=root,
        candidates=tuple(sorted(candidates)),
        evidence=tuple(evidence),
        project_families=tuple(sorted(project_families)),
    )


def select_mcu_build_backend(
    detection: MCUBuildDetection,
    configured_backend: str | None,
) -> str:
    """Select one detected backend, permitting explicit choice in mixed workspaces."""
    if not detection.candidates:
        raise ValueError("no supported MCU build-system markers were found")
    if configured_backend is None:
        if detection.selected_backend is None:
            raise ValueError(
                "multiple MCU build systems are present; select one explicitly: "
                + ", ".join(detection.candidates)
            )
        return detection.selected_backend
    if not isinstance(configured_backend, str):
        raise TypeError("configured MCU build backend must be a string")
    normalized = _BACKEND_ALIASES.get(configured_backend.lower(), configured_backend.lower())
    if normalized in {"stm32", "freertos"}:
        if normalized not in detection.project_families:
            raise ValueError(
                f"configured project family {normalized!r} has no matching workspace evidence"
            )
        compatible = tuple(candidate for candidate in detection.candidates if candidate in {"cmake", "make"})
        if len(compatible) == 1 and detection.candidates == compatible:
            return compatible[0]
        if compatible and len(compatible) == 1:
            raise ValueError(
                f"{normalized} project is mixed with other build systems; "
                "select one detected backend explicitly"
            )
        if not compatible:
            raise ValueError(
                f"{normalized} project evidence requires a detected CMake or Make backend"
            )
        raise ValueError(
            f"{normalized} project evidence has multiple build backends; "
            "select 'cmake' or 'make' explicitly"
        )
    if normalized not in _SUPPORTED_BACKENDS:
        raise ValueError(f"unsupported MCU build backend {configured_backend!r}")
    if normalized not in detection.candidates:
        raise ValueError(
            f"configured backend {normalized!r} has no matching workspace evidence; "
            f"detected: {', '.join(detection.candidates)}"
        )
    return normalized


def _safe_directory(root: Path, relative: str) -> bool:
    candidate = root / relative
    try:
        return candidate.resolve(strict=True).is_relative_to(root) and candidate.is_dir()
    except (OSError, RuntimeError):
        return False


def _safe_file(root: Path, candidate: Path) -> bool:
    try:
        resolved = candidate.resolve(strict=True)
        return (
            resolved.is_relative_to(root)
            and candidate.is_file()
            and candidate.stat().st_size <= _MAX_BUILD_FILE_BYTES
        )
    except (OSError, RuntimeError):
        return False


def _read_build_file(root: Path, candidate: Path) -> str | None:
    if not _safe_file(root, candidate):
        return None
    try:
        return candidate.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _root_project_files(root: Path, suffix: str) -> tuple[tuple[str, ...], bool]:
    """Return bounded, safe matching root files and whether the scan completed."""
    matches: list[str] = []
    try:
        with os.scandir(root) as entries:
            for count, entry in enumerate(entries, start=1):
                if count > _MAX_ROOT_ENTRIES:
                    return (), False
                if entry.name.lower().endswith(suffix) and _safe_file(root, root / entry.name):
                    matches.append(entry.name)
    except OSError:
        return (), False
    return tuple(sorted(matches)), True


def _strip_cmake_bracket_content(source: str) -> str:
    """Blank CMake bracket comments and arguments before marker matching."""
    output: list[str] = []
    index = 0
    while index < len(source):
        opening = index + 1 if source[index] == "#" else index
        if opening < len(source) and source[opening] == "[":
            match = re.match(r"\[(=*)\[", source[opening:])
            if match is not None:
                equals = match.group(1)
                close = "]" + equals + "]"
                end = source.find(close, opening + len(match.group(0)))
                end = len(source) if end < 0 else end + len(close)
                output.extend("\n" if character == "\n" else " " for character in source[index:end])
                index = end
                continue
        output.append(source[index])
        index += 1
    return "".join(output)
