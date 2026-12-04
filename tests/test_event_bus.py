"""Contract and lifecycle tests for the bounded local event bus."""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from antness.core.models import OperationEvent, OperationEventType
from antness.runtime.events import (
    EventBus,
    EventBusError,
    EventCapacityError,
    EventPayloadSizeError,
    EventSequenceError,
)


def test_publish_delivers_correlated_events_in_fifo_sequence() -> None:
    async def scenario() -> None:
        bus = EventBus()
        first = bus.subscribe()
        second = bus.subscribe()

        created = bus.emit(
            operation_id="op_01",
            correlation_id="corr_01",
            event_type=OperationEventType.OPERATION_CREATED,
            payload={"name": "build"},
        )
        started = bus.emit(
            operation_id="op_01",
            correlation_id="corr_01",
            event_type=OperationEventType.OPERATION_STARTED,
        )

        assert created.sequence == 0 and created.delivered_subscribers == 2
        assert started.sequence == 1 and started.delivered_subscribers == 2
        for subscriber in (first, second):
            events = [await subscriber.get(), await subscriber.get()]
            assert [event.sequence for event in events] == [0, 1]
            assert {event.correlation_id for event in events} == {"corr_01"}
            assert events[0].event_type is OperationEventType.OPERATION_CREATED
        bus.close()
        for subscriber in (first, second):
            with pytest.raises(StopAsyncIteration):
                await subscriber.get()

    asyncio.run(scenario())


def test_full_consumer_queue_drops_without_blocking_other_subscribers() -> None:
    async def scenario() -> None:
        bus = EventBus(subscriber_queue_size=1)
        slow = bus.subscribe()
        fast = bus.subscribe(queue_size=2)

        first = bus.emit(
            operation_id="op_02",
            correlation_id="corr_02",
            event_type=OperationEventType.OPERATION_PROGRESS,
        )
        second = bus.emit(
            operation_id="op_02",
            correlation_id="corr_02",
            event_type=OperationEventType.OPERATION_OUTPUT,
        )

        assert first.delivered_subscribers == 2
        assert second.delivered_subscribers == 1
        assert second.dropped_subscribers == 1
        assert slow.dropped_count == 1
        assert (await slow.get()).sequence == 0
        assert [
            (await fast.get()).sequence,
            (await fast.get()).sequence,
        ] == [0, 1]
        third = bus.emit(
            operation_id="op_02",
            correlation_id="corr_02",
            event_type=OperationEventType.OPERATION_COMPLETED,
        )
        assert third.sequence == 2
        assert (await slow.get()).sequence == 2
        bus.close()

    asyncio.run(scenario())


