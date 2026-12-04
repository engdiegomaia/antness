"""Stable process exit codes retained by the modern CLI."""
from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    SUCCESS = 0
    OPERATION_FAILED = 1
    INVALID_REQUEST = 4
    UNAVAILABLE = 5


def for_status(status: str) -> ExitCode:
    """Map a structured operation status to the legacy CLI exit contract."""
    return ExitCode.SUCCESS if status == "ok" else ExitCode.OPERATION_FAILED
