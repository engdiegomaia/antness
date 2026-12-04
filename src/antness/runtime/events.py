"""Bounded local event fan-out for SDK services.

The bus is scoped to one asyncio event loop. Publishing is synchronous and never
waits for subscribers; each subscriber owns an independent bounded FIFO queue.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from antness.core.models import OperationEvent, OperationEventType

DEFAULT_SUBSCRIBER_QUEUE_SIZE = 32
MAX_SUBSCRIBER_QUEUE_SIZE = 10_000
DEFAULT_MAX_SUBSCRIBERS = 16
DEFAULT_MAX_OPERATION_STREAMS = 50_000
DEFAULT_MAX_EVENT_BYTES = 128_000
DEFAULT_MAX_BUFFERED_BYTES = 80_000_000
_CLOSED = object()


class EventBusError(RuntimeError):
    """Base class for event bus lifecycle or contract errors."""


class EventSequenceError(EventBusError):
    """An operation event was out of sequence or changed correlation identity."""


class EventCapacityError(EventBusError):
    """A configured event bus capacity has been reached."""


class EventPayloadSizeError(ValueError):
    """An event exceeds the bus's maximum serialized size."""


@dataclass(frozen=True, slots=True)
class EventPublishReport:
    event_id: str
    sequence: int
    delivered_subscribers: int
    dropped_subscribers: int


class EventSubscription:
    """One bounded FIFO view of the events accepted by an EventBus."""

    def __init__(self, bus: EventBus, queue_size: int, reserved_bytes: int) -> None:
        self._bus = bus
        self._queue: asyncio.Queue[OperationEvent | object] = asyncio.Queue(maxsize=queue_size)
        self._closed = False
        self._dropped_count = 0
        self._reserved_bytes = reserved_bytes

    @property
    def dropped_count(self) -> int:
        """Number of events omitted because this subscriber's queue was full."""
        return self._dropped_count

    @property
    def closed(self) -> bool:
        return self._closed

    async def get(self) -> OperationEvent:
        """Return the next event, raising StopAsyncIteration after close."""
        item = await self._queue.get()
        if item is _CLOSED:
            raise StopAsyncIteration
        assert isinstance(item, OperationEvent)
        return item

    def __aiter__(self) -> EventSubscription:
        return self

    async def __anext__(self) -> OperationEvent:
        return await self.get()

    def close(self) -> None:
        """Unsubscribe and wake a waiting consumer without blocking the publisher."""
        self._bus._check_loop()
        if self._closed:
            return
        self._closed = True
        self._bus._remove(self)
        while not self._queue.empty():
            item = self._queue.get_nowait()
            if item is not _CLOSED:
                self._dropped_count += 1
        # Discard the pending backlog before releasing its reserved memory.
        # Consumers get an explicit end marker and can inspect dropped_count.
        self._queue.put_nowait(_CLOSED)

    def _offer(self, event: OperationEvent) -> bool:
        if self._closed:
            return False
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            self._dropped_count += 1
            return False
        return True


