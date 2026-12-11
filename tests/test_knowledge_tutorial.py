"""DEX-20: the datasheet tutorial's commands and outputs stay true for the example."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from antness.cli.app import main

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "knowledge-base"
TUTORIAL = ROOT / "docs" / "guides" / "datasheets-and-hardware-docs.md"
META = ["--vendor", "ACME", "--provenance", "tutorial-synthetic", "--license", "repository",
        "--applies-to", "k1-dev"]


def _cli(root: Path, capsys: pytest.CaptureFixture[str], *args: str) -> dict:
    capsys.readouterr()
    assert main(["--project", str(root), "--format", "json", *args]) == 0
    return json.loads(capsys.readouterr().out)


def test_tutorial_flow_matches_documented_results(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "k1-firmware"
    shutil.copytree(EXAMPLE, root)
    assert main(["--project", str(root), "init", "--profile", "stm32", "--apply"]) == 0
    config_path = root / ".antness/project.json"
    config = json.loads(config_path.read_text())
    config["project"]["targets"] = [
        {"target_id": "k1-dev", "kind": "board", "vendor": "ACME", "model": "K1 dev board (synthetic)"}
    ]
    config_path.write_text(json.dumps(config))
    _cli(root, capsys, "context", "add", "docs/acme-k1", "--revision", "A", *META)
    for path, revision in (
        ("docs/acme-k1/reference-manual.md", "A"),
        ("docs/acme-k1-rev-b/reference-manual.md", "B"),
    ):
        _cli(root, capsys, "context", "add", path, "--title", "ACME K1 Reference Manual",
             "--revision", revision, *META)
    added = _cli(root, capsys, "context", "add", "firmware/board.dts", "--revision",
                 "working-tree", "--applies-to", "k1-dev")
    assert added["source"]["vendor"] == "unknown"

    assert _cli(root, capsys, "context", "index")["counts"]["indexed"] == 4
    assert _cli(root, capsys, "context", "index")["counts"]["unchanged"] == 4

    hits = _cli(root, capsys, "context", "search", "default timeout")["results"]
    assert [(h["revision"], h["location"]["line"]) for h in hits] == [("A", 15), ("B", 15)]
    assert "128 seconds" in hits[0]["excerpt"] and "64 seconds" in hits[1]["excerpt"]
    manual = root / "docs/acme-k1/reference-manual.md"
    assert hits[0]["content_sha256"] == hashlib.sha256(manual.read_bytes()).hexdigest()
    assert "128 seconds" in manual.read_text().splitlines()[14]

    reload_hits = _cli(root, capsys, "context", "search", "WDOG_RELOAD", "--limit", "2")["results"]
    assert reload_hits[0]["citation"].startswith("docs/acme-k1/acme-k1.svd, revision A, location unavailable")
    assert "partial match" in reload_hits[1]["citation"]

    bundle = _cli(root, capsys, "context", "target", "k1-dev")
    assert bundle["conflicts"][0]["revisions"] == ["A", "B"]
    assert all(d["verified"] for d in bundle["documents"])

    tutorial = TUTORIAL.read_text(encoding="utf-8")
    assert hits[0]["content_sha256"] in tutorial
    assert "line 15, section 12.5 Timeout" in tutorial
