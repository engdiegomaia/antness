"""Local, expiring reservations for configured Antness targets."""

from __future__ import annotations

import getpass
import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.evidence.store import EvidenceStore, EvidenceStoreError


class ReservationError(ValueError):
    """A reservation request could not be safely fulfilled."""


def reserve_target(root: Path, target_id: str, *, ttl_seconds: int = 900) -> dict[str, Any]:
    """Create a bounded lease for a configured target in the local project store."""
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86_400:
        raise ReservationError("lease duration must be between 1 and 86400 seconds")
    store, project_id, targets = _project_store(root)
    target = next((item for item in targets if item.target_id == target_id), None)
    if target is None:
        raise ReservationError("target is not configured in this project")
    now = datetime.now(UTC)
    reservation_id = f"lease-{uuid.uuid4().hex}"
    try:
        lease = store.reserve_target(
            reservation_id=reservation_id,
            project_id=project_id,
            target_id=target_id,
            owner=_owner(),
            expires_at=now + timedelta(seconds=ttl_seconds),
            now=now,
        )
    except EvidenceStoreError as error:
        raise ReservationError(str(error)) from error
    return {"target_id": target_id, "reservation": {"reservation_id": reservation_id, **lease}}


def release_target(root: Path, reservation_id: str) -> dict[str, Any]:
    """Release a lease held by the current local user."""
    store, _project_id, _targets = _project_store(root)
    try:
        released = store.release_target(reservation_id=reservation_id, owner=_owner())
    except EvidenceStoreError as error:
        raise ReservationError(str(error)) from error
    if not released:
        raise ReservationError("reservation is missing, expired, or owned by another user")
    return {"reservation_id": reservation_id, "status": "released"}


def _project_store(root: Path) -> tuple[EvidenceStore, str, tuple[Any, ...]]:
    try:
        loaded = load_configuration_layers(root)
    except (ConfigurationLoadError, OSError, ValueError) as error:
        raise ReservationError(f"could not load project targets: {error}") from error
    project = loaded.layers.project
    if project is None or project.project is None:
        raise ReservationError("project configuration is required for device reservations")
    project_id = "project-" + hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:32]
    store = EvidenceStore(root / ".antness" / "state" / "evidence.sqlite3")
    store.put_project(project_id, {"name": project.project.name, "root": str(root.resolve())})
    targets = tuple(project.targets or ())
    for target in targets:
        store.put_target(target, project_id=project_id)
    return store, project_id, targets


def _owner() -> str:
    raw = getpass.getuser()
    normalized = "".join(
        character if character.isascii() and (character.isalnum() or character in "._-") else "-"
        for character in raw
    )
    return f"local-{normalized[:110] or 'user'}"
