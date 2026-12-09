"""Host tests for the fixed-profile QEMU machine-initialization adapter."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessResult, ProcessStatus
from antness.simulation import SimulationRequest
from antness.simulators import QEMUBackend, QEMUBackendError, qemu_machine_scenario_sha256
from antness.simulators.qemu import _parse_qmp_transcript


class _FakeExecutor:
    def __init__(self) -> None:
        self.requests: list[ProcessRequest] = []
        self.replace_executable_after_version = False

    def execute(self, request: ProcessRequest) -> ProcessResult:
        self.requests.append(request)
        if request.argv[-1] == "--version":
            stdout = "QEMU emulator version 8.2.2 (test build)\n"
            if self.replace_executable_after_version:
                Path(request.argv[0]).write_bytes(b"replacement binary")
        elif request.argv[-2:] == ("-machine", "help"):
            stdout = "Supported machines are:\nq35  Standard PC\nmicrovm  Minimal VM\n"
        elif request.stdin_data is not None:
            stdout = (
                '{"QMP":{"version":{},"capabilities":[]}}\n'
                '{"return":{},"id":"antness-capabilities"}\n'
                '{"return":{"status":"prelaunch"},"id":"antness-status"}\n'
                '{"return":{},"id":"antness-quit"}\n'
            )
        else:
            stdout = ""
        return ProcessResult(
            argv=tuple(request.argv),
            status=ProcessStatus.SUCCESS,
            returncode=0,
            exit_code=0,
            stdout=stdout,
            stderr="",
            duration_ms=6,
        )


def _request(backend: QEMUBackend, model: str = "q35") -> SimulationRequest:
    return SimulationRequest(
        run_id=f"run.{model}",
        simulator=backend.capabilities.simulator,
        machine_model=model,
        scenario_id="qemu.machine-init.v1",
        scenario_sha256=qemu_machine_scenario_sha256(model),
        timeout_seconds=5,
        max_output_bytes=4096,
        observations=("event",),
    )


def _backend(tmp_path: Path) -> tuple[QEMUBackend, _FakeExecutor]:
    executable = tmp_path / "qemu-system-x86_64"
    executable.write_bytes(b"fixed fake qemu binary")
    executable.chmod(0o700)
    fake = _FakeExecutor()
    backend = QEMUBackend.discover(executable, executor=cast(ProcessExecutor, fake))
    return backend, fake


def test_qemu_discovery_exposes_only_fixed_supported_profiles(tmp_path: Path) -> None:
    backend, fake = _backend(tmp_path)

    assert backend.capabilities.simulator.version == "8.2.2"
    assert backend.capabilities.machine_models == ("q35", "microvm")
    assert backend.capabilities.observation_channels == ("event",)
    assert [request.argv[1:] for request in fake.requests] == [
        ("--version",),
        ("-machine", "help"),
    ]


def test_qemu_discovery_rejects_executable_replacement_between_probes(tmp_path: Path) -> None:
    executable = tmp_path / "qemu-system-x86_64"
    executable.write_bytes(b"original fake qemu binary")
    executable.chmod(0o700)
    fake = _FakeExecutor()
    fake.replace_executable_after_version = True

    with pytest.raises(QEMUBackendError, match="changed during capability discovery"):
        QEMUBackend.discover(executable, executor=cast(ProcessExecutor, fake))
    assert len(fake.requests) == 1


def test_qemu_run_uses_only_fixed_paused_networkless_machine_arguments(
    tmp_path: Path,
) -> None:
    backend, fake = _backend(tmp_path)

    execution = backend.run(_request(backend))

    invocation = fake.requests[-1]
    assert invocation.argv[1:] == (
        "-no-user-config",
        "-machine",
        "q35,accel=tcg",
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
    )
    assert invocation.stdin_data is not None
    assert b"qmp_capabilities" in invocation.stdin_data
    assert b"query-status" in invocation.stdin_data
    assert b"quit" in invocation.stdin_data
    assert "-kernel" not in invocation.argv
    assert "-drive" not in invocation.argv
    assert "-nic" not in invocation.argv
    assert execution.result.status == "passed"
    assert execution.evidence.observations[0].value.endswith("guest remained paused")


def test_qemu_rejects_unknown_scenario_and_changed_executable(
    tmp_path: Path,
) -> None:
    backend, _fake = _backend(tmp_path)
    request = _request(backend)
    with pytest.raises(QEMUBackendError, match="only scenario"):
        backend.run(request.model_copy(update={"scenario_id": "arbitrary"}))

    executable = tmp_path / "qemu-system-x86_64"
    executable.write_bytes(b"changed binary")
    with pytest.raises(QEMUBackendError, match="changed after capability discovery"):
        backend.run(request)


def test_qemu_scenario_digest_rejects_non_allowlisted_models() -> None:
    with pytest.raises(ValueError, match="q35 or microvm"):
        qemu_machine_scenario_sha256("pc-q35-noble")


def test_qmp_transcript_rejects_duplicate_contradictory_status_responses() -> None:
    transcript = (
        '{"QMP":{"version":{},"capabilities":[]}}\n'
        '{"return":{},"id":"antness-capabilities"}\n'
        '{"return":{"status":"running"},"id":"antness-status"}\n'
        '{"return":{"status":"prelaunch"},"id":"antness-status"}\n'
        '{"return":{},"id":"antness-quit"}\n'
    )

    with pytest.raises(QEMUBackendError, match="duplicate command response ID"):
        _parse_qmp_transcript(transcript)
