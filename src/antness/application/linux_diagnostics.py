"""Controlled SSH diagnostics for configured Embedded Linux targets (DEX-21/23).

Only the fixed, read-only commands registered in the SSH transport can run. Nothing here
accepts a caller-defined command.

Each target must be declared in ``.antness/project.json``. Its reachability (host, user,
``known_hosts``, key) is machine-local, in ``.antness/local.json`` under ``ssh_targets``.
Unknown host keys are never accepted: OpenSSH runs with ``StrictHostKeyChecking=yes``
against the configured ``known_hosts`` only.

Execution is a human-controlled two-step flow. A first call returns a token bound to the
exact plan: host, port, user, ``known_hosts`` and identity digests, and the diagnostics.
Only a repeat call with that token runs. The authorizer then rejects any request that
differs from the plan. A target reserved by someone else is refused, and the caller's own
reservation is honoured.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.application.linux_observations import observe, redact_assignments
from antness.application.reservations import (
    ReservationError,
    _owner,
    _project_store,
    dispatch_reserved_backend,
)
from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.core.models import OperationRequest, OperationResult, OperationStatus, TargetIdentity
from antness.evidence.store import EvidenceStore, EvidenceStoreError
from antness.hardware.transports.ssh import (
    _REMOTE_COMMANDS,
    SSHHostProfile,
    SSHRemoteDiagnostic,
    SSHTransportBackend,
    remote_command,
    takes_argument,
)
from antness.platforms.base import dispatch_backend
from antness.runtime.process import ProcessExecutor

_DOCKER = ("Docker socket access (root or the docker group); that access is equivalent to "
           "root on the target, so it is never granted by Antness")
_PRIVILEGED = {"kernel_log": "may need root or kernel.dmesg_restrict=0",
               "system_log": "may need the systemd-journal or adm group",
               **{name: _DOCKER for name in ("docker_version", "compose_version", "containers",
                                             "container_stats", "docker_networks", "container_logs")}}
_SIDE_EFFECTS = {
    "video0_formats": "opens /dev/video0 read-only (enumeration ioctls); may trigger runtime "
                      "power-up of the device; no format, control or stream change",
    "media0_topology": "opens /dev/media0 and enumerates entities and links; no link change",
    "video_devices": "opens video/media nodes to query capabilities; no configuration change",
    "gstreamer_elements": "loads GStreamer plugins and may refresh the user's registry cache "
                          "(~/.cache/gstreamer-1.0); no device access",
    "container_logs": "reads the last 200 lines of one container's log; application logs may "
                      "hold sensitive data (secret-looking assignments are masked)",
}
DEFAULT_SET = (
    "kernel", "architecture", "os_release", "uptime", "memory", "storage", "block_devices",
    "mounts", "kernel_cmdline", "modules", "interrupts", "network_interfaces", "kernel_log",
    "system_log", "services_failed",
)
DIAGNOSTICS: dict[str, dict[str, Any]] = {
    item.value: {
        "command": " ".join(_REMOTE_COMMANDS[item]) + (" <container>" if takes_argument(item) else ""),
        "executable": _REMOTE_COMMANDS[item][0],
        "capability": "linux.ssh",
        "side_effects": _SIDE_EFFECTS.get(item.value, "none"),
        "risk": "R2",
        "privileges": _PRIVILEGED.get(item.value, "unprivileged user"),
    }
    for item in SSHRemoteDiagnostic
}
_SSH_MARKERS = ("ssh:", "kex_", "connection", "broken pipe", "could not resolve",
                "no route to host", "timed out")
_STOPPING = {"host_key_rejected", "authentication_failed", "communication_failure", "timed_out",
             "cancelled", "dependency_missing", "denied"}


class LinuxDiagnosticsError(ValueError):
    """The diagnostic request is invalid or its configuration is incomplete."""


class _PlanAuthorizer:
    """Authorize only canonical requests that match the confirmed plan exactly."""

    def __init__(self, plan: dict[str, Any]) -> None:
        self._connection = plan["connection"]
        self._diagnostics = {(d["diagnostic"], d["argument"]) for d in plan["diagnostics"]}

    def authorize(self, request: OperationRequest) -> bool:
        p = request.parameters
        c = self._connection
        return (
            (p.get("diagnostic"), p.get("argument")) in self._diagnostics
            and p.get("hostname") == c["hostname"]
            and p.get("port") == c["port"]
            and p.get("username") == c["username"]
            and p.get("known_hosts_sha256") == c["known_hosts_sha256"]
            and p.get("identity_sha256") == c["identity_sha256"]
        )


def _profile(root: Path, target_id: str) -> SSHHostProfile:
    try:
        layers = load_configuration_layers(root).layers
    except (ConfigurationLoadError, OSError, ValueError) as error:
        raise LinuxDiagnosticsError(f"configuration cannot be loaded: {error}") from error
    project = layers.project
    targets = {t.target_id: t for t in (project.targets or [])} if project else {}
    if target_id not in targets:
        raise LinuxDiagnosticsError(f"target {target_id!r} is not configured in .antness/project.json")
    settings = (layers.local.ssh_targets or {}).get(target_id)
    if settings is None:
        raise LinuxDiagnosticsError(
            f"no SSH settings for {target_id!r}: add it under ssh_targets in .antness/local.json"
        )
    target = targets[target_id]
    try:
        return SSHHostProfile(
            target=TargetIdentity(target_id=target.target_id, kind=target.kind,
                                  vendor=target.vendor, model=target.model),
            hostname=settings.hostname,
            username=settings.username,
            known_hosts=Path(settings.known_hosts),
            identity_file=Path(settings.identity_file),
            port=settings.port,
            connect_timeout_seconds=settings.connect_timeout_seconds,
            operation_timeout_seconds=settings.operation_timeout_seconds,
            max_output_bytes=settings.max_output_bytes,
        )
    except (TypeError, ValueError) as error:
        raise LinuxDiagnosticsError(f"SSH settings for {target_id!r} are not usable: {error}") from error


def _plan(profile: SSHHostProfile, diagnostics: list[str]) -> dict[str, Any]:
    connection = {
        "hostname": profile.hostname,
        "port": profile.port,
        "username": profile.username,
        "known_hosts": str(profile.known_hosts),
        "known_hosts_sha256": hashlib.sha256(profile.known_hosts.read_bytes()).hexdigest(),
        "identity_file": str(profile.identity_file),
        "identity_sha256": hashlib.sha256(profile.identity_file.read_bytes()).hexdigest(),
        "host_key_checking": "strict",
        "batch_mode": True,
        "connect_timeout_seconds": profile.connect_timeout_seconds,
        "operation_timeout_seconds": profile.operation_timeout_seconds,
        "max_output_bytes": profile.max_output_bytes,
    }
    planned = []
    for selection in diagnostics:
        name, argument = _split(selection)
        planned.append({
            "diagnostic": name, **DIAGNOSTICS[name], "argument": argument,
            "command": " ".join(remote_command(SSHRemoteDiagnostic(name), argument)),
        })
    binding = json.dumps(
        {"target": profile.target.target_id, "connection": connection,
         "diagnostics": diagnostics}, sort_keys=True,
    )
    return {
        "target_id": profile.target.target_id,
        "connection": connection,
        "diagnostics": planned,
        "token": hashlib.sha256(binding.encode("utf-8")).hexdigest()[:16],
    }


def _foreign_lease(store: EvidenceStore, target_id: str, owner: str) -> str | None:
    lease = store.get_active_device_lease(target_id)
    if lease is None or lease.owner_principal == owner:
        return None
    return lease.owner_principal


def _classify(result: OperationResult) -> str:
    stderr = str(result.details.get("stderr", "")).lower()
    code = result.exit_code
    if result.status is OperationStatus.SUCCESS:
        return "ok"
    mapping = {
        OperationStatus.TIMED_OUT: "timed_out", OperationStatus.CANCELLED: "cancelled",
        OperationStatus.UNAVAILABLE: "dependency_missing", OperationStatus.DENIED: "denied",
    }
    if result.status in mapping:
        return mapping[result.status]
    if code == 255:
        if "host key verification failed" in stderr or "identification has changed" in stderr:
            return "host_key_rejected"
        if "permission denied (publickey" in stderr:
            return "authentication_failed"
        # A remote command may itself exit 255; only OpenSSH-originated messages mean
        # the connection failed.
        if any(marker in stderr for marker in _SSH_MARKERS) or not stderr.strip():
            return "communication_failure"
        return "failed"
    if code == 127 or "command not found" in stderr:
        return "missing_command"
    if code == 126 or "operation not permitted" in stderr or "permission denied" in stderr:
        return "privilege_required"
    return "failed"


def profile_diagnostics(profiles: list[str]) -> list[str]:
    """Return the registered diagnostics selected by the given profiles."""
    from antness.application.profiles import ProfileError, resolve_profiles

    try:
        return list(resolve_profiles(profiles)["diagnostics"])
    except ProfileError as error:
        raise LinuxDiagnosticsError(str(error)) from error


def _split(selection: str) -> tuple[str, str | None]:
    name, separator, argument = selection.partition("=")
    return name, (argument if separator else None)


def _select(diagnostics: list[str] | None) -> list[str]:
    """Validate selections of the form ``name`` or ``name=argument``."""
    selected = list(dict.fromkeys(diagnostics or DEFAULT_SET))
    for selection in selected:
        name, argument = _split(selection)
        if name not in DIAGNOSTICS:
            raise LinuxDiagnosticsError(f"{name!r} is not a registered diagnostic")
        try:
            remote_command(SSHRemoteDiagnostic(name), argument)
        except ValueError as error:
            raise LinuxDiagnosticsError(str(error)) from error
    return selected


def run_linux_diagnostics(
    project: Path,
    target_id: str,
    *,
    diagnostics: list[str] | None = None,
    dry_run: bool = False,
    confirm: str | None = None,
    executor: ProcessExecutor | Any | None = None,
    keep_output: bool = False,
) -> dict[str, Any]:
    """Plan, or with the matching token run, registered read-only diagnostics.

    ``keep_output`` adds the redacted stdout of each diagnostic under ``outputs`` for
    in-process analysis (for example the camera report).
    """
    root = project.expanduser().resolve(strict=True)
    selected = _select(diagnostics)
    profile = _profile(root, target_id)
    plan = _plan(profile, selected)
    if dry_run:
        return {"status": "planned", **plan, "validated_on": "host"}
    if confirm != plan["token"]:
        return {
            "status": "confirmation_required", **plan,
            "message": "Review the target, host, user and diagnostics, then rerun with "
                       f"--confirm {plan['token']}. The token is bound to this exact plan.",
        }
    try:
        store, project_id, _targets = _project_store(root)
    except ReservationError as error:
        raise LinuxDiagnosticsError(str(error)) from error
    owner = _owner()
    holder = _foreign_lease(store, target_id, owner)
    if holder is not None:
        return {"status": "reserved_by_other", "target_id": target_id, "holder": holder}
    own_lease = store.get_active_device_lease(target_id) is not None
    backend = SSHTransportBackend(
        profile, workspace=root, authorizer=_PlanAuthorizer(plan), executor=executor
    )
    return _execute(root, store, project_id, backend, plan, owner, own_lease, keep_output)


def _execute(
    root: Path,
    store: EvidenceStore,
    project_id: str,
    backend: SSHTransportBackend,
    plan: dict[str, Any],
    owner: str,
    own_lease: bool,
    keep_output: bool = False,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    artifacts = root / ".antness/results/diagnostics" / f"{stamp}-{plan['target_id']}"
    results: list[dict[str, Any]] = []
    outputs: dict[str, str] = {}
    stopped: str | None = None
    for item in plan["diagnostics"]:
        name, argument = item["diagnostic"], item["argument"]
        key = name if argument is None else f"{name}={argument}"
        if stopped:
            results.append({"diagnostic": name, "argument": argument, "status": "not_run",
                            "error": f"skipped after {stopped}"})
            continue
        request = OperationRequest(
            operation_id=f"diag-{uuid.uuid4().hex}", operation="diagnostics",
            target=backend.profile.target, requesting_principal=owner,
            correlation_id=f"diagnose-{stamp}", created_at=datetime.now(UTC),
            backend="linux.ssh", timeout_seconds=backend.profile.operation_timeout_seconds,
            parameters={"diagnostic": name} if argument is None
            else {"diagnostic": name, "argument": argument},
        )
        try:
            result = (dispatch_backend(backend, request) if own_lease
                      else dispatch_reserved_backend(store, project_id, backend, request))
        except (EvidenceStoreError, ValueError) as error:
            results.append({"diagnostic": name, "argument": argument, "status": "denied",
                            "error": str(error)})
            stopped = "denied"
            continue
        status = _classify(result)
        stdout = redact_assignments(str(result.details.get("stdout", "")))
        stderr = redact_assignments(str(result.details.get("stderr", "")))
        outputs[key] = stdout
        raw = artifacts / (f"{name}.txt" if argument is None else f"{name}-{argument}.txt")
        _atomic_write(root, raw, (stdout + ("\n--- stderr ---\n" + stderr if stderr else "")).encode())
        results.append({
            "diagnostic": name,
            "argument": argument,
            "status": status,
            "observation": observe(name, stdout) if status == "ok" else None,
            "exit_code": result.exit_code,
            "truncated": bool(result.details.get("stdout_truncated")),
            "error": None if status == "ok" else (stderr.strip()[:500] or status),
            "raw": raw.relative_to(root).as_posix(),
            "duration_ms": result.duration_ms,
        })
        if status in _STOPPING:
            stopped = status
    ok = sum(1 for r in results if r["status"] == "ok")
    report = {
        "status": "ok" if ok == len(results) else "partial" if ok else "failed",
        "target_id": plan["target_id"],
        "host": plan["connection"]["hostname"],
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "results": results,
        "artifacts": artifacts.relative_to(root).as_posix(),
        "validated_on": "hardware" if ok and backend.profile.target.kind == "board" else "host",
        "note": "read-only registered commands; no target state was changed by Antness",
    }
    _atomic_write(root, artifacts / "report.json", (json.dumps(report, indent=2) + "\n").encode())
    return {**report, "outputs": outputs} if keep_output else report


def inspect_device(project: Path, target_id: str) -> dict[str, Any]:
    """Describe one configured target and its local reachability without contacting it."""
    root = project.expanduser().resolve(strict=True)
    try:
        layers = load_configuration_layers(root).layers
    except (ConfigurationLoadError, OSError, ValueError) as error:
        raise LinuxDiagnosticsError(f"configuration cannot be loaded: {error}") from error
    targets = {t.target_id: t for t in ((layers.project.targets or []) if layers.project else [])}
    if target_id not in targets:
        raise LinuxDiagnosticsError(f"target {target_id!r} is not configured in .antness/project.json")
    target = targets[target_id]
    settings = (layers.local.ssh_targets or {}).get(target_id)
    ssh: dict[str, Any] | None = None
    if settings is not None:
        known_hosts = Path(settings.known_hosts).expanduser()
        ssh = {
            "hostname": settings.hostname, "port": settings.port, "username": settings.username,
            "known_hosts": str(known_hosts), "known_hosts_present": known_hosts.is_file(),
            "identity_file_present": Path(settings.identity_file).expanduser().is_file(),
        }
    lease = None
    try:
        store, _project_id, _targets = _project_store(root)
        active = store.get_active_device_lease(target_id)
        if active is not None:
            lease = {"owner": active.owner_principal, "expires_at": active.expires_at.isoformat()}
    except (ReservationError, EvidenceStoreError):
        lease = None
    facts = ((layers.project.target_facts or {}) if layers.project else {}).get(target_id)
    return {
        "status": "ok",
        "target": {"target_id": target.target_id, "kind": target.kind,
                   "vendor": target.vendor, "model": target.model},
        "declared_facts": facts.model_dump(exclude_none=True) if facts else None,
        "facts_verified": False,
        "ssh": ssh,
        "reservation": lease,
        "diagnostics_available": ssh is not None,
        "contacted": False,
        "validated_on": "host",
    }


def run_camera_diagnostics(
    project: Path,
    target_id: str,
    *,
    dry_run: bool = False,
    confirm: str | None = None,
    executor: ProcessExecutor | Any | None = None,
) -> dict[str, Any]:
    """Run the camera diagnostic set and add a staged camera report (DEX-25)."""
    from antness.application.linux_camera import CAMERA_SET, camera_report

    result = run_linux_diagnostics(project, target_id, diagnostics=list(CAMERA_SET),
                                   dry_run=dry_run, confirm=confirm, executor=executor,
                                   keep_output=True)
    if "results" not in result:
        return result
    outputs = result.pop("outputs")
    return {**result, "camera": camera_report(result["results"], outputs)}


def run_container_diagnostics(
    project: Path,
    target_id: str,
    *,
    logs: list[str] | None = None,
    dry_run: bool = False,
    confirm: str | None = None,
    executor: ProcessExecutor | Any | None = None,
) -> dict[str, Any]:
    """Run the read-only Docker diagnostic set (plus selected logs) and structure it (DEX-26)."""
    from antness.application.linux_containers import CONTAINER_SET, container_report

    selection = [*CONTAINER_SET, *(f"container_logs={name}" for name in logs or [])]
    result = run_linux_diagnostics(project, target_id, diagnostics=selection, dry_run=dry_run,
                                   confirm=confirm, executor=executor, keep_output=True)
    if "results" not in result:
        return result
    outputs = result.pop("outputs")
    return {**result, "containers": container_report(result["results"], outputs)}

