"""Sectioned, actionable, read-only engineering diagnostics for `antness doctor`.

Doctor answers one question per check: what was looked at, what was found, why it
matters, and what to do about it. It never writes to the project, never runs an
external command, and never contacts a target. Tool discovery only resolves names on
``PATH``.

Optional dependencies are resolved against the project's active tracks, so the absence
of BitBake in an MCU project, or of OpenOCD in a Yocto project, is reported as not
applicable rather than as a fault.
"""
from __future__ import annotations

import platform
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from importlib.util import find_spec
from pathlib import Path
from shutil import which
from typing import Any

from antness import __version__
from antness.application.projects import diagnose_project


class Severity(StrEnum):
    """How much attention a check needs. Only ERROR means something is broken."""

    OK = "OK"
    WARNING = "WARNING"
    ERROR = "ERROR"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


DIAGNOSTIC_SECTIONS: tuple[str, ...] = (
    "Host environment",
    "SDK installation",
    "Project configuration",
    "Framework detection",
    "Toolchain availability",
    "Agent integration",
    "Optional dependencies",
    "Knowledge engine",
    "Evidence storage",
    "Hardware configuration",
)

DOCS = {
    "install": "docs/getting-started.md",
    "project": "docs/reference/CONFIGURATION.md",
    "capabilities": "README.md#cli-availability",
    "safety": "docs/architecture/SAFETY_MODEL.md",
    "platforms": "docs/reference/PLATFORM_SUPPORT.md",
}

#: Toolchains, the tracks that need them, and what to do when they are absent.
TOOLCHAINS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("cmake", ("mcu",), "Install CMake from your distribution or kitware.com."),
    ("west", ("mcu",), "Install the Zephyr tooling: pip install west."),
    ("idf.py", ("mcu",), "Install ESP-IDF and source its export script."),
    ("openocd", ("mcu",), "Install OpenOCD for on-chip debugging and flashing."),
    ("bitbake", ("linux",), "Enter a Yocto build environment: source oe-init-build-env."),
    ("kas", ("linux",), "Install kas: pip install kas."),
    ("ssh", ("linux",), "Install an OpenSSH client to reach embedded Linux targets."),
    ("git", ("mcu", "linux"), "Install Git; pinned layer and SDK revisions need it."),
)

#: Optional Python extras and the extra that provides each one.
OPTIONAL_IMPORTS: tuple[tuple[str, str, str], ...] = (
    ("mcp", "mcp", "Install the MCP extra: uv sync --extra mcp."),
    ("yaml", "torizon", "Install the Torizon extra: uv sync --extra torizon."),
)

#: Coding agents Antness can generate harness configuration for.
AGENT_EXECUTABLES: tuple[str, ...] = ("claude", "codex", "gemini")


@dataclass(frozen=True, slots=True)
class Check:
    """One diagnostic observation."""

    section: str
    name: str
    severity: Severity
    checked: str
    observed: str
    impact: str = ""
    remediation: str = ""
    documentation: str = ""
    provenance: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "severity": self.severity,
            "checked": self.checked,
            "observed": self.observed,
            "impact": self.impact,
            "remediation": self.remediation,
            "documentation": self.documentation,
            "provenance": self.provenance,
        }


def _ok(section: str, name: str, checked: str, observed: str, provenance: str | None = None) -> Check:
    return Check(section, name, Severity.OK, checked, observed, provenance=provenance)


def _host_environment() -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[0]
    yield _ok(section, "operating system", "host platform", f"{platform.system()} {platform.release()}")
    yield _ok(section, "architecture", "host architecture", platform.machine())
    version = ".".join(str(part) for part in sys.version_info[:3])
    # The package declares requires-python >= 3.12, so an older interpreter cannot
    # import it at all; there is nothing left for doctor to catch here.
    yield _ok(
        section,
        "python",
        "interpreter version (requires 3.12 or newer)",
        version,
        provenance=sys.executable,
    )


def _sdk_installation() -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[1]
    package_root = Path(__file__).resolve().parents[1]
    editable = (package_root.parents[1] / "pyproject.toml").is_file()
    yield _ok(section, "antness", "installed package version", __version__, provenance=str(package_root))
    yield _ok(
        section,
        "installation mode",
        "whether the package runs from a source checkout",
        "editable checkout" if editable else "installed distribution",
    )


def _project_configuration(root: Path, inspection: dict[str, Any]) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[2]
    config = root / ".antness" / "project.json"
    errors = [str(error) for error in inspection["configuration_errors"]]
    if not config.is_file():
        yield Check(
            section,
            "project.json",
            Severity.NOT_CONFIGURED,
            "versioned project configuration",
            "no .antness/project.json in this directory",
            impact="Without it Antness cannot resolve tracks, commands, or workflows.",
            remediation="Run `antness init --apply` to create it, or pass --project.",
            documentation=DOCS["project"],
        )
    elif errors:
        yield Check(
            section,
            "project.json",
            Severity.ERROR,
            "versioned project configuration",
            "; ".join(errors),
            impact="An invalid configuration blocks every configured operation.",
            remediation="Fix the reported fields, then run `antness project validate`.",
            documentation=DOCS["project"],
            provenance=str(config),
        )
    else:
        yield _ok(section, "project.json", "versioned project configuration", "valid", str(config))

    tracks = inspection["tracks"]
    if tracks:
        yield _ok(section, "tracks", "detected project tracks", ", ".join(tracks))
    else:
        yield Check(
            section,
            "tracks",
            Severity.NOT_CONFIGURED,
            "detected project tracks",
            "none detected",
            impact="Track resolution decides which toolchains and diagnostics apply.",
            remediation="Run `antness init --track mcu` or `--track linux` in the project.",
            documentation=DOCS["project"],
        )


