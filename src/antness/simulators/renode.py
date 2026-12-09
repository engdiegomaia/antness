"""Pinned Renode profile for a bounded STM32F4 Cortex-M4 core simulation."""

from __future__ import annotations

import hashlib
import importlib.resources
import json
import os
import re
from contextlib import ExitStack
from pathlib import Path
from typing import Literal

from antness.core.models import ContractModel
from antness.runtime.process import ProcessExecutor, ProcessRequest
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

_PROFILE_NAME = "stm32f4-discovery-core-v1"
_PROFILE_RESOURCE = f"profiles/{_PROFILE_NAME}.json"
_PLATFORM_RESOURCE = f"profiles/{_PROFILE_NAME}.repl"
_RENODE_VERSION = "1.17.1"
_SCENARIO_ID = "renode.stm32f4-core-run.v1"
_VIRTUAL_TIME_SECONDS = "0.001"
_MAX_TIMEOUT_SECONDS = 15
_MAX_OUTPUT_BYTES = 8192
_RENODE_VERSION_PATTERN = re.compile(r"Renode, version ([0-9]+\.[0-9]+\.[0-9]+)(?:\.[0-9]+)?")
_MODEL_READY_MARKER = "ANTNESS_RENODE_MODEL_READY"
_RUN_COMPLETE_MARKER = "ANTNESS_RENODE_RUN_COMPLETE"


class _RenodeProfile(ContractModel):
    """Strict versioned metadata for the one bundled Renode core model."""

    profile_version: Literal["1"]
    simulator_version: Literal["1.17.1"]
    source_revision: Literal["v1.17.1"]
    model_id: Literal["stm32f4-discovery-core-v1"]
    platform_description: Literal["stm32f4-discovery-core-v1.repl"]
    scenario_id: Literal["renode.stm32f4-core-run.v1"]
    virtual_time_seconds: Literal["0.001"]


class RenodeBackendError(RuntimeError):
    """Renode could not provide validated evidence for the fixed core profile."""


class RenodeBackend:
    """Run one pinned, CPU-halted STM32F4 core profile without firmware or networking."""

    def __init__(
        self,
        executable: Path,
        identity: SimulatorIdentity,
        executable_sha256: str,
        profile: _RenodeProfile,
        profile_sha256: str,
        executor: ProcessExecutor,
    ) -> None:
        self._executable = executable
        self._identity = identity
        self._executable_sha256 = executable_sha256
        self._profile = profile
        self._profile_sha256 = profile_sha256
        self._executor = executor
        self._capabilities = SimulatorCapabilities(
            simulator=identity,
            machine_models=(profile.model_id,),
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
    ) -> RenodeBackend:
        """Check an explicit Renode executable and require the profile's exact release."""
        if not isinstance(executable, Path) or not executable.is_absolute():
            raise TypeError("Renode executable must be an explicit absolute pathlib.Path")
        resolved = executable.resolve(strict=True)
        if not resolved.is_file() or not os.access(resolved, os.X_OK):
            raise RenodeBackendError("Renode executable must be a readable executable file")
        if resolved.name not in {"renode", "renode.exe"}:
            raise RenodeBackendError("only an explicit Renode executable is supported")

        executable_sha256 = _sha256_file(resolved)
        process_executor = executor or ProcessExecutor()
        version_result = process_executor.execute(
            ProcessRequest(
                argv=(str(resolved), "-v"),
                cwd=Path.cwd(),
                timeout_seconds=5,
                max_output_bytes=4096,
                inherit_environment=False,
            )
        )
        version_text = (version_result.stdout + version_result.stderr).strip()
        version_match = _RENODE_VERSION_PATTERN.search(version_text)
        if not version_result.ok or version_match is None:
            raise RenodeBackendError("could not determine the explicit Renode executable version")
        if version_match.group(1) != _RENODE_VERSION:
            raise RenodeBackendError(
                f"Renode {_RENODE_VERSION} is required by the bundled model profile"
            )
        if _sha256_file(resolved) != executable_sha256:
            raise RenodeBackendError("Renode executable changed during capability discovery")

        profile, profile_sha256 = _load_profile()
        return cls(
            executable=resolved,
            identity=SimulatorIdentity(simulator_id="renode", version=version_match.group(1)),
            executable_sha256=executable_sha256,
            profile=profile,
            profile_sha256=profile_sha256,
            executor=process_executor,
        )

    @property
    def capabilities(self) -> SimulatorCapabilities:
        """Return the single pinned model profile supported by this backend."""
        return self._capabilities

    def run(self, request: SimulationRequest) -> SimulationExecution:
        """Advance 1 ms of virtual time with the modeled CPU held and no firmware loaded."""
        validate_simulation_request(self.capabilities, request)
        if request.scenario_id != self._profile.scenario_id:
            raise RenodeBackendError(f"only scenario {self._profile.scenario_id!r} is supported")
        if request.scenario_sha256 != renode_model_scenario_sha256():
            raise RenodeBackendError("scenario digest does not match the pinned Renode profile")
        if _sha256_file(self._executable) != self._executable_sha256:
            raise RenodeBackendError("Renode executable changed after capability discovery")

        with ExitStack() as stack:
            profile, profile_sha256 = _load_profile()
            if profile != self._profile or profile_sha256 != self._profile_sha256:
                raise RenodeBackendError("bundled Renode model profile changed after discovery")
            platform_resource = importlib.resources.files(__package__).joinpath(
                self._profile.platform_description
            )
            platform_path = stack.enter_context(importlib.resources.as_file(platform_resource))
            process_result = self._executor.execute(
                ProcessRequest(
                    argv=_renode_argv(self._executable, platform_path.name),
                    cwd=platform_path.parent,
                    timeout_seconds=request.timeout_seconds,
                    max_output_bytes=request.max_output_bytes,
                    inherit_environment=False,
                )
            )
        if not process_result.ok:
            raise RenodeBackendError(
                f"Renode model run failed with exit code {process_result.exit_code}"
            )
        if process_result.stdout_truncated or process_result.stderr_truncated:
            raise RenodeBackendError("Renode output exceeded the capture limit")
        output = process_result.stdout + process_result.stderr
        if _MODEL_READY_MARKER not in output or _RUN_COMPLETE_MARKER not in output:
            raise RenodeBackendError(
                "Renode did not report successful model initialization and run"
            )
        if _sha256_file(self._executable) != self._executable_sha256:
            raise RenodeBackendError("Renode executable changed during simulation")

        evidence_id = "renode." + hashlib.sha256(request.run_id.encode("utf-8")).hexdigest()[:32]
        result = SimulationRunResult(
            run_id=request.run_id,
            simulator=self._identity,
            machine_model=self._profile.model_id,
            scenario_sha256=request.scenario_sha256,
            status="passed",
            duration_ms=process_result.duration_ms,
            evidence_id=evidence_id,
        )
        evidence = SimulationEvidence(
            evidence_id=evidence_id,
            run_id=request.run_id,
            simulator=self._identity,
            machine_model=self._profile.model_id,
            scenario_id=self._profile.scenario_id,
            scenario_sha256=request.scenario_sha256,
            status="passed",
            duration_ms=process_result.duration_ms,
            observations=(
                SimulationObservation(
                    sequence=0,
                    at_ms=process_result.duration_ms,
                    channel="event",
                    value=(
                        "STM32F4 Cortex-M4 core profile initialized and advanced 1 ms of virtual "
                        "time with the CPU halted; no firmware or board peripherals were exercised"
                    ),
                ),
            ),
        )
        return validate_simulation_execution(
            request,
            SimulationExecution(result=result, evidence=evidence),
        )


