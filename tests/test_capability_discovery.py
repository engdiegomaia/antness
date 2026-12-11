"""Host tests for `antness capabilities` and the discovery it reads from.

DEX-04. Discovery must be derived from the real registries, bounded, and read-only.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from antness.application.capabilities import (
    CapabilityStatus,
    capabilities_report,
    discover_capabilities,
)
from antness.cli import app
from antness.cli.availability import COMMANDS
from antness.cli.exit_codes import ExitCode
from antness.policy.defaults import DEFAULT_RISK_ENGINE


def _invoke(*args: str) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        patch.object(sys, "argv", ["antness", *args]),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        code = app.main()
    return code, stdout.getvalue(), stderr.getvalue()


def test_every_registered_operation_is_discovered_exactly_once() -> None:
    discovered = {item.id for item in discover_capabilities()}
    assert set(DEFAULT_RISK_ENGINE.registry.operations) <= discovered
    identifiers = [item.id for item in discover_capabilities()]
    assert len(identifiers) == len(set(identifiers))


def test_every_declared_cli_leaf_is_represented() -> None:
    discovered = {item.id for item in discover_capabilities()}
    for spec in COMMANDS:
        expected = (
            spec.operation
            if spec.operation is not None
            else f"cli.{spec.name.replace(' ', '.')}"
        )
        assert expected in discovered, spec.name


def test_unimplemented_commands_are_never_reported_as_available() -> None:
    by_id = {item.id: item for item in discover_capabilities()}
    assert by_id["cli.setup"].status is CapabilityStatus.NOT_IMPLEMENTED
    assert by_id["cli.agent.run"].status is CapabilityStatus.NOT_IMPLEMENTED
    assert by_id["cli.setup"].interfaces == ()


def test_target_bound_capability_is_library_only_not_available() -> None:
    by_id = {item.id: item for item in discover_capabilities()}
    diagnostics = by_id["diagnostics"]
    assert diagnostics.status is CapabilityStatus.LIBRARY_ONLY
    assert "cli" not in diagnostics.interfaces
    assert diagnostics.limitations
    assert diagnostics.qualification["hardware"] == "unqualified"


def test_planning_capabilities_are_reported_as_plan_only() -> None:
    by_id = {item.id: item for item in discover_capabilities()}
    assert by_id["workflow.plan"].status is CapabilityStatus.PLAN_ONLY
    assert by_id["workflow.list"].status is CapabilityStatus.PLAN_ONLY


def test_missing_optional_dependency_is_reported_not_treated_as_available() -> None:
    with patch("antness.application.capabilities.find_spec", return_value=None):
        by_id = {item.id: item for item in discover_capabilities()}
    assert by_id["context.search"].status is CapabilityStatus.DEPENDENCY_MISSING
    assert by_id["cli.mcp.serve"].status is CapabilityStatus.DEPENDENCY_MISSING
    assert any("mcp" in limitation for limitation in by_id["context.search"].limitations)


def test_implementation_status_never_claims_qualification() -> None:
    for item in discover_capabilities():
        assert item.qualification["host"] == "unqualified"
        assert item.qualification["hardware"] in {"unqualified", "not_applicable"}


def test_discovery_does_not_execute_toolchains_or_contact_devices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("capability discovery must not run external commands")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    assert discover_capabilities()


def test_available_only_and_track_filters_narrow_the_report() -> None:
    report = capabilities_report(available_only=True)
    assert report["capabilities"]
    assert all(item["status"] == "available" for item in report["capabilities"])

    linux = capabilities_report(track="linux")
    assert all(item["track"] in (None, "linux") for item in linux["capabilities"])


def test_cli_renders_a_table_and_stable_json(tmp_path: Path) -> None:
    code, stdout, stderr = _invoke("--project", str(tmp_path), "--no-banner", "capabilities")
    assert code == ExitCode.SUCCESS
    assert "CAPABILITY" in stdout and "STATUS" in stdout
    assert stderr == ""

    code, stdout, _ = _invoke(
        "--project", str(tmp_path), "--format", "json", "capabilities", "--available-only"
    )
    assert code == ExitCode.SUCCESS
    payload = json.loads(stdout)
    assert payload["schema_version"] == 1
    assert payload["policy_revision"].startswith("sha256:")
    assert all(item["status"] == "available" for item in payload["capabilities"])
    assert "qualification" in payload["capabilities"][0]
