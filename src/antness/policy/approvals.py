"""Short-lived, target-bound approvals with fail-closed human authorization."""
from __future__ import annotations

import math
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import RLock
from time import monotonic
from typing import Protocol, Self
from uuid import uuid4

from antness.core.models import (
    ApprovalDecision,
    ApprovalOutcome,
    ApprovalRequest,
    OperationRequest,
    RiskLevel,
)
from antness.evidence.artifacts import ArtifactRegistry, ArtifactRegistryError, VerifiedArtifact
from antness.policy.risk import RiskClassification, RiskEngine

DEFAULT_APPROVAL_TTL = timedelta(minutes=5)
MAX_APPROVAL_TTL = timedelta(minutes=15)
DEFAULT_MAX_APPROVALS = 10_000


class ApprovalEngineError(ValueError):
    """An approval lifecycle operation cannot proceed safely."""


class ApprovalPolicyError(ApprovalEngineError):
    """The operation risk is outside the supported approval policy."""


class ApprovalAuthorizationError(ApprovalEngineError):
    """No trusted human authorization exists for this decision."""


class ApprovalBindingError(ApprovalEngineError):
    """A consuming request differs from the approved operation."""


class ApprovalExpiredError(ApprovalEngineError):
    """The approval request has expired."""


class ApprovalStateError(ApprovalEngineError):
    """The approval request is missing or already has a decision."""


class ApprovalAlreadyConsumedError(ApprovalStateError):
    """The approved operation has already consumed its one-time approval."""


class ApprovalStoreFullError(ApprovalEngineError):
    """The bounded in-memory approval store has reached capacity."""


class ApprovalAuthority(Protocol):
    """Trusted out-of-band source that verifies an explicit human decision."""

    def authorize(
        self,
        request: ApprovalRequest,
        approver_principal: str,
        outcome: ApprovalOutcome,
    ) -> bool:
        """Return true only when the human decision was independently verified."""


class DenyApprovalAuthority:
    """Default authority; approvals remain unavailable until a trusted channel is wired."""

    def authorize(
        self,
        request: ApprovalRequest,
        approver_principal: str,
        outcome: ApprovalOutcome,
    ) -> bool:
        del request, approver_principal, outcome
        return False


@dataclass(frozen=True, slots=True)
class _ApprovalRecord:
    request: ApprovalRequest
    deadline_monotonic: float
    decision: ApprovalDecision | None = None
    consumed: bool = False


@dataclass(frozen=True, slots=True)
class ApprovalConsumption:
    """Consumed decision and, when bound, the sealed bytes approved for backend use."""

    decision: ApprovalDecision
    artifact: VerifiedArtifact | None

    def close(self) -> None:
        if self.artifact is not None:
            self.artifact.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        self.close()


