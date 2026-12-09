"""Explicit simulator adapters; importing this package launches no processes."""

from antness.simulators.qemu import QEMUBackend, QEMUBackendError, qemu_machine_scenario_sha256
from antness.simulators.renode import (
    RenodeBackend,
    RenodeBackendError,
    renode_model_scenario_sha256,
)
from antness.simulators.twister import (
    TwisterCaseResult,
    TwisterOutcome,
    TwisterReport,
    TwisterReportAdapter,
    TwisterReportError,
    TwisterSuiteResult,
)

__all__ = [
    "QEMUBackend",
    "QEMUBackendError",
    "RenodeBackend",
    "RenodeBackendError",
    "TwisterCaseResult",
    "TwisterOutcome",
    "TwisterReport",
    "TwisterReportAdapter",
    "TwisterReportError",
    "TwisterSuiteResult",
    "qemu_machine_scenario_sha256",
    "renode_model_scenario_sha256",
]
