"""Application dispatch helpers that serialize operations on configured targets."""
from __future__ import annotations

from threading import Event

from antness.core.models import OperationRequest, OperationResult
from antness.evidence.store import MAX_DEVICE_LEASE_SECONDS, EvidenceStore
from antness.platforms.base import PlatformBackend, dispatch_backend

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
