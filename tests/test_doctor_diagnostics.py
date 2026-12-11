"""Host tests for the sectioned `antness doctor` diagnostic.

DEX-06. Doctor must be read-only, resolve optional dependencies per project track,
and give actionable remediation for anything it flags.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from antness.application.doctor import (
    DIAGNOSTIC_SECTIONS,
    Severity,
    diagnose,
)
from antness.cli import app
from antness.cli.exit_codes import ExitCode


def _invoke(*args: str) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        patch.object(sys, "argv", ["antness", *args]),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        code = app.main()
    return code, stdout.getvalue(), stderr.getvalue()


def _linux_project(root: Path) -> Path:
    (root / "conf").mkdir()
    (root / "conf" / "local.conf").write_text("MACHINE = 'verdin-imx8mp'\n", encoding="utf-8")
    config = root / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
        json.dumps(
            {"schema_version": 1, "project": {"name": root.name}, "tracks": {"linux": {}}}
        ),
        encoding="utf-8",
    )
    return root


def test_report_covers_every_documented_section(tmp_path: Path) -> None:
    report = diagnose(tmp_path)
    assert [section["section"] for section in report["sections"]] == list(DIAGNOSTIC_SECTIONS)


def test_every_warning_or_error_carries_actionable_remediation(tmp_path: Path) -> None:
    report = diagnose(tmp_path)
    flagged = [
        check
        for section in report["sections"]
        for check in section["checks"]
        if check["severity"] in {Severity.WARNING, Severity.ERROR}
    ]
    for check in flagged:
        assert check["checked"], check["name"]
        assert check["observed"], check["name"]
        assert check["impact"], check["name"]
        assert check["remediation"], check["name"]
        assert check["documentation"], check["name"]


def test_missing_optional_toolchain_is_not_an_error_for_an_unrelated_track(
    tmp_path: Path,
) -> None:
    """The absence of BitBake must not be an error in an MCU-only project."""
    config = tmp_path / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
        json.dumps({"schema_version": 1, "project": {"name": "m"}, "tracks": {"mcu": {}}}),
        encoding="utf-8",
    )
    with patch("antness.application.doctor.which", return_value=None):
        report = diagnose(tmp_path)

    toolchains = next(
        section for section in report["sections"] if section["section"] == "Toolchain availability"
    )
    bitbake = next(check for check in toolchains["checks"] if check["name"] == "bitbake")
    assert bitbake["severity"] is Severity.NOT_APPLICABLE
    assert all(check["severity"] is not Severity.ERROR for check in toolchains["checks"])


def test_track_relevant_toolchain_absence_is_a_warning_not_an_error(tmp_path: Path) -> None:
    with patch("antness.application.doctor.which", return_value=None):
        report = diagnose(_linux_project(tmp_path))

    toolchains = next(
        section for section in report["sections"] if section["section"] == "Toolchain availability"
    )
    bitbake = next(check for check in toolchains["checks"] if check["name"] == "bitbake")
    assert bitbake["severity"] is Severity.WARNING
    assert "bitbake" in bitbake["impact"].lower()
    assert bitbake["remediation"]


def test_resolved_tools_report_path_provenance(tmp_path: Path) -> None:
    with patch("antness.application.doctor.which", return_value="/usr/bin/cmake"):
        report = diagnose(tmp_path)
    paths = [
        check["provenance"]
        for section in report["sections"]
        for check in section["checks"]
        if check.get("provenance")
    ]
    assert "/usr/bin/cmake" in paths


def test_doctor_does_not_modify_the_project(tmp_path: Path) -> None:
    _linux_project(tmp_path)
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    diagnose(tmp_path)
    assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")) == before


def test_doctor_contacts_no_hardware_and_runs_no_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket
    import subprocess

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("doctor must not run commands or open connections")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    assert diagnose(tmp_path)["sections"]


def test_report_preserves_the_compatible_legacy_keys(tmp_path: Path) -> None:
    report = diagnose(_linux_project(tmp_path))
    for key in ("project", "tracks", "frameworks", "configuration_errors", "tools", "status"):
        assert key in report
    assert report["status"] in {"ok", "incomplete"}


def test_cli_doctor_emits_sections_in_text_and_json(tmp_path: Path) -> None:
    _linux_project(tmp_path)
    code, stdout, _ = _invoke("--project", str(tmp_path), "--no-banner", "doctor")
    assert code in {ExitCode.SUCCESS, ExitCode.UNAVAILABLE}
    assert "Host environment" in stdout
    assert "Evidence storage" in stdout

    code, stdout, _ = _invoke("--project", str(tmp_path), "--format", "json", "doctor")
    payload = json.loads(stdout)
    assert payload["schema_version"] == 1
    assert len(payload["sections"]) == len(DIAGNOSTIC_SECTIONS)
    assert set(payload["severity_counts"]) <= {severity.value for severity in Severity}
