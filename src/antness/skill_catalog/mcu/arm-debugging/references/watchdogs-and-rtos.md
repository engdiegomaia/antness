# Watchdogs and RTOS Timing Failures

## Contents
- [Use watchdogs as diagnostic evidence](#use-watchdogs-as-diagnostic-evidence)
- [Investigate task scheduling](#investigate-task-scheduling)
- [Debug without hiding the timing fault](#debug-without-hiding-the-timing-fault)

## Use watchdogs as diagnostic evidence

A watchdog detects that progress has stopped according to its configured policy; it does not identify why. Record reset cause, watchdog status, the last known task or phase, and any retained trace data before reinitialization. Feed the watchdog only after meaningful progress or health checks. A timer that is refreshed unconditionally by a fast task can conceal a stalled critical function.

Check watchdog clock source, timeout, window restrictions, debugger halt behavior, and reset scope. A debugger can stop the core while an independent watchdog continues, causing resets that do not reproduce in normal operation. Conversely, disabling the watchdog during debug may hide the production failure. Make the halt policy explicit in the test setup.

## Investigate task scheduling

For a missed deadline or starvation, collect task states, priorities, ready/waiting transitions, interrupt activity, and execution timing. Look for priority inversion, unbounded critical sections, a high-priority task that never blocks, excessive interrupt load, stack exhaustion, and shared-resource contention. Check the RTOS port and configuration; debugger awareness tools often depend on internal task structures.

Use task-switch trace or hardware trace to understand chronology. If only a snapshot is available, inspect ready lists and stack high-water marks at the failure point, not only after recovery. Compare with an uninstrumented build to detect changes caused by logging and breakpoints.

## Debug without hiding the timing fault

Halting changes scheduling, peripheral timing, watchdog behavior, and external interactions. For rare timing bugs, prefer trace buffers, non-blocking event capture, GPIO timing markers, or a repeatable stress test. If a breakpoint is necessary, place it after collecting the state that must survive and confirm the pause does not invalidate the hypothesis.

Vary one factor at a time: task priority, interrupt load, critical-section duration, or peripheral timing. Keep a known-good workload and record the exact scheduler and clock configuration. Do not infer worst-case behavior from an average task runtime.

## Sources

- *Practical Debugging for Embedded ARM Systems*, chapters 4–5.
