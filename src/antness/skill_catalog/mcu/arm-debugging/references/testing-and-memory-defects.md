# Automated Tests and Memory Defects

## Contents
- [Reproduce and isolate](#reproduce-and-isolate)
- [Use tests and coverage](#use-tests-and-coverage)
- [Investigate memory defects](#investigate-memory-defects)

## Reproduce and isolate

Convert an intermittent field symptom into the smallest repeatable test. Preserve input data, timing, reset sequence, task priorities, interrupt sources, and build options. Use assertions or event markers at state transitions, but keep them bounded and account for their effect on execution.

Separate unit tests for algorithms and state machines from target integration tests for clocks, interrupts, DMA, and peripherals. A host test can expose logic errors quickly but cannot validate target memory layout, bus timing, or exception behavior.

## Use tests and coverage

Automated tests can check expected state transitions and error paths on every change. Code coverage shows which instrumented paths executed; it does not prove the tests asserted the right behavior or that rare timing paths are correct. Coverage instrumentation may alter timing and code placement, so use it for structural insight and separately test timing-sensitive behavior.

Keep logging structured and rate-limited. For a defect that disappears with logging enabled, replace text output with a small binary event or trace marker, then compare instrumented and normal runs.

## Investigate memory defects

Common embedded memory failures include out-of-bounds reads or writes, invalid pointers, use-after-lifetime, stack overflow, buffer-length mistakes, and corrupted shared state. Check stack bounds, canaries or RTOS overflow hooks, linker map, DMA buffer placement, and alignment requirements. A failure appearing in an unrelated function can result from earlier corruption.

Use data watchpoints on a suspicious location to catch writes at the point they occur. Hardware limits may restrict address alignment, size, and count. If the corruption is too broad or timing-sensitive, use trace, memory guards, allocator checks, or targeted checksums and narrow the capture.

Memory leak diagnosis in a long-running target should compare allocations and ownership over repeated equivalent workload cycles. Where the firmware has no heap, investigate static buffers, task stacks, and pool exhaustion instead of applying desktop leak assumptions.

## Sources

- *Practical Debugging for Embedded ARM Systems*, chapter 5.