def test_publish_rejects_sequence_and_correlation_changes() -> None:
    async def scenario() -> None:
        bus = EventBus()
        event = OperationEvent(
            event_id="evt_manual",
            operation_id="op_03",
            sequence=1,
            event_type=OperationEventType.OPERATION_STARTED,
            timestamp=datetime.now(UTC),
            correlation_id="corr_03",
        )
        with pytest.raises(EventSequenceError, match="expected 0"):
            bus.publish(event)
        bus.emit(
            operation_id="op_03",
            correlation_id="corr_03",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        with pytest.raises(EventSequenceError, match="correlation_id changed"):
            bus.emit(
                operation_id="op_03",
                correlation_id="corr_other",
                event_type=OperationEventType.OPERATION_STARTED,
            )
        bus.close()

    asyncio.run(scenario())


def test_publish_rejects_wrong_contract_type_and_correlation() -> None:
    async def scenario() -> None:
        bus = EventBus()
        with pytest.raises(TypeError, match="OperationEvent"):
            bus.publish(object())  # type: ignore[arg-type]
        bus.emit(
            operation_id="op_03b",
            correlation_id="corr_03b",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        mismatched = OperationEvent(
            event_id="evt_mismatch",
            operation_id="op_03b",
            sequence=1,
            event_type=OperationEventType.OPERATION_STARTED,
            timestamp=datetime.now(UTC),
            correlation_id="corr_wrong",
        )
        with pytest.raises(EventSequenceError, match="correlation_id changed"):
            bus.publish(mismatched)
        bus.close()

    asyncio.run(scenario())


def test_event_payload_size_is_bounded_before_delivery() -> None:
    async def scenario() -> None:
        bus = EventBus(max_event_bytes=512)
        subscriber = bus.subscribe()
        with pytest.raises(EventPayloadSizeError, match="maximum encoded size"):
            bus.emit(
                operation_id="op_04",
                correlation_id="corr_04",
                event_type=OperationEventType.OPERATION_OUTPUT,
                payload={"text": "x" * 5_000_000},
            )
        report = bus.emit(
            operation_id="op_04",
            correlation_id="corr_04",
            event_type=OperationEventType.OPERATION_PROGRESS,
            payload={"step": 1},
        )
        assert report.sequence == 0
        assert (await subscriber.get()).payload["step"] == 1
        bus.close()

    asyncio.run(scenario())


def test_payload_json_size_counts_escapes_unicode_arrays_and_scalars() -> None:
    async def scenario() -> None:
        bus = EventBus(max_event_bytes=2048)
        subscriber = bus.subscribe()
        bus.emit(
            operation_id="op_04a",
            correlation_id="corr_04a",
            event_type=OperationEventType.OPERATION_OUTPUT,
            payload={"values": [None, True, False, 1.25, 'quote"\\\n', "é", "🦀"]},
        )
        event = await subscriber.get()
        assert len(event.payload["values"]) == 7
        bus.close()

    asyncio.run(scenario())


def test_payload_preflight_rejects_cycles_and_excessive_nesting_without_sequence_use() -> None:
    async def scenario() -> None:
        bus = EventBus()
        cycle: list[object] = []
        cycle.append(cycle)
        with pytest.raises(ValueError, match="circular sequences"):
            bus.emit(
                operation_id="op_04b",
                correlation_id="corr_04b",
                event_type=OperationEventType.OPERATION_OUTPUT,
                payload={"cycle": cycle},
            )
        nested: dict[str, object] = {}
        current = nested
        for _ in range(65):
            child: dict[str, object] = {}
            current["child"] = child
            current = child
        with pytest.raises(ValueError, match="nesting exceeds"):
            bus.emit(
                operation_id="op_04b",
                correlation_id="corr_04b",
                event_type=OperationEventType.OPERATION_OUTPUT,
                payload=nested,
            )
        report = bus.emit(
            operation_id="op_04b",
            correlation_id="corr_04b",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        assert report.sequence == 0
        bus.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("kwargs", "name"),
    [
        ({"subscriber_queue_size": 0}, "subscriber_queue_size"),
        ({"max_subscribers": True}, "max_subscribers"),
        ({"max_operation_streams": -1}, "max_operation_streams"),
        ({"max_event_bytes": 10_000_001}, "max_event_bytes"),
        ({"max_buffered_bytes": 0}, "max_buffered_bytes"),
    ],
)
def test_invalid_bus_limits_fail_at_construction(kwargs: dict[str, object], name: str) -> None:
    with pytest.raises(ValueError, match=name):
        EventBus(**kwargs)  # type: ignore[arg-type]


def test_subscriber_and_operation_stream_capacities_fail_closed() -> None:
    async def scenario() -> None:
        bus = EventBus(max_subscribers=1, max_operation_streams=1)
        bus.subscribe()
        with pytest.raises(EventCapacityError, match="subscriber capacity"):
            bus.subscribe()
        bus.emit(
            operation_id="op_05",
            correlation_id="corr_05",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        with pytest.raises(EventCapacityError, match="operation stream capacity"):
            bus.emit(
                operation_id="op_06",
                correlation_id="corr_06",
                event_type=OperationEventType.OPERATION_CREATED,
            )
        bus.close()

    asyncio.run(scenario())


def test_total_buffer_reservation_is_bounded_across_subscribers() -> None:
    async def scenario() -> None:
        bus = EventBus(
            subscriber_queue_size=2,
            max_subscribers=2,
            max_event_bytes=512,
            max_buffered_bytes=1500,
        )
        bus.subscribe()
        with pytest.raises(EventCapacityError, match="buffered queue capacity"):
            bus.subscribe()
        bus.close()

    asyncio.run(scenario())


def test_close_discards_buffered_events_before_releasing_capacity() -> None:
    async def scenario() -> None:
        bus = EventBus(
            subscriber_queue_size=2,
            max_subscribers=2,
            max_event_bytes=512,
            max_buffered_bytes=1500,
        )
        first = bus.subscribe()
        bus.emit(
            operation_id="op_06a",
            correlation_id="corr_06a",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        assert first.dropped_count == 0
        first.close()
        assert first.dropped_count == 1
        second = bus.subscribe()
        assert second.closed is False
        with pytest.raises(StopAsyncIteration):
            await first.get()
        bus.close()

    asyncio.run(scenario())


def test_close_wakes_waiting_consumer_and_accounts_for_displaced_event() -> None:
    async def scenario() -> None:
        bus = EventBus(subscriber_queue_size=1)
        subscriber = bus.subscribe()
        bus.emit(
            operation_id="op_07",
            correlation_id="corr_07",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        subscriber.close()
        assert subscriber.closed
        assert subscriber.dropped_count == 1
        with pytest.raises(StopAsyncIteration):
            await subscriber.get()
        bus.close()

    asyncio.run(scenario())


def test_bus_requires_one_running_event_loop_and_rejects_closed_state() -> None:
    bus = EventBus()
    with pytest.raises(EventBusError, match="running asyncio event loop"):
        bus.subscribe()

    async def closed_state() -> None:
        closed_bus = EventBus()
        closed_bus.close()
        with pytest.raises(EventBusError, match="closed"):
            closed_bus.subscribe()

    asyncio.run(closed_state())


def test_bus_rejects_use_from_a_different_event_loop() -> None:
    bus = EventBus()

    async def bind_loop() -> None:
        bus.subscribe()

    asyncio.run(bind_loop())

    async def use_other_loop() -> None:
        with pytest.raises(EventBusError, match="cannot be shared"):
            bus.subscribe()

    asyncio.run(use_other_loop())


def test_async_iteration_and_repeated_close_follow_subscription_lifecycle() -> None:
    async def scenario() -> None:
        bus = EventBus()
        subscriber = bus.subscribe()
        bus.emit(
            operation_id="op_09",
            correlation_id="corr_09",
            event_type=OperationEventType.OPERATION_CREATED,
        )
        iterator = subscriber.__aiter__()
        assert (await iterator.__anext__()).sequence == 0
        subscriber.close()
        subscriber.close()
        with pytest.raises(StopAsyncIteration):
            await iterator.__anext__()
        bus.close()
        bus.close()
        with pytest.raises(EventBusError, match="closed"):
            bus.emit(
                operation_id="op_10",
                correlation_id="corr_10",
                event_type=OperationEventType.OPERATION_CREATED,
            )

    asyncio.run(scenario())


def test_subscription_close_rejects_foreign_thread_and_loop_close_wakes_waiter() -> None:
    async def scenario() -> None:
        bus = EventBus()
        subscription = bus.subscribe()
        consumer = asyncio.create_task(subscription.get())
        await asyncio.sleep(0)
        errors: list[Exception] = []

        def close_from_foreign_thread() -> None:
            try:
                subscription.close()
            except Exception as error:  # noqa: BLE001 - inspect cross-thread rejection
                errors.append(error)

        foreign_thread = threading.Thread(target=close_from_foreign_thread)
        foreign_thread.start()
        foreign_thread.join(timeout=1)
        assert not foreign_thread.is_alive()
        assert len(errors) == 1 and isinstance(errors[0], EventBusError)
        assert "running asyncio event loop" in str(errors[0])
        assert not consumer.done()

        bus.close()
        with pytest.raises(StopAsyncIteration):
            await consumer

    asyncio.run(scenario())


def test_contract_validation_errors_are_not_hidden_by_the_bus() -> None:
    async def scenario() -> None:
        bus = EventBus()
        with pytest.raises(ValidationError):
            bus.emit(
                operation_id="INVALID ID",
                correlation_id="corr_08",
                event_type=OperationEventType.OPERATION_CREATED,
            )
        bus.close()

    asyncio.run(scenario())
