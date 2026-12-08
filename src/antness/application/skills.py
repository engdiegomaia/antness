"""Static validation for the canonical Antness Agent Skills catalog."""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_MAX_SKILLS = 256
_MAX_CATEGORIES = 16
_MAX_CATALOG_ENTRIES = 512
_MAX_SKILL_BYTES = 512 * 1024
_MAX_FRONTMATTER_BYTES = 64 * 1024
_MAX_SCRIPT_FILES = 128
_MAX_SCRIPT_BYTES = 2 * 1024 * 1024
_STANDARD_FIELDS = frozenset(
    {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
)
_ANTNESS_FIELDS = frozenset({"track", "scope", "kind", "risk", "dependencies"})
_KNOWN_SCOPES = frozenset({"both", "linux-embedded", "mcu", "mcu-tools", "shared"})
_CATEGORY_SCOPES = {
    "linux-embedded": frozenset({"linux-embedded"}),
    "mcu": frozenset({"mcu"}),
    "mcu-tools": frozenset({"mcu"}),
    "shared": frozenset({"both", "shared"}),
}
_MARKDOWN_LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


class SkillCatalogError(RuntimeError):
    """The catalog cannot be inspected safely or its parser dependency is absent."""


@dataclass(slots=True)
class _Skill:
    name: str
    relative_path: str
    category: str
    path: Path
    metadata: dict[str, Any]
    body: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    scripts: list[dict[str, Any]] = field(default_factory=list)


def validate_skill_catalog(project_root: Path) -> dict[str, Any]:
    """Validate skill metadata, scope, local dependencies, and script boundaries.

    Bundled scripts are inspected as files only. This function never imports or runs
    skill-provided code.
    """
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError as error:
        raise SkillCatalogError(
            "install antness-sdk[skills] to validate Agent Skills YAML"
        ) from error

    root = project_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise SkillCatalogError("skill validation root must be a directory")
    ant_dir = root / ".ai"
    catalog = ant_dir / "skills"
    if ant_dir.is_symlink() or catalog.is_symlink():
        return _catalog_error(".ai/skills must not be a symlink")
    if not catalog.is_dir():
        return _catalog_error("skill catalog not found: .ai/skills")

    categories: list[Path] = []
    errors: list[str] = []
    warnings: list[str] = []
    try:
        with os.scandir(catalog) as entries:
            catalog_entries = []
            for entry in entries:
                catalog_entries.append(entry)
                if len(catalog_entries) > _MAX_CATALOG_ENTRIES:
                    errors.append(f"skill catalog exceeds {_MAX_CATALOG_ENTRIES} entries")
                    break
            for entry in sorted(catalog_entries, key=lambda item: item.name):
                if entry.is_symlink():
                    errors.append(f"{entry.name}: category directory must not be a symlink")
                elif entry.is_dir(follow_symlinks=False):
                    categories.append(Path(entry.path))
                else:
                    warnings.append(f"{entry.name}: ignored non-directory catalog entry")
            if len(categories) > _MAX_CATEGORIES:
                errors.append(f"skill catalog exceeds {_MAX_CATEGORIES} categories")
    except OSError as error:
        raise SkillCatalogError("skill catalog cannot be listed safely") from error

    skills: list[_Skill] = []
    for category_dir in categories:
        category = category_dir.name
        if category not in _CATEGORY_SCOPES:
            errors.append(f"{category}: unknown Antness skill scope category")
        try:
            with os.scandir(category_dir) as entries:
                child_entries = []
                for entry in entries:
                    child_entries.append(entry)
                    if len(child_entries) > _MAX_SKILLS:
                        errors.append(f"{category}: category exceeds {_MAX_SKILLS} entries")
                        break
                child_entries.sort(key=lambda item: item.name)
        except OSError:
            errors.append(f"{category}: category directory cannot be listed safely")
            continue
        for entry in child_entries:
            relative = f"{category}/{entry.name}"
            if entry.is_symlink():
                errors.append(f"{relative}: skill directory must not be a symlink")
                continue
            if not entry.is_dir(follow_symlinks=False):
                warnings.append(f"{relative}: ignored non-directory skill entry")
                continue
            if len(skills) >= _MAX_SKILLS:
                errors.append(f"skill catalog exceeds {_MAX_SKILLS} entries")
                break
            skill = _load_skill(Path(entry.path), category, yaml)
            skills.append(skill)
            errors.extend(f"{relative}: {message}" for message in skill.errors)
            warnings.extend(f"{relative}: {message}" for message in skill.warnings)

    names: dict[str, _Skill] = {}
    for skill in skills:
        previous = names.get(skill.name)
        if previous is not None:
            message = f"duplicate skill name '{skill.name}' also used by {previous.relative_path}"
            skill.errors.append(message)
            previous.errors.append(message)
            errors.append(f"{skill.relative_path}: {message}")
        else:
            names[skill.name] = skill

    for skill in skills:
        for dependency in skill.dependencies:
            if dependency not in names:
                message = f"unknown skill dependency '{dependency}'"
                skill.errors.append(message)
                errors.append(f"{skill.relative_path}: {message}")
    _validate_dependency_cycles(skills, errors)
    for skill in skills:
        _validate_resources(skill, catalog, errors)
        _inventory_scripts(skill, errors)

    result_skills = [
        {
            "name": skill.name,
            "path": skill.relative_path,
            "scope": skill.metadata.get("scope", skill.metadata.get("track", skill.category)),
            "compatibility": skill.metadata.get("compatibility"),
            "dependencies": sorted(set(skill.dependencies)),
            "resources": sorted(set(skill.resources)),
            "scripts": sorted(skill.scripts, key=lambda item: item["path"]),
            "valid": not skill.errors,
        }
        for skill in sorted(skills, key=lambda item: item.relative_path)
    ]
    return {
        "catalog": ".ai/skills",
        "skill_count": len(skills),
        "script_execution": "not-performed",
        "valid": not errors,
        "skills": result_skills,
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "validated_on": "host",
    }


def _catalog_error(message: str) -> dict[str, Any]:
    return {
        "catalog": ".ai/skills",
        "skill_count": 0,
        "script_execution": "not-performed",
        "valid": False,
        "skills": [],
        "errors": [message],
        "warnings": [],
        "validated_on": "host",
    }


def _load_skill(path: Path, category: str, yaml: Any) -> _Skill:
    relative = f"{category}/{path.name}"
    skill = _Skill(path.name, relative, category, path, {}, "")
    document = path / "SKILL.md"
    try:
        if document.is_symlink():
            raise ValueError("symlinks are not allowed")
        content = _read_regular_file(document, _MAX_SKILL_BYTES)
    except (OSError, ValueError) as error:
        skill.errors.append(f"SKILL.md cannot be read safely: {error}")
        return skill

    if not content.startswith("---\n"):
        skill.errors.append("SKILL.md must begin with YAML frontmatter")
        skill.body = content
        return skill
    closing = re.search(r"(?m)^---\s*$", content[4:])
    if closing is None:
        skill.errors.append("SKILL.md frontmatter has no closing delimiter")
        skill.body = content
        return skill
    frontmatter_end = 4 + closing.start()
    frontmatter = content[4:frontmatter_end]
    if len(frontmatter.encode("utf-8")) > _MAX_FRONTMATTER_BYTES:
        skill.errors.append("SKILL.md frontmatter exceeds the size limit")
        return skill
    skill.body = content[4 + closing.end() :].lstrip("\r\n")
    try:
        if any(
            isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken))
            for token in yaml.scan(frontmatter)
        ):
            skill.errors.append("YAML anchors and aliases are not supported in skill metadata")
            return skill
        parsed = yaml.load(frontmatter, Loader=_unique_key_loader(yaml))
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        skill.errors.append(f"invalid YAML frontmatter: {type(error).__name__}")
        return skill
    if not isinstance(parsed, dict) or not all(isinstance(key, str) for key in parsed):
        skill.errors.append("SKILL.md frontmatter must be a string-keyed mapping")
        return skill
    skill.metadata = parsed
    _validate_metadata(skill)
    return skill


