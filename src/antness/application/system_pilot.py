"""Mixed-system engineering workflow (DEX-39).

A project can declare a ``system`` section in ``.antness/project.json`` to describe several
components that live in their own repositories: Linux applications, MCU firmware, host
simulators, HMIs. ``system_workflow`` turns that declaration into one workflow:

1. workspace inspection (each component's repository, commit and dirty state);
2. configured build and test of every component, each with its own evidence file;
3. artifact validation against declared patterns;
4. communication checks for links that declare a host-side check;
5. HIL execution, only with a declared bench, and always behind a human approval;
6. one unified report that keeps every result attributable to its component.

Nothing here is vendor-specific, and Antness never writes to a component's repository.
Everything executes on the host. A link without a check and a system without a bench
stay **pending** in the report. A HIL command that runs is recorded as executed and
awaiting review: hardware validation needs a reviewed record of real bench evidence.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from antness.config.models import BuildTestSettings

COMPONENT_ID = r"^[a-z][a-z0-9-]{0,31}$"
SEPARATOR = "__"
REPORT_DIR = ".antness/results/system"
_GIT_TIMEOUT_SECONDS = 10


class SystemPilotError(ValueError):
    """The system declaration is missing or invalid."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def _inside(value: str) -> str:
    path = PurePosixPath(value)
    if "\x00" in value or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{value!r} must be a relative path inside the project")
    return value


class SystemComponent(_Model):
    kind: Literal["linux", "mcu", "simulator", "hmi", "other"]
    repository: str = Field(min_length=1, max_length=1024)
    description: str = Field(default="", max_length=512)
    target: str | None = Field(default=None, max_length=128)
    build: BuildTestSettings | None = None
    test: BuildTestSettings | None = None
    artifacts: list[str] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def paths_inside(self) -> SystemComponent:
        _inside(self.repository)
        for pattern in self.artifacts:
            _inside(pattern)
        return self


class SystemLink(_Model):
    name: str = Field(pattern=COMPONENT_ID)
    endpoints: tuple[str, str]
    interface: str = Field(min_length=1, max_length=64)
    check: BuildTestSettings | None = None


class HilBench(_Model):
    """A controlled laboratory bench. Every field is a human declaration, never verified."""

    bench_id: str = Field(pattern=COMPONENT_ID)
    controlled_laboratory: Literal[True]
    command: BuildTestSettings
    abort_procedure: str = Field(min_length=10, max_length=2048)
    recovery_procedure: str = Field(min_length=10, max_length=2048)
    actuators: str = Field(default="", max_length=512)


class SystemSettings(_Model):
    components: dict[str, SystemComponent] = Field(min_length=1, max_length=32)
    links: list[SystemLink] = Field(default_factory=list, max_length=64)
    hil: HilBench | None = None

    @model_validator(mode="after")
    def references(self) -> SystemSettings:
        import re

        for component_id in self.components:
            if not re.match(COMPONENT_ID, component_id):
                raise ValueError(f"component id {component_id!r} must match {COMPONENT_ID}")
        names = [link.name for link in self.links]
        if len(names) != len(set(names)) or set(names) & set(self.components):
            raise ValueError("link names must be unique and differ from component ids")
        for link in self.links:
            unknown = [e for e in link.endpoints if e not in self.components]
            if unknown or link.endpoints[0] == link.endpoints[1]:
                raise ValueError(f"link {link.name!r} must connect two declared components")
        return self


def load_system(config: dict[str, Any]) -> SystemSettings:
    raw = config.get("system")
    if raw is None:
        raise SystemPilotError("no 'system' section in .antness/project.json; declare the components first")
    try:
        settings = SystemSettings.model_validate(raw)
    except ValidationError as error:
        raise SystemPilotError(f"invalid 'system' section: {error}") from error
    declared = {t.get("target_id") for t in config.get("targets") or [] if isinstance(t, dict)}
    for component_id, component in settings.components.items():
        if component.target and component.target not in declared:
            raise SystemPilotError(f"component {component_id!r} uses undeclared target {component.target!r}")
    return settings


# --- workspace inspection -------------------------------------------------------------

