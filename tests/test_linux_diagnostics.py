"""DEX-21/23: controlled SSH diagnostics through the application layer.

These tests use a fake process executor; no network connection is made. They verify
the authorization boundary, the OpenSSH options and result classification, not a
real target (that is DEX-30, operator-pending).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from antness.application.linux_diagnostics import (
    DIAGNOSTICS,
    LinuxDiagnosticsError,
    run_linux_diagnostics,
)
from antness.cli.app import main
from antness.runtime.process import ProcessResult, ProcessStatus

OUTPUTS = {
    "uname -a": (0, "Linux verdin 6.6.23 #1 SMP PREEMPT aarch64 GNU/Linux\n", ""),
    "uname -m": (0, "aarch64\n", ""),
    "cat /etc/os-release": (0, 'NAME="Torizon OS"\nVERSION_ID=7.0.0\n', ""),
    "cat /proc/meminfo": (0, "MemTotal: 3951232 kB\nMemAvailable: 3001000 kB\n", ""),
    "cat /proc/cmdline": (0, "root=PARTUUID=abc ro wifi_password=hunter2 quiet\n", ""),
    "dmesg": (1, "", "dmesg: read kernel buffer failed: Operation not permitted\n"),
    "systemctl --no-pager --plain --failed": (127, "", "bash: systemctl: command not found\n"),
}


class FakeExecutor:
    def __init__(self, outputs: dict[str, tuple[int, str, str]] | None = None) -> None:
        self.outputs = OUTPUTS if outputs is None else outputs
        self.calls: list[tuple[str, ...]] = []

    def execute(self, request: Any) -> ProcessResult:
        self.calls.append(request.argv)
        remote = request.argv[-1]
        code, out, err = self.outputs.get(remote, (0, "ok\n", ""))
        return ProcessResult(
            argv=request.argv, status=ProcessStatus.SUCCESS, returncode=code, exit_code=code,
            stdout=out, stderr=err, duration_ms=5,
        )


def _project(tmp_path: Path) -> Path:
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness/project.json").write_text(json.dumps({
        "schema_version": 1,
        "project": {"name": "lab"},
        "targets": [{"target_id": "verdin-1", "kind": "board"}],
        "tracks": {"linux": {}},
        "evidence": {"directory": ".antness/results"},
    }))
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    (keys / "known_hosts").write_text("192.0.2.10 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample\n")
    (keys / "known_hosts").chmod(0o644)
    (keys / "id_ed25519").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n")
    (keys / "id_ed25519").chmod(0o600)
    (tmp_path / ".antness/local.json").write_text(json.dumps({
        "schema_version": 1,
        "ssh_targets": {"verdin-1": {
            "hostname": "192.0.2.10", "username": "torizon",
            "known_hosts": str(keys / "known_hosts"), "identity_file": str(keys / "id_ed25519"),
        }},
    }))
    return tmp_path


def test_every_diagnostic_declares_its_contract() -> None:
    for name, spec in DIAGNOSTICS.items():
        assert spec["executable"], name
        assert spec["side_effects"], name
        assert spec["risk"] == "R2", name
        assert spec["privileges"], name
    assert DIAGNOSTICS["kernel"]["side_effects"] == "none"
    assert "no format, control or stream change" in DIAGNOSTICS["video0_formats"]["side_effects"]


def test_dry_run_plans_without_network(tmp_path: Path) -> None:
    executor = FakeExecutor()

    plan = run_linux_diagnostics(_project(tmp_path), "verdin-1", dry_run=True, executor=executor)

    assert executor.calls == []
    assert plan["status"] == "planned"
    assert plan["connection"]["host_key_checking"] == "strict"
    assert "uname -a" in [d["command"] for d in plan["diagnostics"]]


def test_execution_requires_the_plan_token(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor()

    pending = run_linux_diagnostics(root, "verdin-1", executor=executor)
    wrong = run_linux_diagnostics(root, "verdin-1", confirm="0" * 16, executor=executor)

    assert pending["status"] == "confirmation_required"
    assert wrong["status"] == "confirmation_required"
    assert executor.calls == []


def test_confirmed_run_classifies_results_and_keeps_partials(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor()
    token = run_linux_diagnostics(root, "verdin-1", executor=executor)["token"]

    report = run_linux_diagnostics(root, "verdin-1", confirm=token, executor=executor)

    by_name = {d["diagnostic"]: d for d in report["results"]}
    assert by_name["os_release"]["observation"] == {"NAME": "Torizon OS", "VERSION_ID": "7.0.0"}
    assert by_name["memory"]["observation"]["MemTotal_kB"] == 3951232
    assert by_name["kernel_log"]["status"] == "privilege_required"
    assert by_name["services_failed"]["status"] == "missing_command"
    assert "hunter2" not in json.dumps(report)
    assert report["target_id"] == "verdin-1" and report["started_at"]
    argv = executor.calls[0]
    assert "StrictHostKeyChecking=yes" in argv and "BatchMode=yes" in argv
    assert (root / report["artifacts"]).is_dir()


def test_communication_failure_stops_remaining_diagnostics(tmp_path: Path) -> None:
    root = _project(tmp_path)
    failing = FakeExecutor({"uname -a": (255, "", "Host key verification failed.\n")})
    token = run_linux_diagnostics(root, "verdin-1", executor=failing)["token"]

    report = run_linux_diagnostics(root, "verdin-1", confirm=token, executor=failing)

    statuses = [d["status"] for d in report["results"]]
    assert statuses[0] == "host_key_rejected"
    assert set(statuses[1:]) == {"not_run"}
    assert len(failing.calls) == 1


def test_unknown_target_and_unregistered_diagnostic_are_rejected(tmp_path: Path) -> None:
    root = _project(tmp_path)
    with pytest.raises(LinuxDiagnosticsError, match="not configured"):
        run_linux_diagnostics(root, "ghost", dry_run=True)
    with pytest.raises(LinuxDiagnosticsError, match="not a registered diagnostic"):
        run_linux_diagnostics(root, "verdin-1", diagnostics=["rm -rf /"], dry_run=True)


def test_missing_ssh_settings_are_reported(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / ".antness/local.json").write_text('{"schema_version": 1}')
    with pytest.raises(LinuxDiagnosticsError, match="ssh_targets"):
        run_linux_diagnostics(root, "verdin-1", dry_run=True)


def test_reservation_by_another_owner_blocks_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from antness.application import linux_diagnostics

    root = _project(tmp_path)
    monkeypatch.setattr(linux_diagnostics, "_foreign_lease", lambda *_a: "local-someone-else")
    executor = FakeExecutor()
    token = run_linux_diagnostics(root, "verdin-1", executor=executor)["token"]

    report = run_linux_diagnostics(root, "verdin-1", confirm=token, executor=executor)

    assert report["status"] == "reserved_by_other"
    assert executor.calls == []


def test_cli_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _project(tmp_path)
    assert main(["--project", str(root), "--format", "json", "diagnose", "linux", "verdin-1",
                 "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "planned"


def test_remote_exit_255_without_ssh_markers_is_not_a_connection_failure(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor({"uname -a": (255, "", "custom tool failure\n")})
    token = run_linux_diagnostics(root, "verdin-1", diagnostics=["kernel", "memory"],
                                  executor=executor)["token"]

    report = run_linux_diagnostics(root, "verdin-1", diagnostics=["kernel", "memory"],
                                   confirm=token, executor=executor)

    assert [r["status"] for r in report["results"]] == ["failed", "ok"]

