"""The authoritative availability model for the Antness command surface.

One table describes every CLI leaf: whether it is dispatched, which registered
capability it uses, and what it is for. The parser builds its help text from this
table and the dispatcher decides what it supports from it, so `antness --help`
cannot claim something the dispatcher refuses, or hide something it implements.

A command either resolves to a registered capability operation (``operation``) or is
an explicitly declared presentation-only action (``presentation_only``) that reads or
manages local SDK state without going through the operation boundary.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum


class CommandStatus(StrEnum):
    """Whether a declared command is actually dispatched."""

    AVAILABLE = "available"
    NOT_IMPLEMENTED = "not_implemented"


@dataclass(frozen=True, slots=True)
class CommandSpec:
    """One CLI leaf and the single truth about what it does."""

    command: str
    subcommand: str | None
    summary: str
    status: CommandStatus = CommandStatus.NOT_IMPLEMENTED
    operation: str | None = None
    presentation_only: bool = False
    optional_dependency: str | None = None

    @property
    def name(self) -> str:
        return f"{self.command} {self.subcommand}" if self.subcommand else self.command

    @property
    def available(self) -> bool:
        return self.status is CommandStatus.AVAILABLE


def _leaf(
    command: str,
    subcommand: str | None,
    summary: str,
    *,
    operation: str | None = None,
    presentation_only: bool = False,
    optional_dependency: str | None = None,
) -> CommandSpec:
    """Declare an implemented command. Implemented commands must say why they exist."""
    if operation is None and not presentation_only:
        raise ValueError("an available command must name an operation or be presentation-only")
    return CommandSpec(
        command=command,
        subcommand=subcommand,
        summary=summary,
        status=CommandStatus.AVAILABLE,
        operation=operation,
        presentation_only=presentation_only,
        optional_dependency=optional_dependency,
    )


def _planned(command: str, subcommand: str | None, summary: str) -> CommandSpec:
    """Declare a command that the parser accepts but no dispatcher implements."""
    return CommandSpec(command=command, subcommand=subcommand, summary=summary)


COMMANDS: tuple[CommandSpec, ...] = (
    _leaf(
        "update",
        None,
        "fetch remote Git refs and tags for the Antness SDK checkout",
        presentation_only=True,
    ),
    _leaf(
        "init",
        None,
        "preview or create Antness configuration and project agent guidance",
        operation="project.initialize",
    ),
    _leaf(
        "adopt",
        None,
        "preview, apply, or remove Antness guidance in an existing project",
        operation="project.adopt",
    ),
    _leaf(
        "setup",
        None,
        "inspect or prepare the local Antness environment",
        operation="environment.setup",
    ),
    _leaf("doctor", None, "diagnose project tools and setup", operation="doctor"),
    _leaf(
        "capabilities",
        None,
        "list SDK capabilities, their interfaces, and their availability",
        presentation_only=True,
    ),
    _leaf("profile", "list", "List bundled engineering profiles", presentation_only=True),
    _leaf("profile", "inspect", "Show a resolved engineering profile", presentation_only=True),
    _leaf(
        "project",
        None,
        "inspect and validate project configuration",
        operation="project.inspect",
    ),
    _leaf("build", None, "run configured build command", operation="build"),
    _leaf("test", None, "run configured test command", operation="test"),
    _planned("clean", None, "Clean a configured target"),
    _planned("flash", None, "Flash a configured target"),
    _leaf("monitor", None, "Capture or wait on a serial console (R2, single-use token)", presentation_only=True),
    _leaf("debug", "probes", "List connected debug probes", presentation_only=True),
    _leaf("debug", "info", "Read target info through the probe (R2, single-use token)", presentation_only=True),
    _leaf("debug", "registers", "Read core registers (R2, single-use token)", presentation_only=True),
    _leaf("report", None, "show latest operation evidence", presentation_only=True),
    _leaf("case", "create", "Create an engineering case workspace", presentation_only=True),
    _leaf("case", "list", "List engineering cases", presentation_only=True),
    _leaf("case", "status", "Show or set a case status", presentation_only=True),
    _leaf("case", "observe", "Record an observation or attach evidence", presentation_only=True),
    _leaf("case", "hypothesis", "Add or update a hypothesis", presentation_only=True),
    _leaf("case", "finding", "Record a reviewed finding", presentation_only=True),
    _leaf("case", "report", "Write the case report", presentation_only=True),
    _leaf("workflow", "list", "List configured workflows", operation="workflow.list"),
    _leaf("workflow", "plan", "Plan a named workflow", operation="workflow.plan"),
    _leaf("workflow", "run", "Run a named workflow", operation="workflow.plan"),
    _leaf("workflow", "status", "Show a workflow run or list runs", operation="workflow.plan"),
    _leaf("workflow", "resume", "Resume a workflow run", operation="workflow.plan"),
    _leaf("workflow", "cancel", "Request cancellation of a workflow run", operation="workflow.plan"),
    _leaf("workflow", "reconcile", "Record the outcome of an uncertain step", operation="workflow.plan"),
    _leaf("device", "list", "List known devices", presentation_only=True),
    _leaf("device", "inspect", "Show a configured target and its local reachability", presentation_only=True),
    _leaf("yocto", "inspect", "Inspect a Yocto build directory statically", presentation_only=True),
    _leaf("yocto", "kas", "Show declared kas configuration and repo pins", presentation_only=True),
    _leaf("yocto", "preflight", "Check host prerequisites for a kas build", presentation_only=True),
    _leaf("yocto", "build", "Run the explicitly configured and confirmed kas build", operation="build"),
    _leaf("dt", "inspect", "Inspect a Device Tree file offline", presentation_only=True),
    _leaf("dt", "validate", "Validate a Device Tree file offline", presentation_only=True),
    _leaf("dt", "compare", "Compare two Device Tree files offline", presentation_only=True),
    _leaf("diagnose", "workflows", "List diagnostic workflows", presentation_only=True),
    _leaf("diagnose", "workflow", "Run a diagnostic workflow", operation="linux.diagnose"),
    _leaf("diagnose", "list", "List registered read-only diagnostics", presentation_only=True),
    _leaf("diagnose", "containers", "Run the read-only Docker runtime report on a configured target", operation="linux.diagnose"),
    _leaf("container", "inspect", "Inspect Compose configuration offline", presentation_only=True),
    _leaf("diagnose", "camera", "Run the read-only camera/V4L2 report on a configured target", operation="linux.diagnose"),
    _leaf("diagnose", "linux", "Run registered SSH diagnostics on a configured target", operation="linux.diagnose"),
    _leaf("device", "reserve", "Reserve a device lease", presentation_only=True),
    _leaf("device", "release", "Release a device lease", presentation_only=True),
    _planned("agent", "list", "List agent"),
    _planned("agent", "run", "Run agent"),
    _planned("agent", "resume", "Resume agent"),
    _planned("agent", "status", "Status agent"),
    _planned("agent", "cancel", "Cancel agent"),
    _leaf("skill", "list", "List bundled skills and install state", presentation_only=True),
    _leaf("skill", "search", "Search bundled skills", presentation_only=True),
    _leaf("skill", "inspect", "Inspect a bundled skill", presentation_only=True),
    _leaf("skill", "install", "Install a bundled skill with ownership", presentation_only=True),
    _leaf("skill", "update", "Update installed managed skills", presentation_only=True),
    _leaf("skill", "validate", "Validate the installed skill catalog", presentation_only=True),
    _leaf("context", "add", "Declare a document source with explicit metadata", presentation_only=True),
    _leaf("context", "index", "Index declared sources locally (incremental)", operation="context.index"),
    _leaf("context", "search", "Search the local document index", presentation_only=True),
    _leaf("context", "list", "List cataloged documents", presentation_only=True),
    _leaf("context", "inspect", "Show one cataloged document", presentation_only=True),
    _leaf("context", "remove", "Drop a document from the index; keep the file", presentation_only=True),
    _leaf("context", "status", "Report index state and integrity", presentation_only=True),
    _leaf("context", "target", "Show the context bundle of one target", presentation_only=True),
    _leaf("harness", "detect", "Detect compatible agent harnesses", presentation_only=True),
    _leaf("harness", "install", "Manage generated agent harness adapters", presentation_only=True),
    _leaf(
        "harness",
        "configure",
        "Add the project-scoped Antness MCP entry for Claude Code or Codex",
        presentation_only=True,
        optional_dependency="mcp",
    ),
    _leaf(
        "harness",
        "validate",
        "Check agent executable, instructions, skills, MCP entry and handshake",
        presentation_only=True,
    ),
    _leaf("simulate", "list", "List managed simulator scenarios", presentation_only=True),
    _leaf("simulate", "run", "Run a managed simulator scenario (validated_on: simulator)",
          presentation_only=True),
    _leaf("artifact", "list", "List build artifacts and record digests", presentation_only=True),
    _leaf("artifact", "inspect", "Inspect ELF/HEX/MAP/DTB/image artifacts without executing them",
          presentation_only=True),
    _leaf("artifact", "validate", "Check an artifact against its recorded or authorized digest",
          presentation_only=True),
    _leaf("evidence", "list", "List evidence with filters and pagination", presentation_only=True),
    _leaf("evidence", "inspect", "Inspect one evidence record", presentation_only=True),
    _leaf("evidence", "export", "Export evidence as JSON, Markdown, JUnit or a bundle", presentation_only=True),
    _leaf("evidence", "retention", "Report old evidence without deleting it", presentation_only=True),
    _leaf(
        "mcp",
        "serve",
        "serve Antness tools over an agent protocol",
        presentation_only=True,
        optional_dependency="mcp",
    ),
)

_BY_NAME: dict[tuple[str, str | None], CommandSpec] = {
    (spec.command, spec.subcommand): spec for spec in COMMANDS
}


def spec_for(command: str, subcommand: str | None = None) -> CommandSpec | None:
    """Return the declared spec for one CLI leaf, or None when undeclared."""
    return _BY_NAME.get((command, subcommand))


def is_available(command: str, subcommand: str | None = None) -> bool:
    """Whether a CLI leaf is dispatched. The dispatcher asks this, not a literal set."""
    spec = spec_for(command, subcommand)
    return spec is not None and spec.available


def subcommands(command: str) -> Iterator[CommandSpec]:
    """Yield the declared subcommand leaves of one command group."""
    return (spec for spec in COMMANDS if spec.command == command and spec.subcommand is not None)
