"""Reusable diagnostic workflows (DEX-35).

Each workflow combines diagnostics Antness already registers: the SSH diagnostic sets,
dt inspect/validate, kas inspection and preflight, build-log classification, doctor
checks and local serial-port checks. It declares its prerequisites, runs each probe
independently so one failure never hides the others, keeps partial results, and lists
what it could not determine.

Rules:
- A workflow that contacts a target uses the plan-bound token of the underlying SSH
  diagnostics. Without ``--confirm`` it only returns the plan.
- No workflow performs a corrective action. ``suggestions`` are text for a person or
  agent to evaluate, not authorization to execute anything.
- The serial workflow never opens the port, because opening it can toggle DTR/RTS and
  reset some boards.
"""
from __future__ import annotations

import grp
import json
import os
import re
import shutil
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.config.loader import ConfigurationLoadError, load_configuration_layers

Probe = dict[str, Any]


@dataclass(frozen=True)
class Context:
    root: Path
    target_id: str | None
    confirm: str | None
    file: Path | None
    executor: Any


@dataclass(frozen=True)
class Spec:
    description: str
    prerequisites: tuple[str, ...]
    needs_target: bool
    remote: bool
    run: Callable[[Context], list[Probe]]


class DiagnosticWorkflowError(ValueError):
    """The workflow cannot start: unknown name or missing required input."""


def _probe(name: str, status: str, detail: Any, *, evidence: str | None = None,
           missing: str | None = None, suggestion: str | None = None) -> Probe:
    return {"probe": name, "status": status, "detail": detail, "evidence": evidence,
            "missing": missing, "suggestion": suggestion}


def _guard(name: str, fn: Callable[[], Probe]) -> Probe:
    try:
        return fn()
    except Exception as error:  # noqa: BLE001 - every probe failure must be visible, not fatal
        return _probe(name, "failed", f"{type(error).__name__}: {error}")


# --- remote (SSH) workflows ---------------------------------------------------------

def _remote(diagnostics: list[str] | None, runner: str = "linux") -> Callable[[Context], list[Probe]]:
    def run(ctx: Context) -> list[Probe]:
        from antness.application import linux_diagnostics as ld

        assert ctx.target_id is not None
        probes = [_guard("device_configuration", lambda: _device_probe(ctx))]
        if runner == "camera":
            result = ld.run_camera_diagnostics(ctx.root, ctx.target_id, confirm=ctx.confirm, executor=ctx.executor)
        elif runner == "containers":
            result = ld.run_container_diagnostics(ctx.root, ctx.target_id, confirm=ctx.confirm,
                                                  executor=ctx.executor)
        else:
            result = ld.run_linux_diagnostics(ctx.root, ctx.target_id, diagnostics=diagnostics,
                                              confirm=ctx.confirm, executor=ctx.executor)
        if "results" not in result:
            raise _NeedsConfirmation(result)
        evidence = f"{result['artifacts']}/report.json"
        for item in result["results"]:
            state = item["status"]
            probes.append(_probe(
                item["diagnostic"], "ok" if state == "ok" else "skipped" if state == "not_run" else "failed",
                state, evidence=evidence,
                missing=None if state in {"ok", "not_run"} else f"{item['diagnostic']}: {state}",
                suggestion=_REMOTE_HINTS.get(state)))
        for key in ("camera", "containers"):
            if key in result:
                probes.append(_probe(f"{key}_report", "ok", result[key], evidence=evidence))
        return probes
    return run


_REMOTE_HINTS = {
    "host_key_rejected": "Verify the target's host key fingerprint on its console, then update known_hosts yourself.",
    "authentication_failed": "Check identity_file and that the public key is in the target user's authorized_keys.",
    "communication_failure": "Check power, network link, address and port; ping from the host.",
    "privilege_required": "This diagnostic needs elevated privileges on the target; run it manually as root if acceptable.",
    "missing_command": "The image does not include this tool; the information must come from another source.",
    "timed_out": "The command did not answer in time; the target may be overloaded.",
}


class _NeedsConfirmation(Exception):
    def __init__(self, plan: dict[str, Any]) -> None:
        super().__init__("confirmation required")
        self.plan = plan


def _device_probe(ctx: Context) -> Probe:
    from antness.application.linux_diagnostics import inspect_device

    assert ctx.target_id is not None
    info = inspect_device(ctx.root, ctx.target_id)
    ssh = info.get("ssh") or {}
    missing = None if ssh else "no ssh_targets entry in .antness/local.json"
    return _probe("device_configuration", "ok" if ssh else "failed", info, missing=missing)


# --- local workflows ----------------------------------------------------------------------

def _ssh_local(ctx: Context) -> list[Probe]:
    """Local SSH prerequisites, then one uname over SSH (confirmed)."""
    probes = [_guard("device_configuration", lambda: _device_probe(ctx))]
    remote = _remote(["kernel"])(ctx)
    return probes + remote[1:]


