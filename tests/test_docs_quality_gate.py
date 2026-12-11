"""DEX-47: documentation quality gate."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _checker():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts/check_docs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_docs"] = module
    spec.loader.exec_module(module)
    return module


def test_repository_documentation_has_no_findings() -> None:
    findings, totals = _checker().run()
    assert [str(f) for f in findings] == []
    assert sum(totals.values()) > 0


def test_checker_detects_each_defect_class(tmp_path: Path) -> None:
    checker = _checker()
    (tmp_path / "other.md").write_text("# Real heading\n")
    page = tmp_path / "page.md"
    page.write_text(
        "[gone](missing.md)\n[bad anchor](other.md#nope)\n[good](other.md#real-heading)\n![img](x.png)\n"
        "```json\n{\"a\": }\n```\n"
        "```yaml\nkey: [unclosed\n```\n"
        "```bash\nantness no-such-command\n```\n"
        "```bash\n```\n"
        "Uses `antness.nothing.here`.\n"
        "```text\nunterminated\n"
    )
    findings, _ = checker.check_file(page, {}, {"antness.host.build"})
    messages = " | ".join(f.message for f in findings)

    for expected in ("link target missing: missing.md", "anchor not found: other.md#nope", "image target missing",
                     "invalid JSON", "invalid YAML", "CLI rejects: antness no-such-command", "empty code block",
                     "unknown capability or module: antness.nothing.here", "unterminated code fence"):
        assert expected in messages, expected
    assert "real-heading" not in messages


def test_snippet_classification_never_marks_hardware_or_external_as_safe() -> None:
    checker = _checker()
    assert checker.classify("antness probe flash --confirm abc") == "hardware_required"
    assert checker.classify("antness monitor --duration 5") == "hardware_required"
    assert checker.classify("git clone https://example.invalid/x") == "external_service_required"
    assert checker.classify("antness simulate list\nantness --version") == "executable_safe"
    assert checker.classify("antness build") == "manual"
    assert checker.classify("antness yocto inspect [--build-dir build]") == "illustrative"


def test_only_allowlisted_snippets_execute(tmp_path: Path) -> None:
    checker = _checker()
    page = tmp_path / "safe.md"
    page.write_text("```bash\nantness simulate list\n```\n```bash\nantness build\n```\n")
    assert checker.execute_safe([page]) == []


def test_jekyll_relative_url_links_are_resolved_and_excluded_pages_flagged() -> None:
    checker = _checker()
    page = ROOT / "docs" / "index.md"
    findings = checker.check_links(page, {})
    assert findings == []
    fake = ROOT / "docs" / "_liquid_probe.md"
    try:
        fake.write_text("[a]({{ '/README.html' | relative_url }})\n[b]({{ '/nope.html' | relative_url }})\n")
        messages = [f.message for f in checker.check_links(fake, {})]
    finally:
        fake.unlink()
    assert any("excludes" in m for m in messages) and any("missing: /nope.md" in m for m in messages)


def test_quoted_shell_punctuation_does_not_hide_a_command_from_the_parser() -> None:
    checker = _checker()
    assert checker.antness_commands('antness case finding "a; b" --evidence O-1 --reviewer R') == [
        ["case", "finding", "a; b", "--evidence", "O-1", "--reviewer", "R"]]
    assert checker.antness_commands("antness build | tee log") == []
    assert checker.antness_commands("antness context add $M") == []


def test_user_facing_pages_must_be_reachable_from_the_site() -> None:
    checker = _checker()
    assert checker.check_reachability() == []
    orphan = ROOT / "docs" / "guides" / "_orphan_probe.md"
    try:
        orphan.write_text("# Orphan\n")
        messages = [str(f) for f in checker.check_reachability()]
    finally:
        orphan.unlink()
    assert messages == ["docs/guides/_orphan_probe.md:1: not reachable from the site home page or menu"]
