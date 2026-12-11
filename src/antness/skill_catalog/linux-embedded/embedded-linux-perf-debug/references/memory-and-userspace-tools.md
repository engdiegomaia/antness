# Memory Behavior and User-Space Analysis

## Contents
- [Classify the memory symptom](#classify-the-memory-symptom)
- [Inspect process memory](#inspect-process-memory)
- [Use dynamic analysis carefully](#use-dynamic-analysis-carefully)
- [Trace system calls](#trace-system-calls)
- [Common traps](#common-traps)

## Classify the memory symptom

Distinguish a leak from a high but stable working set, allocator retention, file-backed cache, and system-wide pressure. Observe a time series under a repeatable workload. Compare process RSS and virtual size with system-wide available memory, swap activity, reclaim, and OOM messages. A single `free` or `top` snapshot is not enough to identify a leak.

Linux overcommit means successful allocation does not guarantee that physical memory is available when pages are later touched. Page faults can therefore appear well after an allocation call. An OOM kill is a system policy outcome; preserve the kernel log and inspect process memory and OOM scoring rather than diagnosing from the victim process alone.

## Inspect process memory

Use `/proc/<pid>/status` for a quick summary, `/proc/<pid>/smaps` or `smaps_rollup` for mapped-region accounting when available, and system counters for reclaim and swap behavior. Compare repeated measurements at equivalent workload points. RSS counts resident pages but does not uniquely identify ownership: shared mappings can be counted in multiple processes, while proportional set size apportions shared pages.

Use `ulimit` or service-manager limits to reproduce resource constraints. Check `RLIMIT_CORE`, address-space limits, stack limits, and cgroup memory limits where applicable. Do not change global overcommit policy as a first diagnostic step on a production system.

## Use dynamic analysis carefully

Valgrind Memcheck can identify invalid accesses and many classes of uninitialized-value use; it can also expose leaks. Callgrind profiles user-space instruction and call costs; Helgrind can help investigate synchronization errors. These tools require compatible architecture support and often impose substantial runtime and memory overhead. Prefer a representative development target, emulator, or host reproducer where possible. Treat a clean run as evidence for that execution path only.

For race and memory faults, also consider compiler sanitizers where the target toolchain and runtime support them. Sanitizer coverage and compatibility vary by architecture and image. Never infer that an instrumentation-only failure reproduces unchanged timing.

## Trace system calls

`strace` shows a process's system-call arguments, results, and durations. Attach to one process or run a bounded command to find blocking I/O, unexpected retries, permission failures, or long waits. Avoid tracing every process indefinitely: output volume and syscall tracing overhead can alter scheduling and fill storage. If syscall tracing is too intrusive, use kernel tracepoints or an eBPF tool with a narrow filter, after checking target support.

## Common traps

- Rising RSS can be a growing cache or intentional working set; validate after the workload reaches steady state.
- A process killed by OOM may not be the process that caused system-wide pressure.
- Debugging an optimized binary can show variables as unavailable or source steps out of order.
- Host analysis is useful only if inputs, libraries, ABI, and relevant kernel behavior match the target closely enough.
- Core dumps and memory traces may contain sensitive data.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapters 18–20.
- *Embedded Linux Essentials Handbook*, chapters 8 and 12.
