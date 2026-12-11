"""DEX-28/29: engineering cases and reports (host only)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from antness.application import cases
from antness.application.engineering_report import build_report, sanitize, write_report
from antness.cli.app import main

DIAG = {"status": "partial", "target_id": "verdin-1", "validated_on": "hardware",
        "started_at": "2026-12-11T10:00:00+00:00",
        "results": [{"diagnostic": "kernel", "status": "ok"},
                    {"diagnostic": "kernel_log", "status": "privilege_required"}]}


@pytest.fixture
def case_dir(tmp_path: Path) -> Path:
    cases.create_case(tmp_path, "cam-1", title="No frames", expected="1080p30",
                      observed="timeout", target_id="verdin-1")
    root = tmp_path / "cam-1"
    (root / "logs/report.json").write_text(json.dumps(DIAG))
    return root


def test_create_preserves_existing_files_and_needs_no_firmware_repo(tmp_path: Path) -> None:
    (tmp_path / "cam-2").mkdir()
    (tmp_path / "cam-2/findings.md").write_text("mine\n")

    result = cases.create_case(tmp_path, "cam-2", title="t")

    assert (tmp_path / "cam-2/findings.md").read_text() == "mine\n"
    assert "findings.md" in result["kept_existing"]
    assert (tmp_path / "cam-2/reproducer").is_dir()
    with pytest.raises(cases.CaseError, match="already exists"):
        cases.create_case(tmp_path, "cam-2", title="t")
    with pytest.raises(cases.CaseError, match="case id"):
        cases.create_case(tmp_path, "Customer X!", title="t")


def test_observations_link_evidence_and_actions(case_dir: Path) -> None:
    observed = cases.observe(case_dir, result="logs/report.json")["observation"]
    cases.observe(case_dir, note="bench supply at 5 V")

    record = cases.load_case(case_dir)
    assert observed["source"] == "tool-result"
    assert observed["evidence"]["sha256"] == hashlib.sha256(
        (case_dir / "logs/report.json").read_bytes()).hexdigest()
    assert record["actions"][0]["kind"] == "diagnostics" and record["actions"][0]["observation"] == "O-1"
    assert record["status"] == "investigating"
    with pytest.raises(cases.CaseError, match="inside the case"):
        cases.observe(case_dir, result="../../etc/passwd")


def test_hypotheses_need_evidence_and_a_named_reviewer(case_dir: Path) -> None:
    cases.observe(case_dir, result="logs/report.json")
    cases.add_hypothesis(case_dir, "dmesg restricted hides sensor probe")

    with pytest.raises(cases.CaseError, match="needs at least one observation"):
        cases.update_hypothesis(case_dir, "H-1", state="supported", reviewer="Ana")
    with pytest.raises(cases.CaseError, match="explicit --reviewer"):
        cases.update_hypothesis(case_dir, "H-1", state="rejected", evidence=["O-1"])
    with pytest.raises(cases.CaseError, match="unknown observation"):
        cases.update_hypothesis(case_dir, "H-1", state="supported", evidence=["O-9"], reviewer="Ana")
    updated = cases.update_hypothesis(case_dir, "H-1", state="supported", evidence=["O-1"], reviewer="Ana")

    assert updated["hypothesis"]["reviewed_by"] == "Ana"
    assert [h["state"] for h in updated["hypothesis"]["history"]] == ["proposed", "supported"]
    with pytest.raises(cases.CaseError, match="state must be"):
        cases.update_hypothesis(case_dir, "H-1", state="confirmed")


def test_resolution_requires_a_reviewed_finding(case_dir: Path) -> None:
    cases.observe(case_dir, result="logs/report.json")
    with pytest.raises(cases.CaseError, match="reviewed finding"):
        cases.set_status(case_dir, "resolved")
    cases.add_finding(case_dir, "kernel log needs privileges", evidence=["O-1"], reviewer="Ana")

    assert cases.set_status(case_dir, "resolved", summary="documented")["case_status"] == "resolved"


def test_report_separates_facts_declarations_conclusions_and_hypotheses(case_dir: Path) -> None:
    cases.observe(case_dir, result="logs/report.json")
    cases.observe(case_dir, note="bench supply at 5 V")
    cases.add_hypothesis(case_dir, "lane count wrong")

    report = build_report(case_dir)

    assert [o["id"] for o in report["user_declared"]["notes"]] == ["O-2"]
    assert any(f.get("id") == "O-1" for f in report["observed_facts"])
    assert report["unverified_hypotheses"][0]["state"] == "proposed"
    assert report["inferred_conclusions"] == []
    assert "logs/report.json: kernel_log privilege_required" in report["missing_evidence"]
    assert report["evidence_references"][0]["integrity"] == "intact"
    assert report["validation_results"] == ["hardware"]


def test_modified_evidence_is_flagged(case_dir: Path) -> None:
    cases.observe(case_dir, result="logs/report.json")
    (case_dir / "logs/report.json").write_text("{}")

    assert build_report(case_dir)["evidence_references"][0]["integrity"] == "modified"


def test_sanitized_export_masks_and_leaves_sources_untouched(case_dir: Path) -> None:
    cases.observe(case_dir, note="host 192.168.1.50, mac 00:11:22:33:44:55, bob@acme.com, /home/bob/x, ACME rig")
    before = (case_dir / cases.CASE_FILE).read_bytes()

    result = write_report(case_dir, sanitized=True, terms=["acme"])

    text = (case_dir / result["markdown"]).read_text()
    for secret in ("192.168.1.50", "00:11:22:33:44:55", "bob@", "/home/bob", "ACME"):
        assert secret not in text
    assert (case_dir / cases.CASE_FILE).read_bytes() == before
    assert sanitize("10.0.0.7 and 8.8.8.8") == "<private-ipv4> and <ipv4>"


def test_cli_case_flow(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--project", str(tmp_path), "case", "create", "net-1", "--title", "Link drops"]) == 0
    root = str(tmp_path / "net-1")
    assert main(["--project", root, "case", "hypothesis", "add", "PHY reset timing"]) == 0
    assert main(["--project", root, "case", "hypothesis", "update", "H-1", "--state",
                 "supported", "--reviewer", "Ana"]) == 4
    capsys.readouterr()
    assert main(["--project", str(tmp_path), "--format", "json", "case", "list"]) == 0
    listed = json.loads(capsys.readouterr().out)["cases"]
    assert [(c["case_id"], c["open_hypotheses"]) for c in listed] == [("net-1", 1)]
    assert main(["--project", root, "report", "--engineering"]) == 0
