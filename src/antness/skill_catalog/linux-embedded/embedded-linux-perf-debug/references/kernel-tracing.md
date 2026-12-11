# Kernel Tracing with ftrace, LTTng, and eBPF

## Contents
- [Choose a tracing layer](#choose-a-tracing-layer)
- [Use tracefs and ftrace](#use-tracefs-and-ftrace)
- [Capture a bounded trace](#capture-a-bounded-trace)
- [LTTng and eBPF](#lttng-and-ebpf)
- [Trace hygiene](#trace-hygiene)

## Choose a tracing layer

Use kernel trace events when the question concerns scheduler activity, interrupts, block I/O, or another exposed event. Use function tracing when the relevant functions are known and supported. LTTng is useful when a structured, multi-domain trace is needed and the target image supports its userspace and kernel components. eBPF can add filtered, programmable observations when the kernel, verifier, privileges, and available toolchain support the required program.

Start with the narrowest mechanism. Each layer has different setup, event availability, overhead, and security implications. Do not assume an example from one kernel release works unchanged on another.

## Use tracefs and ftrace

Modern kernels expose tracing through tracefs, commonly at `/sys/kernel/tracing`; older setups may expose it under debugfs. Check the target's mount and `available_tracers`, `available_events`, and `README` files before selecting options. Kernel configuration determines which tracers and events exist.

Use `current_tracer` for supported tracer selection, event controls under `events/`, and `set_ftrace_filter` or event filters to reduce volume. `function_graph` can show function nesting and durations; event tracing can correlate timestamps with scheduler, IRQ, or subsystem events. `trace` provides a snapshot; `trace_pipe` is a consuming stream. Use the interface documented by the running kernel.

## Capture a bounded trace

1. Save current tracing state and confirm no other diagnostic session owns the buffers.
2. Clear or allocate a dedicated instance when supported.
3. Select one tracer and the smallest set of events/functions that can answer the question.
4. Filter by PID, CPU, event field, or function where appropriate.
5. Enable tracing immediately before the reproduction and disable it immediately after.
6. Save raw output and inspect buffer overruns/lost events before interpreting timing.

Function and graph tracing can generate large volumes and perturb execution. `trace_printk()` is a debugging aid with costs and limitations; do not leave it in production code. Use trace markers only when supported and when the marker does not become the dominant workload.

## LTTng and eBPF

LTTng can collect kernel and user-space events into structured traces for later analysis. Confirm the target's required kernel support, userspace packages, permissions, clock source, and storage budget. A trace spanning host and target requires a deliberate timestamp-correlation strategy.

eBPF depends on kernel configuration, program type support, BTF or headers for the intended workflow, verifier rules, and privilege policy. On embedded images, a full compiler/toolchain may not be present; build tools and runtime components separately if the deployment design allows it. Prefer established tools and narrowly filtered programs. Verify helper availability and program compatibility against the running kernel rather than copying an API example from another version.

## Trace hygiene

Trace data can reveal addresses, process names, I/O patterns, and application behavior. Restrict access and retention. Document buffer size, filters, clock, kernel version, and workload. A trace supports a causal hypothesis only when the event order and relevant system context are understood.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapter 20.
- *Embedded Linux Essentials Handbook*, chapters 12–13.
- *Mastering Linux Device Driver Development*, chapter 14.
