"""Non-destructive environment setup planning (DEX-05).

``setup`` inspects the host, the SDK installation, optional extras, tools on ``PATH``,
agent executables and the project configuration. It never runs external processes,
installs packages, uses privilege, or downloads anything. ``apply`` only creates a missing
``.antness/project.json``; an existing configuration is always preserved.
"""
from __future__ import annotations

import importlib.util
import json
import platform
import shutil
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

from antness import __version__
from antness.application.harness_management import _atomic_write, _check_path
from antness.application.policy import classify_local_operation
from antness.application.profiles import ProfileError, resolve_profiles

CONFIG = ".antness/project.json"
CORE_TOOLS = ("git", "ssh")
SIMULATORS = ("qemu-system-arm", "qemu-system-aarch64", "renode")
AGENTS = ("claude", "codex", "gemini", "cursor-agent")
_EXTRAS = {
    "mcp": ("mcp", "MCP server (antness mcp serve)"),
    "skills": ("yaml", "skill validation and Torizon YAML parsing"),
}


class SetupError(ValueError):
    """Setup cannot be planned for this project."""


def _install_mode() -> tuple[str, str]:
    package_path = str(Path(__file__).resolve().parents[1])
    try:
        distribution = metadata.distribution("antness-sdk")
    except metadata.PackageNotFoundError:
        return "source-checkout", package_path
    direct_url = distribution.read_text("direct_url.json")
    if direct_url and json.loads(direct_url).get("dir_info", {}).get("editable"):
        return "editable", package_path
    if "site-packages" not in package_path and "dist-packages" not in package_path:
        return "source-checkout", package_path
    return "installed", package_path


def _tool(name: str, required_by: list[str]) -> dict[str, Any]:
    path = shutil.which(name)
    return {
        "name": name,
        "status": "found" if path else "missing",
        "path": path,
        "provenance": "PATH" if path else None,
        "required_by": required_by,
    }


def _tools(resolved: dict[str, Any] | None) -> list[dict[str, Any]]:
    owners: dict[str, list[str]] = {name: ["core"] for name in CORE_TOOLS}
    if resolved:
        for name in resolved["optional_tools"]:
            owners.setdefault(name, []).append("profile:" + "+".join(resolved["profiles"]))
    return [_tool(name, owner) for name, owner in owners.items()]


def _extras() -> dict[str, dict[str, Any]]:
    return {
        extra: {"available": importlib.util.find_spec(module) is not None, "purpose": purpose}
        for extra, (module, purpose) in _EXTRAS.items()
    }


def _guidance(tools: list[dict[str, Any]], extras: dict[str, dict[str, Any]], mode: str) -> list[str]:
    lines = [
        f"{tool['name']} not found on PATH (needed by {', '.join(tool['required_by'])}); install it "
        "from your distribution or vendor SDK, then rerun `antness setup`."
        for tool in tools
        if tool["status"] == "missing"
    ]
    for extra, info in extras.items():
        if info["available"]:
            continue
        command = (
            f"uv sync --extra {extra}" if mode != "installed"
            else f"uv tool install --force 'antness-sdk[{extra}]'"
        )
        lines.append(
            f"Optional extra '{extra}' is not installed ({info['purpose']}). In this environment: "
            f"`{command}`. The development environment and a `uv tool` install are separate."
        )
    return lines


def _proposed_config(root: Path, tracks: list[str]) -> bytes:
    document = {
        "schema_version": 1,
        "project": {"name": root.name},
        "tracks": {track: {} for track in tracks},
        "evidence": {"directory": ".antness/results"},
    }
    return (json.dumps(document, indent=2) + "\n").encode("utf-8")


def plan_setup(project: Path, *, profiles: list[str] | None, apply: bool) -> dict[str, Any]:
    """Report the environment and optionally create a missing project configuration."""
    try:
        root = project.expanduser().resolve(strict=True)
        resolved = resolve_profiles(profiles) if profiles else None
    except (OSError, ProfileError) as error:
        raise SetupError(str(error)) from error
    if not root.is_dir():
        raise SetupError("project path must be an existing directory")
    classification = classify_local_operation("environment.setup", {"apply": apply})
    mode, package_path = _install_mode()
    tools = _tools(resolved)
    extras = _extras()
    config_path = root / CONFIG
    config_exists = config_path.exists() or config_path.is_symlink()
    actions = [{"action": "preserve" if config_exists else "create", "path": CONFIG}]
    mutations: list[str] = []
    if apply and not config_exists:
        _check_path(root, config_path)
        _atomic_write(root, config_path, _proposed_config(root, resolved["tracks"] if resolved else []))
        mutations.append(CONFIG)
    return {
        "status": "ok",
        "apply": apply,
        "host": {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "python_executable": sys.executable,
        },
        "sdk": {"version": __version__, "install_mode": mode, "package_path": package_path},
        "extras": extras,
        "profiles": resolved["profiles"] if resolved else [],
        "tools": tools,
        "simulators": [_tool(name, ["simulation"]) for name in SIMULATORS],
        "agents": [_tool(name, ["agent-integration"]) for name in AGENTS],
        "project": {"configuration": "present" if config_exists else "missing", "path": CONFIG},
        "actions": actions,
        "guidance": _guidance(tools, extras, mode),
        "mutations": mutations,
        "processes_executed": False,
        "risk": classification.risk.value,
        "policy_revision": classification.policy_revision,
        "validated_on": "host",
    }
