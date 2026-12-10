# Device Reservations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete EMB-12 with expiring, target-exclusive leases that guard concurrent backend operations.

**Architecture:** Extend the local SQLite `EvidenceStore` with a v2 active lease table while retaining lease history in `device_reservations`. Add an application-level dispatch wrapper that acquires before target backend execution and releases after a known result.

**Tech Stack:** Python 3.11+, SQLite, pytest, Pydantic operation contracts, existing `dispatch_backend` protocol.

**Spec:** `docs/superpowers/specs/2026-12-10-device-reservations-design.md`; task contract in `.antness-development/tasks.json` (`EMB-12`).

## Global Constraints

- `EMB-12`: Provide expiring leases and prevent conflicting concurrent device operations.
- Local SQLite mutations use short `BEGIN IMMEDIATE` transactions and fail visibly.
- Lease ownership is bound to target, project, requesting principal, and operation ID.
- Lease acquisition does not authorize the operation or relax hardware safety requirements.
- No live target, simulator, or hardware operation is part of host validation.

## Review Focus

- Same-target lease acquisition from separate store instances must allow only one winner.
- Expired leases must not block new operations, and a lease must not be renewed or released by a different principal.
- Target/project ownership and lease IDs must be validated before changing persistent state.
- A request with no target must not create a device lease; a targeted request cannot execute when lease acquisition fails.
- Uncertain backend completion must not release the target early.

### Task 1: Persist and enforce active leases

**Files:**
- Modify: `src/antness/evidence/store.py`
- Modify: `src/antness/evidence/__init__.py`
- Modify: `tests/test_evidence_store.py`
- Create: `tests/test_device_reservations.py`

**Interfaces:**
- Consumes: existing `EvidenceStore` transactions, registered projects/targets, and `device_reservations` history.
- Produces: `DeviceLease`, `EvidenceStore.acquire_device_lease`, `renew_device_lease`, `release_device_lease`, `get_active_device_lease`, and a typed lease-conflict error.

- [x] Write and run failing tests for same-target exclusivity, independent targets, owner-bound renewal/release, and expiry/reacquisition.
- [x] Add schema-v2 active lease storage and an in-transaction v1-to-v2 migration.
- [x] Implement bounded lease validation and lifecycle methods with reservation history updates.
- [x] Run focused lease and evidence-store tests.

### Task 2: Guard application backend dispatch

**Files:**
- Create: `src/antness/application/reservations.py`
- Create: `tests/test_reserved_backend_dispatch.py`
- Modify: `src/antness/application/__init__.py`

**Interfaces:**
- Consumes: `EvidenceStore` lease methods and existing `dispatch_backend(backend, request, cancellation=...)`.
- Produces: `dispatch_reserved_backend(store, project_id, backend, request, cancellation=None) -> OperationResult`.

- [x] Write and run failing tests proving conflicting dispatch never invokes the backend and successful dispatch releases its lease.
- [x] Add the wrapper with a timeout-plus-30-second lease and retain the lease for uncertain results or backend exceptions.
- [x] Test targetless operations bypass reservations and targeted dispatch holds one lease throughout backend execution.

### Task 3: Document and verify EMB-12

**Files:**
- Create: `docs/adr/0028-device-reservation-leases.md`
- Modify: `docs/architecture/EVIDENCE_STORE.md`
- Modify: `docs/architecture/HARDWARE_ABSTRACTION.md`

- [x] Document lease bounds, local-process coordination limits, migration, uncertainty behavior, and the separation from authorization.
- [x] Run the complete locked host suites, Ruff, mypy, repository validator, manifest validator, and diff checks.
- [x] Review the change against EMB-12; no hardware access.
