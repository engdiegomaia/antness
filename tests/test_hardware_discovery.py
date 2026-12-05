"""Host-only contracts for configured and local device discovery."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from antness.core.models import TargetIdentity
from antness.hardware.discovery import (
    DeviceDiscoveryError,
    DiscoveredDevice,
    SerialPortDiscoveryProvider,
    discover_devices,
)
from antness.runtime.process import ProcessRequest, ProcessResult, ProcessStatus


def target(target_id: str) -> TargetIdentity:
    return TargetIdentity(target_id=target_id, kind="board", vendor="Example", model="Fixture")


class StaticProvider:
    name = "fixture"

    def __init__(self, devices: list[DiscoveredDevice]) -> None:
        self.devices = devices

    def discover(self) -> list[DiscoveredDevice]:
        return self.devices


class FakeExecutor:
    def __init__(self, payload: dict[str, Any], status: ProcessStatus = ProcessStatus.SUCCESS) -> None:
        self.payload = payload
        self.status = status
        self.requests: list[ProcessRequest] = []

    def execute(self, request: ProcessRequest) -> ProcessResult:
        self.requests.append(request)
        return ProcessResult(
            argv=tuple(request.argv),
            status=self.status,
            returncode=0 if self.status is ProcessStatus.SUCCESS else 1,
            exit_code=0 if self.status is ProcessStatus.SUCCESS else 1,
            stdout=json.dumps(self.payload),
            stderr="",
            duration_ms=2,
            process_termination_confirmed=True,
            side_effect_state="completed",
        )


def serial_device(locator: str, stable_id: str | None, source: str = "fixture") -> DiscoveredDevice:
    return DiscoveredDevice(
        transport="serial",
        stable_id=stable_id,
        locator=locator,
        description="USB UART adapter",
        state="available" if stable_id else "unstable_identity",
        source=source,
    )


def test_exact_local_stable_mapping_attaches_configured_target() -> None:
    configured = target("board-main")
    resource = serial_device("/dev/ttyUSB0", "/dev/serial/by-id/usb-fixture")

    result = discover_devices(
        configured_targets=(configured,),
        device_mappings={"board-main": {"stable_id": "/dev/serial/by-id/usb-fixture"}},
        providers=(StaticProvider([resource]),),
    )

    assert len(result.devices) == 1
    assert result.devices[0].target == configured
    assert result.devices[0].state == "available"
    assert result.devices[0].stable_id == "/dev/serial/by-id/usb-fixture"


def test_unstable_tty_node_never_guesses_a_configured_board() -> None:
    configured = target("board-main")
    resource = serial_device("/dev/ttyUSB0", None)

    result = discover_devices(configured_targets=(configured,), providers=(StaticProvider([resource]),))

    assert result.devices[0].target is None
    assert result.devices[0].state == "unstable_identity"
    configured_target = next(item for item in result.devices if item.target is not None)
    assert configured_target.state == "configured_unmapped"


def test_missing_mapping_remains_not_observed() -> None:
    result = discover_devices(
        configured_targets=(target("board-main"),),
        device_mappings={"board-main": {"port": "/dev/serial/by-id/missing"}},
        providers=(StaticProvider([]),),
    )

    assert result.devices[0].state == "not_observed"
    assert result.devices[0].target.target_id == "board-main"  # type: ignore[union-attr]


def test_duplicate_configured_mapping_is_ambiguous() -> None:
    result = discover_devices(
        configured_targets=(target("board-a"), target("board-b")),
        device_mappings={
            "board-a": {"stable_id": "/dev/serial/by-id/shared"},
            "board-b": {"stable_id": "/dev/serial/by-id/shared"},
        },
        providers=(StaticProvider([serial_device("/dev/ttyUSB0", "/dev/serial/by-id/shared")]),),
    )

    assert result.devices[0].state == "ambiguous"
    assert result.devices[0].target is None
    assert {item.target.target_id for item in result.devices[1:] if item.target} == {"board-a", "board-b"}
    assert all(item.state == "ambiguous" for item in result.devices)


def test_duplicate_observations_for_one_configured_locator_are_ambiguous() -> None:
    result = discover_devices(
        configured_targets=(target("board-main"),),
        device_mappings={"board-main": {"stable_id": "/dev/serial/by-id/duplicate"}},
        providers=(
            StaticProvider(
                [
                    serial_device("/dev/ttyUSB0", "/dev/serial/by-id/duplicate"),
                    serial_device("/dev/ttyUSB1", "/dev/serial/by-id/duplicate"),
                ]
            ),
        ),
    )

    observed = [device for device in result.devices if device.source == "fixture"]
    configured = [device for device in result.devices if device.source == "configuration"]
    assert len(observed) == 2
    assert all(device.state == "ambiguous" and device.target is None for device in observed)
    assert len(configured) == 1
    assert configured[0].state == "ambiguous"
    assert configured[0].target is not None


def test_duplicate_stable_ids_are_ambiguous_even_without_configured_targets() -> None:
    result = discover_devices(
        providers=(
            StaticProvider(
                [
                    serial_device("/dev/ttyUSB0", "/dev/serial/by-id/duplicate"),
                    serial_device("/dev/ttyUSB1", "/dev/serial/by-id/duplicate"),
                ]
            ),
        )
    )

    assert all(device.state == "ambiguous" for device in result.devices)


def test_unknown_local_mapping_target_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown target IDs"):
        discover_devices(device_mappings={"unknown": {"port": "COM3"}})


def test_direct_service_rejects_overlong_locator() -> None:
    with pytest.raises(ValueError, match="at most 1024 characters"):
        discover_devices(
            configured_targets=(target("board-main"),),
            device_mappings={"board-main": {"port": "x" * 1025}},
        )


def test_port_mapping_is_not_reported_as_stable_identity() -> None:
    result = discover_devices(
        configured_targets=(target("board-main"),),
        device_mappings={"board-main": {"port": "/dev/ttyUSB0"}},
    )

    assert result.devices[0].stable_id is None
    assert result.devices[0].locator == "/dev/ttyUSB0"
    assert result.devices[0].state == "not_observed"


def test_reused_port_mapping_does_not_bind_a_different_stable_device() -> None:
    configured = target("board-main")
    observed = serial_device("/dev/ttyUSB0", "/dev/serial/by-id/other-board")

    result = discover_devices(
        configured_targets=(configured,),
        device_mappings={"board-main": {"port": "/dev/ttyUSB0"}},
        providers=(StaticProvider([observed]),),
    )

    observed_result = next(device for device in result.devices if device.source == "fixture")
    configured_result = next(device for device in result.devices if device.source == "configuration")
    assert observed_result.target is None
    assert observed_result.stable_id == "/dev/serial/by-id/other-board"
    assert configured_result.target == configured
    assert configured_result.state == "not_observed"


def test_probe_serial_mapping_does_not_bind_a_serial_transport() -> None:
    configured = target("probe-main")
    serial_resource = serial_device("/dev/ttyUSB0", "probe-42")

    result = discover_devices(
        configured_targets=(configured,),
        device_mappings={"probe-main": {"probe_serial": "probe-42"}},
        providers=(StaticProvider([serial_resource]),),
    )

    observed_result = next(device for device in result.devices if device.source == "fixture")
    configured_result = next(device for device in result.devices if device.source == "configuration")
    assert observed_result.transport == "serial"
    assert observed_result.target is None
    assert configured_result.target == configured
    assert configured_result.state == "not_observed"


def test_probe_serial_mapping_binds_only_debug_probe_transport() -> None:
    configured = target("probe-main")
    probe = DiscoveredDevice(
        transport="debug_probe",
        stable_id="probe-42",
        locator="probe-42",
        state="available",
        source="fixture",
    )

    result = discover_devices(
        configured_targets=(configured,),
        device_mappings={"probe-main": {"probe_serial": "probe-42"}},
        providers=(StaticProvider([probe]),),
    )

    assert result.devices[0].target == configured


@pytest.mark.parametrize(
    ("state", "stable_id"),
    [("available", None), ("unstable_identity", "/dev/serial/by-id/fixture")],
)
def test_device_identity_state_combinations_are_validated(
    state: str, stable_id: str | None
) -> None:
    with pytest.raises(ValidationError):
        DiscoveredDevice(
            transport="serial",
            stable_id=stable_id,
            locator="/dev/ttyUSB0",
            state=state,  # type: ignore[arg-type]
            source="fixture",
        )


def test_serial_provider_uses_existing_cli_with_bounded_process_request(tmp_path: Path) -> None:
    executor = FakeExecutor(
        {
            "status": "ok",
            "details": {
                "ports": [
                    {
                        "device": "/dev/ttyUSB0",
                        "stable_id": "/dev/serial/by-id/usb-fixture",
                        "description": "Fixture UART",
                        "manufacturer": "Example",
                        "serial_number": "USB-42",
                        "source": "pyserial",
                    }
                ]
            },
        }
    )
    provider = SerialPortDiscoveryProvider(tmp_path, executor=executor)  # type: ignore[arg-type]

    devices = provider.discover()

    assert len(devices) == 1
    assert devices[0].stable_id == "/dev/serial/by-id/usb-fixture"
    assert devices[0].serial_number == "USB-42"
    assert executor.requests[0].argv[2:4] == ("list", "--workspace")
    assert executor.requests[0].timeout_seconds == 20
    assert executor.requests[0].max_output_bytes == 200_000


def test_serial_provider_rejects_invalid_or_oversized_output(tmp_path: Path) -> None:
    executor = FakeExecutor({"status": "ok", "details": {"ports": ["x"] * 257}})
    provider = SerialPortDiscoveryProvider(tmp_path, executor=executor)  # type: ignore[arg-type]

    with pytest.raises(DeviceDiscoveryError, match="oversized"):
        provider.discover()