def _framework_detection(inspection: dict[str, Any]) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[3]
    frameworks = inspection["frameworks"]
    if frameworks:
        yield _ok(section, "frameworks", "project marker files", ", ".join(frameworks))
    else:
        yield Check(
            section,
            "frameworks",
            Severity.NOT_CONFIGURED,
            "project marker files",
            "no recognized framework markers found",
            impact="Framework detection selects the matching skills and diagnostics.",
            remediation="Run doctor from the directory holding west.yml, sdkconfig, or conf/local.conf.",
            documentation=DOCS["platforms"],
        )


def _toolchains(tracks: set[str]) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[4]
    for name, needed_by, remediation in TOOLCHAINS:
        path = which(name)
        if path:
            yield _ok(section, name, f"{name} on PATH", "found", path)
        elif tracks and not tracks & set(needed_by):
            yield Check(
                section,
                name,
                Severity.NOT_APPLICABLE,
                f"{name} on PATH",
                f"not found; not required by the {', '.join(sorted(tracks))} track",
            )
        else:
            yield Check(
                section,
                name,
                Severity.WARNING,
                f"{name} on PATH",
                "not found",
                impact=f"Operations that need {name} cannot run on this host.",
                remediation=remediation,
                documentation=DOCS["platforms"],
            )


def _agent_integration(root: Path) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[5]
    guidance = root / "AGENTS.md"
    if guidance.is_file():
        yield _ok(section, "AGENTS.md", "project agent guidance", "present", str(guidance))
    else:
        yield Check(
            section,
            "AGENTS.md",
            Severity.NOT_CONFIGURED,
            "project agent guidance",
            "not present",
            impact="Agents work without it, but without the project's safety rules.",
            remediation="Run `antness init --apply` to generate it.",
            documentation=DOCS["install"],
        )
    found = [(name, which(name)) for name in AGENT_EXECUTABLES]
    available = [(name, path) for name, path in found if path]
    if available:
        for name, path in available:
            yield _ok(section, name, f"{name} on PATH", "found", path)
    else:
        yield Check(
            section,
            "coding agent",
            Severity.NOT_CONFIGURED,
            "a supported coding agent on PATH",
            "none of " + ", ".join(AGENT_EXECUTABLES) + " found",
            impact="The SDK is usable without one; agent integration simply stays unused.",
            remediation="Install a supported agent, then run `antness harness detect`.",
            documentation=DOCS["install"],
        )


def _optional_dependencies() -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[6]
    for module, extra, remediation in OPTIONAL_IMPORTS:
        try:
            present = find_spec(module) is not None
        except (ImportError, ValueError):
            present = False
        if present:
            yield _ok(section, extra, f"optional import {module}", "available")
        else:
            yield Check(
                section,
                extra,
                Severity.NOT_CONFIGURED,
                f"optional import {module}",
                "not installed",
                impact=f"Capabilities needing the {extra} extra report dependency_missing.",
                remediation=remediation,
                documentation=DOCS["capabilities"],
            )


def _knowledge_engine(root: Path) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[7]
    database = root / ".antness" / "state" / "context-search.sqlite3"
    if database.is_file():
        yield _ok(section, "context index", "project context database", "present", str(database))
    else:
        yield Check(
            section,
            "context index",
            Severity.NOT_CONFIGURED,
            "project context database",
            "no indexed project context",
            impact="Context search returns nothing until documents are indexed.",
            remediation="Index project documents once the context CLI commands are available.",
            documentation=DOCS["capabilities"],
        )


def _evidence_storage(root: Path) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[8]
    canonical = root / ".antness" / "state" / "evidence.sqlite3"
    legacy = root / ".antness" / "evidence.sqlite3"
    if canonical.is_file():
        yield _ok(section, "evidence database", "canonical evidence store", "present", str(canonical))
    else:
        yield Check(
            section,
            "evidence database",
            Severity.NOT_CONFIGURED,
            "canonical evidence store",
            "no evidence recorded yet for this project",
            impact="Evidence is created on first use; nothing is wrong before then.",
            remediation="Run any Antness operation in this project.",
            documentation=DOCS["safety"],
        )
    if legacy.is_file():
        yield Check(
            section,
            "legacy evidence database",
            Severity.WARNING,
            "evidence written by an earlier SDK version",
            f"found at {legacy}",
            impact="It is carried forward on first use and never deleted, but it is no longer written.",
            remediation="Keep it for history, or archive it once you have confirmed the migration.",
            documentation=DOCS["safety"],
            provenance=str(legacy),
        )


