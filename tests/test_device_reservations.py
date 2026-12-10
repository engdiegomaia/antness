"""Host-only tests for persistent, target-exclusive device leases."""
from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest

from antness.core.models import TargetIdentity
from antness.evidence.store import (
    MAX_DEVICE_LEASE_SECONDS,
    DeviceLeaseConflictError,
    EvidenceStore,
    EvidenceStoreValidationError,
)

TARGET = TargetIdentity(target_id="board-lease-1", kind="board")
OTHER_TARGET = TargetIdentity(target_id="board-lease-2", kind="board")


def prepared_store(path: Path) -> EvidenceStore:
    store = EvidenceStore(path)
    store.put_project("project-lease", {"name": "lease fixture"})
    store.put_target(TARGET, project_id="project-lease")
    store.put_target(OTHER_TARGET, project_id="project-lease")
    return store


def acquire(store: EvidenceStore, *, target_id: str = TARGET.target_id, **overrides: object):
    arguments: dict[str, object] = {
        "project_id": "project-lease",
        "target_id": target_id,
        "owner_principal": "agent:one",
        "operation_id": "op-reserved-1",
        "ttl_seconds": 60,
    }
    arguments.update(overrides)
    return store.acquire_device_lease(**arguments)  # type: ignore[arg-type]


def expire_lease(store: EvidenceStore, lease_id: str) -> None:
    expired_at = (datetime.now(UTC) - timedelta(seconds=1)).isoformat(timespec="microseconds")
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE device_leases SET expires_at = ? WHERE lease_id = ?",
            (expired_at, lease_id),
        )


def test_leases_are_exclusive_per_target_and_independent_between_targets(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "evidence.sqlite3")

    first = acquire(store)
    other_target_lease = acquire(store, target_id=OTHER_TARGET.target_id)

    assert first.target_id == TARGET.target_id
    assert first.owner_principal == "agent:one"
    assert first.expires_at == first.created_at + timedelta(seconds=60)
    assert other_target_lease.target_id == OTHER_TARGET.target_id
    with pytest.raises(DeviceLeaseConflictError, match="active lease"):
        acquire(store, operation_id="op-reserved-2", owner_principal="agent:two")
    history = store.get("reservation", first.lease_id)
    assert json.loads(history["payload_json"])["status"] == "active"


def test_expired_lease_can_be_reacquired_and_history_records_expiry(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "evidence.sqlite3")
    original = acquire(store, ttl_seconds=10)
    expire_lease(store, original.lease_id)

    replacement = acquire(
        store,
        operation_id="op-reserved-2",
        owner_principal="agent:two",
    )

    assert replacement.lease_id != original.lease_id
    original_history = store.get("reservation", original.lease_id)
    assert json.loads(original_history["payload_json"])["status"] == "expired"


def test_renewal_and_release_are_bound_to_lease_owner(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "evidence.sqlite3")
    lease = acquire(store, ttl_seconds=10)

    with pytest.raises(EvidenceStoreValidationError, match="owner"):
        store.renew_device_lease(
            lease.lease_id,
            owner_principal="agent:two",
            ttl_seconds=30,
        )
    with pytest.raises(EvidenceStoreValidationError, match="owner"):
        store.release_device_lease(lease.lease_id, owner_principal="agent:two")

    renewal_started = datetime.now(UTC)
    renewed = store.renew_device_lease(lease.lease_id, owner_principal="agent:one", ttl_seconds=30)
    assert renewed.expires_at >= renewal_started + timedelta(seconds=30)
    assert store.release_device_lease(
        lease.lease_id, owner_principal="agent:one"
    ) is True
    assert store.release_device_lease(
        lease.lease_id, owner_principal="agent:one"
    ) is False
    history = store.get("reservation", lease.lease_id)
    assert json.loads(history["payload_json"])["status"] == "released"


def test_expired_lease_renewal_commits_expiry_to_history(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "evidence.sqlite3")
    lease = acquire(store, ttl_seconds=10)
    expire_lease(store, lease.lease_id)

    with pytest.raises(EvidenceStoreValidationError, match="expired"):
        store.renew_device_lease(
            lease.lease_id,
            owner_principal="agent:one",
            ttl_seconds=30,
        )

    history = store.get("reservation", lease.lease_id)
    assert json.loads(history["payload_json"])["status"] == "expired"
    assert store.get_active_device_lease(TARGET.target_id) is None


def test_lease_duration_and_target_project_are_validated(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "evidence.sqlite3")

    with pytest.raises(ValueError, match="ttl_seconds"):
        acquire(store, ttl_seconds=MAX_DEVICE_LEASE_SECONDS + 1)
    with pytest.raises(EvidenceStoreValidationError, match="target does not belong"):
        store.acquire_device_lease(
            project_id="other-project",
            target_id=TARGET.target_id,
            owner_principal="agent:one",
            operation_id="op-other-project",
            ttl_seconds=10,
        )


def test_concurrent_store_instances_allow_only_one_same_target_lease(tmp_path: Path) -> None:
    database = tmp_path / "evidence.sqlite3"
    first_store = prepared_store(database)
    second_store = EvidenceStore(database)
    barrier = Barrier(2)

    def attempt(store: EvidenceStore, operation_id: str) -> str:
        barrier.wait(timeout=3)
        try:
            return store.acquire_device_lease(
                project_id="project-lease",
                target_id=TARGET.target_id,
                owner_principal=f"agent:{operation_id}",
                operation_id=operation_id,
                ttl_seconds=60,
            ).lease_id
        except DeviceLeaseConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda item: attempt(*item), ((first_store, "op-a"), (second_store, "op-b"))))

    assert outcomes.count("conflict") == 1
    assert sum(outcome != "conflict" for outcome in outcomes) == 1


def test_schema_v1_migrates_active_lease_table_without_losing_reservation_history(
    tmp_path: Path,
) -> None:
    database = tmp_path / "evidence.sqlite3"
    store = prepared_store(database)
    reservation = acquire(store)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE device_leases")
        connection.execute("PRAGMA user_version = 1")

    migrated = EvidenceStore(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM device_leases").fetchone()[0] == 0
    history = migrated.get("reservation", reservation.lease_id)
    assert json.loads(history["payload_json"])["status"] == "active"
