"""Structured observations from bounded, read-only Linux diagnostic output (DEX-23).

Parsers are pure functions over text that was already redacted by the transport. They
never execute anything. Unparseable output yields ``None`` so the raw artifact stays
the source of truth.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_SECRET_KEY = re.compile(r"(pass(word)?|passwd|secret|token|key|cred(ential)?s?|psk|auth)", re.IGNORECASE)
_ASSIGNMENT = re.compile(r"(?P<key>[A-Za-z0-9_.\-]+)=(?P<value>[^\s,]+)")
MAX_LOG_LINES = 50


def redact_assignments(text: str) -> str:
    """Mask values of ``key=value`` pairs whose key looks like a secret."""

    def mask(match: re.Match[str]) -> str:
        key = match.group("key")
        return f"{key}=<redacted>" if _SECRET_KEY.search(key) else match.group(0)

    return _ASSIGNMENT.sub(mask, text)


def _key_values(text: str) -> dict[str, str]:
    result = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            result[key.strip()] = value.strip().strip('"')
    return result


def _meminfo(text: str) -> dict[str, int]:
    result = {}
    for line in text.splitlines():
        match = re.match(r"^(\w+(?:\(\w+\))?):\s+(\d+)\s*kB", line)
        if match and match.group(1) in {
            "MemTotal", "MemFree", "MemAvailable", "SwapTotal", "SwapFree", "CmaTotal", "CmaFree",
        }:
            result[f"{match.group(1)}_kB"] = int(match.group(2))
    return result


def _table(text: str, columns: list[str], *, skip_header: bool = True) -> list[dict[str, str]]:
    lines = [line for line in text.splitlines() if line.strip()]
    rows = []
    for line in lines[1 if skip_header else 0:]:
        parts = line.split(maxsplit=len(columns) - 1)
        if len(parts) == len(columns):
            rows.append(dict(zip(columns, parts, strict=True)))
    return rows


def _modules(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1].isdigit():
            rows.append({"name": parts[0], "size": int(parts[1]), "used_by": int(parts[2])})
    return rows


def _interrupts(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    return {"cpus": len(lines[0].split()) if lines else 0, "sources": max(len(lines) - 1, 0)}


def _network(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            rows.append({"interface": parts[0], "state": parts[1], "addresses": parts[2:]})
    return rows


def _log(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    return {"lines": len(lines), "last": lines[-MAX_LOG_LINES:]}


def _failed_units(text: str) -> list[str]:
    return [
        line.split()[0] for line in text.splitlines()
        if line.strip() and not line.startswith(("UNIT", "LOAD", "ACTIVE", "SUB")) and
        re.match(r"^\S+\.(service|socket|mount|timer|target|path|device|scope|slice)\b", line)
    ]


def _entries(text: str) -> dict[str, list[str]]:
    return {"entries": text.split()}


PARSERS: dict[str, Callable[[str], Any]] = {
    "kernel": lambda text: {"uname": text.strip()},
    "architecture": lambda text: {"machine": text.strip()},
    "os_release": _key_values,
    "uptime": lambda text: {"uptime": text.strip()},
    "memory": _meminfo,
    "storage": lambda text: _table(
        text, ["filesystem", "blocks_1k", "used", "available", "capacity", "mounted_on"]
    ),
    "block_devices": lambda text: _table(text, ["major", "minor", "blocks", "name"]),
    "mounts": lambda text: _table(
        text, ["device", "mountpoint", "fstype", "options", "dump", "pass"], skip_header=False
    ),
    "kernel_cmdline": lambda text: {"parameters": text.split()},
    "modules": _modules,
    "interrupts": _interrupts,
    "network_interfaces": _network,
    "kernel_log": _log,
    "system_log": _log,
    "services_failed": lambda text: {"failed_units": _failed_units(text)},
}


def observe(diagnostic: str, text: str) -> Any:
    """Return a structured observation, or None when the output does not parse."""
    parser = PARSERS.get(diagnostic, _entries)
    try:
        return parser(text)
    except (ValueError, IndexError):
        return None
