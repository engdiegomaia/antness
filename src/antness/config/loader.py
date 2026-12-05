"""Bounded configuration file loading without implicit rewrites."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from antness.config.migrations import (
    ConfigLayer,
    ConfigurationMigrationError,
    MigrationResult,
    migrate_document,
)
from antness.config.models import ConfigurationLayers

MAX_CONFIGURATION_FILE_BYTES = 2_000_000


class ConfigurationLoadError(ValueError):
    """A configuration file is missing, unsafe, malformed, or invalid."""


@dataclass(frozen=True, slots=True)
class LoadedConfiguration:
    layers: ConfigurationLayers
    migrations: tuple[MigrationResult, ...]


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationLoadError(f"duplicate configuration key: {key}")
        result[key] = value
    return result


def _reject_nonstandard_constant(value: str) -> None:
    raise ConfigurationLoadError(f"non-standard JSON numeric constant: {value}")


def _read_document(path: Path, *, required: bool, config_root: Path) -> dict[str, Any]:
    if not path.exists():
        if path.is_symlink():
            raise ConfigurationLoadError(f"configuration path is a dangling symlink: {path.name}")
        if required:
            raise ConfigurationLoadError(f"required configuration file is missing: {path.name}")
        return {}
    if not path.is_file():
        raise ConfigurationLoadError(f"configuration path is not a file: {path.name}")
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(config_root)
    except (OSError, ValueError) as error:
        raise ConfigurationLoadError(f"configuration path escapes .antness/: {path.name}") from error
    try:
        size = resolved.stat().st_size
    except OSError as error:
        raise ConfigurationLoadError(f"cannot inspect configuration file {path.name}") from error
    if size > MAX_CONFIGURATION_FILE_BYTES:
        raise ConfigurationLoadError(
            f"configuration file {path.name} exceeds {MAX_CONFIGURATION_FILE_BYTES} bytes"
        )
    try:
        document = json.loads(
            resolved.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_nonstandard_constant,
        )
    except ConfigurationLoadError:
        raise
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise ConfigurationLoadError(f"cannot parse configuration file {path.name}: {type(error).__name__}") from error
    if not isinstance(document, dict):
        raise ConfigurationLoadError(f"configuration file {path.name} must contain a JSON object")
    return document


def load_configuration_layers(
    workspace: Path,
    *,
    migrate_legacy: bool = False,
) -> LoadedConfiguration:
    """Load and validate all configuration layers without writing any files.

    When `migrate_legacy` is explicitly true, unversioned local/state values are
    transformed in memory and returned as migration records. Applying those
    documents to disk remains a separate caller-controlled operation.
    """
    root = workspace.resolve()
    config_dir = root / ".antness"
    try:
        config_root = config_dir.resolve(strict=True)
        config_root.relative_to(root)
    except FileNotFoundError:
        raise ConfigurationLoadError("required configuration directory is missing: .antness") from None
    except (OSError, ValueError) as error:
        raise ConfigurationLoadError("configuration directory escapes the workspace") from error

    project = _read_document(config_dir / "project.json", required=True, config_root=config_root)
    local_path = config_dir / "local.json"
    state_path = config_dir / "state.json"
    local = _read_document(local_path, required=False, config_root=config_root)
    state = _read_document(state_path, required=False, config_root=config_root)
    migrations: list[MigrationResult] = []

    try:
        project_result = migrate_document(ConfigLayer.PROJECT, project)
    except ConfigurationMigrationError as error:
        raise ConfigurationLoadError(f"project.json migration failed: {error}") from error
    project = project_result.document
    if project_result.changed:
        migrations.append(project_result)
    if migrate_legacy:
        present_documents = (
            (ConfigLayer.LOCAL, local, local_path.exists()),
            (ConfigLayer.STATE, state, state_path.exists()),
        )
        for layer, document, present in present_documents:
            if not present:
                continue
            try:
                result = migrate_document(layer, document)
            except ConfigurationMigrationError as error:
                raise ConfigurationLoadError(
                    f"{layer.value}.json migration failed: {error}"
                ) from error
            if result.changed:
                migrations.append(result)
            if layer is ConfigLayer.LOCAL:
                local = result.document
            else:
                state = result.document

    try:
        layers = ConfigurationLayers.model_validate(
            {"project": project, "local": local, "state": state}
        )
    except ValidationError as error:
        details = "; ".join(
            f"{'.'.join(map(str, item['loc'])) or 'configuration'}: {item['msg']}"
            for item in error.errors(include_input=False, include_context=False)
        )
        raise ConfigurationLoadError(f"configuration validation failed: {details}") from error
    return LoadedConfiguration(layers=layers, migrations=tuple(migrations))
