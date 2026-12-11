"""DEX-33/34: unified evidence query, provenance separation, export (host only)."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from antness.application import evidence_export, evidence_index


def _write(root: Path, relative: str, data: object) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


def _operation(root: Path, name: str, validated_on: str, status: str = "ok", started: str = "2026-12-01") -> Path:
    log = f".antness/results/{name}.log"
    (root / ".antness/results").mkdir(parents=True, exist_ok=True)
    (root / log).write_text("ran on 10.1.2.3 by dev@example.com\n")
    return _write(root, f".antness/results/{name}.json", {
        "operation": "test", "track": "mcu", "status": status, "validated_on": validated_on,
        "started_at": started, "log": log, "command": ["x"]})


def _diagnostics(root: Path, statuses: list[str]) -> Path:
    path = _write(root, ".antness/results/diagnostics/s-verdin/report.json", {
        "status": "ok" if all(s == "ok" for s in statuses) else "failed", "target_id": "verdin-1",
        "started_at": "2026-12-02", "validated_on": "hardware" if "ok" in statuses else "host",
        "results": [{"diagnostic": f"d{i}", "status": s} for i, s in enumerate(statuses)]})
    (path.parent / "d0.txt").write_text("Linux verdin 6.6\n")
    return path


def test_configured_validated_on_never_becomes_physical_validation(tmp_path: Path) -> None:
    _operation(tmp_path, "hil", validated_on="hardware")

    record = evidence_index.collect(tmp_path)[0]

    assert record.requested_environment == "hardware"
    assert record.execution_environment == "host"
    assert record.observed_validation_environment == "host"
    assert record.validation_status == "not_verified"
    assert not record.satisfies_physical_qualification


def test_only_answered_ssh_diagnostics_are_hardware_observations(tmp_path: Path) -> None:
    _diagnostics(tmp_path, ["ok", "ok"])
    answered = evidence_index.collect(tmp_path)[0]
    assert answered.origin == "hardware_observation"
    assert answered.satisfies_physical_qualification

    _diagnostics(tmp_path, ["communication_failure", "not_run"])
    unreached = evidence_index.collect(tmp_path)[0]
    assert unreached.observed_validation_environment == "none"
    assert not unreached.satisfies_physical_qualification


def test_store_records_are_read_only_and_mock_cannot_qualify(tmp_path: Path) -> None:
    store = tmp_path / ".antness/state/evidence.sqlite3"
    store.parent.mkdir(parents=True)
    with sqlite3.connect(store) as db:
        db.execute("CREATE TABLE operations(operation_id TEXT, project_id TEXT, target_id TEXT, status TEXT,"
                   " request_json TEXT, parameters_sha256 TEXT, result_json TEXT)")
        db.execute("CREATE TABLE validation_evidence(evidence_id TEXT, project_id TEXT, operation_id TEXT,"
                   " status TEXT, payload_json TEXT)")
        db.execute("INSERT INTO operations VALUES('op1','p','t1','succeeded','{}','x',?)",
                   (json.dumps({"operation": "probe.flash", "backend": "mock-probe", "validated_on": "hardware"}),))
        db.execute("INSERT INTO validation_evidence VALUES('v1','p','op1','passed',?)",
                   (json.dumps({"category": "boot", "environment": "hardware", "result": "booted"}),))
    before = store.read_bytes()

    records = {r.evidence_id: r for r in evidence_index.collect(tmp_path)}

    assert records["op:op1"].origin == "mock" and not records["op:op1"].satisfies_physical_qualification
    assert records["val:v1"].origin == "operator_reported"
    assert records["val:v1"].validation_status == "not_verified"
    assert store.read_bytes() == before


def test_filters_and_bounded_pagination(tmp_path: Path) -> None:
    for i in range(7):
        _operation(tmp_path, f"op{i}", "host", status="ok" if i % 2 else "failed", started=f"2026-12-0{i + 1}")
    _diagnostics(tmp_path, ["ok"])

    page = evidence_index.query(tmp_path, kind="operation", limit=3)
    assert page["total"] == 7 and len(page["records"]) == 3 and page["next_offset"] == 3
    assert evidence_index.query(tmp_path, status="failed", limit=10)["total"] == 4
    assert evidence_index.query(tmp_path, environment="hardware")["total"] == 1
    assert evidence_index.query(tmp_path, since="2026-12-06", kind="operation")["total"] == 2
    with pytest.raises(ValueError, match="limit"):
        evidence_index.query(tmp_path, limit=10_000)


def test_bundle_is_sanitized_traceable_and_leaves_originals(tmp_path: Path) -> None:
    source = _operation(tmp_path, "build1", "host")
    _write(tmp_path, ".antness/local.json", {"secret": "x"})
    original_log = (tmp_path / ".antness/results/build1.log").read_bytes()
    evidence_id = evidence_index.collect(tmp_path)[0].evidence_id

    result = evidence_export.export(tmp_path, evidence_id, "junit", bundle=True)

    bundle = tmp_path / result["bundle"]
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert manifest["evidence"]["sha256"] == evidence_index.collect(tmp_path)[0].sha256
    assert {f["path"] for f in manifest["files"]} == {source.relative_to(tmp_path).as_posix(),
                                                      ".antness/results/build1.log"}
    copied = (bundle / "files/.antness/results/build1.log").read_text()
    assert "10.1.2.3" not in copied and "dev@example.com" not in copied
    assert (tmp_path / ".antness/results/build1.log").read_bytes() == original_log
    assert "<testsuite" in (bundle / "junit.xml").read_text()
    assert not list(bundle.rglob("local.json"))


def test_large_logs_are_truncated_in_bundles(tmp_path: Path) -> None:
    _operation(tmp_path, "big", "host")
    (tmp_path / ".antness/results/big.log").write_text("x" * (evidence_export.MAX_LOG_BYTES * 3))
    evidence_id = evidence_index.collect(tmp_path)[0].evidence_id
    bundle = tmp_path / evidence_export.export(tmp_path, evidence_id, bundle=True)["bundle"]
    entry = next(f for f in json.loads((bundle / "manifest.json").read_text())["files"] if f["path"].endswith(".log"))
    assert entry["truncated"] and (bundle / "files/.antness/results/big.log").stat().st_size <= evidence_export.MAX_LOG_BYTES


def test_retention_reports_but_never_deletes(tmp_path: Path) -> None:
    old = _operation(tmp_path, "old", "host")
    past = time.time() - 40 * 86_400
    os.utime(old, (past, past))

    report = evidence_export.retention(tmp_path, 30)

    assert [c["source"] for c in report["candidates"]] == [old.relative_to(tmp_path).as_posix()]
    assert old.exists()


def test_cli_list_inspect_export(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from antness.cli.app import main

    _operation(tmp_path, "one", "simulator")
    assert main(["--project", str(tmp_path), "--format", "json", "evidence", "list"]) == 0
    record = json.loads(capsys.readouterr().out)["records"][0]
    assert record["validation_status"] == "not_verified"
    assert main(["--project", str(tmp_path), "--format", "json", "evidence", "inspect", record["evidence_id"]]) == 0
    assert json.loads(capsys.readouterr().out)["satisfies_physical_qualification"] is False
    assert main(["--project", str(tmp_path), "evidence", "export", record["evidence_id"], "--as", "markdown"]) == 0
    assert main(["--project", str(tmp_path), "evidence", "inspect", "R-nope"]) == 4
