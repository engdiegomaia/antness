"""DEX-48: the feature matrix is generated from metadata and qualification is traceable."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("generate_feature_matrix",
                                                  ROOT / "scripts/generate_feature_matrix.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_feature_matrix"] = module
    spec.loader.exec_module(module)
    return module


def test_matrix_is_current_and_covers_every_command() -> None:
    from antness.cli.availability import COMMANDS

    text = (ROOT / "docs/reference/FEATURE_MATRIX.md").read_text(encoding="utf-8")
    assert text == _generator().render(), "run: python3 scripts/generate_feature_matrix.py"
    for spec in COMMANDS:
        row = next(line for line in text.splitlines() if line.startswith(f"| `antness {spec.name}` |"))
        assert ("Not implemented" in row) is (not spec.available), spec.name


def test_nothing_is_qualified_without_a_reviewed_record() -> None:
    text = (ROOT / "docs/reference/FEATURE_MATRIX.md").read_text(encoding="utf-8")
    records = json.loads((ROOT / "docs/qualification/qualification-records.json").read_text())["records"]
    assert records == []
    assert "| Qualified features | 0 |" in text
    assert "qualified on" not in text


def test_record_for_unknown_feature_fails_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    generator = _generator()
    bogus = tmp_path / "records.json"
    bogus.write_text(json.dumps({"records": [{"feature": "teleport", "environment": "x", "evidence": "y",
                                              "reviewer": "z", "date": "2026-12-11"}]}))
    monkeypatch.setattr(generator, "RECORDS", bogus)
    with pytest.raises(SystemExit, match="invalid qualification record"):
        generator.render()
