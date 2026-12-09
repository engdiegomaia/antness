"""Explicit simulator adapters; importing this package launches no processes."""

from antness.simulators.qemu import QEMUBackend, QEMUBackendError, qemu_machine_scenario_sha256
from antness.simulators.renode import (
    RenodeBackend,
    RenodeBackendError,
    renode_model_scenario_sha256,
)

__all__ = [
    "QEMUBackend",
    "QEMUBackendError",
    "RenodeBackend",
    "RenodeBackendError",
    "qemu_machine_scenario_sha256",
    "renode_model_scenario_sha256",
]