def renode_model_scenario_sha256() -> str:
    """Return the digest bound to the bundled profile and fixed virtual-time scenario."""
    _, profile_sha256 = _load_profile()
    scenario = {
        "profile_sha256": profile_sha256,
        "scenario_id": _SCENARIO_ID,
        "virtual_time_seconds": _VIRTUAL_TIME_SECONDS,
        "firmware": None,
        "cpu_execution": "halted",
    }
    encoded = json.dumps(scenario, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_profile() -> tuple[_RenodeProfile, str]:
    package = importlib.resources.files(__package__)
    profile_resource = package.joinpath(_PROFILE_RESOURCE)
    platform_resource = package.joinpath(_PLATFORM_RESOURCE)
    with profile_resource.open("rb") as source:
        profile_bytes = source.read(4097)
    with platform_resource.open("rb") as source:
        platform_bytes = source.read(4097)
    if len(profile_bytes) > 4096 or len(platform_bytes) > 4096:
        raise RenodeBackendError("bundled Renode model profile exceeds its size limit")
    try:
        profile = _RenodeProfile.model_validate_json(profile_bytes)
    except ValueError as error:
        raise RenodeBackendError("bundled Renode model profile is invalid") from error
    if profile.platform_description != _PROFILE_NAME + ".repl":
        raise RenodeBackendError("bundled Renode platform resource does not match its profile")
    profile_hash = hashlib.sha256(profile_bytes + b"\x00" + platform_bytes).hexdigest()
    return profile, profile_hash


def _renode_argv(executable: Path, platform_name: str) -> tuple[str, ...]:
    commands = (
        'mach create "antness_hil03_stm32f4"',
        f"machine LoadPlatformDescription @{platform_name}",
        "cpu IsHalted true",
        f'log "{_MODEL_READY_MARKER}"',
        f'emulation RunFor "{_VIRTUAL_TIME_SECONDS}"',
        f'log "{_RUN_COMPLETE_MARKER}"',
        "quit",
    )
    argv = [str(executable), "--console", "--disable-gui", "--hide-analyzers", "-p"]
    for command in commands:
        argv.extend(("-e", command))
    return tuple(argv)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
