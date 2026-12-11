Multi-core and multi-processor designs, plus a method for debugging FreeRTOS systems.

## Contents

- [Multi-core vocabulary](#multi-core-vocabulary)
- [Inter-core communication](#inter-core-communication)
- [Why use more than one processor](#why-use-more-than-one-processor)
- [Debugging with configASSERT](#debugging-with-configassert)
- [Worked example: priority grouping assert](#worked-example-priority-grouping-assert)
- [Tracing and debugger tools](#tracing-and-debugger-tools)
- [Troubleshooting checklist](#troubleshooting-checklist)
- [Pitfalls](#pitfalls)

## Multi-core vocabulary

| Term | Meaning |
|---|---|
| Homogeneous | Cores of the same kind |
| Heterogeneous | Different core types, for example a Cortex-M next to a Cortex-A |
| AMP | Asymmetric multiprocessing: each core runs its own OS or image |
| SMP | Symmetric multiprocessing: one OS schedules tasks across cores |

Classic FreeRTOS runs one kernel instance on one core. Multi-core designs normally run one instance per
core (AMP) and connect them with explicit messaging. SMP support exists in newer FreeRTOS releases; verify
availability, ports and limits for your version before designing around it.

## Inter-core communication

- Mailbox or shared-memory hardware with doorbell interrupts is the usual low-level link.
- A UART is a legacy fallback for a link between two processors.
- Treat the link like any other driver: ISR plus buffer or stream buffer on each side (see
  [isr-and-drivers.md](isr-and-drivers.md)).
- Define message framing, ownership and cache or ordering rules explicitly. Shared memory without
  barriers or cache maintenance causes intermittent, hard-to-reproduce corruption.

## Why use more than one processor

Reasons the book gives for a multi-processor system: isolate hard real-time work from a rich OS, add
processing power, use a peripheral set that one chip lacks, separate safety-critical code, and contain
faults.

Buses commonly used between processors: CAN, Ethernet, I2C, LIN, Modbus, SPI and USB. Pick by bandwidth,
distance, number of nodes, determinism and available peripherals.

## Debugging with configASSERT

- Define `configASSERT` in every development build. Many kernel misuse conditions are caught only by it.
- Do not remove or disable an assert to make a symptom go away. It is reporting a real violated assumption.
- Make the assert handler stop somewhere you can inspect: disable interrupts and spin, or break into the
  debugger, and keep the failing file and line visible.
- Typical asserts: wrong interrupt priority grouping, an invalid interrupt priority for a `FromISR` call,
  a NULL handle, corrupted kernel data.

## Worked example: priority grouping assert

Symptom: `configASSERT` fires during start-up on a priority-grouping check.

1. The check compares `ulMaxPRIGROUPValue` with the expected value. FreeRTOS on Cortex-M needs all priority
   bits to be preemption bits (`NVIC_PRIORITYGROUP_4`, or `NVIC_SetPriorityGrouping(0)` in CMSIS terms).
2. The obvious fix is to set the grouping. Here it was already set.
3. A data breakpoint (watchpoint) on `ulMaxPRIGROUPValue` showed something else overwriting it.
4. The writer was a task stack that had overflowed into the variable.
5. Enlarging that task's stack fixed the assert.

Lesson: an assert about kernel state that "cannot" be wrong is usually memory corruption, and the usual
corrupter is a stack overflow. Use a watchpoint on the corrupted variable and enable stack checking
(see [memory-management.md](memory-management.md)).

## Tracing and debugger tools

The book uses SEGGER Ozone and SystemView on an STM32 board. The ideas carry to other tools:

- A trace tool shows task switches, ISRs, and blocking calls on a timeline. Use it to confirm priority
  inversion, starvation, missed deadlines and jitter instead of guessing.
- Name your tasks; names appear in traces and in the debugger task list. The timer task shows as `Tmr Svc`.
- Debugger task awareness (thread view, stack usage) needs RTOS awareness for your kernel version.
- Tool quirks from the book: SystemView's `PrintfHost` supports only `%c %d %p %u %x`, and a zero byte
  ends a string. Check the documentation of the tool you use.

## Troubleshooting checklist

1. Does `configASSERT` fire? Read the file and line before anything else.
2. Check stack high-water marks and the overflow hook.
3. Check free heap and the malloc-failed hook.
4. Check interrupt priorities against `configMAX_SYSCALL_INTERRUPT_PRIORITY` for every ISR that calls a
   `FromISR` function.
5. Check that ISR names match the vector table (a misnamed handler falls into the default handler loop).
6. Capture a trace and look for a task that never blocks.
7. Check for priority inversion where a semaphore guards a shared resource (use a mutex).

## Pitfalls

- Disabling `configASSERT` for release without ever running with it on.
- Fixing a grouping assert by editing the check rather than finding the corruption.
- Assuming a second core can call FreeRTOS APIs of the first core's kernel instance.
- Sending pointers across cores without agreeing on memory ownership and cache handling.
- Relying on UART logging inside time-critical code. Use a trace buffer instead.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 15 (multi-core and multi-processor systems), ch 16 (troubleshooting and debugging).
