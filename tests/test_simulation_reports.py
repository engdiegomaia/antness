from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from antness.core.models import Artifact, TargetIdentity, ValidationEnvironment, ValidationEvidence
from antness.simulators import ValidationReport, ValidationReportArtifact, ValidationReportStatus

NOW = datetime(2026, 12, 9, tzinfo=UTC)
ARTIFACT_SHA256 = "a" * 64


def evidence(
    *,
    evidence_id: str = "host-tests",
    status: str = "passed",
    environment: ValidationEnvironment = ValidationEnvironment.HOST,
    artifact_ids: tuple[str, ...] = ("pytest-log",),
    completed_at: datetime | None = NOW,
    result: str = "Host checks completed.",
) -> ValidationEvidence:
    return ValidationEvidence(
        evidence_id=evidence_id,
        category="unit",
        status=status,  # type: ignore[arg-type]
        environment=environment,
        result=result,
        artifact_ids=artifact_ids,
        started_at=NOW,
        completed_at=completed_at,
    )


def report(
    *items: ValidationEvidence,
    report_target_id: str | None = "board-1",
    artifact_target: TargetIdentity | None = None,
) -> ValidationReport:
    return ValidationReport(
        report_id="validation-run-1",
        target=(
            TargetIdentity(target_id=report_target_id, kind="board")
            if report_target_id is not None
            else None
        ),
        evidence=items or (evidence(),),
        artifacts=(
            ValidationReportArtifact(
                artifact_id="pytest-log",
                artifact=Artifact(
                    path="artifacts/pytest.log",
                    artifact_type="test_log",
                    size_bytes=42,
                    sha256=ARTIFACT_SHA256,
                    producing_operation_id="pytest-run-1",
                    target=artifact_target,
                    created_at=NOW,
                ),
            ),
        ),
        created_at=NOW,
    )


def test_report_binds_environments_evidence_and_artifact_digests() -> None:
    result = report(evidence())

    assert result.status is ValidationReportStatus.PASSED
    assert result.evidence[0].environment is ValidationEnvironment.HOST
    assert result.artifacts[0].artifact.sha256 == ARTIFACT_SHA256
    assert result.model_dump(mode="json")["target"]["target_id"] == "board-1"


def test_unavailable_hardware_remains_pending_in_report() -> None:
    result = report(
        evidence(),
        evidence(
            evidence_id="hardware-smoke",
            status="pending",
            environment=ValidationEnvironment.HARDWARE,
            artifact_ids=(),
            completed_at=None,
            result="No authorized physical target is available.",
        ),
        report_target_id=None,
    )

    assert result.status is ValidationReportStatus.PENDING
    assert result.evidence[1].status == "pending"
    assert result.evidence[1].environment is ValidationEnvironment.HARDWARE


def test_failed_evidence_takes_precedence_over_pending_evidence() -> None:
    result = report(
        evidence(status="failed", result="Host check failed."),
        evidence(
            evidence_id="hardware-smoke",
            status="pending",
            environment=ValidationEnvironment.HARDWARE,
            artifact_ids=(),
            completed_at=None,
            result="Target unavailable.",
        ),
    )

    assert result.status is ValidationReportStatus.FAILED


def test_report_rejects_artifact_references_missing_from_report() -> None:
    with pytest.raises(ValidationError, match="artifact absent"):
        report(evidence(artifact_ids=("missing-artifact",)))


def test_completed_hardware_evidence_requires_report_target() -> None:
    with pytest.raises(ValidationError, match="requires a report target"):
        report(
            evidence(
                environment=ValidationEnvironment.HARDWARE,
                artifact_ids=(),
            ),
            report_target_id=None,
        )


def test_report_rejects_artifact_target_mismatch() -> None:
    with pytest.raises(ValidationError, match="does not match the report target"):
        report(artifact_target=TargetIdentity(target_id="board-2", kind="board"))


@pytest.mark.parametrize(
    "artifact_ids",
    [
        tuple(f"artifact-{index}" for index in range(65)),
        ("a" * 129,),
    ],
)
def test_report_bounds_nested_artifact_references(artifact_ids: tuple[str, ...]) -> None:
    with pytest.raises(
        ValidationError, match="too many artifact references|malformed or oversized"
    ):
        report(evidence(artifact_ids=artifact_ids))


def test_report_rejects_duplicate_evidence_or_artifact_ids() -> None:
    with pytest.raises(ValidationError, match="evidence IDs must be unique"):
        report(evidence(), evidence())

    duplicate = ValidationReportArtifact(
        artifact_id="pytest-log",
        artifact=Artifact(
            path="artifacts/other.log",
            artifact_type="test_log",
            size_bytes=1,
            sha256=ARTIFACT_SHA256,
            producing_operation_id="pytest-run-2",
            created_at=NOW,
        ),
    )
    with pytest.raises(ValidationError, match="artifact IDs must be unique"):
        ValidationReport(
            report_id="validation-run-1",
            evidence=(evidence(),),
            artifacts=(report().artifacts[0], duplicate),
            created_at=NOW,
        )


@pytest.mark.parametrize(
    ("status", "completed_at"),
    [("pending", NOW), ("passed", None)],
)
def test_report_rejects_inconsistent_pending_and_completion_times(
    status: str, completed_at: datetime | None
) -> None:
    with pytest.raises(ValidationError, match="pending validation evidence|requires a completion"):
        report(evidence(status=status, completed_at=completed_at))


def test_pending_evidence_requires_a_reason() -> None:
    with pytest.raises(ValidationError):
        report(
            evidence(
                status="pending",
                environment=ValidationEnvironment.HARDWARE,
                artifact_ids=(),
                completed_at=None,
                result="   ",
            )
        )


def test_report_rejects_evidence_with_invalid_time_order() -> None:
    item = evidence().model_copy(update={"completed_at": NOW - timedelta(seconds=1)})

    with pytest.raises(ValidationError, match="completed_at"):
        report(item)
