# Local event bus

`antness.runtime.EventBus` fans out the versioned `OperationEvent` contract inside one
asyncio event loop. A producer calls `emit()` or `publish()` without awaiting consumers.
Each subscription owns a bounded FIFO queue. A full queue drops the newest delivery for
that subscriber; `EventPublishReport` reports delivered and dropped subscriber counts,
and each subscription exposes its cumulative `dropped_count`.

The bus defaults to 32 events per subscriber, 16 subscribers, a 128,000-byte event
limit, and an 80,000,000-byte aggregate queue reservation. A subscription reserves its
worst-case queue capacity before it is accepted; custom queue sizes cannot exceed the
bus's configured aggregate buffer budget.

Events are validated against the public model and incrementally measured against a
serialized-size bound before delivery. Oversized strings and containers are rejected
without building a full serialized copy, and payload nesting is capped.
Each operation stream starts at sequence zero and must keep one correlation ID. The bus
rejects sequence gaps, replays, changed correlation IDs, oversized events, and capacity
exhaustion. Stream tracking is bounded for the lifetime of one bus; create a new bus when
the configured operation-stream capacity has been reached. The current implementation
does not persist or replay events across process restarts.

Bus and subscription methods are confined to the event loop that first uses the bus.
Consumers can `await subscription.get()` or iterate asynchronously. Closing a
subscription wakes a blocked consumer and discards every buffered event before releasing
its reserved capacity; discarded events increment `dropped_count`. Close the bus to
close every current subscription.

The bus is a local delivery primitive, not an audit store. Producers remain responsible
for sanitizing sensitive output before publication. `ProcessExecutor` output has already
passed its bounded capture and redaction path; arbitrary event payloads are size-limited
but are not automatically redacted.
