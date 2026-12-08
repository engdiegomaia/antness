"""Host-only tests for operation-bound, single-use serial approvals."""
from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SHARED_RUNTIME = Path(__file__).resolve().parents[1] / "shared" / "runtime"
if str(SHARED_RUNTIME) not in sys.path:
    sys.path.insert(0, str(SHARED_RUNTIME))

from antness_runtime.serial_approval import (
    SerialApprovalError,
    consume_serial_approval,
    issue_serial_approval,
    serial_operation,
)


def operation(*, baud: int = 115200, payload: bytes = b"status\r\n") -> dict[str, object]:
    return serial_operation(
        "send",
        "/dev/serial/by-id/fixture-board",
        baud,
        payload,
        3.0,
        "OK",
    )


def test_serial_approval_is_bound_to_parameters_and_consumed_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(tmp_path / "approval.sqlite3"))
    token = issue_serial_approval(operation(), now=100)

    assert not consume_serial_approval(token, operation(baud=230400), now=101)
    assert not consume_serial_approval(token, operation(payload=b"erase\r\n"), now=101)
    assert consume_serial_approval(token, operation(), now=101)
    assert not consume_serial_approval(token, operation(), now=102)


def test_serial_approval_token_has_option_safe_leading_character(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(tmp_path / "approval.sqlite3"))
    monkeypatch.setattr(
        "antness_runtime.serial_approval.secrets.token_urlsafe", lambda _size: "-fixture"
    )

    token = issue_serial_approval(operation(), now=100)

    assert token == "a-fixture"
    assert consume_serial_approval(token, operation(), now=101)


def test_serial_approval_expires_and_is_not_persisted_as_plain_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import sqlite3

    database = tmp_path / "approval.sqlite3"
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(database))
    token = issue_serial_approval(operation(), now=100)

    with sqlite3.connect(database) as connection:
        stored = connection.execute("SELECT token_hash FROM serial_approvals").fetchone()[0]
    assert stored != token
    assert not consume_serial_approval(token, operation(), now=401)


def test_concurrent_consumption_allows_only_one_use(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(tmp_path / "approval.sqlite3"))
    token = issue_serial_approval(operation(), now=100)

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: consume_serial_approval(token, operation(), now=101), range(2)))

    assert sorted(outcomes) == [False, True]


def test_serial_approval_fails_closed_when_state_storage_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    not_a_directory = tmp_path / "ordinary-file"
    not_a_directory.write_text("fixture", encoding="utf-8")
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(not_a_directory / "approval.sqlite3"))

    with pytest.raises(SerialApprovalError):
        issue_serial_approval(operation(), now=100)


def test_serial_approval_refuses_a_hard_link_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "shared-file"
    source.write_text("preserve this file", encoding="utf-8")
    database = tmp_path / "approval.sqlite3"
    try:
        os.link(source, database)
    except OSError as error:
        pytest.skip(f"hard links unavailable: {error}")
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(database))

    with pytest.raises(SerialApprovalError):
        issue_serial_approval(operation(), now=100)
    assert source.read_text(encoding="utf-8") == "preserve this file"
