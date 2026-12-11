---
name: embedded-linux-perf-debug
description: Use when diagnosing performance, latency, memory, crashes, hangs, or scheduling problems on embedded Linux; especially with GDB/gdbserver, perf, ftrace/tracefs, LTTng, eBPF, Valgrind, strace, cyclictest, PREEMPT_RT, kernel oopses, or core dumps.
track: linux-embedded
---

# Embedded Linux Performance and Debugging

Use this skill to turn a symptom into a measurable, reproducible failure and choose the least intrusive tool that can isolate it. It covers user-space and kernel debugging, profiling, tracing, memory behavior, and real-time latency.

## Triage workflow

1. **Define the symptom and budget.** Record what is slow or incorrect, how often it occurs, the expected bound, workload, kernel and userspace versions, and whether the target can be rebooted.
2. **Capture a baseline.** Save kernel configuration, boot arguments, `uname -a`, process and memory snapshots, relevant `dmesg`, and the exact test workload. Preserve symbols and build identifiers for the deployed image.
3. **Start with low-impact observations.** Check `top`/`ps`, `/proc`, `vmstat`, `free`, `dmesg`, and targeted `strace` before enabling broad tracing. Repeat the same workload with and without instrumentation to estimate observer effect.
4. **Choose the tool by question.** Use GDB for state and control flow, `perf` for sampled CPU behavior, ftrace/tracefs for kernel events and latency, Valgrind tools for user-space correctness, and `cyclictest` plus tracing for scheduling latency.
5. **Narrow the capture.** Filter by PID, CPU, event, function, or time window. Check trace buffer loss and sampling periods. Stop tracing as soon as the failure is captured.
6. **Correlate and verify.** Convert addresses with the matching unstripped ELF and build ID. Relate timestamps across logs and traces. Change one suspected cause at a time and rerun the baseline workload.
7. **Keep evidence.** Store commands, kernel config fragments, raw traces, symbols, test input, and a short interpretation with the bug report.

## Tool selection

| Question | First tool | Escalate to |
|---|---|---|
| Which process or thread consumes CPU? | `top`, `ps`, `/proc` | `perf top`, `perf record` |
| Which system calls or files are involved? | `strace` on a bounded process | ftrace syscall events or eBPF where supported |
| Where does CPU time go? | `perf record` and report | call graphs, `perf annotate`, targeted tracing |
| Which kernel path or event causes delay? | tracefs events / ftrace | LTTng or eBPF if available and justified |
| What caused a process crash? | core dump + matching GDB symbols | remote GDB, sanitizers or Valgrind on a reproducer |
| What caused a kernel crash or hang? | persistent console and pstore if configured | kdump, KGDB/KDB, ftrace, lockdep |
| Are deadlines missed? | define a repeatable load and measure | `cyclictest`, wakeup/irq latency tracers, PREEMPT_RT analysis |
| Is memory pressure or leakage growing? | `/proc/<pid>/status`, `smaps`, system counters | Valgrind, allocator instrumentation, kernel tracing |

## Guardrails

- Do not treat one profile as proof. Sampling, tracing, debug builds, and console logging can change timing and resource use.
- Keep the exact unstripped executable, shared-library and module symbols, source revision, compiler settings, and kernel image for the target build.
- Kernel tracing interfaces, config symbols, eBPF capabilities, `perf` events, and PREEMPT_RT support vary by kernel, architecture, and distribution. Verify against your version and target configuration.
- Avoid broad function tracing or high-rate logging on a production device. Bound the capture and protect sensitive data in traces and core files.
- Real-time means meeting a stated deadline under stated conditions. A low average latency does not establish a worst-case bound.

## Reference map

- [Application and kernel debugging](references/debugging-workflows.md) — symbols, remote GDB, core files, oopses, KGDB/KDB, lockdep, and evidence preservation.
- [Memory behavior and user-space analysis](references/memory-and-userspace-tools.md) — process memory, page faults, Valgrind, `strace`, and common interpretation traps.
- [Profiling with perf](references/perf-profiling.md) — counters, sampling, call graphs, annotation, and embedded build integration.
- [Kernel tracing](references/kernel-tracing.md) — ftrace/tracefs, LTTng, and eBPF selection and capture practice.
- [Real-time latency](references/realtime-latency.md) — sources of jitter, PREEMPT_RT, cyclictest, IRQ/thread behavior, and tracing latency.

## Review checklist

- [ ] Target image, kernel configuration, workload, and build identifiers are recorded.
- [ ] Debug symbols match the deployed image; artifacts are not mixed across builds.
- [ ] Capture scope, duration, filters, and trace loss are understood.
- [ ] Measurements include load, affinity, power state, and relevant system conditions.
- [ ] The conclusion distinguishes observed evidence from an inferred cause.
- [ ] The fix is checked using the same workload and measurement method.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapters 18–21.
- *Embedded Linux Essentials Handbook*, chapters 8 and 12–13.
- *Mastering Linux Device Driver Development*, chapter 14.

Some command details and kernel options in these books are version-specific. Check current kernel, distribution, and tool documentation before applying them.