def _devicetree(ctx: Context) -> list[Probe]:
    from antness.application.devicetree_tools import inspect_tree, validate_tree

    if ctx.file is None:
        return [_probe("source", "failed", "no --file given", missing="device tree source or blob (--file)")]
    if shutil.which("dtc") is None:
        return [_probe("dtc", "failed", "dtc not found", missing="dtc (device-tree-compiler) on PATH")]
    return [_guard("inspect", lambda: _probe("inspect", "ok", inspect_tree(ctx.file))),  # type: ignore[arg-type]
            _guard("validate", lambda: _validated(validate_tree(ctx.file)))]  # type: ignore[arg-type]


def _validated(result: dict[str, Any]) -> Probe:
    status = "ok" if result.get("status") == "ok" else "failed"
    return _probe("validate", status, result, suggestion=None if status == "ok" else
                  "Fix the reported structural problems first; binding validation needs --schema.")


def _latest(root: Path, pattern: str) -> Path | None:
    files = sorted(root.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def _yocto(ctx: Context) -> list[Probe]:
    from antness.application.yocto_kas import classify_build_log, inspect_kas, preflight

    try:
        layers = load_configuration_layers(ctx.root).layers
    except (ConfigurationLoadError, OSError, ValueError) as error:
        return [_probe("configuration", "failed", str(error), missing="valid .antness/project.json")]
    linux = (layers.project.tracks or {}).get("linux") if layers.project else None
    yocto = getattr(linux, "yocto", None)
    if yocto is None:
        return [_probe("configuration", "failed", "no tracks.linux.yocto",
                       missing="tracks.linux.yocto.kas_file in .antness/project.json")]
    probes: list[Probe] = []
    kas: dict[str, Any] = {}

    def inspect() -> Probe:
        kas.update(inspect_kas(ctx.root, yocto.kas_file))
        unpinned = [r["name"] for r in kas.get("repos", []) if r.get("pin") in {"branch", "none"}]
        return _probe("kas_inspect", "ok" if not unpinned else "failed", kas,
                      missing=f"pinned revisions for {', '.join(unpinned)}" if unpinned else None)

    probes.append(_guard("kas_inspect", inspect))
    probes.append(_guard("preflight", lambda: _probe("preflight", "ok", preflight(ctx.root, kas or None))))
    latest = _latest(ctx.root, ".antness/results/yocto/*/result.json")
    if latest is None:
        probes.append(_probe("last_build", "skipped", "no recorded build", missing="a recorded `antness yocto build`"))
    else:
        result = json.loads(latest.read_text(encoding="utf-8"))
        log = ctx.root / result.get("log", "")
        failure = result.get("failure") or (classify_build_log(log.read_text(errors="replace")) if log.is_file()
                                            and result.get("status") != "ok" else None)
        probes.append(_probe("last_build", "ok" if result.get("status") == "ok" else "failed",
                             {"status": result.get("status"), "failure": failure},
                             evidence=latest.relative_to(ctx.root).as_posix()))
    return probes


_MCU_ERRORS = re.compile(r"(error:|undefined reference|No such file|region .* overflowed|fatal error)", re.IGNORECASE)


def _mcu(ctx: Context) -> list[Probe]:
    from antness.application.doctor import diagnose
    from antness.application.projects import detect

    probes = [_guard("project_detection", lambda: _probe("project_detection", "ok", detect(ctx.root)))]

    def toolchains() -> Probe:
        report = diagnose(ctx.root)
        checks = [c for s in report["sections"] if "toolchain" in s["section"].lower() for c in s["checks"]]
        bad = [c["name"] for c in checks if c["severity"] in {"ERROR", "NOT_CONFIGURED"}]
        return _probe("toolchains", "failed" if bad else "ok", checks,
                      missing=f"toolchain: {', '.join(bad)}" if bad else None)

    probes.append(_guard("toolchains", toolchains))
    latest = _latest(ctx.root, ".antness/results/*-mcu-build.json")
    if latest is None:
        probes.append(_probe("last_build", "skipped", "no recorded build", missing="a recorded `antness build`"))
        return probes
    result = json.loads(latest.read_text(encoding="utf-8"))
    log = ctx.root / str(result.get("log", ""))
    lines = [ln for ln in log.read_text(errors="replace").splitlines() if _MCU_ERRORS.search(ln)][:40] \
        if log.is_file() else []
    probes.append(_probe("last_build", "ok" if result.get("status") == "ok" else "failed",
                         {"status": result.get("status"), "exit_code": result.get("exit_code"), "error_lines": lines},
                         evidence=latest.relative_to(ctx.root).as_posix(),
                         suggestion="Overflowed region: check the memory budget in project.json." if any(
                             "overflowed" in ln for ln in lines) else None))
    return probes


def _serial(ctx: Context) -> list[Probe]:
    try:
        layers = load_configuration_layers(ctx.root).layers
    except (ConfigurationLoadError, OSError, ValueError) as error:
        return [_probe("configuration", "failed", str(error))]
    mapping = (layers.local.device_mappings or {}).get(ctx.target_id or "", {})
    port = mapping.get("port")
    if not port:
        return [_probe("port_mapping", "failed", "no port", missing=f"device_mappings.{ctx.target_id}.port in local.json")]
    path = Path(port)
    probes = [_probe("port_mapping", "ok", port)]
    if not path.exists():
        return [*probes, _probe("port_present", "failed", f"{port} does not exist", missing="connected serial adapter",
                                suggestion="Check the cable and `ls /dev/serial/by-id/`; prefer a stable by-id path.")]
    mode = path.stat().st_mode
    probes.append(_probe("port_present", "ok" if stat.S_ISCHR(mode) else "failed",
                         {"path": str(path.resolve()), "character_device": stat.S_ISCHR(mode)}))
    access = os.access(path, os.R_OK | os.W_OK)
    group = grp.getgrgid(path.stat().st_gid).gr_name
    probes.append(_probe("permissions", "ok" if access else "failed", {"group": group, "read_write": access},
                         suggestion=None if access else
                         f"Your user lacks access to {group}; an administrator can add it (Antness will not)."))
    locks = [p.as_posix() for p in (Path("/var/lock"), Path("/run/lock"))
             if (p / f"LCK..{path.resolve().name}").exists()]
    probes.append(_probe("lock_files", "failed" if locks else "ok", locks or "none",
                         suggestion="Another program holds the port; close it before connecting." if locks else None))
    return probes


WORKFLOWS: dict[str, Spec] = {
    "linux-system": Spec("Kernel, OS, memory, storage, logs and services over SSH",
                         ("ssh_targets entry in local.json", "host key in known_hosts"), True, True, _remote(None)),
    "ssh-connection": Spec("Local SSH configuration, then a single uname over SSH",
                           ("ssh_targets entry in local.json",), True, True, _ssh_local),
    "devicetree": Spec("Compile, inspect and structurally validate a device tree (--file)",
                       ("dtc on PATH", "--file"), False, False, _devicetree),
    "camera": Spec("Camera stages: sensor, driver, media graph, formats (no streaming)",
                   ("ssh_targets entry in local.json",), True, True, _remote(None, "camera")),
    "containers": Spec("Docker engine, containers, networks and stats (read-only)",
                       ("ssh_targets entry in local.json",), True, True, _remote(None, "containers")),
    "yocto-build": Spec("kas pins, host preflight and the last recorded build failure",
                        ("tracks.linux.yocto in project.json",), False, False, _yocto),
    "mcu-build": Spec("Project detection, toolchains and the last recorded MCU build log",
                      ("tracks.mcu.build in project.json",), False, False, _mcu),
    "serial": Spec("Serial port presence, permissions and locks (never opens the port)",
                   ("device_mappings.<target>.port in local.json",), True, False, _serial),
}


def run_workflow(project: Path, name: str, *, target_id: str | None = None, confirm: str | None = None,
                 file: Path | None = None, case: Path | None = None, executor: Any = None) -> dict[str, Any]:
    spec = WORKFLOWS.get(name)
    if spec is None:
        raise DiagnosticWorkflowError(f"unknown diagnostic workflow {name!r}; choose from {', '.join(WORKFLOWS)}")
    if spec.needs_target and not target_id:
        raise DiagnosticWorkflowError(f"{name} needs a target: use --target")
    root = project.expanduser().resolve(strict=True)
    ctx = Context(root=root, target_id=target_id, confirm=confirm, file=file, executor=executor)
    try:
        probes = spec.run(ctx)
    except _NeedsConfirmation as pending:
        return {"workflow": name, "status": "confirmation_required", "plan": pending.plan,
                "prerequisites": list(spec.prerequisites), "validated_on": "host"}
    failed = [p for p in probes if p["status"] == "failed"]
    ok = [p for p in probes if p["status"] == "ok"]
    summary = {
        "workflow": name, "description": spec.description, "target_id": target_id,
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": "ok" if not failed else "partial" if ok else "failed",
        "prerequisites": list(spec.prerequisites), "probes": probes,
        "missing_information": [p["missing"] for p in probes if p["missing"]],
        "suggestions": [p["suggestion"] for p in probes if p["suggestion"]],
        "suggestions_note": "Suggestions are not authorizations; Antness performed no corrective action.",
        "evidence": sorted({p["evidence"] for p in probes if p["evidence"]}),
        "validated_on": "hardware" if spec.remote and any(p["evidence"] and p["status"] == "ok" for p in probes)
        else "host",
    }
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = root / ".antness/results/troubleshoot" / f"{stamp}-{name}" / "summary.json"
    _atomic_write(root, out, (json.dumps(summary, indent=2, default=str) + "\n").encode())
    summary["summary_file"] = out.relative_to(root).as_posix()
    if case is not None:
        summary["case_observation"] = _attach(case, out, summary)
    return summary


def _attach(case: Path, summary_path: Path, summary: dict[str, Any]) -> str:
    from antness.application import cases

    case_root = case.expanduser().resolve()
    copy = case_root / "logs" / f"{summary_path.parent.name}.json"
    _atomic_write(case_root, copy, summary_path.read_bytes())
    observed = cases.observe(case_root, result=copy.relative_to(case_root).as_posix(),
                             summary=f"{summary['workflow']}: {summary['status']}")
    return str(observed["observation"]["id"])
