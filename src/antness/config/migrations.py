"""Explicit, in-memory migrations for configuration document versions."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ConfigLayer(StrEnum):
    PROJECT = "project"
    LOCAL = "local"
    STATE = "state"


class ConfigurationMigrationError(ValueError):
    """A configuration document cannot be migrated safely."""


@dataclass(frozen=True, slots=True)
class MigrationResult:
    layer: ConfigLayer
    document: dict[str, Any]
    from_version: int | None
    to_version: int
    migration_id: str | None

    @property
    def changed(self) -> bool:
        return self.migration_id is not None


def migrate_document(layer: ConfigLayer | str, document: Mapping[str, Any]) -> MigrationResult:
    """Transform one supported document to v1 without writing it to disk.

    Unversioned local/state files predate schema metadata and receive an explicit
    `*_unversioned_to_v1` migration. Project v1 already has an established integer
    version and is validated without a migration.
    """
    try:
        selected_layer = ConfigLayer(layer)
    except ValueError as error:
        raise ConfigurationMigrationError(f"unknown configuration layer: {layer}") from error
    if not isinstance(document, Mapping):
        raise ConfigurationMigrationError(f"{selected_layer.value}.json must contain an object")

    migrated = deepcopy(dict(document))
    if selected_layer is ConfigLayer.PROJECT:
        version = migrated.get("schema_version")
        if type(version) is not int or version != 1:
            raise ConfigurationMigrationError("project.json requires supported integer schema_version 1")
        return MigrationResult(selected_layer, migrated, 1, 1, None)

    if "schema_version" not in migrated:
        migrated["schema_version"] = 1
        return MigrationResult(
            selected_layer,
            migrated,
            None,
            1,
            f"{selected_layer.value}_unversioned_to_v1",
        )

    version = migrated["schema_version"]
    if type(version) is not int or version != 1:
        raise ConfigurationMigrationError(
            f"{selected_layer.value}.json has unsupported schema_version; expected integer 1"
        )
    return MigrationResult(selected_layer, migrated, 1, 1, None)