def _git(repository: Path, *args: str) -> str | None:
    try:
        completed = subprocess.run(["git", "-C", str(repository), *args], capture_output=True, text=True,
                                   timeout=_GIT_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return completed.stdout.strip() if completed.returncode == 0 else None


def inspect_repository(root: Path, repository: str) -> dict[str, Any]:
    path = (root / repository).resolve()
    if not path.is_dir():
        return {"repository": repository, "exists": False}
    top = _git(path, "rev-parse", "--show-toplevel")
    commit = _git(path, "rev-parse", "HEAD") if top else None
    dirty = _git(path, "status", "--porcelain") if top else None
    return {
        "repository": repository, "exists": True,
        "repository_root": top,
        "vcs": "git" if top else "none",
        "independent_repository": top is not None and Path(top).resolve() == path,
        "commit": commit,
        "uncommitted_changes": None if dirty is None else bool(dirty),
    }


def inspect_system(root: Path, settings: SystemSettings) -> dict[str, Any]:
    components = {}
    for component_id, component in settings.components.items():
        components[component_id] = {"kind": component.kind, "target": component.target,
                                    **inspect_repository(root, component.repository)}
    return {"components": components,
            "kinds": sorted({c.kind for c in settings.components.values()}),
            "links": [link.name for link in settings.links],
            "hil_bench": settings.hil.bench_id if settings.hil else None}


def validate_artifacts(root: Path, settings: SystemSettings) -> dict[str, Any]:
    found: dict[str, list[dict[str, Any]]] = {}
    missing: list[str] = []
    for component_id, component in settings.components.items():
        base = (root / component.repository).resolve()
        for pattern in component.artifacts:
            matches = sorted(p for p in base.glob(pattern) if p.is_file())
            if not matches:
                missing.append(f"{component_id}:{pattern}")
            for path in matches:
                found.setdefault(component_id, []).append({
                    "path": str(path.relative_to(root.resolve())),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "size_bytes": path.stat().st_size})
    return {"artifacts": found, "missing": missing}


# --- workflow definition --------------------------------------------------------------

def system_workflow(config: dict[str, Any]) -> Any:
    """Build the mixed-system workflow from the project's ``system`` declaration."""
    from antness.application.workflow_steps import REGISTRY
    from antness.workflows.contracts import (
        WorkflowApprovalRequirement,
        WorkflowCapabilityReference,
        WorkflowDefinition,
        WorkflowOutput,
        WorkflowResourceClaim,
        WorkflowStep,
        WorkflowValueDeclaration,
    )

    settings = load_system(config)

    def step(step_id: str, operation: str, depends: list[str], *, writes: bool,
             approval: Any = None) -> Any:
        name, version, _ = REGISTRY[operation]
        extra = {"approval": approval} if approval is not None else {}
        return WorkflowStep(
            step_id=step_id, operation=operation,
            capability=WorkflowCapabilityReference(name=name, version=version),
            depends_on=tuple(depends),
            resources=(WorkflowResourceClaim(name="workspace", mode="exclusive" if writes else "shared"),),
            outputs=(WorkflowValueDeclaration(name="report", value_type="string", required=False),),
            **extra)

    steps = [step("workspace_inspection", "system.inspect", [], writes=False)]
    builds, tests = [], {}
    for component_id, component in settings.components.items():
        before = ["workspace_inspection"]
        if component.build:
            builds.append(f"{component_id}{SEPARATOR}build")
            steps.append(step(builds[-1], "system.component.build", before, writes=True))
            before = [builds[-1]]
        if component.test:
            tests[component_id] = f"{component_id}{SEPARATOR}test"
            steps.append(step(tests[component_id], "system.component.test", before, writes=True))
    steps.append(step("artifact_validation", "system.artifacts", builds or ["workspace_inspection"], writes=False))
    checks = []
    for link in settings.links:
        if link.check is None:
            continue
        checks.append(f"{link.name}{SEPARATOR}link")
        depends = [tests[e] for e in link.endpoints if e in tests] or ["artifact_validation"]
        steps.append(step(checks[-1], "system.link.check", depends, writes=True))
    before_report = ["artifact_validation", *tests.values(), *checks]
    if settings.hil:
        reason = (f"HIL on bench {settings.hil.bench_id}: confirm the controlled laboratory setup, "
                  "the abort procedure and the recovery procedure before approving")
        steps.append(step("hil_execution", "system.hil", before_report, writes=True,
                          approval=WorkflowApprovalRequirement(mode="always", reason=reason)))
        before_report = [*before_report, "hil_execution"]
    steps.append(step("system_report", "system.report", before_report, writes=True))
    return WorkflowDefinition(
        workflow_id="system", steps=tuple(steps),
        outputs=(WorkflowOutput(name="report", source_step_id="system_report",
                                source_output_name="report", value_type="string", required=False),))


# --- unified report ---------------------------------------------------------------------

def _step(run: dict[str, Any], step_id: str) -> dict[str, Any] | None:
    state = run["steps"].get(step_id)
    if state is None:
        return None
    return {"step_id": step_id, "status": state.get("status"), "summary": state.get("summary"),
            "evidence_file": state.get("evidence_file"), "validated_on": state.get("validated_on", "host")}


def build_report(run: dict[str, Any], settings: SystemSettings) -> dict[str, Any]:
    inspection_raw = (run["steps"].get("workspace_inspection") or {}).get("outputs", {}).get("report")
    inspection = json.loads(inspection_raw) if inspection_raw else {"components": {}}
    artifacts_raw = (run["steps"].get("artifact_validation") or {}).get("outputs", {}).get("report")
    artifacts = json.loads(artifacts_raw) if artifacts_raw else {"artifacts": {}, "missing": []}
    pending: list[str] = []
    components = []
    for component_id, component in settings.components.items():
        if component.target:
            pending.append(f"{component_id}: no result on target {component.target}; "
                           "every step ran on the host")
        components.append({
            "component": component_id, "kind": component.kind, "target": component.target,
            "repository": inspection["components"].get(component_id, {"repository": component.repository}),
            "build": _step(run, f"{component_id}{SEPARATOR}build"),
            "test": _step(run, f"{component_id}{SEPARATOR}test"),
            "artifacts": artifacts["artifacts"].get(component_id, []),
        })
    links = []
    for link in settings.links:
        result = _step(run, f"{link.name}{SEPARATOR}link")
        if result is None:
            pending.append(f"link {link.name} ({link.interface}): no check configured")
        links.append({"link": link.name, "endpoints": list(link.endpoints), "interface": link.interface,
                      "check": result, "state": result["status"] if result else "pending"})
    hil: dict[str, Any]
    if settings.hil is None:
        hil = {"state": "pending", "reason": "no HIL bench is declared"}
        pending.append("HIL: no bench declared")
    else:
        result = _step(run, "hil_execution")
        executed = result is not None and result["status"] == "completed"
        hil = {"bench": settings.hil.bench_id, "check": result,
               "state": "executed_awaiting_review" if executed else (result or {}).get("status", "pending"),
               "note": "hardware validation requires a reviewed record of the bench evidence"}
        pending.append("HIL: bench evidence not reviewed")
    return {
        "schema_version": 1, "kind": "system_report", "run_id": run["run_id"],
        "generated_at": datetime.now(UTC).isoformat(), "validated_on": "host",
        "components": components, "links": links, "hil": hil,
        "missing_artifacts": artifacts["missing"], "pending": pending,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [f"# System report — run {report['run_id']}", "",
             ("Every step ran on the development host. Target and HIL results are listed as pending "
              "until real evidence is reviewed."), "",
             "| Component | Kind | Repository | Commit | Build | Test | Artifacts |", "|---|---|---|---|---|---|---|"]
    for c in report["components"]:
        repo = c["repository"]
        commit = (repo.get("commit") or "—")[:12]
        status = [(c[k] or {}).get("status", "—") for k in ("build", "test")]
        lines.append(f"| {c['component']} | {c['kind']} | `{repo.get('repository')}` | `{commit}` | "
                     f"{status[0]} | {status[1]} | {len(c['artifacts'])} |")
    lines += ["", "| Link | Endpoints | Interface | State |", "|---|---|---|---|"]
    lines += [f"| {li['link']} | {' ↔ '.join(li['endpoints'])} | {li['interface']} | {li['state']} |"
              for li in report["links"]]
    lines += ["", f"HIL: **{report['hil']['state']}**", "", "## Pending", ""]
    lines += [f"- {item}" for item in report["pending"]] or ["- nothing"]
    if report["missing_artifacts"]:
        lines += ["", "## Missing artifacts", ""] + [f"- {m}" for m in report["missing_artifacts"]]
    return "\n".join(lines) + "\n"


def write_report(root: Path, run: dict[str, Any], settings: SystemSettings) -> dict[str, str]:
    report = build_report(run, settings)
    directory = root / REPORT_DIR / run["run_id"]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (directory / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return {"json": str((directory / "report.json").relative_to(root)),
            "markdown": str((directory / "report.md").relative_to(root))}
