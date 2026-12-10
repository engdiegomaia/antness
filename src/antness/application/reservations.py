"""Local, expiring reservations for configured Antness targets."""

from __future__ import annotations

import getpass
import hashlib
import uuid
from pathlib import Path
from threading import Event
from typing import Any

from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.core.models import OperationRequest, OperationResult
from antness.evidence.store import (
    MAX_DEVICE_LEASE_SECONDS,
    EvidenceStore,
    EvidenceStoreError,
)
from antness.platforms.base import PlatformBackend, dispatch_backend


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
    try:
        lease = store.acquire_device_lease(
            project_id=project_id,
            target_id=target_id,
            owner_principal=_owner(),
            operation_id=f"manual-reservation-{uuid.uuid4().hex}",
            ttl_seconds=ttl_seconds,
        )
    except EvidenceStoreError as error:
        raise ReservationError(str(error)) from error
    return {
        "target_id": target_id,
        "reservation": {
            "reservation_id": lease.lease_id,
            "status": "active",
            "owner": lease.owner_principal,
            "created_at": lease.created_at.isoformat(),
            "expires_at": lease.expires_at.isoformat(),
        },
    }


def release_target(root: Path, reservation_id: str) -> dict[str, Any]:
    """Release a lease held by the current local user."""
    store, _project_id, _targets = _project_store(root)
    try:
        released = store.release_device_lease(
            reservation_id,
            owner_principal=_owner(),
        )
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


_LEASE_COMPLETION_MARGIN_SECONDS = 30


def dispatch_reserved_backend(
    store: EvidenceStore,
    project_id: str,
    backend: PlatformBackend,
    request: OperationRequest,
    *,
    cancellation: Event | None = None,
) -> OperationResult:
    """Dispatch a backend request while holding an exclusive target lease.

    Policy and approval checks remain the caller's responsibility. An uncertain
    result or exception retains the lease until its bounded expiry so a potentially
    active side effect cannot overlap a second operation.
    """
    if request.target is None:
        return dispatch_backend(backend, request, cancellation=cancellation)

    ttl_seconds = request.timeout_seconds + _LEASE_COMPLETION_MARGIN_SECONDS
    if ttl_seconds > MAX_DEVICE_LEASE_SECONDS:
        raise ValueError(
            "operation timeout plus completion margin exceeds the maximum device lease"
        )
    lease = store.acquire_device_lease(
        project_id=project_id,
        target_id=request.target.target_id,
        owner_principal=request.requesting_principal,
        operation_id=request.operation_id,
        ttl_seconds=ttl_seconds,
    )
    result = dispatch_backend(backend, request, cancellation=cancellation)
    if result.details.get("side_effect_state") != "uncertain":
        store.release_device_lease(
            lease.lease_id,
            owner_principal=request.requesting_principal,
        )
    return result
