"""Host tests for the pinned Renode STM32F4 core profile."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessResult, ProcessStatus
from antness.simulation import SimulationRequest
from antness.simulators import (
    RenodeBackend,
    RenodeBackendError,
    renode_model_scenario_sha256,
)
from antness.simulators.renode import _MODEL_READY_MARKER, _RUN_COMPLETE_MARKER


class _FakeExecutor:
    def __init__(self, *, version: str = "1.17.1") -> None:
        self.requests: list[ProcessRequest] = []
        self.version = version
        self.replace_executable_after_version = False
        self.omit_run_complete_marker = False

    def execute(self, request: ProcessRequest) -> ProcessResult:
        self.requests.append(request)
        if request.argv[-1] == "-v":
            stdout = f"Renode, version {self.version}\n"
            if self.replace_executable_after_version:
                Path(request.argv[0]).write_bytes(b"replacement Renode executable")
        else:
            stdout = f"{_MODEL_READY_MARKER}\n"
            if not self.omit_run_complete_marker:
                stdout += f"{_RUN_COMPLETE_MARKER}\n"
        return ProcessResult(
            argv=tuple(request.argv),
            status=ProcessStatus.SUCCESS,
            returncode=0,
            exit_code=0,
            stdout=stdout,
            stderr="",
            duration_ms=12,
        )


def _backend(tmp_path: Path) -> tuple[RenodeBackend, _FakeExecutor]:
    executable = tmp_path / "renode"
    executable.write_bytes(b"fixed fake Renode executable")
    executable.chmod(0o700)
    fake = _FakeExecutor()
    backend = RenodeBackend.discover(executable, executor=cast(ProcessExecutor, fake))
    return backend, fake


def _request(backend: RenodeBackend) -> SimulationRequest:
    return SimulationRequest(
        run_id="hil03-stm32f4-core",
        simulator=backend.capabilities.simulator,
        machine_model="stm32f4-discovery-core-v1",
        scenario_id="renode.stm32f4-core-run.v1",
        scenario_sha256=renode_model_scenario_sha256(),
        timeout_seconds=10,
        max_output_bytes=4096,
        observations=("event",),
    )


def test_renode_discovery_requires_exact_versioned_profile(tmp_path: Path) -> None:
    backend, fake = _backend(tmp_path)

    assert backend.capabilities.simulator.simulator_id == "renode"
    assert backend.capabilities.simulator.version == "1.17.1"
    assert backend.capabilities.machine_models == ("stm32f4-discovery-core-v1",)
    assert fake.requests[0].argv[1:] == ("-v",)


def test_renode_discovery_rejects_other_versions(tmp_path: Path) -> None:
    executable = tmp_path / "renode"
    executable.write_bytes(b"fake Renode")
    executable.chmod(0o700)
    fake = _FakeExecutor(version="1.17.0")

    with pytest.raises(RenodeBackendError, match="1.17.1 is required"):
        RenodeBackend.discover(executable, executor=cast(ProcessExecutor, fake))


def test_renode_discovery_rejects_executable_replacement(tmp_path: Path) -> None:
    executable = tmp_path / "renode"
    executable.write_bytes(b"original fake Renode")
    executable.chmod(0o700)
    fake = _FakeExecutor()
    fake.replace_executable_after_version = True

    with pytest.raises(RenodeBackendError, match="changed during capability discovery"):
        RenodeBackend.discover(executable, executor=cast(ProcessExecutor, fake))


def test_renode_run_uses_only_bundled_core_profile_and_binds_evidence(
    tmp_path: Path,
) -> None:
    backend, fake = _backend(tmp_path)

    execution = backend.run(_request(backend))

    assert execution.result.status == "passed"
    assert execution.result.scenario_sha256 == renode_model_scenario_sha256()
    assert execution.evidence.machine_model == "stm32f4-discovery-core-v1"
    assert "advanced 1 ms of virtual time" in execution.evidence.observations[0].value
    assert "no firmware or board peripherals" in execution.evidence.observations[0].value
    request = fake.requests[-1]
    assert request.argv[1:5] == (
        "--console",
        "--disable-gui",
        "--hide-analyzers",
        "-p",
    )
    commands = [
        request.argv[index + 1] for index, value in enumerate(request.argv[:-1]) if value == "-e"
    ]
    assert commands[1].startswith("machine LoadPlatformDescription @")
    assert "cpu IsHalted true" in commands
    assert 'emulation RunFor "0.001"' in commands
    assert commands[-1] == "quit"
    assert not any("LoadELF" in command or "https://" in command for command in commands)
    assert request.stdin_data is None
    assert request.timeout_seconds == 10
    assert request.max_output_bytes == 4096


def test_renode_run_rejects_missing_completion_marker(tmp_path: Path) -> None:
    backend, fake = _backend(tmp_path)
    fake.omit_run_complete_marker = True

    with pytest.raises(RenodeBackendError, match="successful model initialization and run"):
        backend.run(_request(backend))


def test_renode_run_rejects_executable_replacement(tmp_path: Path) -> None:
    backend, fake = _backend(tmp_path)
    executable = Path(fake.requests[0].argv[0])
    executable.write_bytes(b"replacement after discovery")

    with pytest.raises(RenodeBackendError, match="changed after capability discovery"):
        backend.run(_request(backend))
