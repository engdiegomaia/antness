"""Operation-, target- and parameter-bound, short-lived, single-use CLI approvals (DEX-36).

A plan call issues a token that binds the exact operation, target identity and parameter
digest, and expires after ``TTL_SECONDS``. The token authorizes one execution: the
authorizer claims it with an atomic rename before the operation runs, so a replay or a
request with different parameters is refused. Tokens are capped at ``MAX_RISK``:
physical writes (flash, erase, reset, serial send) cannot be approved here at all.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from antness.core.models import OperationRequest, RiskLevel

TTL_SECONDS = 300
MAX_RISK = RiskLevel.R2
_DIR = ".antness/state/cli-approvals"


def parameters_digest(parameters: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(dict(parameters), sort_keys=True, separators=(",", ":"),
                                     default=str).encode()).hexdigest()


def _binding(operation: str, target_id: str | None, serial: str | None, parameters: dict[str, Any]) -> dict[str, Any]:
    return {"operation": operation, "target_id": target_id, "target_serial": serial,
            "parameters_sha256": parameters_digest(parameters)}


def issue(root: Path, operation: str, risk: RiskLevel, target_id: str | None, serial: str | None,
          parameters: dict[str, Any]) -> dict[str, Any]:
    if list(RiskLevel).index(risk) > list(RiskLevel).index(MAX_RISK):
        raise PermissionError(f"{operation} is {risk.value}; the CLI approval channel stops at {MAX_RISK.value}")
    token = secrets.token_hex(8)
    expires = datetime.now(UTC) + timedelta(seconds=TTL_SECONDS)
    record = {**_binding(operation, target_id, serial, parameters), "risk": risk.value,
              "expires_at": expires.isoformat(), "issued_pid": os.getpid()}
    directory = root / _DIR
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    (directory / f"{token}.json").write_text(json.dumps(record), encoding="utf-8")
    return {"token": token, "expires_at": record["expires_at"], **record}


class CLIApprovalAuthorizer:
    """Authorizes exactly one request matching an unexpired, unused token."""

    def __init__(self, root: Path, token: str | None) -> None:
        self.root = root
        self.token = token
        self.refusal: str | None = None

    def authorize(self, request: OperationRequest) -> bool:
        if not self.token or not self.token.isalnum():
            self.refusal = "no approval token"
            return False
        pending = self.root / _DIR / f"{self.token}.json"
        claimed = pending.with_suffix(".used")
        try:
            os.rename(pending, claimed)  # atomic claim: a second use finds nothing
        except FileNotFoundError:
            self.refusal = "approval token unknown or already used"
            return False
        record = json.loads(claimed.read_text(encoding="utf-8"))
        target = request.target
        expected = _binding(request.operation, target.target_id if target else None,
                            target.serial_number if target else None, dict(request.parameters))
        if datetime.fromisoformat(record["expires_at"]) < datetime.now(UTC):
            self.refusal = "approval token expired"
            return False
        if any(record.get(k) != v for k, v in expected.items()):
            self.refusal = "approval token was issued for a different operation, target or parameters"
            return False
        return True
