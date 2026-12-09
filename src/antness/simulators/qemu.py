"""Fixed-profile QEMU x86 machine-initialization adapter."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessResult
from antness.simulation import (
    SimulationEvidence,
    SimulationExecution,
    SimulationObservation,
    SimulationRequest,
    SimulationRunResult,
    SimulatorCapabilities,
    SimulatorIdentity,
    validate_simulation_execution,
    validate_simulation_request,
)

_SUPPORTED_MACHINES = ("q35", "microvm")
_SCENARIO_ID = "qemu.machine-init.v1"
_MAX_TIMEOUT_SECONDS = 10
_MAX_OUTPUT_BYTES = 8192
_QEMU_VERSION = re.compile(r"QEMU emulator version ([^\s(]+)")
_QMP_LINE_LIMIT = 16_384
_QMP_COMMANDS = (
    {"execute": "qmp_capabilities", "id": "antness-capabilities"},
    {"execute": "query-status", "id": "antness-status"},
    {"execute": "quit", "id": "antness-quit"},
)


class QEMUBackendError(RuntimeError):
    """QEMU could not provide validated evidence for the fixed scenario."""


class QEMUBackend:
    """Run an empty, paused x86 machine profile with bounded QMP observation.

    The adapter does not load guest firmware, disks, network devices, host paths, or
    caller-provided command-line arguments. It verifies machine construction only.
    """

    def __init__(
        self,
        executable: Path,
        identity: SimulatorIdentity,
        machine_models: tuple[str, ...],
        executable_sha256: str,
        executor: ProcessExecutor,
    ) -> None:
        self._executable = executable
        self._identity = identity
        self._machine_models = machine_models
        self._executable_sha256 = executable_sha256
        self._executor = executor
        self._capabilities = SimulatorCapabilities(
            simulator=identity,
            machine_models=machine_models,
            observation_channels=("event",),
            max_timeout_seconds=_MAX_TIMEOUT_SECONDS,
            max_output_bytes=_MAX_OUTPUT_BYTES,
        )

    @classmethod
    def discover(
        cls,
        executable: Path,
        *,
        executor: ProcessExecutor | None = None,
    ) -> QEMUBackend:
        """Probe an explicit trusted QEMU executable using fixed read-only queries."""
        if not isinstance(executable, Path) or not executable.is_absolute():
            raise TypeError("QEMU executable must be an explicit absolute pathlib.Path")
        resolved = executable.resolve(strict=True)
        if not resolved.is_file() or not os.access(resolved, os.X_OK):
            raise QEMUBackendError("QEMU executable must be a readable executable file")
        if resolved.name != "qemu-system-x86_64":
            raise QEMUBackendError("only qemu-system-x86_64 is supported by this adapter")
        executable_sha256 = _sha256_file(resolved)
        process_executor = executor or ProcessExecutor()
        version_result = process_executor.execute(
            ProcessRequest(
                argv=(str(resolved), "--version"),
                cwd=Path.cwd(),
                timeout_seconds=5,
                max_output_bytes=4096,
                inherit_environment=False,
            )
        )
        version_text = (version_result.stdout + version_result.stderr).strip()
        version_match = _QEMU_VERSION.search(version_text)
        if not version_result.ok or version_match is None:
            raise QEMUBackendError("could not determine the explicit QEMU executable version")
        if _sha256_file(resolved) != executable_sha256:
            raise QEMUBackendError("QEMU executable changed during capability discovery")

        machine_result = process_executor.execute(
            ProcessRequest(
                argv=(str(resolved), "-machine", "help"),
                cwd=Path.cwd(),
                timeout_seconds=5,
                max_output_bytes=65_536,
                inherit_environment=False,
            )
        )
        if not machine_result.ok:
            raise QEMUBackendError("could not enumerate QEMU machine models")
        if _sha256_file(resolved) != executable_sha256:
            raise QEMUBackendError("QEMU executable changed during capability discovery")
        discovered = _parse_machine_models(machine_result.stdout + machine_result.stderr)
        supported = tuple(model for model in _SUPPORTED_MACHINES if model in discovered)
        if not supported:
            raise QEMUBackendError("QEMU does not expose a supported q35 or microvm model")

        return cls(
            executable=resolved,
            identity=SimulatorIdentity(
                simulator_id="qemu-system-x86_64",
                version=version_match.group(1),
            ),
            machine_models=supported,
            executable_sha256=executable_sha256,
            executor=process_executor,
        )

    @property
    def capabilities(self) -> SimulatorCapabilities:
        """Return machine models discovered from this exact QEMU binary."""
        return self._capabilities

    def run(self, request: SimulationRequest) -> SimulationExecution:
        """Initialize one fixed machine model, query paused status, and shut down."""
        validate_simulation_request(self.capabilities, request)
        if request.scenario_id != _SCENARIO_ID:
            raise QEMUBackendError(f"only scenario {_SCENARIO_ID!r} is supported")
        if request.scenario_sha256 != qemu_machine_scenario_sha256(request.machine_model):
            raise QEMUBackendError("scenario digest does not match the fixed machine-init profile")
        if _sha256_file(self._executable) != self._executable_sha256:
            raise QEMUBackendError("QEMU executable changed after capability discovery")

        process_result = self._run_qmp(request)
        if not process_result.ok:
            raise QEMUBackendError(
                f"QEMU machine initialization failed with exit code {process_result.exit_code}"
            )
        if process_result.stdout_truncated or process_result.stderr_truncated:
            raise QEMUBackendError("QEMU output exceeded the capture limit")
        if process_result.stdin_delivery_incomplete:
            raise QEMUBackendError("QMP commands were not fully delivered to QEMU")
        observed_status = _parse_qmp_transcript(process_result.stdout)

        evidence_id = "qemu." + hashlib.sha256(request.run_id.encode("utf-8")).hexdigest()[:32]
        result = SimulationRunResult(
            run_id=request.run_id,
            simulator=self._identity,
            machine_model=request.machine_model,
            scenario_sha256=request.scenario_sha256,
            status="passed",
            duration_ms=process_result.duration_ms,
            evidence_id=evidence_id,
        )
        evidence = SimulationEvidence(
            evidence_id=evidence_id,
            run_id=request.run_id,
            simulator=self._identity,
            machine_model=request.machine_model,
            scenario_id=request.scenario_id,
            scenario_sha256=request.scenario_sha256,
            status="passed",
            duration_ms=process_result.duration_ms,
            observations=(
                SimulationObservation(
                    sequence=0,
                    at_ms=process_result.duration_ms,
                    channel="event",
                    value=f"machine initialized; QMP status={observed_status}; guest remained paused",
                ),
            ),
        )
        return validate_simulation_execution(
            request,
            SimulationExecution(result=result, evidence=evidence),
        )

    def _run_qmp(self, request: SimulationRequest) -> ProcessResult:
        commands = b"".join(
            json.dumps(command, separators=(",", ":")).encode("ascii") + b"\r\n"
            for command in _QMP_COMMANDS
        )
        return self._executor.execute(
            ProcessRequest(
                argv=(
                    str(self._executable),
                    "-no-user-config",
                    "-machine",
                    f"{request.machine_model},accel=tcg",
                    "-m",
                    "256M",
                    "-smp",
                    "1",
                    "-nodefaults",
                    "-display",
                    "none",
                    "-monitor",
                    "none",
                    "-serial",
                    "none",
                    "-parallel",
                    "none",
                    "-no-reboot",
                    "-S",
                    "-qmp",
                    "stdio",
                ),
                cwd=Path.cwd(),
                timeout_seconds=request.timeout_seconds,
                max_output_bytes=request.max_output_bytes,
                stdin_data=commands,
                inherit_environment=False,
            )
        )


def qemu_machine_scenario_sha256(machine_model: str) -> str:
    """Return the stable digest for the fixed paused machine-initialization scenario."""
    if machine_model not in _SUPPORTED_MACHINES:
        raise ValueError("machine_model must be one of the fixed q35 or microvm profiles")
    scenario = {
        "acceleration": "tcg",
        "architecture": "x86_64",
        "machine_model": machine_model,
        "scenario_id": _SCENARIO_ID,
        "settings_version": 1,
        "start_guest": False,
    }
    encoded = json.dumps(scenario, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_machine_models(value: str) -> frozenset[str]:
    models: set[str] = set()
    for line in value.splitlines():
        match = re.match(r"^\s*([a-zA-Z0-9_.-]+)\s{2,}", line)
        if match is not None:
            models.add(match.group(1))
    return frozenset(models)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_qmp_transcript(value: str) -> str:
    greeting_seen = False
    responses: dict[str, dict[str, Any]] = {}
    for line in value.splitlines():
        if not line.startswith("{"):
            continue
        if len(line.encode("utf-8")) > _QMP_LINE_LIMIT:
            raise QEMUBackendError("QMP response exceeded its line limit")
        try:
            message = json.loads(line)
        except json.JSONDecodeError as error:
            raise QEMUBackendError("QMP returned invalid JSON") from error
        if not isinstance(message, dict):
            raise QEMUBackendError("QMP response must be an object")
        if isinstance(message.get("QMP"), dict):
            greeting_seen = True
        identifier = message.get("id")
        if isinstance(identifier, str) and identifier in {item["id"] for item in _QMP_COMMANDS}:
            if identifier in responses:
                raise QEMUBackendError("QMP returned a duplicate command response ID")
            if "error" in message:
                raise QEMUBackendError("QMP command returned an error")
            result = message.get("return")
            if not isinstance(result, dict):
                raise QEMUBackendError("QMP command returned a malformed response")
            responses[identifier] = result
    expected_ids = {item["id"] for item in _QMP_COMMANDS}
    if not greeting_seen or responses.keys() != expected_ids:
        raise QEMUBackendError("QMP transcript is missing its greeting or command responses")
    status = responses["antness-status"].get("status")
    if not isinstance(status, str) or status != "prelaunch":
        raise QEMUBackendError("QEMU guest did not remain in prelaunch state")
    return status
