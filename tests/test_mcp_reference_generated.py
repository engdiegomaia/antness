"""DEX-44: the generated MCP reference matches the registry and the canonical server."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("mcp")
ROOT = Path(__file__).resolve().parents[1]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("generate_mcp_reference", ROOT / "scripts/generate_mcp_reference.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mcp_reference_is_current() -> None:
    current = (ROOT / "docs/reference/MCP_TOOLS.md").read_text(encoding="utf-8")
    assert current == _generator().render(), "run: python3 scripts/generate_mcp_reference.py"


def test_every_registered_tool_is_documented_and_served() -> None:
    from antness.mcp.registry import MCP_TOOLS

    generator = _generator()
    served = {tool.name for tool in generator._server_tools()}
    text = (ROOT / "docs/reference/MCP_TOOLS.md").read_text(encoding="utf-8")
    for spec in MCP_TOOLS:
        assert spec.name in served
        assert f"## {spec.name}" in text


def test_registry_server_mismatch_fails_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    generator = _generator()
    real = generator._server_tools
    monkeypatch.setattr(generator, "_server_tools", lambda: real()[1:])
    with pytest.raises(SystemExit, match="mismatch"):
        generator.render()
