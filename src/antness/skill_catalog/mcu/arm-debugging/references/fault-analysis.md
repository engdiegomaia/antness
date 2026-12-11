# Cortex-M Fault and Crash Analysis

## Contents
- [Capture before reset](#capture-before-reset)
- [Decode the exception context](#decode-the-exception-context)
- [Trace the cause](#trace-the-cause)
- [Check reset and startup](#check-reset-and-startup)

## Capture before reset

Fault handling should preserve diagnostic state before clearing status registers or entering a recovery path. Record the reset cause, exception type, fault status registers, stacked register frame, stack pointer selection, and relevant memory around the fault. If the device restarts automatically, arrange a persistent record in retained RAM, nonvolatile storage, or a debugger capture path appropriate to the product.

Keep a matching ELF and map file. Convert the saved PC and LR to symbols and disassembly for the exact build. A PC may point at the faulting instruction, the next instruction, or an exception return context depending on fault type and architecture state; confirm the core's exception semantics before attributing the line.

## Decode the exception context

On Cortex-M, exceptions stack a basic register frame when the relevant stack is valid. The frame commonly contains r0–r3, r12, LR, PC, and xPSR; floating-point context and alignment can extend or shift the frame. Determine whether MSP or PSP was active, inspect EXC_RETURN, and check whether stacking itself failed. Do not blindly cast an arbitrary stack address to a basic frame: nested faults or stack overflow can corrupt it.

Interpret configurable fault status bits together with the instruction and memory map. Bus, memory protection, usage, and hard faults can indicate invalid access, unaligned or unsupported operations, execute-never violations, stacking errors, or escalation from a disabled handler. The precise registers and bits vary across Cortex-M revisions and implementations; use the target reference manual.

## Trace the cause

The faulting instruction may be downstream of the original bug. Inspect its operands, recent call path, interrupt nesting, stack bounds, and buffers. Use watchpoints on suspected state, data tracing where supported, or a controlled reproduction with assertions. Compare the stacked context with the current debugger state because handler execution changes registers and stack use.

For a lockup or repeated reset, inspect reset-cause flags and watchdog state early in boot. Preserve the original cause before startup code clears it. Add a bounded crash record rather than printing extensively from a fault handler.

## Check reset and startup

Reset buttons, debugger reset actions, power-on reset, watchdog reset, and software reset may enter different boot paths or preserve different peripheral state. Verify actual reset behavior with a marker at reset entry and observe relevant clocks, pins, and reset flags. Repeat tests after cold and warm reset where the bug suggests retained state or initialization order matters.

## Sources

- *Practical Debugging for Embedded ARM Systems*, chapters 3 and 5.