def _hardware_configuration(root: Path) -> Iterator[Check]:
    section = DIAGNOSTIC_SECTIONS[9]
    local = root / ".antness" / "local.json"
    if local.is_file():
        yield _ok(section, "local.json", "machine-local hardware context", "present", str(local))
    else:
        yield Check(
            section,
            "local.json",
            Severity.NOT_CONFIGURED,
            "machine-local hardware context",
            "not present",
            impact="Probe serials and tool paths are resolved per machine; none are recorded here.",
            remediation="Create .antness/local.json when you attach a probe or target.",
            documentation=DOCS["safety"],
        )
    yield Check(
        section,
        "target contact",
        Severity.NOT_APPLICABLE,
        "whether doctor contacted a target",
        "no target was contacted; doctor is read-only and host-local",
    )


def _declared_profiles(configuration: object) -> list[str]:
    facts = configuration.get("target_facts") if isinstance(configuration, dict) else None
    if not isinstance(facts, dict):
        return []
    found = [p for fact in facts.values() if isinstance(fact, dict) for p in fact.get("profiles", [])]
    return list(dict.fromkeys(str(p) for p in found))


def _profile_checks(requested: list[str] | None, configuration: object) -> Iterator[Check]:
    """Tools an engineering profile expects, from --profile or the declared target facts."""
    from antness.application.profiles import ProfileError, resolve_profiles

    ids, provenance = (requested, "--profile") if requested else (_declared_profiles(configuration), "target_facts")
    if not ids:
        return
    try:
        resolved = resolve_profiles(ids)
    except ProfileError as error:
        yield Check(DIAGNOSTIC_SECTIONS[2], "profiles", Severity.ERROR, "engineering profiles resolve",
                    str(error), remediation="Run `antness profile list` and use a listed profile.",
                    provenance=provenance)
        return
    label = " -> ".join(resolved["profiles"])
    yield _ok(DIAGNOSTIC_SECTIONS[2], "profiles", "engineering profiles resolve", label, provenance)
    known = {name for name, _tracks, _fix in TOOLCHAINS}
    for tool in resolved["optional_tools"]:
        if tool in known:
            continue  # already reported by the toolchain section
        path = which(tool)
        if path:
            yield _ok(DIAGNOSTIC_SECTIONS[4], tool, f"{tool} on PATH (profile {label})", "found", path)
        else:
            yield Check(DIAGNOSTIC_SECTIONS[4], tool, Severity.WARNING, f"{tool} on PATH (profile {label})",
                        "not found", impact=f"Profile workflows that use {tool} cannot run on this host.",
                        remediation=f"Install {tool}; `antness setup --profile {resolved['profiles'][-1]}` "
                                    "lists what the profile expects.",
                        documentation=DOCS["platforms"], provenance=provenance)


def diagnose(root: Path, profiles: list[str] | None = None) -> dict[str, Any]:
    """Produce the full sectioned diagnostic report for one project directory."""
    inspection = diagnose_project(root)
    # Tracks come from detected markers and from the configuration, so a configured
    # project without marker files still resolves its optional dependencies correctly.
    configuration = inspection.get("configuration")
    configured = configuration.get("tracks", {}) if isinstance(configuration, dict) else {}
    tracks = set(inspection["tracks"]) | (
        set(configured) if isinstance(configured, dict) else set()
    )
    checks = [
        *_host_environment(),
        *_sdk_installation(),
        *_project_configuration(root, inspection),
        *_framework_detection(inspection),
        *_toolchains(tracks),
        *_profile_checks(profiles, configuration),
        *_agent_integration(root),
        *_optional_dependencies(),
        *_knowledge_engine(root),
        *_evidence_storage(root),
        *_hardware_configuration(root),
    ]
    sections = [
        {
            "section": name,
            "checks": [check.as_dict() for check in checks if check.section == name],
        }
        for name in DIAGNOSTIC_SECTIONS
    ]
    counts: dict[str, int] = {}
    for check in checks:
        counts[check.severity.value] = counts.get(check.severity.value, 0) + 1
    return {
        **inspection,
        "schema_version": 1,
        "sections": sections,
        "severity_counts": counts,
        "validated_on": "host",
    }


def render_report(report: dict[str, Any]) -> str:
    """Render the report for a terminal, leading with what needs attention."""
    lines: list[str] = []
    for section in report["sections"]:
        lines.append(section["section"])
        for check in section["checks"]:
            lines.append(f"  [{check['severity']:<15}] {check['name']}: {check['observed']}")
            if check["severity"] in {Severity.WARNING, Severity.ERROR}:
                lines.append(f"      why: {check['impact']}")
                lines.append(f"      fix: {check['remediation']}")
                lines.append(f"      see: {check['documentation']}")
        lines.append("")
    counts = ", ".join(f"{count} {severity}" for severity, count in sorted(report["severity_counts"].items()))
    lines.append(f"Summary: {counts}. Validated on: host.")
    return "\n".join(lines)
