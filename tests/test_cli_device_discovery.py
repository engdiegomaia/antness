"""CLI contract tests for read-only local device discovery."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.cli.app import main
from antness.cli.exit_codes import ExitCode
from antness.runtime.process import ProcessRequest, ProcessResult, ProcessStatus


def test_device_list_returns_configured_target_and_serial_observation_json(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    config_dir = tmp_path / ".antness"
    config_dir.mkdir()
    (config_dir / "project.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "project": {"name": "fixture"},
                "tracks": {"mcu": {}},
                "targets": [
                    {
                        "target_id": "board-main",
                        "kind": "board",
                        "vendor": "Example",
                        "model": "Fixture",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (config_dir / "local.json").write_text(
        json.dumps({"device_mappings": {"board-main": {"stable_id": "/dev/serial/by-id/usb-fixture"}}}),
        encoding="utf-8",
    )
    serial_result = {
        "status": "ok",
        "action": "list",
        "summary": "1 serial device(s)",
        "details": {
            "ports": [
                {
                    "device": "/dev/ttyUSB0",
                    "stable_id": "/dev/serial/by-id/usb-fixture",
                    "description": "Fixture UART",
                    "manufacturer": "Example",
                    "serial_number": "USB-42",
                    "source": "by-id",
                }
            ]
        },
    }

    def execute(_executor, request: ProcessRequest) -> ProcessResult:
        assert "serial_cli.py" in request.argv[1]
        assert request.argv[2] == "list"
        assert "--workspace" in request.argv
        return ProcessResult(
            argv=tuple(request.argv),
            status=ProcessStatus.SUCCESS,
            returncode=0,
            exit_code=0,
            stdout=json.dumps(serial_result),
            stderr="",
            duration_ms=1,
            process_termination_confirmed=True,
            side_effect_state="completed",
        )

    monkeypatch.setattr("antness.hardware.discovery.ProcessExecutor.execute", execute)

    exit_code = main(["device", "list", "--project", str(tmp_path), "--format", "json"])

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == ExitCode.SUCCESS
    assert payload["validated_on"] == "host"
    assert payload["devices"][0]["target"]["target_id"] == "board-main"
    assert payload["devices"][0]["state"] == "available"


def test_device_list_without_project_configuration_still_reports_empty_local_discovery(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    empty_result = {"status": "ok", "action": "list", "details": {"ports": []}}

    def execute(_executor, request: ProcessRequest) -> ProcessResult:
        return ProcessResult(
            argv=tuple(request.argv),
            status=ProcessStatus.SUCCESS,
            returncode=0,
            exit_code=0,
            stdout=json.dumps(empty_result),
            stderr="",
            duration_ms=1,
            process_termination_confirmed=True,
            side_effect_state="completed",
        )

    monkeypatch.setattr("antness.hardware.discovery.ProcessExecutor.execute", execute)

    exit_code = main(["device", "list", "--project", str(tmp_path), "--format", "json"])

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == ExitCode.SUCCESS
    assert payload["devices"] == []


def test_device_list_rejects_missing_project_directory_as_json_error(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    missing = tmp_path / "missing-project"

    def unexpected_enumeration(*_args, **_kwargs):
        pytest.fail("missing project path must be rejected before local enumeration")

    monkeypatch.setattr("antness.hardware.discovery.ProcessExecutor.execute", unexpected_enumeration)

    exit_code = main(["device", "list", "--project", str(missing), "--format", "json"])

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == ExitCode.INVALID_REQUEST
    assert payload["status"] == "error"
    assert "existing directory" in payload["error"]["message"]


@pytest.mark.parametrize("invalid_case", ["stale_mapping", "too_many_targets"])
def test_device_list_rejects_invalid_configuration_before_enumeration(
    tmp_path: Path, monkeypatch, capsys, invalid_case: str
) -> None:
    config_dir = tmp_path / ".antness"
    config_dir.mkdir()
    project = {"schema_version": 1, "project": {"name": "fixture"}, "tracks": {"mcu": {}}}
    local: dict[str, object] = {}
    if invalid_case == "stale_mapping":
        project["targets"] = [{"target_id": "board-main", "kind": "board"}]
        local["device_mappings"] = {"removed-board": {"port": "COM3"}}
    else:
        project["targets"] = [
            {"target_id": f"board-{index}", "kind": "board"} for index in range(257)
        ]
    (config_dir / "project.json").write_text(json.dumps(project), encoding="utf-8")
    if local:
        (config_dir / "local.json").write_text(json.dumps(local), encoding="utf-8")

    def unexpected_enumeration(*_args, **_kwargs):
        pytest.fail("invalid configuration must be rejected before local enumeration")

    monkeypatch.setattr("antness.hardware.discovery.ProcessExecutor.execute", unexpected_enumeration)

    exit_code = main(["device", "list", "--project", str(tmp_path), "--format", "json"])

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == ExitCode.INVALID_REQUEST
    assert payload["status"] == "error"