def _unique_key_loader(yaml: Any) -> type[Any]:
    class Loader(yaml.SafeLoader):  # type: ignore[misc]
        pass

    def construct_mapping(loader: Any, node: Any, deep: bool = False) -> dict[Any, Any]:
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            try:
                duplicate = key in mapping
            except TypeError as error:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    "found an unhashable key",
                    key_node.start_mark,
                ) from error
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"duplicate key {key!r}",
                    key_node.start_mark,
                )
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)
    return Loader


def _validate_metadata(skill: _Skill) -> None:
    metadata = skill.metadata
    unknown = set(metadata) - _STANDARD_FIELDS - _ANTNESS_FIELDS
    if unknown:
        skill.errors.append(f"unsupported frontmatter fields: {', '.join(sorted(unknown))}")

    name = metadata.get("name")
    if not isinstance(name, str) or not name or len(name) > 64:
        skill.errors.append("name must be a non-empty string of at most 64 characters")
    elif (
        name != name.lower()
        or name.startswith("-")
        or name.endswith("-")
        or "--" in name
        or not all(character.isalnum() or character == "-" for character in name)
    ):
        skill.errors.append("name must use lowercase alphanumeric characters and single hyphens")
    elif name != skill.path.name:
        skill.errors.append(f"name '{name}' must match its directory '{skill.path.name}'")
    else:
        skill.name = name

    description = metadata.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        skill.errors.append("description must be non-empty and at most 1024 characters")

    compatibility = metadata.get("compatibility")
    if compatibility is not None and (
        not isinstance(compatibility, str) or not compatibility.strip() or len(compatibility) > 500
    ):
        skill.errors.append("compatibility must be a non-empty string of at most 500 characters")

    license_value = metadata.get("license")
    if license_value is not None and (
        not isinstance(license_value, str) or not license_value.strip()
    ):
        skill.errors.append("license must be a non-empty string when provided")

    allowed_tools = metadata.get("allowed-tools")
    if allowed_tools is not None and (
        not isinstance(allowed_tools, str) or "\n" in allowed_tools or "\r" in allowed_tools
    ):
        skill.errors.append("allowed-tools must be a single-line space-separated string")
    elif allowed_tools:
        skill.warnings.append("allowed-tools is experimental and support varies between harnesses")

    extra_metadata = metadata.get("metadata")
    if extra_metadata is not None and (
        not isinstance(extra_metadata, dict)
        or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in extra_metadata.items()
        )
    ):
        skill.errors.append("metadata must map string keys to string values")

    track = metadata.get("track")
    scope = metadata.get("scope")
    if track is not None and (not isinstance(track, str) or track not in _KNOWN_SCOPES):
        skill.errors.append(f"track must be one of {', '.join(sorted(_KNOWN_SCOPES))}")
    scope_values: list[str] = []
    if scope is not None:
        values = [scope] if isinstance(scope, str) else scope
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value in _KNOWN_SCOPES for value in values)
        ):
            skill.errors.append(
                f"scope must be a scope name or list from {', '.join(sorted(_KNOWN_SCOPES))}"
            )
        else:
            scope_values = values
            if track is not None and values != [track]:
                skill.errors.append("scope and track declarations conflict")
    elif isinstance(track, str) and track in _KNOWN_SCOPES:
        scope_values = [track]
    expected = _CATEGORY_SCOPES.get(skill.category)
    if expected and any(value not in expected for value in scope_values):
        skill.errors.append(
            f"declared scope is incompatible with catalog category '{skill.category}'"
        )

    kind = metadata.get("kind")
    if kind is not None and (not isinstance(kind, str) or not kind.strip()):
        skill.errors.append("kind must be a non-empty string when provided")
    risk = metadata.get("risk")
    if risk is not None and (not isinstance(risk, str) or not risk.strip()):
        skill.errors.append("risk must be a non-empty string when provided")
    if kind == "executable" and not isinstance(risk, str):
        skill.errors.append("executable skills must declare Antness risk guidance")

    dependencies = metadata.get("dependencies", [])
    if isinstance(extra_metadata, dict) and "dependencies" in extra_metadata and dependencies == []:
        dependency_value = extra_metadata["dependencies"]
        if isinstance(dependency_value, str):
            dependencies = [item.strip() for item in dependency_value.split(",") if item.strip()]
        else:
            skill.errors.append("metadata.dependencies must be a comma-separated string")
    if not isinstance(dependencies, list) or not all(
        isinstance(item, str) and item and item == item.strip() for item in dependencies
    ):
        skill.errors.append("dependencies must be a list of skill names")
    else:
        if len(set(dependencies)) != len(dependencies):
            skill.errors.append("dependencies must not contain duplicate skill names")
        skill.dependencies = dependencies


