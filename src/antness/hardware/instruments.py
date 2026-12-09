"""Bounded discovery contracts and policy classification for test instruments."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Protocol, Self, runtime_checkable

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel, RiskLevel

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_MAX_INSTRUMENTS = 128
_MAX_CHANNELS = 64


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


InstrumentId = Annotated[str, Field(min_length=1, max_length=128, pattern=_IDENTIFIER)]
InstrumentChannel = Annotated[str, Field(min_length=1, max_length=128, pattern=_IDENTIFIER)]


class InstrumentOperation(StrEnum):
    """Operations an instrument adapter may declare as supported."""

    MEASURE = "measure"
    CONFIGURE = "configure"
    STIMULATE = "stimulate"


class InstrumentIdentity(ContractModel):
    """Stable instrument identity supplied by an explicitly selected adapter."""

    instrument_id: InstrumentId
    kind: InstrumentId
    manufacturer: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    serial_number: str | None = Field(default=None, max_length=128, repr=False)


class InstrumentCapabilities(ContractModel):
    """Bounded operation and channel declarations for one test instrument."""

    instrument: InstrumentIdentity
    operations: Annotated[tuple[InstrumentOperation, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1, max_length=len(InstrumentOperation)
    )
    channels: Annotated[tuple[InstrumentChannel, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=_MAX_CHANNELS
    )

    @model_validator(mode="after")
    def validate_unique_capabilities(self) -> Self:
        if len(self.operations) != len(set(self.operations)):
            raise ValueError("instrument operations must be unique")
        if len(self.channels) != len(set(self.channels)):
            raise ValueError("instrument channels must be unique")
        return self


class InstrumentDiscoverySnapshot(ContractModel):
    """Validated discovery output from one explicitly selected adapter."""

    adapter_id: InstrumentId
    instruments: Annotated[tuple[InstrumentCapabilities, ...], BeforeValidator(_as_tuple)] = Field(
        max_length=_MAX_INSTRUMENTS
    )

    @model_validator(mode="after")
    def validate_unique_instruments(self) -> Self:
        instrument_ids = [item.instrument.instrument_id for item in self.instruments]
        if len(instrument_ids) != len(set(instrument_ids)):
            raise ValueError("instrument identities must be unique within a discovery snapshot")
        return self


@runtime_checkable
class InstrumentBackend(Protocol):
    """Explicit adapter seam; implementations must perform read-only discovery only."""

    @property
    def adapter_id(self) -> str:
        """Return the stable identity of this configured adapter."""

    def discover(self) -> tuple[InstrumentCapabilities, ...]:
        """Return instrument declarations without performing measurement or stimulus."""


class UnsupportedInstrumentOperationError(ValueError):
    """Raised when an instrument does not declare an operation as supported."""


_OPERATION_RISK = {
    InstrumentOperation.MEASURE: RiskLevel.R2,
    InstrumentOperation.CONFIGURE: RiskLevel.R2,
    InstrumentOperation.STIMULATE: RiskLevel.R3,
}


def discover_instruments(backend: InstrumentBackend) -> InstrumentDiscoverySnapshot:
    """Query one selected backend and validate its bounded, read-only inventory."""
    if not isinstance(backend, InstrumentBackend):
        raise TypeError("instrument discovery requires an InstrumentBackend")
    adapter_id = backend.adapter_id
    if not isinstance(adapter_id, str) or not adapter_id.strip():
        raise ValueError("instrument adapter identity must be a non-empty string")
    instruments = backend.discover()
    if not isinstance(instruments, tuple):
        raise TypeError("instrument backend discovery must return a tuple")
    if len(instruments) > _MAX_INSTRUMENTS:
        raise ValueError("instrument discovery exceeds the maximum instrument count")
    if any(not isinstance(item, InstrumentCapabilities) for item in instruments):
        raise TypeError("instrument backend returned an invalid capability declaration")
    return InstrumentDiscoverySnapshot(adapter_id=adapter_id, instruments=instruments)


def classify_instrument_operation(operation: InstrumentOperation) -> RiskLevel:
    """Return fixed Antness risk for an operation; adapter claims cannot lower it."""
    if not isinstance(operation, InstrumentOperation):
        raise TypeError("instrument operation classification requires an InstrumentOperation")
    return _OPERATION_RISK[operation]


def require_instrument_operation(
    capabilities: InstrumentCapabilities,
    operation: InstrumentOperation,
) -> RiskLevel:
    """Check declared support and return the trusted fixed operation risk."""
    if not isinstance(capabilities, InstrumentCapabilities):
        raise TypeError("instrument operation validation requires InstrumentCapabilities")
    risk = classify_instrument_operation(operation)
    if operation not in capabilities.operations:
        raise UnsupportedInstrumentOperationError(
            f"instrument operation {operation.value!r} is not supported"
        )
    return risk
