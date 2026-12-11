---
name: arm-debugging
description: Use when debugging Arm Cortex-M firmware or board bring-up with JTAG/SWD probes, GDB, debug symbols, disassembly, breakpoints/watchpoints, SWO/RTT/semihosting, ITM/ETM trace, crash dumps, watchdogs, RTOS task awareness, or target faults.
track: mcu
---

# Arm Embedded Debugging

Use a debugger to establish what the target did, what state it was in, and what changed at the failure. Match tools to the silicon and board: probe, debug port, trace blocks, memory map, reset wiring, and firmware build all constrain the available observations.

## Debug workflow

1. **Reproduce and classify.** Record reset cause, fault status, workload, timing, power state, and whether the problem is deterministic. Distinguish a startup, runtime, interrupt, sleep, watchdog, and data-corruption failure.
2. **Verify the connection and reset model.** Confirm target voltage, ground, reset, SWD/JTAG wiring, probe firmware, and interface speed. Determine what the IDE's reset command actually does and whether startup code runs after it.
3. **Match symbols and image.** Preserve the exact ELF, map file, source revision, compiler options, and flashed image. Use disassembly when source stepping disagrees with optimized code.
4. **Observe with a bounded method.** Start with registers, call stack, and a small number of breakpoints. Use watchpoints for suspected data writers. Use logging only when its timing impact is acceptable; use trace for timing and history questions.
5. **Capture the failure before recovery.** Save fault registers, stack frame, reset cause, trace buffer, and watchdog state before clearing flags or rebooting.
6. **Form and test one hypothesis.** Change one variable, preserve the original test, and confirm both the expected path and the absence of the fault over repeated runs.

## Observation choices

| Need | Starting method | Main limitation |
|---|---|---|
| Stop at a code location | Hardware breakpoint | Few comparators; scarce on flash-running MCUs |
| Find who changes memory | Data watchpoint | Limited address/size/condition support |
| Inspect historical behavior | ITM/ETM or software trace | Trace hardware and bandwidth are target-dependent |
| Inspect output | UART, SWO, RTT-style buffer, semihosting | Each has different timing, pins, and host dependencies |
| Inspect a crash | Fault frame, status registers, disassembly | Stack may be corrupt or incomplete |
| Understand scheduling | RTOS-aware debugger and trace | RTOS plug-in may misread port/version-specific internals |

## References

- [Probe and debug interface](references/debug-hardware-and-probes.md) — JTAG/SWD, wiring, target voltage, and probe setup.
- [Breakpoints and execution control](references/breakpoints-and-watchpoints.md) — debug states, stepping, breakpoint budgets, and data watchpoints.
- [Logging and semihosting](references/logging-and-semihosting.md) — output transports, debug symbols, and timing costs.
- [Trace and profiling](references/trace-and-profiling.md) — ITM/ETM, trace sinks, coverage, profiling, RTOS awareness, and monitor mode.
- [Fault and crash analysis](references/fault-analysis.md) — Cortex-M exception state, stack-frame decoding, reset causes, and evidence capture.
- [Watchdogs and RTOS timing](references/watchdogs-and-rtos.md) — watchdog diagnosis, scheduling faults, priorities, and non-halting observation.
- [Testing and memory defects](references/testing-and-memory-defects.md) — automated tests, coverage, memory corruption, and failure isolation.

## Review checklist

- [ ] The probe, target voltage, pinout, reset behavior, and flashed build are known.
- [ ] Symbols and source match the exact target image and optimization settings.
- [ ] The observation method has enough resources and acceptable timing impact.
- [ ] Fault and reset evidence is saved before status flags or buffers are cleared.
- [ ] Breakpoint/watchpoint use is within hardware limits.
- [ ] RTOS, watchdog, interrupt, and low-power behavior is accounted for in the reproduction.

## Sources

- *Practical Debugging for Embedded ARM Systems*, chapters 2–5.

Probe capabilities, IDE labels, trace availability, and exception details vary by core and vendor. Confirm them in the Arm architecture and device technical reference manuals for the target.
