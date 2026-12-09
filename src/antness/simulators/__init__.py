"""Explicit simulator adapters; importing this package launches no processes."""

from antness.simulators.faults import (
    FaultInjectionDenied,
    FaultInjectionPlan,
    FaultInjectionRegistry,
    FaultInjectionRequest,
    FaultInjectionTarget,
    FaultKind,
    validate_fault_injection,
)
from antness.simulators.qemu import QEMUBackend, QEMUBackendError, qemu_machine_scenario_sha256
from antness.simulators.renode import (
    RenodeBackend,
    RenodeBackendError,
    renode_model_scenario_sha256,
)
from antness.simulators.reports import (
    ValidationReport,
    ValidationReportArtifact,
    ValidationReportStatus,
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
    "FaultInjectionDenied",
    "FaultInjectionPlan",
    "FaultInjectionRegistry",
    "FaultInjectionRequest",
    "FaultInjectionTarget",
    "FaultKind",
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
    "ValidationReport",
    "ValidationReportArtifact",
    "ValidationReportStatus",
    "qemu_machine_scenario_sha256",
    "renode_model_scenario_sha256",
    "validate_fault_injection",
]