def _validate_dependency_cycles(skills: list[_Skill], errors: list[str]) -> None:
    graph = {skill.name: skill.dependencies for skill in skills if skill.name}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str, trail: tuple[str, ...]) -> None:
        if name in visiting:
            cycle = " -> ".join((*trail, name))
            message = f"skill dependency cycle: {cycle}"
            errors.append(message)
            cycle_names = {*trail, name}
            for skill in skills:
                if skill.name in cycle_names:
                    skill.errors.append(message)
            return
        if name in visited:
            return
        visiting.add(name)
        for dependency in graph.get(name, []):
            if dependency in graph:
                visit(dependency, (*trail, name))
        visiting.remove(name)
        visited.add(name)

    for name in sorted(graph):
        visit(name, ())


def _validate_resources(skill: _Skill, catalog: Path, errors: list[str]) -> None:
    for match in _MARKDOWN_LINK.finditer(skill.body):
        target = match.group(1).strip().split(maxsplit=1)[0].strip("<>")
        parsed = urlsplit(target)
        if parsed.scheme.lower() in {"http", "https", "mailto"}:
            continue
        if parsed.scheme or parsed.netloc:
            _skill_error(skill, errors, f"unsupported resource URI '{target}'")
            continue
        if not parsed.path:
            continue
        candidate = Path(parsed.path)
        if candidate.is_absolute():
            _skill_error(skill, errors, "resource link escapes the skill directory")
            continue
        current = skill.path
        unsafe = False
        for part in candidate.parts:
            current = current / part
            try:
                if current.is_symlink():
                    unsafe = True
                    break
            except OSError:
                unsafe = True
                break
        try:
            resolved = (skill.path / candidate).resolve(strict=True)
            resolved.relative_to(catalog.resolve(strict=True))
        except (OSError, ValueError):
            _skill_error(skill, errors, f"missing or escaping resource '{parsed.path}'")
            continue
        if unsafe:
            _skill_error(skill, errors, f"resource '{parsed.path}' contains a symlink")
            continue
        skill.resources.append(parsed.path)


