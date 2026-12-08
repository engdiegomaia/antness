"""Read-only discovery of supported agent harnesses."""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

_HARNESS_SPECS: tuple[tuple[str, str, str | None, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "claude-code",
        "Claude Code",
        "claude",
        (".claude", "CLAUDE.md"),
        (".claude",),
    ),
    ("openai-codex", "OpenAI Codex", "codex", (".codex",), (".codex",)),
    ("cursor", "Cursor", "cursor", (".cursor",), (".cursor",)),
    ("gemini-cli", "Gemini CLI", "gemini", ("GEMINI.md",), (".gemini",)),
    (
        "github-copilot",
        "GitHub Copilot",
        None,
        (".github/copilot-instructions.md",),
        (),
    ),
    ("continue", "Continue", "cn", (".continue",), (".continue",)),
)


def detect_harnesses(
    project_root: Path,
    *,
    home: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> dict[str, Any]:
    """Report known harness executables and entry-point markers without modifying files."""
    root = project_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("project path must be an existing directory")
    user_home = (home or Path.home()).expanduser()

    harnesses: list[dict[str, Any]] = []
    for harness_id, name, executable, project_markers, user_markers in _HARNESS_SPECS:
        markers = [_marker(root / marker, f"project/{marker}") for marker in project_markers]
        markers.extend(_marker(user_home / marker, f"user/~/{marker}") for marker in user_markers)
        if harness_id == "github-copilot":
            markers.extend(_copilot_extension_markers(user_home))
        executable_available = bool(executable and which(executable))
        detected = executable_available or any(
            marker["state"] in {"file", "directory", "extension"} for marker in markers
        )
        harnesses.append(
            {
                "id": harness_id,
                "name": name,
                "detected": detected,
                "executable": executable,
                "executable_available": executable_available,
                "markers": markers,
            }
        )

    detected_count = sum(harness["detected"] for harness in harnesses)
    return {
        "status": "ok",
        "summary": f"Detected {detected_count} of {len(harnesses)} supported harnesses.",
        "project": root.name,
        "supported_count": len(harnesses),
        "detected_count": detected_count,
        "harnesses": harnesses,
        "configuration_contents_read": False,
        "mutations": [],
        "validated_on": "host",
    }


def _marker(path: Path, label: str) -> dict[str, str]:
    current = Path(path.anchor)
    state = "missing"
    for component in path.parts[1:] if path.is_absolute() else path.parts:
        current = current / component
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            state = "missing"
            break
        except OSError:
            state = "inaccessible"
            break
        if stat.S_ISLNK(metadata.st_mode):
            state = "symlink"
            break
        if current != path:
            if not stat.S_ISDIR(metadata.st_mode):
                state = "other"
                break
        elif stat.S_ISREG(metadata.st_mode):
            state = "file"
        elif stat.S_ISDIR(metadata.st_mode):
            state = "directory"
        else:
            state = "other"
    return {"path": label, "state": state}


def _copilot_extension_markers(home: Path) -> list[dict[str, str]]:
    markers: list[dict[str, str]] = []
    for relative in (
        ".vscode/extensions",
        ".vscode-insiders/extensions",
        ".vscode-server/extensions",
    ):
        path = home / relative
        marker = _marker(path, f"user/~/{relative}")
        if marker["state"] != "directory":
            markers.append(marker)
            continue
        try:
            with os.scandir(path) as entries:
                for index, entry in enumerate(entries):
                    if index >= 2048:
                        marker["state"] = "scan-limit"
                        break
                    if entry.name.lower().startswith(("github.copilot-", "github.copilot-chat-")):
                        marker["state"] = "extension"
                        break
        except OSError:
            marker["state"] = "inaccessible"
        markers.append(marker)
    return markers
