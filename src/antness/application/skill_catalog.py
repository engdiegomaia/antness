"""Agent Skills bundled with the SDK and installed into projects by ``antness init``."""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import PurePosixPath

SCOPE_ORDER = ("shared", "mcu", "linux-embedded")
_SCOPE_TITLES = {
    "shared": "Shared",
    "mcu": "MCU",
    "linux-embedded": "Embedded Linux",
}


@dataclass(frozen=True)
class BundledSkill:
    name: str
    scope: str
    load_when: str


def _catalog_root() -> Traversable:
    return files("antness.skill_catalog")


def bundled_skills() -> tuple[BundledSkill, ...]:
    """Return the bundled skills in routing-index order."""
    index = json.loads(_catalog_root().joinpath("index.json").read_text(encoding="utf-8"))
    return tuple(
        BundledSkill(name=name, scope=entry["scope"], load_when=entry["load_when"])
        for name, entry in index["skills"].items()
    )


def _walk(directory: Traversable, prefix: PurePosixPath) -> dict[PurePosixPath, bytes]:
    collected: dict[PurePosixPath, bytes] = {}
    for entry in sorted(directory.iterdir(), key=lambda item: item.name):
        if entry.name == "__pycache__":
            continue
        relative = prefix / entry.name
        if entry.is_dir():
            collected.update(_walk(entry, relative))
        else:
            collected[relative] = entry.read_bytes()
    return collected


def selected_skills(
    track_ids: list[str], names: list[str] | None = None
) -> tuple[BundledSkill, ...]:
    """Return named skills, or shared skills plus the skills for the given track scopes."""
    if names is not None:
        wanted = set(names)
        return tuple(skill for skill in bundled_skills() if skill.name in wanted)
    scopes = {"shared", *track_ids}
    return tuple(skill for skill in bundled_skills() if skill.scope in scopes)


def files_for(skill: BundledSkill) -> dict[PurePosixPath, bytes]:
    """Return project paths and contents for one bundled skill."""
    prefix = PurePosixPath(".ai/skills") / skill.scope / skill.name
    return _walk(_catalog_root().joinpath(skill.scope, skill.name), prefix)


def skill_files(
    track_ids: list[str], names: list[str] | None = None
) -> dict[PurePosixPath, bytes]:
    """Return project paths and contents for every selected skill."""
    root = _catalog_root()
    generated: dict[PurePosixPath, bytes] = {}
    for skill in selected_skills(track_ids, names):
        prefix = PurePosixPath(".ai/skills") / skill.scope / skill.name
        generated.update(_walk(root.joinpath(skill.scope, skill.name), prefix))
    return generated


def skill_index_markdown(track_ids: list[str], names: list[str] | None = None) -> str:
    """Render the routing table written to ``.ai/skills/README.md``."""
    chosen = selected_skills(track_ids, names)
    lines = [
        "# Project Agent Skills",
        "",
        "Load the one skill whose condition matches the task before acting; add a second only",
        "when the task genuinely spans two. Each skill keeps detailed `references/` files that",
        "are read only when its `SKILL.md` points to them. Skills are guidance, not an",
        "authorization boundary: review any bundled script before running it.",
        "",
        "Add project-specific skills as `<scope>/<skill-name>/SKILL.md`.",
    ]
    for scope in SCOPE_ORDER:
        rows = [skill for skill in chosen if skill.scope == scope]
        if not rows:
            continue
        lines.extend(
            ["", f"## {_SCOPE_TITLES[scope]} (`{scope}/`)", "", "| Skill | Load when |", "|---|---|"]
        )
        lines.extend(f"| `{skill.name}` | {skill.load_when} |" for skill in rows)
    return "\n".join(lines) + "\n"
