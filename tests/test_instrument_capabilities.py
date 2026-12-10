from __future__ import annotations

import pytest
from pydantic import ValidationError

from antness.core.models import RiskLevel
from antness.hardware import (
    InstrumentCapabilities,
    InstrumentIdentity,
    InstrumentOperation,
    UnsupportedInstrumentOperationError,
    classify_instrument_operation,
    discover_instruments,
    require_instrument_operation,
)


def capabilities(
    *, operations: tuple[InstrumentOperation, ...] = (InstrumentOperation.MEASURE,)
) -> InstrumentCapabilities:
    return InstrumentCapabilities(
        instrument=InstrumentIdentity(
            instrument_id="scope-1",
            kind="oscilloscope",
            manufacturer="Example",
            model="Scope",
            serial_number="private-serial",
        ),
        operations=operations,
        channels=("ch1", "ch2"),
    )


class FakeInstrumentBackend:
    adapter_id = "fixture"

    def __init__(self, result: object) -> None:
        self.result = result
        self.calls = 0

    def discover(self) -> tuple[InstrumentCapabilities, ...]:
        self.calls += 1
        return self.result  # type: ignore[return-value]


def test_discovery_uses_only_the_selected_backend_and_returns_an_immutable_snapshot() -> None:
    backend = FakeInstrumentBackend((capabilities(),))

    snapshot = discover_instruments(backend)

    assert backend.calls == 1
    assert snapshot.adapter_id == "fixture"
    assert snapshot.instruments[0].instrument.instrument_id == "scope-1"
    assert "private-serial" not in repr(snapshot.instruments[0].instrument)
    with pytest.raises(ValidationError):
        snapshot.instruments = ()


def test_discovery_rejects_non_tuple_backend_output() -> None:
    backend = FakeInstrumentBackend([capabilities()])

    with pytest.raises(TypeError, match="must return a tuple"):
        discover_instruments(backend)


def test_discovery_rejects_duplicate_instrument_identities() -> None:
    backend = FakeInstrumentBackend((capabilities(), capabilities()))

    with pytest.raises(ValidationError, match="must be unique"):
        discover_instruments(backend)


def test_discovery_rejects_inventory_above_the_bound() -> None:
    item = capabilities()
    backend = FakeInstrumentBackend(
        tuple(
            item.model_copy(
                update={
                    "instrument": item.instrument.model_copy(
                        update={"instrument_id": f"scope-{index}"}
                    )
                }
            )
            for index in range(129)
        )
    )

    with pytest.raises(ValueError, match="maximum instrument count"):
        discover_instruments(backend)


@pytest.mark.parametrize(
    ("operation", "expected"),
    [
        (InstrumentOperation.MEASURE, RiskLevel.R2),
        (InstrumentOperation.CONFIGURE, RiskLevel.R2),
        (InstrumentOperation.STIMULATE, RiskLevel.R3),
    ],
)
def test_instrument_operation_risk_is_fixed_by_antness_policy(
    operation: InstrumentOperation, expected: RiskLevel
) -> None:
    assert classify_instrument_operation(operation) is expected


def test_adapter_declaration_cannot_lower_risk_and_unsupported_operations_fail_closed() -> None:
    instrument = capabilities(operations=(InstrumentOperation.STIMULATE,))

    assert require_instrument_operation(instrument, InstrumentOperation.STIMULATE) is RiskLevel.R3
    with pytest.raises(UnsupportedInstrumentOperationError, match="not supported"):
        require_instrument_operation(instrument, InstrumentOperation.MEASURE)


def test_capabilities_reject_duplicate_or_unknown_operations_and_duplicate_channels() -> None:
    identity = InstrumentIdentity(instrument_id="scope-1", kind="oscilloscope")

    with pytest.raises(ValidationError, match="must be unique"):
        InstrumentCapabilities(
            instrument=identity,
            operations=(InstrumentOperation.MEASURE, InstrumentOperation.MEASURE),
        )
    with pytest.raises(ValidationError, match="must be unique"):
        InstrumentCapabilities(
            instrument=identity,
            operations=(InstrumentOperation.MEASURE,),
            channels=("ch1", "ch1"),
        )
    with pytest.raises(ValidationError):
        InstrumentCapabilities(
            instrument=identity,
            operations=("write-arbitrary-command",),  # type: ignore[arg-type]
        )
