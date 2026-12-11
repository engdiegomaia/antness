"""Capability discovery derived from the real registries, never a second hardcoded list.

Three sources are combined, and only these three:

* the policy capability registry (:data:`antness.policy.defaults.DEFAULT_RISK_ENGINE`),
  which owns operation names, risk, and parameter contracts;
* the CLI availability model (:mod:`antness.cli.availability`);
* the canonical MCP tool registry (:mod:`antness.mcp.registry`).

Discovery is read-only and bounded. It never runs a toolchain, never contacts a device,
and never imports an optional dependency's heavy runtime: dependency checks only ask
whether a module can be found.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from importlib.util import find_spec
from typing import Any

from antness.cli.availability import COMMANDS, CommandSpec
from antness.mcp.registry import MCP_TOOLS
from antness.policy.defaults import DEFAULT_RISK_ENGINE


class CapabilityStatus(StrEnum):
    """Implementation availability. This is never a statement about qualification."""

    AVAILABLE = "available"
    LIBRARY_ONLY = "library_only"
    PLAN_ONLY = "plan_only"
    EXPERIMENTAL = "experimental"
    DEPENDENCY_MISSING = "dependency_missing"
    DISABLED_BY_POLICY = "disabled_by_policy"
    NOT_IMPLEMENTED = "not_implemented"


#: Optional import names each operation needs before it can be used at all.
OPTIONAL_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "context.search": ("mcp",),
}

#: Operations the registry defines but no interface dispatches yet, with the reason.
KNOWN_LIMITATIONS: dict[str, tuple[str, ...]] = {
    "diagnostics": (
        "requires a reserved target and an authorized SSH adapter; not reachable from the CLI",
    ),
}


@dataclass(frozen=True, slots=True)
class Capability:
    """One discovered capability and where it can actually be used."""

    id: str
    status: CapabilityStatus
    interfaces: tuple[str, ...]
    risk: str
    track: str | None = None
    dependencies: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    presentation_only: bool = False
    qualification: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status.value,
            "interfaces": list(self.interfaces),
            "risk": self.risk,
            "track": self.track,
            "dependencies": list(self.dependencies),
            "limitations": list(self.limitations),
            "presentation_only": self.presentation_only,
            "qualification": dict(self.qualification),
        }


def _missing_dependencies(names: tuple[str, ...]) -> tuple[str, ...]:
    """Report which optional imports are absent without importing any of them."""
    missing = []
    for name in names:
        try:
            found = find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(name)
    return tuple(missing)


def _cli_interfaces() -> dict[str, list[CommandSpec]]:
    mapping: dict[str, list[CommandSpec]] = {}
    for spec in COMMANDS:
        if spec.operation is not None and spec.available:
            mapping.setdefault(spec.operation, []).append(spec)
    return mapping


def _track_for(platforms: tuple[str, ...]) -> str | None:
    if "linux" in platforms:
        return "linux"
    if "mcu" in platforms:
        return "mcu"
    return None


def _registry_capabilities() -> list[Capability]:
    registry = DEFAULT_RISK_ENGINE.registry
    cli = _cli_interfaces()
    mcp_operations = {tool.operation for tool in MCP_TOOLS}
    capabilities: list[Capability] = []

    for operation in registry.operations:
        definition = registry.definition_for(operation)
        dependencies = OPTIONAL_DEPENDENCIES.get(operation, ())
        missing = _missing_dependencies(dependencies)
        interfaces = ["python"]
        if operation in cli:
            interfaces.insert(0, "cli")
        if operation in mcp_operations:
            interfaces.append("mcp")
        limitations = list(KNOWN_LIMITATIONS.get(operation, ()))

        if missing:
            status = CapabilityStatus.DEPENDENCY_MISSING
            limitations.append("missing optional dependency: " + ", ".join(missing))
        elif definition.target_required:
            # A target-bound operation has no CLI or MCP dispatch path yet.
            status = CapabilityStatus.LIBRARY_ONLY
        elif operation.endswith((".plan", ".list")) and "cli" in interfaces:
            status = CapabilityStatus.PLAN_ONLY
        elif len(interfaces) > 1:
            status = CapabilityStatus.AVAILABLE
        else:
            status = CapabilityStatus.LIBRARY_ONLY

        capabilities.append(
            Capability(
                id=operation,
                status=status,
                interfaces=tuple(interfaces),
                risk=definition.capability.risk.value,
                track=_track_for(tuple(definition.capability.platforms)),
                dependencies=dependencies,
                limitations=tuple(limitations),
                qualification={
                    "host": "unqualified",
                    "hardware": "unqualified" if definition.target_required else "not_applicable",
                },
            )
        )
    return capabilities


def _presentation_capabilities() -> list[Capability]:
    """Declared local actions that do not go through the operation boundary."""
    capabilities = []
    for spec in COMMANDS:
        if spec.operation is not None:
            continue
        dependencies = (spec.optional_dependency,) if spec.optional_dependency else ()
        missing = _missing_dependencies(dependencies)
        if not spec.available:
            status = CapabilityStatus.NOT_IMPLEMENTED
        elif missing:
            status = CapabilityStatus.DEPENDENCY_MISSING
        else:
            status = CapabilityStatus.AVAILABLE
        capabilities.append(
            Capability(
                id=f"cli.{spec.name.replace(' ', '.')}",
                status=status,
                interfaces=("cli",) if spec.available else (),
                risk="R0",
                dependencies=dependencies,
                limitations=(
                    ("missing optional dependency: " + ", ".join(missing),) if missing else ()
                ),
                presentation_only=spec.available,
                qualification={"host": "unqualified", "hardware": "not_applicable"},
            )
        )
    return capabilities


def discover_capabilities(
    *, track: str | None = None, available_only: bool = False
) -> list[Capability]:
    """Return every discovered capability, newest sources first, sorted by id."""
    capabilities = _registry_capabilities() + _presentation_capabilities()
    if track is not None:
        capabilities = [item for item in capabilities if item.track in (None, track)]
    if available_only:
        capabilities = [
            item for item in capabilities if item.status is CapabilityStatus.AVAILABLE
        ]
    return sorted(capabilities, key=lambda item: item.id)


def capabilities_report(
    *, track: str | None = None, available_only: bool = False
) -> dict[str, Any]:
    """A stable JSON-shaped report. Implementation status only; never qualification."""
    discovered = discover_capabilities(track=track, available_only=available_only)
    return {
        "schema_version": 1,
        "policy_revision": DEFAULT_RISK_ENGINE.registry.policy_revision,
        "track": track,
        "capabilities": [item.as_dict() for item in discovered],
        "note": (
            "Status describes implementation availability on this host. It does not "
            "describe qualification; see docs/roadmap/DEX_STATUS.md."
        ),
    }
