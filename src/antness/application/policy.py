"""Build validated local requests before application side effects."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from antness.core.models import OperationRequest
from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.policy.risk import RiskClassification


def classify_local_operation(
    operation: str,
    parameters: dict[str, Any],
) -> RiskClassification:
    """Classify a CLI-originated operation using the fixed SDK capability registry."""
    request_id = uuid4().hex
    request = OperationRequest(
        operation_id=f"op_{request_id}",
        operation=operation,
        parameters=parameters,
        requesting_principal="human:local-cli",
        correlation_id=f"corr_{request_id}",
        created_at=datetime.now(UTC),
    )
    return DEFAULT_RISK_ENGINE.classify(request)
