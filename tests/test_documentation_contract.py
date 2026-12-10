from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LINK_PATTERN = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")


def _local_markdown_targets(source: Path) -> list[Path]:
    targets: list[Path] = []
    for raw_target in LINK_PATTERN.findall(source.read_text(encoding="utf-8")):
        target = raw_target.strip().split(maxsplit=1)[0].strip("<>")
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        targets.append((source.parent / parsed.path).resolve())
    return targets


def test_documentation_index_covers_required_topics_and_resolves_local_links() -> None:
    index = ROOT / "docs/README.md"
    content = index.read_text(encoding="utf-8").lower()

    for topic in (
        "install",
        "architecture",
        "workflows",
        "mcu",
        "embedded linux",
        "integrations",
        "safety",
        "migration",
    ):
        assert topic in content

    missing = [
        path.relative_to(ROOT) for path in _local_markdown_targets(index) if not path.is_file()
    ]
    assert not missing, f"Documentation index contains missing local links: {missing}"


def test_migration_guide_describes_current_non_writing_migration_contract() -> None:
    guide = ROOT / "docs/MIGRATION.md"
    content = guide.read_text(encoding="utf-8")

    for required in (
        "migrate_legacy=True",
        "does not write to disk",
        "schema_version: 1",
        "AGENTS.md",
        "--dry-run",
        "rollback",
        "hardware safety",
    ):
        assert required in content

    missing = [
        path.relative_to(ROOT) for path in _local_markdown_targets(guide) if not path.is_file()
    ]
    assert not missing, f"Migration guide contains missing local links: {missing}"


def test_root_readme_links_to_documentation_index_and_migration_guide() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/README.md" in readme
    assert "docs/MIGRATION.md" in readme
