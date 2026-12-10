"""Provider validation provenance contracts and persistence integration."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from antness.agents.validation import ProviderValidationRecord, ProviderValidationSource
from antness.evidence.store import EvidenceStore

NOW = datetime(2026, 12, 8, 18, tzinfo=UTC)
CONFIGURATION_ID = UUID("a5c4d198-d47b-4890-a217-765ed4ce34c9")


def record(
    source: ProviderValidationSource,
    *,
    configuration_id: UUID | None = None,
    evidence_id: str = "provider-check-1",
) -> ProviderValidationRecord:
    return ProviderValidationRecord(
        evidence_id=evidence_id,
        provider_id="mock" if source == ProviderValidationSource.MOCK else "codex",
        check_id="session-contract",
        source=source,
        status="passed",
        configuration_id=configuration_id,
        started_at=NOW,
        completed_at=NOW + timedelta(seconds=1),
    )


def test_provider_validation_records_keep_mock_and_live_categories_separate(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-1", {})

    store.save_provider_validation_evidence(
        record(ProviderValidationSource.MOCK), project_id="project-1"
    )
    store.save_provider_validation_evidence(
        record(
            ProviderValidationSource.LIVE_PROVIDER,
            configuration_id=CONFIGURATION_ID,
            evidence_id="provider-check-2",
        ),
        project_id="project-1",
    )

    mock_row = store.get("validation_evidence", "provider-check-1")
    live_row = store.get("validation_evidence", "provider-check-2")
    assert mock_row is not None
    assert live_row is not None
    mock = json.loads(mock_row["payload_json"])
    live = json.loads(live_row["payload_json"])
    assert mock["category"] == "agent_provider_mock"
    assert "configuration_id" not in mock["result"]
    assert live["category"] == "agent_provider_live"
    assert f"configuration_id={CONFIGURATION_ID}" in live["result"]
    assert mock["environment"] == live["environment"] == "host"


def test_live_provider_record_requires_configured_profile_reference() -> None:
    with pytest.raises(ValidationError, match="configured provider reference"):
        record(ProviderValidationSource.LIVE_PROVIDER)


def test_mock_record_cannot_claim_a_live_configuration() -> None:
    with pytest.raises(ValidationError, match="cannot reference"):
        record(ProviderValidationSource.MOCK, configuration_id=CONFIGURATION_ID)


def test_mock_provider_identity_cannot_be_recorded_as_live() -> None:
    with pytest.raises(ValidationError, match="cannot be recorded as a live provider"):
        ProviderValidationRecord(
            evidence_id="provider-check-live-mock",
            provider_id="mock",
            check_id="session-contract",
            source=ProviderValidationSource.LIVE_PROVIDER,
            status="passed",
            configuration_id=CONFIGURATION_ID,
            started_at=NOW,
        )


def test_provider_validation_record_rejects_extra_credential_fields() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        ProviderValidationRecord.model_validate(
            {
                **record(ProviderValidationSource.MOCK).model_dump(),
                "api_key": "must-not-be-recorded",
            }
        )


def test_provider_validation_record_checks_time_order() -> None:
    with pytest.raises(ValidationError, match="cannot precede"):
        ProviderValidationRecord(
            evidence_id="provider-check-3",
            provider_id="mock",
            check_id="session-contract",
            source=ProviderValidationSource.MOCK,
            status="passed",
            started_at=NOW,
            completed_at=NOW - timedelta(seconds=1),
        )
