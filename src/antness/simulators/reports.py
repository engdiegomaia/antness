"""Bounded validation reports for host, simulator, and hardware evidence."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Self

from pydantic import AwareDatetime, BeforeValidator, Field, model_validator

from antness.core.models import Artifact, ContractModel, TargetIdentity, ValidationEvidence

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_MAX_EVIDENCE = 128
_MAX_ARTIFACTS = 256
_MAX_ARTIFACT_REFERENCES_PER_EVIDENCE = 64
_MAX_ARTIFACT_ID_LENGTH = 128


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


class ValidationReportStatus(StrEnum):
    """Aggregate status that never treats pending evidence as a pass."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    PENDING = "pending"


class ValidationReportArtifact(ContractModel):
    """A stable report-local artifact ID bound to the SDK artifact digest record."""

    artifact_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    artifact: Artifact


class ValidationReport(ContractModel):
    """Immutable report joining explicit validation evidence to bounded artifacts."""

    report_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    target: TargetIdentity | None = None
    evidence: Annotated[tuple[ValidationEvidence, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1, max_length=_MAX_EVIDENCE
    )
    artifacts: Annotated[tuple[ValidationReportArtifact, ...], BeforeValidator(_as_tuple)] = Field(
        max_length=_MAX_ARTIFACTS
    )
    created_at: AwareDatetime

    @model_validator(mode="after")
    def validate_report_integrity(self) -> Self:
        evidence_ids = [item.evidence_id for item in self.evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("validation report evidence IDs must be unique")
        artifact_ids = [item.artifact_id for item in self.artifacts]
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("validation report artifact IDs must be unique")
        available_artifacts = set(artifact_ids)
        for artifact_record in self.artifacts:
            if (
                artifact_record.artifact.target is not None
                and artifact_record.artifact.target != self.target
            ):
                raise ValueError(
                    "validation report artifact target does not match the report target"
                )
        for check in self.evidence:
            if len(check.artifact_ids) > _MAX_ARTIFACT_REFERENCES_PER_EVIDENCE:
                raise ValueError("validation evidence has too many artifact references")
            if any(
                not isinstance(artifact_id, str)
                or not artifact_id
                or len(artifact_id) > _MAX_ARTIFACT_ID_LENGTH
                for artifact_id in check.artifact_ids
            ):
                raise ValueError("validation evidence artifact IDs are malformed or oversized")
            if len(check.artifact_ids) != len(set(check.artifact_ids)):
                raise ValueError("validation evidence artifact IDs must be unique")
            if not set(check.artifact_ids).issubset(available_artifacts):
                raise ValueError(
                    "validation evidence references an artifact absent from the report"
                )
            if (
                check.environment.value == "hardware"
                and check.status != "pending"
                and self.target is None
            ):
                raise ValueError("completed hardware evidence requires a report target")
            if check.status == "pending":
                if check.completed_at is not None:
                    raise ValueError("pending validation evidence cannot have a completion time")
            elif check.completed_at is None:
                raise ValueError("completed validation evidence requires a completion time")
            if check.status == "pending" and not check.result.strip():
                raise ValueError("pending validation evidence requires a reason")
        return self

    @property
    def status(self) -> ValidationReportStatus:
        """Summarize recorded checks while keeping incomplete evidence visible."""
        statuses = {item.status for item in self.evidence}
        if "failed" in statuses:
            return ValidationReportStatus.FAILED
        if "pending" in statuses:
            return ValidationReportStatus.PENDING
        if "passed" in statuses:
            return ValidationReportStatus.PASSED
        return ValidationReportStatus.SKIPPED
