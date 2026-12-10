"""Host contract tests for preserving native Zephyr Twister report results."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from antness.simulators import TwisterOutcome, TwisterReportAdapter, TwisterReportError


def _report() -> bytes:
    return json.dumps(
        {
            "environment": {"zephyr_version": "4.2.0"},
            "testsuites": [
                {
                    "name": "tests/kernel/sync/sync.api",
                    "platform": "native_sim",
                    "arch": "posix",
                    "toolchain": "host/gnu",
                    "status": "passed",
                    "testcases": [
                        {"identifier": "sync.api.sem", "status": "passed"},
                        {"identifier": "sync.api.mutex", "status": "skipped"},
                    ],
                },
                {
                    "name": "tests/kernel/sync/sync.api",
                    "platform": "native_sim",
                    "arch": "posix",
                    "toolchain": "host/llvm",
                    "status": "failed",
                    "testcases": [{"identifier": "sync.api.sem", "status": "failed"}],
                },
                {
                    "name": "tests/drivers/foo",
                    "platform": "qemu_cortex_m3",
                    "arch": "arm",
                    "status": "filtered",
                    "testcases": [],
                },
                {
                    "name": "tests/samples/foo",
                    "platform": "native_sim",
                    "arch": "posix",
                    "status": "not run",
                    "testcases": [{"identifier": "foo.main", "status": None}],
                },
            ],
        }
    ).encode()


def test_twister_report_preserves_matrix_native_statuses_and_outcomes() -> None:
    report = TwisterReportAdapter.parse_bytes(_report())

    assert report.zephyr_version == "4.2.0"
    assert len(report.suites) == 4
    assert [suite.toolchain for suite in report.suites[:2]] == ["host/gnu", "host/llvm"]
    assert [suite.native_status for suite in report.suites] == [
        "passed",
        "failed",
        "filtered",
        "not run",
    ]
    assert [suite.outcome for suite in report.suites] == [
        TwisterOutcome.PASSED,
        TwisterOutcome.FAILED,
        TwisterOutcome.SKIPPED,
        TwisterOutcome.SKIPPED,
    ]
    assert [case.native_status for case in report.suites[0].testcases] == ["passed", "skipped"]
    assert [case.outcome for case in report.suites[0].testcases] == [
        TwisterOutcome.PASSED,
        TwisterOutcome.SKIPPED,
    ]
    assert report.suites[-1].testcases[0].native_status is None
    assert report.suites[-1].testcases[0].outcome is TwisterOutcome.PENDING
    assert report.count(TwisterOutcome.PASSED) == 1
    assert report.count(TwisterOutcome.FAILED) == 1
    assert report.count(TwisterOutcome.SKIPPED) == 2


def test_twister_report_can_be_read_from_a_path(tmp_path: Path) -> None:
    path = tmp_path / "twister.json"
    path.write_bytes(_report())

    assert TwisterReportAdapter.parse_file(path).zephyr_version == "4.2.0"


@pytest.mark.parametrize(
    "payload",
    [
        b'{"testsuites": [], "testsuites": []}',
        b'{"testsuites": [], "environment": {"x": NaN}}',
        b"\xff",
        b"[]",
        b'{"testsuites": [{"name":"a","platform":"p","arch":"arm","status":"surprise"}]}',
        b'{"testsuites": [{"name":"a","platform":"p","arch":"arm","status":"passed"},{"name":"a","platform":"p","arch":"arm","status":"failed"}]}',
    ],
)
def test_twister_report_rejects_malformed_duplicate_or_unknown_data(payload: bytes) -> None:
    with pytest.raises(TwisterReportError):
        TwisterReportAdapter.parse_bytes(payload)


def test_twister_report_enforces_byte_limit_before_json_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from antness.simulators import twister

    monkeypatch.setattr(twister, "_MAX_REPORT_BYTES", 8)
    path = tmp_path / "large-twister.json"
    path.write_bytes(b"{" + b" " * 8)

    with pytest.raises(TwisterReportError, match="16 MiB limit"):
        TwisterReportAdapter.parse_file(path)
    with pytest.raises(TwisterReportError, match="16 MiB limit"):
        TwisterReportAdapter.parse_bytes(b"{" + b" " * 8)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO support is platform-specific")
def test_twister_report_rejects_non_regular_files_without_waiting(tmp_path: Path) -> None:
    path = tmp_path / "twister-pipe.json"
    os.mkfifo(path)

    with pytest.raises(TwisterReportError, match="regular file"):
        TwisterReportAdapter.parse_file(path)
