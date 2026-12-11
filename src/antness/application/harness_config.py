"""Project-scoped MCP configuration for Claude Code and Codex (DEX-10).

``configure`` adds one ``antness`` MCP server entry to the project file each client reads:

* Claude Code: ``.mcp.json`` (``mcpServers.antness``), merged into an existing file.
* Codex: ``.codex/config.toml`` (``[mcp_servers.antness]``), appended to an existing file.
  Codex reads project ``.codex/`` layers only for trusted projects.

Existing settings are kept, a backup precedes every rewrite, a different existing
``antness`` entry is a conflict, and global user configuration is never touched. The
server is launched with the current interpreter so it uses this Antness installation.

``validate`` reports each integration layer separately. It starts the MCP server only when
the configured entry is exactly the one Antness generates, so an edited entry cannot make
validation run an arbitrary command. Live agent and provider execution are never claimed.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import (
    HarnessManagementError,
    _atomic_write,
    _check_path,
    _current_file,
)

CLIENTS = {
    "claude": {"path": ".mcp.json", "executable": "claude", "qualification": "QAL-03-02"},
    "codex": {"path": ".codex/config.toml", "executable": "codex", "qualification": "QAL-03-01"},
}
MAX_CONFIG_BYTES = 256 * 1024
HANDSHAKE_TIMEOUT_SECONDS = 30


class HarnessConfigError(ValueError):
    """The harness configuration request is invalid or unsafe."""


def _mcp_available() -> bool:
    return importlib.util.find_spec("mcp") is not None


def _root(project: Path) -> Path:
    try:
        root = project.expanduser().resolve(strict=True)
    except OSError as error:
        raise HarnessConfigError(f"project directory cannot be resolved: {error}") from error
    if not root.is_dir():
        raise HarnessConfigError("project path must be an existing directory")
    return root


def _client(name: str) -> dict[str, str]:
    if name not in CLIENTS:
        raise HarnessConfigError(f"unsupported client: {name} (supported: claude, codex)")
    return CLIENTS[name]


def server_entry(root: Path) -> dict[str, Any]:
    """Return the canonical launch entry for this installation and project."""
    return {
        "command": sys.executable,
        "args": ["-m", "antness", "--project", str(root), "mcp", "serve", "--transport", "stdio"],
    }


def _toml_table(entry: dict[str, Any]) -> str:
    args = ", ".join(json.dumps(arg) for arg in entry["args"])
    return (
        "\n# Added by `antness harness configure codex`.\n"
        "[mcp_servers.antness]\n"
        f"command = {json.dumps(entry['command'])}\n"
        f"args = [{args}]\n"
    )


def _read(root: Path, relative: str) -> bytes | None:
    path = root / relative
    _check_path(root, path)
    state, content = _current_file(path, limit=MAX_CONFIG_BYTES)
    if state == "missing":
        return None
    if content is None:
        raise HarnessConfigError(f"{relative} is not a regular file within size limits")
    return content


def _existing_entry(client: str, content: bytes | None) -> dict[str, Any] | None:
    if content is None:
        return None
    try:
        if client == "claude":
            document = json.loads(content)
            servers = document.get("mcpServers", {}) if isinstance(document, dict) else {}
        else:
            servers = tomllib.loads(content.decode("utf-8")).get("mcp_servers", {})
    except (UnicodeDecodeError, json.JSONDecodeError, tomllib.TOMLDecodeError) as error:
        raise HarnessConfigError(f"existing configuration cannot be parsed: {error}") from error
    entry = servers.get("antness") if isinstance(servers, dict) else None
    return entry if isinstance(entry, dict) else None


def _same(entry: dict[str, Any] | None, wanted: dict[str, Any]) -> bool:
    if entry is None:
        return False
    return bool(entry.get("command") == wanted["command"] and entry.get("args") == wanted["args"])


def _render(client: str, content: bytes | None, wanted: dict[str, Any]) -> bytes:
    if client == "claude":
        document = json.loads(content) if content else {}
        servers = dict(document.get("mcpServers", {}))
        servers["antness"] = {"type": "stdio", **wanted, "env": {}}
        return (json.dumps({**document, "mcpServers": servers}, indent=2) + "\n").encode("utf-8")
    prefix = content.decode("utf-8") if content else ""
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    return (prefix + _toml_table(wanted)).encode("utf-8")


def configure_harness(project: Path, client: str, *, apply: bool) -> dict[str, Any]:
    """Preview or write the project-scoped MCP entry for one client."""
    spec = _client(client)
    root = _root(project)
    wanted = server_entry(root)
    try:
        content = _read(root, spec["path"])
    except HarnessManagementError as error:
        raise HarnessConfigError(str(error)) from error
    existing = _existing_entry(client, content)
    if _same(existing, wanted):
        action = "unchanged"
    elif existing is not None:
        action = "conflict"
    else:
        action = "create" if content is None else "merge"
    status = "conflict" if action == "conflict" else "ok"
    notes = [
        "Global user configuration was not read or changed.",
        "The server runs with the current interpreter: " + sys.executable,
    ]
    if client == "codex":
        notes.append("Codex loads project .codex/config.toml only after the project is trusted.")
    if not _mcp_available():
        status = "dependency_missing"
        notes.append("Install the MCP extra into this interpreter's environment first.")
    result: dict[str, Any] = {
        "status": status, "client": client, "path": spec["path"], "action": action,
        "entry": wanted, "apply": apply, "mutations": [], "backups": [], "notes": notes,
        "validated_on": "host",
    }
    if not apply or status != "ok" or action == "unchanged":
        return result
    rendered = _render(client, content, wanted)
    if content is not None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = root / ".antness/backups/harness-config" / stamp / spec["path"]
        _atomic_write(root, backup, content)
        result["backups"] = [backup.relative_to(root).as_posix()]
    _atomic_write(root, root / spec["path"], rendered)
    result["mutations"] = [spec["path"]]
    return result


async def _handshake(entry: dict[str, Any]) -> dict[str, Any]:
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    parameters = StdioServerParameters(command=entry["command"], args=entry["args"])
    async with stdio_client(parameters) as (read, write), ClientSession(read, write) as session:
        with anyio.fail_after(HANDSHAKE_TIMEOUT_SECONDS):
            initialized = await session.initialize()
            listed = await session.list_tools()
    return {
        "server": initialized.server_info.name,
        "protocol_version": initialized.protocol_version,
        "tools": sorted(tool.name for tool in listed.tools),
    }


def _check(check_id: str, status: str, detail: str) -> dict[str, str]:
    return {"id": check_id, "status": status, "detail": detail}


def validate_harness(project: Path, client: str) -> dict[str, Any]:
    """Report executable, instructions, skills, MCP config and a real local handshake."""
    spec = _client(client)
    root = _root(project)
    executable = shutil.which(spec["executable"])
    skills = len(list((root / ".ai/skills").glob("*/*/SKILL.md")))
    try:
        existing = _existing_entry(client, _read(root, spec["path"]))
    except (HarnessConfigError, HarnessManagementError):
        existing = None
    wanted = server_entry(root)
    configured = _same(existing, wanted)
    checks = [
        _check("executable_found", "pass" if executable else "fail", executable or "not on PATH"),
        _check(
            "instructions_present",
            "pass" if (root / "AGENTS.md").is_file() else "fail",
            "AGENTS.md",
        ),
        _check("skills_available", "pass" if skills else "fail", f"{skills} skills in .ai/skills"),
        _check(
            "mcp_config_present",
            "pass" if configured else "fail",
            f"{spec['path']} antness entry " + ("matches" if configured else "missing or edited"),
        ),
    ]
    handshake = None
    if not configured:
        checks.append(_check("mcp_handshake", "not_run", "entry is missing or not Antness-generated"))
    elif not _mcp_available():
        checks.append(_check("mcp_handshake", "dependency_missing", "mcp extra not installed"))
    else:
        import anyio

        try:
            handshake = anyio.run(_handshake, wanted)
            checks.append(_check("mcp_handshake", "pass", f"{len(handshake['tools'])} tools listed"))
        except Exception as error:  # noqa: BLE001 - any start or protocol failure is reported
            checks.append(_check("mcp_handshake", "fail", f"{type(error).__name__}: {error}"))
    pending = f"requires an operator-run live session ({spec['qualification']})"
    checks.append(_check("agent_integration_verified", "not_verified", pending))
    checks.append(_check("provider_execution_verified", "not_verified", pending))
    ready = all(check["status"] == "pass" for check in checks[:5])
    return {
        "status": "configured" if ready else "incomplete",
        "client": client,
        "checks": checks,
        "handshake": handshake,
        "validated_on": "host",
    }