class EventBus:
    """Validate and fan out versioned operation events on one asyncio loop."""

    def __init__(
        self,
        *,
        subscriber_queue_size: int = DEFAULT_SUBSCRIBER_QUEUE_SIZE,
        max_subscribers: int = DEFAULT_MAX_SUBSCRIBERS,
        max_operation_streams: int = DEFAULT_MAX_OPERATION_STREAMS,
        max_event_bytes: int = DEFAULT_MAX_EVENT_BYTES,
        max_buffered_bytes: int = DEFAULT_MAX_BUFFERED_BYTES,
    ) -> None:
        self._validate_positive_int("subscriber_queue_size", subscriber_queue_size, MAX_SUBSCRIBER_QUEUE_SIZE)
        self._validate_positive_int("max_subscribers", max_subscribers, 10_000)
        self._validate_positive_int("max_operation_streams", max_operation_streams, 1_000_000)
        self._validate_positive_int("max_event_bytes", max_event_bytes, 10_000_000)
        self._validate_positive_int("max_buffered_bytes", max_buffered_bytes, 512_000_000)
        self._subscriber_queue_size = subscriber_queue_size
        self._max_subscribers = max_subscribers
        self._max_operation_streams = max_operation_streams
        self._max_event_bytes = max_event_bytes
        self._max_buffered_bytes = max_buffered_bytes
        self._reserved_buffered_bytes = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscriptions: set[EventSubscription] = set()
        self._streams: dict[str, tuple[str, int]] = {}
        self._closed = False

    def subscribe(self, *, queue_size: int | None = None) -> EventSubscription:
        """Add a consumer in the currently running event loop."""
        self._check_loop()
        if self._closed:
            raise EventBusError("event bus is closed")
        if len(self._subscriptions) >= self._max_subscribers:
            raise EventCapacityError("event bus subscriber capacity reached")
        actual_size = self._subscriber_queue_size if queue_size is None else queue_size
        self._validate_positive_int("queue_size", actual_size, MAX_SUBSCRIBER_QUEUE_SIZE)
        reserved_bytes = actual_size * self._max_event_bytes
        if self._reserved_buffered_bytes + reserved_bytes > self._max_buffered_bytes:
            raise EventCapacityError("event bus buffered queue capacity reached")
        subscription = EventSubscription(self, actual_size, reserved_bytes)
        self._subscriptions.add(subscription)
        self._reserved_buffered_bytes += reserved_bytes
        return subscription

    def emit(
        self,
        *,
        operation_id: str,
        correlation_id: str,
        event_type: OperationEventType,
        payload: Mapping[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> EventPublishReport:
        """Create, sequence, validate, and publish one operation event atomically."""
        self._check_loop()
        if self._closed:
            raise EventBusError("event bus is closed")
        stream = self._streams.get(operation_id)
        if stream is None:
            if len(self._streams) >= self._max_operation_streams:
                raise EventCapacityError("event bus operation stream capacity reached")
            expected_sequence = 0
        else:
            existing_correlation, expected_sequence = stream
            if existing_correlation != correlation_id:
                raise EventSequenceError("correlation_id changed within an operation event stream")
        payload_data = payload if payload is not None else {}
        self._bounded_json_size(payload_data)
        event = OperationEvent(
            event_id=f"evt_{uuid4().hex}",
            operation_id=operation_id,
            sequence=expected_sequence,
            event_type=event_type,
            timestamp=timestamp or datetime.now(UTC),
            correlation_id=correlation_id,
            payload=dict(payload_data),
        )
        return self.publish(event)

    def publish(self, event: OperationEvent) -> EventPublishReport:
        """Validate a versioned event and nonblocking-fan-out to current consumers."""
        self._check_loop()
        if self._closed:
            raise EventBusError("event bus is closed")
        if not isinstance(event, OperationEvent):
            raise TypeError("event must be an OperationEvent")
        try:
            self._encoded_event_size(event)
        except (TypeError, ValueError, RecursionError) as error:
            if isinstance(error, EventPayloadSizeError):
                raise
            raise ValueError("event payload is not JSON serializable") from error

        stream = self._streams.get(event.operation_id)
        if stream is None:
            if len(self._streams) >= self._max_operation_streams:
                raise EventCapacityError("event bus operation stream capacity reached")
            expected_correlation, expected_sequence = event.correlation_id, 0
        else:
            expected_correlation, expected_sequence = stream
        if event.correlation_id != expected_correlation:
            raise EventSequenceError("correlation_id changed within an operation event stream")
        if event.sequence != expected_sequence:
            raise EventSequenceError(
                f"operation event sequence {event.sequence} received; expected {expected_sequence}"
            )

        self._streams[event.operation_id] = (expected_correlation, expected_sequence + 1)
        delivered = 0
        dropped = 0
        for subscription in tuple(self._subscriptions):
            if subscription._offer(event):
                delivered += 1
            else:
                dropped += 1
        return EventPublishReport(event.event_id, event.sequence, delivered, dropped)

    def _encoded_event_size(self, event: OperationEvent) -> int:
        """Measure the wire object without allocating a serialized event copy."""
        wire_event = {
            "event_id": event.event_id,
            "operation_id": event.operation_id,
            "sequence": event.sequence,
            "event_type": event.event_type.value,
            "timestamp": event.timestamp.isoformat(),
            "correlation_id": event.correlation_id,
            "payload": event.payload,
        }
        return self._bounded_json_size(wire_event)

    def _bounded_json_size(self, value: Any) -> int:
        """Count compact ASCII JSON bytes with bounded work and no large string copy."""
        total = 0
        active_containers: set[int] = set()
        stack: list[tuple[str, Any]] = [("value", value)]

        def add_size(amount: int) -> None:
            nonlocal total
            total += amount
            if total > self._max_event_bytes:
                raise EventPayloadSizeError(
                    f"event exceeds maximum encoded size of {self._max_event_bytes} bytes"
                )

        def string_size(item: str) -> int:
            size = 2  # opening and closing quote
            for character in item:
                codepoint = ord(character)
                if character in {'"', "\\", "\b", "\f", "\n", "\r", "\t"}:
                    size += 2
                elif codepoint < 0x20:
                    size += 6  # \\u00XX
                elif codepoint < 0x80:
                    size += 1
                elif codepoint <= 0xFFFF:
                    size += 6  # \\uXXXX with ensure_ascii=True
                else:
                    size += 12  # UTF-16 surrogate pair
                if size + total > self._max_event_bytes:
                    raise EventPayloadSizeError(
                        f"event exceeds maximum encoded size of {self._max_event_bytes} bytes"
                    )
            return size

        while stack:
            kind, item = stack.pop()
            if kind == "mapping-next":
                iterator, marker, first = item
                try:
                    key, nested = next(iterator)
                except StopIteration:
                    active_containers.remove(marker)
                    add_size(1)
                    continue
                if not isinstance(key, str):
                    raise TypeError("event payload object keys must be strings")
                if not first:
                    add_size(1)
                stack.append(("mapping-next", (iterator, marker, False)))
                stack.append(("value", nested))
                add_size(1)  # colon
                add_size(string_size(key))
                continue
            if kind == "sequence-next":
                iterator, marker, first = item
                try:
                    nested = next(iterator)
                except StopIteration:
                    active_containers.remove(marker)
                    add_size(1)
                    continue
                if not first:
                    add_size(1)
                stack.append(("sequence-next", (iterator, marker, False)))
                stack.append(("value", nested))
                continue

            if item is None or item is True:
                add_size(4)
            elif item is False:
                add_size(5)
            elif isinstance(item, str):
                add_size(string_size(item))
            elif isinstance(item, int):
                add_size(len(str(item)))
            elif isinstance(item, float):
                add_size(len(json.dumps(item, allow_nan=False, separators=(",", ":"))))
            elif isinstance(item, Mapping):
                marker = id(item)
                if marker in active_containers:
                    raise ValueError("event payload cannot contain circular mappings")
                if len(active_containers) >= 64:
                    raise ValueError("event payload nesting exceeds 64 levels")
                active_containers.add(marker)
                add_size(1)
                iterator = iter(item.items())
                stack.append(("mapping-next", (iterator, marker, True)))
            elif isinstance(item, (list, tuple)):
                marker = id(item)
                if marker in active_containers:
                    raise ValueError("event payload cannot contain circular sequences")
                if len(active_containers) >= 64:
                    raise ValueError("event payload nesting exceeds 64 levels")
                active_containers.add(marker)
                add_size(1)
                stack.append(("sequence-next", (iter(item), marker, True)))
            else:
                raise TypeError(f"unsupported event payload value: {type(item).__name__}")
        return total

    def close(self) -> None:
        """Close the bus and all subscriptions; buffered delivery stays bounded."""
        if self._closed:
            return
        self._check_loop()
        self._closed = True
        for subscription in tuple(self._subscriptions):
            subscription.close()

    def _remove(self, subscription: EventSubscription) -> None:
        if subscription in self._subscriptions:
            self._subscriptions.remove(subscription)
            self._reserved_buffered_bytes -= subscription._reserved_bytes

    def _check_loop(self) -> None:
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError as error:
            raise EventBusError("event bus operations require a running asyncio event loop") from error
        if self._loop is None:
            self._loop = running_loop
        elif self._loop is not running_loop:
            raise EventBusError("event bus cannot be shared across asyncio event loops")

    @staticmethod
    def _validate_positive_int(name: str, value: int, maximum: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= maximum:
            raise ValueError(f"{name} must be an integer in [1, {maximum}]")
