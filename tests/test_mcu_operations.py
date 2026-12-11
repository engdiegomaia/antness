"""DEX-36: MCU CLI operations through the guarded backend and the CLI approval channel (host only)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from antness.application import cli_approvals, mcu_operations
from antness.core.models import RiskLevel
from antness.platforms.mcu import LegacyMCUBackend
from antness.runtime.process import ProcessResult, ProcessStatus

PORT = "/dev/serial/by-id/usb-FTDI_TTL232R_A1B2C3-if00-port0"


class FakeExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def execute(self, request: Any) -> ProcessResult:
        self.calls.append(tuple(request.argv))
        out = json.dumps({"status": "ok", "action": request.argv[2], "summary": "captured",
                          "validated_on": "hardware", "data": {"lines": ["Booting Zephyr"]}})
        return ProcessResult(argv=request.argv, status=ProcessStatus.SUCCESS, returncode=0, exit_code=0,
                             stdout=out, stderr="", duration_ms=3)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness/project.json").write_text(json.dumps({
        "schema_version": 1, "project": {"name": "fw"}, "tracks": {"mcu": {}},
        "targets": [{"target_id": "nrf-1", "kind": "board", "model": "nRF52840_xxAA"}]}))
    (tmp_path / ".antness/local.json").write_text(json.dumps({
        "schema_version": 1, "device_mappings": {"nrf-1": {"port": PORT}}}))
    return tmp_path


def _backend(root: Path, token: str | None, executor: FakeExecutor) -> LegacyMCUBackend:
    return LegacyMCUBackend(root, executor=executor,  # type: ignore[arg-type]
                            authorizer=cli_approvals.CLIApprovalAuthorizer(root, token))


def test_serial_capture_needs_a_token_and_contacts_nothing_first(root: Path) -> None:
    executor = FakeExecutor()
    plan = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0},
                              backend=_backend(root, None, executor))
    assert plan["status"] == "confirmation_required"
    assert plan["parameters"]["port"] == PORT and "DTR" in plan["reason"]
    assert executor.calls == []


def test_token_is_single_use_and_bound_to_parameters(root: Path) -> None:
    executor = FakeExecutor()
    token = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0})["token"]

    other = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 9.0},
                               confirm=token, backend=_backend(root, token, executor))
    assert other["status"] == "pending" and executor.calls == []

    fresh = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0})["token"]
    first = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0},
                               confirm=fresh, backend=_backend(root, fresh, executor))
    replay = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0},
                                confirm=fresh, backend=_backend(root, fresh, executor))
    assert first["status"] == "success" and len(executor.calls) == 1
    assert replay["status"] == "pending" and len(executor.calls) == 1
    assert (root / first["result_file"]).is_file()
    from antness.application.evidence_index import collect

    record = next(r for r in collect(root) if r.kind == "mcu" and r.status == "success")
    assert record.origin == "hardware_observation" and record.target_id == "nrf-1"


def test_expired_token_is_refused(root: Path) -> None:
    token = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0})["token"]
    path = root / ".antness/state/cli-approvals" / f"{token}.json"
    record = json.loads(path.read_text())
    record["expires_at"] = "2000-01-01T00:00:00+00:00"
    path.write_text(json.dumps(record))
    executor = FakeExecutor()
    result = mcu_operations.run(root, "serial.capture", target_id="nrf-1", parameters={"duration": 2.0},
                                confirm=token, backend=_backend(root, token, executor))
    assert result["status"] == "pending" and executor.calls == []


def test_physical_writes_cannot_be_approved_on_the_cli(root: Path) -> None:
    with pytest.raises(PermissionError, match="stops at R2"):
        cli_approvals.issue(root, "debug.flash", RiskLevel.R3, "nrf-1", PORT, {})
    with pytest.raises(mcu_operations.MCUOperationError, match="not offered"):
        mcu_operations.run(root, "debug.flash", target_id="nrf-1")


def test_unmapped_target_is_refused(root: Path) -> None:
    with pytest.raises(mcu_operations.MCUOperationError, match="probe_serial"):
        mcu_operations.run(root, "debug.info", target_id="nrf-1", parameters={"backend": "jlink"})
    with pytest.raises(mcu_operations.MCUOperationError, match="not declared"):
        mcu_operations.run(root, "serial.capture", target_id="ghost")


def test_flash_remains_unavailable() -> None:
    from antness.cli.availability import is_available

    assert not is_available("flash")
    assert is_available("monitor") and is_available("debug", "probes")
