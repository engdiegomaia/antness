"""Typed records that keep mock and configured live-provider checks distinct."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from antness.core.models import ContractModel, ValidationEnvironment, ValidationEvidence


class ProviderValidationSource(StrEnum):
    """Origin claimed by a provider integration check record."""

    MOCK = "mock"
    LIVE_PROVIDER = "live_provider"


class ProviderValidationRecord(ContractModel):
    """Bounded metadata for one provider check; it does not prove execution.

    ``configuration_id`` is an opaque UUID identifying a locally configured
    provider profile. It is metadata only: this model never reads that profile
    or contains credentials, prompts, or provider output.
    """

    evidence_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    provider_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    check_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    source: ProviderValidationSource
    status: Literal["passed", "failed", "skipped", "pending"]
    configuration_id: UUID | None = None
    started_at: AwareDatetime
    completed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_provenance(self) -> Self:
        if self.source == ProviderValidationSource.LIVE_PROVIDER and self.configuration_id is None:
            raise ValueError("live-provider records require a configured provider reference")
        if self.source == ProviderValidationSource.MOCK and self.configuration_id is not None:
            raise ValueError("mock records cannot reference a live provider configuration")
        if self.source == ProviderValidationSource.MOCK and self.provider_id != "mock":
            raise ValueError("mock records must use the reserved mock provider identity")
        if self.source == ProviderValidationSource.LIVE_PROVIDER and self.provider_id == "mock":
            raise ValueError("mock provider identity cannot be recorded as a live provider")
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("completed_at cannot precede started_at")
        return self

    def to_validation_evidence(self) -> ValidationEvidence:
        """Map provenance to the existing searchable evidence categories."""
        category = (
            "agent_provider_mock"
            if self.source == ProviderValidationSource.MOCK
            else "agent_provider_live"
        )
        result = (
            f"source={self.source.value}; provider={self.provider_id}; check={self.check_id}"
        )
        if self.configuration_id is not None:
            result += f"; configuration_id={self.configuration_id}"
        return ValidationEvidence(
            evidence_id=self.evidence_id,
            category=category,
            status=self.status,
            environment=ValidationEnvironment.HOST,
            result=result,
            started_at=self.started_at,
            completed_at=self.completed_at,
        )
