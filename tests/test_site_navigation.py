"""The site sidebar lists every published page and stays in sync with the docs tree."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("generate_site_navigation",
                                                  ROOT / "scripts/generate_site_navigation.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_site_navigation"] = module
    spec.loader.exec_module(module)
    return module


def test_navigation_is_current_and_lists_every_published_page() -> None:
    generator = _generator()
    navigation = ROOT / "docs/_data/navigation.yml"
    assert navigation.read_text(encoding="utf-8") == generator.render()
    listed = [item["path"] for s in yaml.safe_load(navigation.read_text())["sections"] for item in s["pages"]]
    assert len(listed) == len(set(listed))
    assert set(listed) == generator.published_pages()
    assert all((ROOT / "docs" / path).is_file() for path in listed)


def test_a_page_outside_every_section_fails_generation() -> None:
    generator = _generator()
    stray = ROOT / "docs" / "_stray_probe_dir"
    page = ROOT / "docs" / "stray-probe.md"
    try:
        page.write_text("# Stray\n")
        with pytest.raises(SystemExit, match="stray-probe.md"):
            generator.render()
    finally:
        page.unlink()
    assert not stray.exists()


def test_layout_uses_the_sidebar_and_keeps_branding_includes() -> None:
    layout = (ROOT / "docs/_layouts/default.html").read_text()
    assert "{%- include sidebar.html -%}" in layout and "{%- include head.html -%}" in layout
    sidebar = (ROOT / "docs/_includes/sidebar.html").read_text()
    assert "site.data.navigation.sections" in sidebar and 'aria-current="page"' in sidebar