class ApprovalEngine:
    """Issue, record, and atomically consume one-time operation approvals.

    The store is intentionally in-memory and process-local. Process restart loses
    outstanding approvals, which fail closed; durable persistence belongs to CORE-09.
    """

    __slots__ = (
        "_artifact_registry",
        "_authority",
        "_clock",
        "_lock",
        "_max_approvals",
        "_monotonic_clock",
        "_records",
        "_risk_engine",
        "_ttl",
    )
    _authority: ApprovalAuthority
    _artifact_registry: ArtifactRegistry | None
    _clock: Callable[[], datetime]
    _lock: RLock
    _max_approvals: int
    _monotonic_clock: Callable[[], float]
    _records: dict[str, _ApprovalRecord]
    _risk_engine: RiskEngine
    _ttl: timedelta

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("ApprovalEngine policy and dependencies are immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("ApprovalEngine policy and dependencies are immutable")

    def __init__(
        self,
        risk_engine: RiskEngine,
        *,
        authority: ApprovalAuthority | None = None,
        artifact_registry: ArtifactRegistry | None = None,
        clock: Callable[[], datetime] | None = None,
        monotonic_clock: Callable[[], float] | None = None,
        ttl: timedelta = DEFAULT_APPROVAL_TTL,
        max_approvals: int = DEFAULT_MAX_APPROVALS,
    ) -> None:
        if not isinstance(risk_engine, RiskEngine):
            raise TypeError("ApprovalEngine requires the trusted SDK RiskEngine")
        if artifact_registry is not None and not isinstance(artifact_registry, ArtifactRegistry):
            raise TypeError("artifact_registry must be a trusted ArtifactRegistry")
        if ttl <= timedelta(0) or ttl > MAX_APPROVAL_TTL:
            raise ValueError("approval TTL must be positive and at most 15 minutes")
        if type(max_approvals) is not int or max_approvals < 1:
            raise ValueError("max_approvals must be a positive integer")
        object.__setattr__(self, "_risk_engine", risk_engine)
        object.__setattr__(self, "_authority", authority if authority is not None else DenyApprovalAuthority())
        object.__setattr__(self, "_artifact_registry", artifact_registry)
        object.__setattr__(self, "_clock", clock or _utc_now)
        object.__setattr__(self, "_monotonic_clock", monotonic_clock or monotonic)
        object.__setattr__(self, "_ttl", ttl)
        object.__setattr__(self, "_max_approvals", max_approvals)
        object.__setattr__(self, "_records", {})
        object.__setattr__(self, "_lock", RLock())

    def request_approval(
        self,
        operation: OperationRequest,
        *,
        artifact_sha256: str | None = None,
    ) -> ApprovalRequest:
        """Create an approval request for an exactly classified R2 or R3 operation."""
        classification = self._risk_engine.classify(operation)
        if classification.risk not in (RiskLevel.R2, RiskLevel.R3):
            raise ApprovalPolicyError(
                f"approval requests support R2 and R3 only; {classification.risk.value} is denied"
            )
        if operation.target is None or classification.target_id != operation.target.target_id:
            raise ApprovalBindingError("approval request requires the classifier's validated target")
        if artifact_sha256 is not None and (
            len(artifact_sha256) != 64
            or any(character not in "0123456789abcdef" for character in artifact_sha256)
        ):
            raise ApprovalBindingError("artifact hash must be a lowercase SHA-256 digest")
        self._verify_artifact(artifact_sha256, operation)

        created_at = self._now()
        deadline_monotonic = self._monotonic_now() + self._ttl.total_seconds()
        approval = ApprovalRequest(
            approval_id=f"approval_{uuid4().hex}",
            operation_id=operation.operation_id,
            requester_principal=operation.requesting_principal,
            operation=operation.operation,
            parameters_sha256=classification.parameters_sha256,
            target=operation.target,
            backend=operation.backend,
            artifact_sha256=artifact_sha256,
            policy_revision=classification.policy_revision,
            timeout_seconds=operation.timeout_seconds,
            created_at=created_at,
            expires_at=created_at + self._ttl,
            nonce=secrets.token_urlsafe(24),
        )
        with self._lock:
            self._purge_unusable()
            if len(self._records) >= self._max_approvals:
                raise ApprovalStoreFullError("in-memory approval store is full")
            if approval.approval_id in self._records:
                raise ApprovalStateError("approval identifier collision")
            self._records[approval.approval_id] = _ApprovalRecord(
                request=approval,
                deadline_monotonic=deadline_monotonic,
            )
        return approval

    def record_decision(
        self,
        approval_id: str,
        *,
        approver_principal: str,
        outcome: ApprovalOutcome,
        reason: str | None = None,
    ) -> ApprovalDecision:
        """Record one separately verified human decision; a request alone grants nothing."""
        with self._lock:
            record = self._get_pending(approval_id)
        request = record.request
        if not isinstance(approver_principal, str) or not approver_principal.startswith("human:"):
            raise ApprovalAuthorizationError("approval decisions require a human principal")
        if approver_principal == request.requester_principal:
            raise ApprovalAuthorizationError("the requester cannot approve their own operation")
        if not isinstance(outcome, ApprovalOutcome):
            raise ApprovalAuthorizationError("decision outcome must be an explicit approved/denied value")
        decision = ApprovalDecision(
            approval_id=approval_id,
            outcome=outcome,
            approver_principal=approver_principal,
            decided_at=self._now(),
            decision_id=f"decision_{uuid4().hex}",
            reason=reason,
        )
        try:
            authorized = self._authority.authorize(request, approver_principal, outcome)
        except Exception as error:
            raise ApprovalAuthorizationError("trusted approval authority failed closed") from error
        if authorized is not True:
            raise ApprovalAuthorizationError("trusted human authorization was not verified")

        with self._lock:
            current = self._get_pending(approval_id)
            self._records[approval_id] = _ApprovalRecord(
                request=current.request,
                deadline_monotonic=current.deadline_monotonic,
                decision=decision,
            )
        return decision

    def consume(
        self,
        approval_id: str,
        operation: OperationRequest,
        *,
        artifact_sha256: str | None = None,
    ) -> ApprovalConsumption:
        """Consume a decision and return the exact sealed artifact bytes it approved."""
        classification = self._risk_engine.classify(operation)
        with self._lock:
            record = self._records.get(approval_id)
            if record is None:
                raise ApprovalStateError("unknown approval request")
            if record.consumed:
                raise ApprovalAlreadyConsumedError("approval was already consumed")
            self._ensure_unexpired(record)
            self._assert_binding(record.request, operation, classification, artifact_sha256)
            if record.decision is None:
                raise ApprovalAuthorizationError("approval request has no human decision")
            if record.decision.outcome is not ApprovalOutcome.APPROVED:
                raise ApprovalAuthorizationError("approval request was not approved")
        verified_artifact = self._open_artifact(artifact_sha256, operation)
        try:
            with self._lock:
                current = self._records.get(approval_id)
                if current is None:
                    raise ApprovalStateError("unknown approval request")
                if current.consumed:
                    raise ApprovalAlreadyConsumedError("approval was already consumed")
                self._ensure_unexpired(current)
                self._assert_binding(current.request, operation, classification, artifact_sha256)
                if current.decision is None or current.decision.outcome is not ApprovalOutcome.APPROVED:
                    raise ApprovalAuthorizationError("approval request is not approved")
                self._records[approval_id] = _ApprovalRecord(
                    request=current.request,
                    deadline_monotonic=current.deadline_monotonic,
                    decision=current.decision,
                    consumed=True,
                )
                return ApprovalConsumption(current.decision, verified_artifact)
        except BaseException:
            if verified_artifact is not None:
                verified_artifact.close()
            raise

    def _get_pending(self, approval_id: str) -> _ApprovalRecord:
        record = self._records.get(approval_id)
        if record is None:
            raise ApprovalStateError("unknown approval request")
        self._ensure_unexpired(record)
        if record.consumed:
            raise ApprovalAlreadyConsumedError("approval was already consumed")
        if record.decision is not None:
            raise ApprovalStateError("approval request already has a decision")
        return record

    def _purge_unusable(self) -> None:
        """Free bounded in-memory slots without making any approval reusable."""
        now = self._monotonic_now()
        expired_or_consumed = [
            approval_id
            for approval_id, record in self._records.items()
            if record.consumed or now >= record.deadline_monotonic
        ]
        for approval_id in expired_or_consumed:
            del self._records[approval_id]

    def _assert_binding(
        self,
        approved: ApprovalRequest,
        operation: OperationRequest,
        classification: RiskClassification,
        artifact_sha256: str | None,
    ) -> None:
        fields_match = (
            approved.operation_id == operation.operation_id
            and approved.requester_principal == operation.requesting_principal
            and approved.operation == operation.operation
            and approved.parameters_sha256 == classification.parameters_sha256
            and approved.target == operation.target
            and approved.backend == operation.backend
            and approved.artifact_sha256 == artifact_sha256
            and approved.policy_revision == classification.policy_revision
            and approved.timeout_seconds == operation.timeout_seconds
        )
        if not fields_match:
            raise ApprovalBindingError("operation differs from the approved request")

    def _verify_artifact(
        self,
        artifact_sha256: str | None,
        operation: OperationRequest,
    ) -> None:
        if artifact_sha256 is None:
            return
        if self._artifact_registry is None:
            raise ApprovalBindingError("artifact-bound approval requires a configured ArtifactRegistry")
        if operation.target is None:
            raise ApprovalBindingError("artifact-bound approval requires a target")
        try:
            self._artifact_registry.verify_sha256(artifact_sha256, target=operation.target)
        except ArtifactRegistryError as error:
            raise ApprovalBindingError(f"artifact is not currently registered and verified: {error}") from error

    def _open_artifact(
        self,
        artifact_sha256: str | None,
        operation: OperationRequest,
    ) -> VerifiedArtifact | None:
        if artifact_sha256 is None:
            return None
        if self._artifact_registry is None or operation.target is None:
            raise ApprovalBindingError("artifact-bound approval requires a configured registry and target")
        try:
            return self._artifact_registry.open_verified(artifact_sha256, target=operation.target)
        except ArtifactRegistryError as error:
            raise ApprovalBindingError(f"artifact snapshot could not be verified: {error}") from error

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ApprovalEngineError("approval clock must return an aware datetime")
        return value.astimezone(UTC)

    def _ensure_unexpired(self, record: _ApprovalRecord) -> None:
        if self._monotonic_now() >= record.deadline_monotonic:
            raise ApprovalExpiredError("approval request has expired")

    def _monotonic_now(self) -> float:
        value = self._monotonic_clock()
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ApprovalEngineError("monotonic clock must return a finite number")
        return float(value)


def _utc_now() -> datetime:
    return datetime.now(UTC)
