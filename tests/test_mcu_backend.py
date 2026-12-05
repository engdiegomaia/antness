"""Host-only contract tests for the legacy MCU-tools backend adapter."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest

from antness.core.models import (
    OperationRequest,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
)
from antness.platforms import (
    BackendSelectionError,
    LegacyMCUBackend,
    PlatformOperation,
    UnsupportedPlatformOperationError,
    dispatch_backend,
)
from antness.platforms.mcu import _shared_tool_runtime
from antness.runtime.process import (
    ProcessExecutor,
    ProcessRequest,
    ProcessResult,
    ProcessStatus,
)

NOW = datetime(2026, 12, 4, tzinfo=UTC)


class FakeExecutor:
    def __init__(self, result: dict[str, object], *, status: ProcessStatus = ProcessStatus.SUCCESS) -> None:
        self.result = result
        self.status = status
        self.requests: list[ProcessRequest] = []

    def execute(self, request: ProcessRequest) -> ProcessResult:
        self.requests.append(request)
        status = self.result.get("status")
        exit_code = {"ok": 0, "confirmation_required": 3, "blocked": 4}.get(status, 1)
        process_status = ProcessStatus.SUCCESS if exit_code == 0 else ProcessStatus.FAILED
        return ProcessResult(
            argv=tuple(request.argv),
            status=self.status if self.status is not ProcessStatus.SUCCESS else process_status,
            returncode=exit_code,
            exit_code=exit_code,
            stdout=json.dumps(self.result),
            stderr="",
            duration_ms=23,
            process_termination_confirmed=True,
            side_effect_state="completed",
        )


def request(
    operation: PlatformOperation = PlatformOperation.DETECT,
    *,
    parameters: dict[str, object] | None = None,
    target: TargetIdentity | None = None,
    backend: str | None = "mcu.tools",
) -> OperationRequest:
    return OperationRequest(
        operation_id="op-mcu-adapter",
        operation=operation.value,
        parameters=parameters or {},
        target=target,
        backend=backend,
        requesting_principal="test:adapter",
        correlation_id="corr-mcu-adapter",
        created_at=NOW,
    )


def legacy_result(status: str = "ok", **values: object) -> dict[str, object]:
    return {
        "status": status,
        "action": values.pop("action", "detect"),
        "summary": "fixture result",
        "validated_on": "host",
        "details": {"evidence": ["fixture"]},
        **values,
    }


def test_artifact_listing_uses_an_explicit_argv_and_preserves_structured_result(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(host_fixture)\n", encoding="utf-8")
    executor = FakeExecutor(legacy_result(backend="cmake"))
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(
        backend,
        request(PlatformOperation.ARTIFACTS, parameters={"backend": "cmake"}),
    )

    assert result.status is OperationStatus.SUCCESS
    assert result.backend == "mcu.tools"
    assert result.risk is RiskLevel.R0
    assert result.validated_on is ValidationEnvironment.HOST
    assert result.details["backend"] == "cmake"
    assert len(executor.requests) == 1
    argv = executor.requests[0].argv
    assert argv[1].endswith("mcu/tools/build/scripts/build_cli.py")
    assert argv[2:] == (
        "artifacts",
        "--backend",
        "cmake",
        "--timeout",
        "60",
        "--workspace",
        str(tmp_path),
        "--json",
    )


def test_real_read_only_detection_preserves_legacy_status_and_backend(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(host_fixture)\n", encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "mcu/tools/build/scripts/build_cli.py"
    legacy = ProcessExecutor().execute(
        ProcessRequest(
            argv=(
                sys.executable,
                str(script),
                "detect",
                "--backend",
                "cmake",
                "--workspace",
                str(tmp_path),
                "--json",
            ),
            cwd=tmp_path,
        )
    )
    assert legacy.status is ProcessStatus.SUCCESS
    legacy_payload = json.loads(legacy.stdout)

    adapter = LegacyMCUBackend(tmp_path)
    result = dispatch_backend(
        adapter,
        request(PlatformOperation.DETECT, parameters={"backend": "cmake"}),
    )

    assert result.status is OperationStatus.SUCCESS
    assert result.details["backend"] == legacy_payload["backend"] == "cmake"
    assert result.details["candidates"] == ("cmake",)
    assert result.details["evidence"] == ("CMakeLists.txt build entrypoint",)


def test_detect_reports_no_build_markers_without_invoking_legacy_tool(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(backend, request(PlatformOperation.DETECT))

    assert result.status is OperationStatus.UNAVAILABLE
    assert result.errors[0].code.value == "unsupported"
    assert result.details["build_detection"]["candidates"] == ()
    assert executor.requests == []


def test_mixed_project_detection_requires_selection_before_build(tmp_path: Path) -> None:
    (tmp_path / "west.yml").write_text("manifest:\n", encoding="utf-8")
    (tmp_path / "sdkconfig").write_text("CONFIG_IDF_TARGET=esp32\n", encoding="utf-8")
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(backend, request(PlatformOperation.BUILD))

    assert result.status is OperationStatus.DENIED
    assert "multiple MCU build systems" in result.errors[0].message
    assert result.details["build_detection"]["candidates"] == ("idf", "west")
    assert executor.requests == []


def test_explicit_zephyr_selection_in_mixed_project_is_bound_to_evidence(tmp_path: Path) -> None:
    (tmp_path / "west.yml").write_text("manifest:\n", encoding="utf-8")
    (tmp_path / "sdkconfig").write_text("CONFIG_IDF_TARGET=esp32\n", encoding="utf-8")
    executor = FakeExecutor(legacy_result(backend="west", action="build"))
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(
        backend,
        request(PlatformOperation.BUILD, parameters={"backend": "zephyr", "board": "fixture"}),
    )

    assert result.status is OperationStatus.SUCCESS
    assert result.details["build_detection"]["backend"] == "west"
    assert result.details["build_detection"]["ambiguous"] is True
    assert "--backend" in executor.requests[0].argv
    assert executor.requests[0].argv[executor.requests[0].argv.index("--backend") + 1] == "west"


def test_project_stm32_alias_is_normalized_before_legacy_cli_dispatch(tmp_path: Path) -> None:
    (tmp_path / "board.ioc").write_text("# fixture\n", encoding="utf-8")
    (tmp_path / "CMakeLists.txt").write_text("project(stm32_fixture)\n", encoding="utf-8")
    config = tmp_path / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
        json.dumps({"build": {"backend": "stm32"}}), encoding="utf-8"
    )
    executor = FakeExecutor(legacy_result(backend="cmake", action="build"))
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(backend, request(PlatformOperation.BUILD))

    assert result.status is OperationStatus.SUCCESS
    assert result.details["build_detection"]["project_families"] == ("stm32",)
    assert result.details["build_detection"]["backend"] == "cmake"
    argv = executor.requests[0].argv
    assert argv[argv.index("--backend") + 1] == "cmake"


def test_framework_alias_without_its_marker_fails_before_legacy_cli_dispatch(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(generic)\n", encoding="utf-8")
    config = tmp_path / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
        json.dumps({"build": {"backend": "freertos"}}), encoding="utf-8"
    )
    executor = FakeExecutor(legacy_result(backend="cmake", action="build"))
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(backend, request(PlatformOperation.BUILD))

    assert result.status is OperationStatus.DENIED
    assert "no matching workspace evidence" in result.errors[0].message
    assert executor.requests == []


def test_parameter_validation_fails_before_any_subprocess(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(
        backend,
        request(PlatformOperation.BUILD, parameters={"shell": "west flash"}),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert executor.requests == []


def test_adapter_rejects_a_different_sdk_backend_binding(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    with pytest.raises(BackendSelectionError):
        dispatch_backend(backend, request(backend="other.backend"))

    assert executor.requests == []


def test_probe_operation_requires_explicit_target_and_probe_identity(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(target_id="board-test", kind="board", model="STM32H743ZI")

    missing_serial = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            target=target,
            parameters={"backend": "jlink", "device": "STM32H743ZI"},
        ),
    )
    missing_target = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            parameters={"backend": "jlink", "device": "STM32H743ZI", "serial": "probe-42"},
        ),
    )

    assert missing_serial.status is OperationStatus.DENIED
    assert missing_target.status is OperationStatus.DENIED
    assert executor.requests == []


def test_probe_operation_rejects_conflicting_target_id_and_probe_serial(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(
        target_id="logical-board-id",
        kind="board",
        model="STM32H743ZI",
        serial_number="actual-probe-serial",
    )

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            target=target,
            parameters={
                "backend": "jlink",
                "device": target.model,
                "serial": "logical-board-id",
            },
        ),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "target_mismatch"
    assert executor.requests == []


def test_debug_action_unsupported_by_selected_adapter_fails_before_executor(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(target_id="probe-test", kind="probe", model="STM32H743ZI")

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_REGISTERS,
            target=target,
            parameters={"backend": "probe-rs", "device": target.model, "serial": "probe-test"},
        ),
    )

    assert result.status is OperationStatus.UNAVAILABLE
    assert result.errors[0].code.value == "unsupported"
    assert "does not support action 'regs'" in result.errors[0].message
    assert executor.requests == []


def test_debug_action_unknown_explicit_adapter_fails_before_executor(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(target_id="probe-test", kind="probe", model="STM32H743ZI")

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            target=target,
            parameters={"backend": "unregistered", "device": target.model, "serial": "probe-test"},
        ),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert "unknown debug adapter" in result.errors[0].message
    assert executor.requests == []


def test_debug_action_requires_explicit_backend_before_executor(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(target_id="probe-test", kind="probe", model="STM32H743ZI")

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            target=target,
            parameters={"device": target.model, "serial": "probe-test"},
        ),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert "explicit registered backend" in result.errors[0].message
    assert executor.requests == []


def test_openocd_target_action_fails_closed_for_project_controlled_tcl(tmp_path: Path) -> None:
    ant_dir = tmp_path / ".antness"
    ant_dir.mkdir()
    (ant_dir / "project.json").write_text(
        json.dumps(
            {
                "probe": {
                    "backend": "openocd",
                    "openocd_interface": "interface/cmsis-dap.cfg",
                    "openocd_target": "target/stm32h7x.cfg",
                }
            }
        ),
        encoding="utf-8",
    )
    executor = FakeExecutor(legacy_result())
    class Authorizer:
        calls = 0

        def authorize(self, _request: OperationRequest) -> bool:
            self.calls += 1
            return True

    authorizer = Authorizer()
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=authorizer,
    )
    target = TargetIdentity(target_id="probe-test", kind="probe", model="STM32H743ZI")

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            target=target,
            parameters={"backend": "openocd", "device": target.model, "serial": "probe-test"},
        ),
    )

    assert result.status is OperationStatus.UNAVAILABLE
    assert result.errors[0].code.value == "unsupported"
    assert "does not support action 'info'" in result.errors[0].message
    assert authorizer.calls == 0
    assert executor.requests == []


@pytest.mark.parametrize(
    "address",
    ["0x2000\nreset", "0x2000;erase", "0x2000} reset", "9" * 5000],
)
def test_debug_memory_rejects_command_syntax_before_authorization_or_executor(
    tmp_path: Path, address: str
) -> None:
    class Authorizer:
        calls = 0

        def authorize(self, _request: OperationRequest) -> bool:
            self.calls += 1
            return True

    authorizer = Authorizer()
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=authorizer,
    )
    target = TargetIdentity(target_id="probe-test", kind="probe", model="STM32H743ZI")

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_MEMORY,
            target=target,
            parameters={
                "backend": "jlink",
                "device": target.model,
                "serial": "probe-test",
                "address": address,
                "length": 16,
            },
        ),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert authorizer.calls == 0
    assert executor.requests == []


def test_debug_memory_rejects_oversized_length_before_authorization_or_executor(
    tmp_path: Path,
) -> None:
    class Authorizer:
        calls = 0

        def authorize(self, _request: OperationRequest) -> bool:
            self.calls += 1
            return True

    authorizer = Authorizer()
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=authorizer,
    )
    target = TargetIdentity(target_id="probe-test", kind="probe", model="STM32H743ZI")

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_MEMORY,
            target=target,
            parameters={
                "backend": "jlink",
                "device": target.model,
                "serial": "probe-test",
                "address": "0x20000000",
                "length": 1024 * 1024 + 1,
            },
        ),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert authorizer.calls == 0
    assert executor.requests == []


def test_supported_debug_action_uses_guarded_probe_cli_after_authorization(tmp_path: Path) -> None:
    class Authorizer:
        def authorize(self, _request: OperationRequest) -> bool:
            return True

    executor = FakeExecutor(legacy_result(backend="probe-rs", action="info"))
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=Authorizer(),
    )
    target = TargetIdentity(
        target_id="probe-test",
        kind="probe",
        model="STM32H743ZI",
        serial_number="probe-test",
    )

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_INFO,
            target=target,
            parameters={
                "backend": "probe-rs",
                "device": target.model,
                "serial": "probe-test",
            },
        ),
    )

    assert result.status is OperationStatus.SUCCESS
    assert len(executor.requests) == 1
    argv = executor.requests[0].argv
    assert argv[1].endswith("mcu/tools/probe/scripts/probe_cli.py")
    assert argv[2] == "info"
    assert argv[argv.index("--backend") + 1] == "probe-rs"
    assert argv[argv.index("--device") + 1] == target.model
    assert argv[argv.index("--serial") + 1] == "probe-test"


def test_flash_is_unavailable_without_a_sealed_artifact_transport(tmp_path: Path) -> None:
    artifact = tmp_path / "build" / "fw.hex"
    artifact.parent.mkdir()
    artifact.write_bytes(b"unprogrammed fixture artifact")
    executor = FakeExecutor(
        legacy_result(
            "confirmation_required",
            risk="high",
            details={
                "confirm_token": "fixture-token",
                "what_is_at_stake": ["fixture only; no probe command ran"],
            },
            validated_on="host",
        )
    )
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(target_id="probe-42", kind="probe", model="STM32H743ZI")

    flash_request = request(
        PlatformOperation.DEBUG_FLASH,
        target=target,
        parameters={"device": "STM32H743ZI", "serial": "probe-42", "file": "build/fw.hex"},
    )
    result = backend.execute(flash_request)

    assert result.status is OperationStatus.UNAVAILABLE
    assert result.risk is RiskLevel.R3
    assert result.errors[0].code.value == "unsupported"
    assert result.validated_on is ValidationEnvironment.HOST
    assert "sealed artifact" in result.errors[0].message
    assert executor.requests == []
    assert PlatformOperation.DEBUG_FLASH not in backend.descriptor.operations
    with pytest.raises(UnsupportedPlatformOperationError):
        dispatch_backend(backend, flash_request)


def test_serial_send_fails_closed_without_trusted_authorizer(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(
        target_id="usb-serial-fixture",
        kind="board",
        model="fixture-board",
        serial_number="/dev/serial/by-id/usb-serial-fixture",
    )

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.SERIAL_SEND,
            target=target,
            parameters={
                "port": "/dev/serial/by-id/usb-serial-fixture",
                "data": "status\\n",
            },
        ),
    )

    assert result.status is OperationStatus.PENDING
    assert result.risk is RiskLevel.R3
    assert result.errors[0].code.value == "approval_required"
    assert executor.requests == []


@pytest.mark.parametrize(
    ("operation", "parameters"),
    [
        (PlatformOperation.SERIAL_CAPTURE, {"port": "/dev/ttyUSB0"}),
        (PlatformOperation.SERIAL_SEND, {"port": "/dev/serial/by-id/usb-serial-fixture"}),
        (
            PlatformOperation.SERIAL_WAIT,
            {"port": "/dev/serial/by-id/usb-serial-fixture", "pattern": "a.*a.*a.*a.*z"},
        ),
        (
            PlatformOperation.SERIAL_SEND,
            {"port": "/dev/serial/by-id/usb-serial-fixture", "data": "x" * 4097},
        ),
        (
            PlatformOperation.SERIAL_CAPTURE,
            {"port": "/dev/serial/by-id/usb-serial-fixture", "baud": 4_000_001},
        ),
        (
            PlatformOperation.SERIAL_CAPTURE,
            {"port": "/dev/serial/by-id/usb-serial-fixture", "duration": 61.0},
        ),
    ],
)
def test_invalid_serial_contract_fails_before_authorizer_or_executor(
    tmp_path: Path,
    operation: PlatformOperation,
    parameters: dict[str, object],
) -> None:
    class Authorizer:
        calls = 0

        def authorize(self, _request: OperationRequest) -> bool:
            self.calls += 1
            return True

    authorizer = Authorizer()
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=authorizer,
    )
    target = TargetIdentity(
        target_id="serial-board",
        kind="board",
        model="fixture-board",
        serial_number="/dev/serial/by-id/usb-serial-fixture",
    )
    operation_parameters = {**parameters, "baud": parameters.get("baud", 115200)}

    result = dispatch_backend(backend, request(operation, target=target, parameters=operation_parameters))

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value in {"invalid_request", "target_mismatch"}
    assert authorizer.calls == 0
    assert executor.requests == []


def test_caller_cannot_supply_legacy_confirmation_token(tmp_path: Path) -> None:
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    target = TargetIdentity(
        target_id="probe-42",
        kind="probe",
        model="STM32H743ZI",
    )

    result = dispatch_backend(
        backend,
        request(
            PlatformOperation.DEBUG_RESET,
            target=target,
            parameters={
                "backend": "jlink",
                "device": "STM32H743ZI",
                "serial": "probe-42",
                "confirm": "user-supplied-token",
            },
        ),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert executor.requests == []


def test_authorized_serial_send_uses_exact_request_and_dispatches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    relative_database = "serial-approval-sdk-relative-test.sqlite3"
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", relative_database)

    config = tmp_path / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
        json.dumps({"serial": {"baud": 230400}}), encoding="utf-8"
    )

    class Authorizer:
        def __init__(self) -> None:
            self.requests: list[OperationRequest] = []

        def authorize(self, operation: OperationRequest) -> bool:
            self.requests.append(operation)
            return operation.operation == PlatformOperation.SERIAL_SEND.value

    executor = FakeExecutor(legacy_result())
    authorizer = Authorizer()
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=authorizer,
    )
    operation = request(
        PlatformOperation.SERIAL_SEND,
        target=TargetIdentity(
                target_id="usb-serial-fixture",
            kind="board",
            model="fixture-board",
                serial_number="/dev/serial/by-id/usb-serial-fixture",
        ),
        parameters={
            "port": "/dev/serial/by-id/usb-serial-fixture",
            "data": "status\\n",
        },
    )

    result = dispatch_backend(backend, operation)

    assert result.status is OperationStatus.SUCCESS
    assert len(authorizer.requests) == 1
    authorized = authorizer.requests[0]
    assert authorized.operation_id == operation.operation_id
    assert authorized.target == operation.target
    assert authorized.parameters["port"] == "/dev/serial/by-id/usb-serial-fixture"
    assert authorized.parameters["baud"] == 230400
    assert authorized.parameters["timeout"] == 30
    assert authorized.parameters["data"] == "status\\n"
    assert authorized.parameters["payload_sha256"] == hashlib.sha256(b"status\n").hexdigest()
    assert len(executor.requests) == 1
    argv = executor.requests[0].argv
    assert argv[argv.index("--baud") + 1] == "230400"
    assert argv[argv.index("--timeout") + 1] == "30"
    token = argv[argv.index("--confirm") + 1]
    runtime = _shared_tool_runtime()
    approval = runtime.serial_approval.serial_operation(
        "send",
        "/dev/serial/by-id/usb-serial-fixture",
        230400,
        b"status\n",
        30.0,
        None,
    )
    database_path = runtime.serial_approval.serial_approval_database_path(tmp_path)
    assert database_path == tmp_path / relative_database
    assert database_path.is_file()
    assert not (Path.cwd() / relative_database).exists()
    assert runtime.serial_approval.consume_serial_approval(
        token, approval, database_path=database_path
    )
    assert not runtime.serial_approval.consume_serial_approval(
        token, approval, database_path=database_path
    )


def test_serial_sdk_accepts_bounded_fractional_send_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(tmp_path / "serial-approvals.sqlite3"))

    class Authorizer:
        authorized_request: OperationRequest | None = None

        def authorize(self, operation: OperationRequest) -> bool:
            self.authorized_request = operation
            return True

    authorizer = Authorizer()
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=authorizer,
    )
    operation = request(
        PlatformOperation.SERIAL_SEND,
        target=TargetIdentity(
            target_id="fractional-serial-fixture",
            kind="board",
            model="fixture-board",
            serial_number="/dev/serial/by-id/fractional-serial-fixture",
        ),
        parameters={
            "port": "/dev/serial/by-id/fractional-serial-fixture",
            "data": "status\\n",
            "timeout": 0.25,
        },
    )

    result = dispatch_backend(backend, operation)

    assert result.status is OperationStatus.SUCCESS
    assert authorizer.authorized_request is not None
    assert authorizer.authorized_request.parameters["timeout"] == 0.25
    assert executor.requests[0].argv[executor.requests[0].argv.index("--timeout") + 1] == "0.25"


def test_platform_dispatch_passes_cancellation_to_legacy_process(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(host_fixture)\n", encoding="utf-8")
    executor = FakeExecutor(legacy_result(backend="cmake"))
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]
    cancellation = Event()

    result = dispatch_backend(
        backend,
        request(PlatformOperation.ARTIFACTS, parameters={"backend": "cmake"}),
        cancellation=cancellation,
    )

    assert result.status is OperationStatus.SUCCESS
    assert executor.requests[0].cancellation is cancellation


def test_pre_cancelled_operation_does_not_authorize_or_start_tool(tmp_path: Path) -> None:
    class Authorizer:
        def authorize(self, operation: OperationRequest) -> bool:
            raise AssertionError(f"pre-cancelled request must not authorize: {operation.operation}")

    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(
        tmp_path,
        executor=executor,  # type: ignore[arg-type]
        authorizer=Authorizer(),
    )
    cancellation = Event()
    cancellation.set()
    operation = request(PlatformOperation.DEBUG_RESET,
                        target=TargetIdentity(
                            target_id="probe-42", kind="probe", model="STM32H743ZI"
                        ),
                        parameters={
                            "backend": "jlink",
                            "device": "STM32H743ZI",
                            "serial": "probe-42",
                        })

    result = dispatch_backend(backend, operation, cancellation=cancellation)

    assert result.status is OperationStatus.CANCELLED
    assert result.details["side_effect_state"] == "not_started"
    assert executor.requests == []


def test_arbitrary_build_executable_is_not_an_allowed_parameter(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(tmp_path, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(
        backend,
        request(PlatformOperation.BUILD, parameters={"tool": "/tmp/untrusted-builder"}),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert executor.requests == []


@pytest.mark.parametrize("parameter", ["app", "build_dir"])
def test_build_paths_cannot_escape_workspace(tmp_path: Path, parameter: str) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "CMakeLists.txt").write_text("project(path_fixture)\n", encoding="utf-8")
    outside = tmp_path / "external"
    outside.mkdir()
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(workspace, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(
        backend,
        request(PlatformOperation.BUILD, parameters={parameter: str(outside)}),
    )

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert "escapes the selected workspace" in result.errors[0].message
    assert executor.requests == []


def test_external_app_directory_in_project_config_is_rejected(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    ant_dir = workspace / ".antness"
    ant_dir.mkdir(parents=True)
    (workspace / "CMakeLists.txt").write_text("project(config_fixture)\n", encoding="utf-8")
    external = tmp_path / "external-app"
    external.mkdir()
    (ant_dir / "project.json").write_text(
        json.dumps({"build": {"app_dir": str(external)}}), encoding="utf-8"
    )
    executor = FakeExecutor(legacy_result())
    backend = LegacyMCUBackend(workspace, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(backend, request(PlatformOperation.BUILD))

    assert result.status is OperationStatus.DENIED
    assert result.errors[0].code.value == "invalid_request"
    assert executor.requests == []


def test_build_artifact_is_hashed_and_confined_to_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "west.yml").write_text("manifest:\n", encoding="utf-8")
    artifact_file = workspace / "build" / "firmware.elf"
    artifact_file.parent.mkdir()
    content = b"host-only simulated build output"
    artifact_file.write_bytes(content)
    executor = FakeExecutor(
        legacy_result(
            action="build",
            details={
                "backend": "west",
                "artifacts": [
                    {
                        "path": "build/firmware.elf",
                        "absolute": str(artifact_file.resolve()),
                        "bytes": len(content),
                    }
                ],
            },
        )
    )
    backend = LegacyMCUBackend(workspace, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(
        backend,
        request(PlatformOperation.BUILD, parameters={"backend": "west", "board": "fixture"}),
    )

    assert len(result.artifacts) == 1
    assert result.artifacts[0].sha256 == hashlib.sha256(content).hexdigest()
    assert result.artifacts[0].path == "build/firmware.elf"
    assert result.artifacts[0].producing_operation_id == "op-mcu-adapter"


def test_artifact_symlink_is_not_registered(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "CMakeLists.txt").write_text("project(artifact_fixture)\n", encoding="utf-8")
    outside = tmp_path / "outside.elf"
    outside.write_bytes(b"outside project")
    artifact_dir = workspace / "build"
    artifact_dir.mkdir()
    (artifact_dir / "linked.elf").symlink_to(outside)
    executor = FakeExecutor(
        legacy_result(
            action="build",
            details={
                "backend": "cmake",
                "artifacts": [{"path": "build/linked.elf", "absolute": str(outside)}],
            },
        )
    )
    backend = LegacyMCUBackend(workspace, executor=executor)  # type: ignore[arg-type]

    result = dispatch_backend(backend, request(PlatformOperation.BUILD))

    assert result.artifacts == ()
    assert any("ignored unsafe or unavailable artifact" in warning for warning in result.warnings)