def _inventory_scripts(skill: _Skill, errors: list[str]) -> None:
    scripts_dir = skill.path / "scripts"
    if not scripts_dir.exists() and not scripts_dir.is_symlink():
        return
    if scripts_dir.is_symlink() or not scripts_dir.is_dir():
        _skill_error(skill, errors, "scripts must be a regular directory, not a symlink")
        return
    count = 0
    directory_count = 0
    total_bytes = 0
    pending_directories = [scripts_dir]
    while pending_directories:
        current_path = pending_directories.pop()
        directory_count += 1
        if directory_count > _MAX_SCRIPT_FILES:
            _skill_error(
                skill, errors, f"scripts directory exceeds {_MAX_SCRIPT_FILES} subdirectories"
            )
            return
        try:
            entries = os.scandir(current_path)
        except OSError:
            relative_dir = current_path.relative_to(skill.path).as_posix()
            _skill_error(skill, errors, f"script directory '{relative_dir}' cannot be read")
            continue
        with entries:
            for entry in entries:
                path = Path(entry.path)
                relative = path.relative_to(skill.path).as_posix()
                try:
                    if entry.is_symlink():
                        _skill_error(skill, errors, f"script resource '{relative}' is a symlink")
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if directory_count + len(pending_directories) >= _MAX_SCRIPT_FILES:
                            _skill_error(
                                skill,
                                errors,
                                f"scripts directory exceeds {_MAX_SCRIPT_FILES} subdirectories",
                            )
                            return
                        pending_directories.append(path)
                        continue
                    metadata = entry.stat(follow_symlinks=False)
                except OSError:
                    _skill_error(skill, errors, f"script resource '{relative}' cannot be inspected")
                    continue
                if not stat.S_ISREG(metadata.st_mode):
                    _skill_error(
                        skill, errors, f"script resource '{relative}' is not a regular file"
                    )
                    continue
                count += 1
                total_bytes += metadata.st_size
                if count > _MAX_SCRIPT_FILES:
                    _skill_error(
                        skill, errors, f"scripts directory exceeds {_MAX_SCRIPT_FILES} files"
                    )
                    return
                if metadata.st_size > _MAX_SCRIPT_BYTES:
                    _skill_error(skill, errors, f"script '{relative}' exceeds the size limit")
                skill.scripts.append(
                    {
                        "path": relative,
                        "size_bytes": metadata.st_size,
                        "executable": bool(metadata.st_mode & 0o111),
                    }
                )
    if total_bytes > _MAX_SCRIPT_FILES * _MAX_SCRIPT_BYTES:
        _skill_error(skill, errors, "total script bytes exceed the catalog limit")
    if skill.scripts and skill.metadata.get("kind") != "executable":
        skill.warnings.append("bundled scripts are untrusted and are never executed by validation")


def _read_regular_file(path: Path, limit: int) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("not a regular file")
        if metadata.st_size > limit:
            raise ValueError("file exceeds the size limit")
        chunks: list[bytes] = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(descriptor, min(64 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > limit:
            raise ValueError("file exceeds the size limit")
        return data.decode("utf-8")
    finally:
        os.close(descriptor)


def _skill_error(skill: _Skill, errors: list[str], message: str) -> None:
    skill.errors.append(message)
    errors.append(f"{skill.relative_path}: {message}")
