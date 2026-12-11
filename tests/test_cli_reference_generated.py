"""DEX-43: the generated CLI reference matches the parser (drift check)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("generate_cli_reference", ROOT / "scripts/generate_cli_reference.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_reference_is_current() -> None:
    expected = _generator().render()
    current = (ROOT / "docs/reference/CLI.md").read_text(encoding="utf-8")
    assert current == expected, "run: python3 scripts/generate_cli_reference.py"


def test_every_parser_leaf_is_documented_and_unavailable_ones_are_labeled() -> None:
    from antness.cli.availability import COMMANDS

    text = (ROOT / "docs/reference/CLI.md").read_text(encoding="utf-8")
    for spec in COMMANDS:
        assert f"## `antness {spec.name}`" in text, spec.name
        if not spec.available:
            section = text.split(f"## `antness {spec.name}`", 1)[1].split("\n## ", 1)[0]
            assert "performs no operation" in section, spec.name
    assert "undocumented" not in text


def test_rendering_is_deterministic() -> None:
    generator = _generator()
    assert generator.render() == generator.render()
