---
name: freertos
description: Design, write, debug and review FreeRTOS applications on microcontrollers (Cortex-M focus). Use whenever the user mentions FreeRTOS, FreeRTOSConfig.h, xTaskCreate, vTaskDelay, vTaskStartScheduler, xQueueSend/Receive, xSemaphoreTake/Give, mutexes, priority inversion, task notifications, stream or message buffers, software timers, FromISR APIs, portYIELD_FROM_ISR, configMAX_SYSCALL_INTERRUPT_PRIORITY, configASSERT, heap_1 to heap_5, configTOTAL_HEAP_SIZE, stack overflow hooks, or RTOS task/ISR/driver design, even if they do not say "RTOS". Covers task scheduling, synchronization, queues, interrupt-safe code, DMA and UART drivers under an RTOS, sharing peripherals between tasks, memory management, multi-core, and debugging asserts and hard faults.
track: mcu
---

# FreeRTOS on microcontrollers

Practical guidance for building and debugging FreeRTOS firmware. Examples target Cortex-M. The source
book uses an STM32F7 board, but the advice is vendor-neutral. Detailed topics live in `references/`.

## When to use this skill

- Writing or reviewing tasks, queues, semaphores, mutexes, timers or notifications.
- Deciding how an ISR should hand work to a task.
- Designing a UART, SPI or similar driver under an RTOS (polled, interrupt, DMA).
- Debugging: asserts, stack overflows, missed deadlines, tasks that never run, hard faults on start-up.
- Choosing a heap scheme or sizing stacks.

Not covered: FreeRTOS+TCP, file systems, SMP internals, Zephyr (see `zephyr-rtos`), bare-metal start-up
code (see `bare-metal-cortex-m`).

## Workflow

1. **Name the activities.** List each independent job with its deadline, trigger (time or event) and the
   data it consumes and produces.
2. **Assign priorities by deadline urgency.** Shorter deadline means higher priority. Priority is not
   importance. Keep the number of levels small.
3. **Pick the communication primitive** with the decision table below.
4. **Time-bound every blocking call** and write the failure branch.
5. **Keep ISRs tiny.** Clear the flag, move data, signal a task with a `FromISR` call, yield if woken.
6. **Size memory empirically.** Start generous, measure stack high-water marks and minimum free heap, then trim.
7. **Develop with `configASSERT` on** and stack checking set to mode 2.
8. **Trace.** Confirm timing claims with a trace tool rather than reasoning alone.

## Choosing a primitive

| Need | Use | Reference |
|---|---|---|
| ISR or task says "event happened" | Binary semaphore, or task notification (faster, no RAM object) | [synchronization.md](references/synchronization.md), [queues-and-messaging.md](references/queues-and-messaging.md) |
| Limit N users of a pool | Counting semaphore | synchronization |
| Mutual exclusion on data or a peripheral | Mutex (priority inheritance) | synchronization |
| Pass data between tasks | Queue (copy by value) | queues-and-messaging |
| Pass a byte stream, one writer and one reader | Stream buffer | isr-and-drivers |
| Pass whole variable-length messages | Message buffer | isr-and-drivers |
| Run a short action later or periodically | Software timer | synchronization |
| Share one peripheral among tasks | Owner task plus a buffer | [shared-peripherals.md](references/shared-peripherals.md) |

Rule of thumb: signalling uses a semaphore or notification, exclusion uses a mutex. A binary semaphore used
for exclusion invites priority inversion.

## Core rules

### Tasks and scheduling

- Higher number is higher task priority. Cortex-M interrupt priorities work the opposite way (lower number
  is more urgent).
- A task function never returns. End it with `vTaskDelete(NULL)` if it must finish.
- Stack depth is in words; `configTOTAL_HEAP_SIZE` is in bytes.
- `vTaskDelay(n)` waits between n-1 and n ticks. For a fixed period use `vTaskDelayUntil`.
- A task that never blocks starves everything below it.
- If `xTaskCreate` fails or `vTaskStartScheduler` returns, suspect a too-small heap first.

See [scheduler-and-tasks.md](references/scheduler-and-tasks.md).

### Blocking and timeouts

- Every `Take`, `Receive` and `Send` takes a tick timeout. An RTOS guarantees the call returns in time, not
  that it succeeds. Handle the failure.
- `portMAX_DELAY` means forever only when `INCLUDE_vTaskSuspend` is 1.
- Do not poll a flag in a loop. Block instead.
- Convert milliseconds with `pdMS_TO_TICKS()`.

### Shared data

- A mutex around writes only protects nothing. Guard reads too.
- Aligned 32-bit reads and writes are atomic on Cortex-M. Multi-field structs are not.
- `volatile` constrains the compiler. It does not make anything atomic.
- Keep critical sections short. Compute first, lock only around the load or store.
- Software timer callbacks run on one shared task. Keep them short and non-blocking.

### Interrupts

- Use only `...FromISR` functions in ISRs. They never block.
- Pass a `BaseType_t` woken flag and call `portYIELD_FROM_ISR` at the end.
- All priority bits must be preemption bits (priority grouping 4). Otherwise a `configASSERT` fires.
- An ISR that calls FreeRTOS must have a priority numerically at or above
  `configMAX_SYSCALL_INTERRUPT_PRIORITY` (that is, equal or less urgent). Verify the macro name against your
  version; the source book also uses `configMAX_API_CALL_INTERRUPT_PRIORITY`.
- ISRs share the main stack; tasks use their own.
- Clear the peripheral interrupt flag, and make sure the handler name matches the vector table. A
  misnamed handler lands in the default infinite loop. In C++ use `extern "C"`.

See [isr-and-drivers.md](references/isr-and-drivers.md).

### Drivers under an RTOS

| Model | CPU cost in the book's UART test | Use when |
|---|---|---|
| Polled | About 96% | Never in a multi-task system |
| ISR plus queue | About 1.6% | Low rates, simple code |
| ISR plus buffer and semaphore | Cheaper task, slightly costlier ISR | Medium rates |
| Single-buffer DMA plus semaphore | ISR about 0.09%, limited ceiling | Moderate rates, gaps tolerable |
| Circular DMA plus stream buffer | Highest sustained rate | High or continuous data |

Numbers are from one board and one test. Treat them as ratios, not targets.

### Memory

- Dynamic creation is simpler; static creation (`...CreateStatic`) removes allocation failures.
- heap_4 is the usual default. heap_1 never frees. heap_2 does not coalesce. heap_5 spans regions.
- Enable stack overflow checking mode 2 and a malloc-failed hook.
- Use `uxTaskGetStackHighWaterMark` and `xPortGetMinimumEverFreeHeapSize` to size.
- The overflow hook signature in the book is outdated. Use the current `(TaskHandle_t, char *)` form.

See [memory-management.md](references/memory-management.md).

## Debugging order

1. Read the `configASSERT` file and line.
2. Check stack high-water marks and the overflow hook.
3. Check free heap and the malloc-failed hook.
4. Check interrupt priorities for every ISR using `FromISR`.
5. Capture a trace; look for a task that never blocks and for priority inversion.
6. Use a data watchpoint on any kernel variable that looks corrupted. A stack overflow is the usual writer.

See [multicore-and-debugging.md](references/multicore-and-debugging.md).

## Review checklist

- [ ] Every blocking call has a timeout and a handled failure branch
- [ ] No semaphore used for mutual exclusion between tasks of different priority
- [ ] Shared structs guarded on both reads and writes
- [ ] ISRs call only `FromISR` APIs and yield with the woken flag
- [ ] Interrupt priorities set and grouping correct
- [ ] Stack depths in words and measured with high-water marks
- [ ] Heap scheme chosen deliberately; malloc-failed and overflow hooks installed
- [ ] `configASSERT` enabled in development builds
- [ ] No long work in timer callbacks
- [ ] Handles stored where all users can see them and checked for NULL after creation
- [ ] Queue item type matches the receive buffer (the API takes `void *`, so the compiler cannot help)
- [ ] Ownership and lifetime defined for any pointer passed through a queue

## Reference map

| File | Read when |
|---|---|
| [scheduler-and-tasks.md](references/scheduler-and-tasks.md) | Scheduling, task states, task creation, delays, start-up failures |
| [synchronization.md](references/synchronization.md) | Semaphores, mutexes, priority inversion, race conditions, software timers |
| [queues-and-messaging.md](references/queues-and-messaging.md) | Queues, pass by value or reference, task notifications, command-queue interfaces |
| [isr-and-drivers.md](references/isr-and-drivers.md) | `FromISR` APIs, Cortex-M priorities, driver models, DMA, stream buffers |
| [shared-peripherals.md](references/shared-peripherals.md) | Several tasks sharing one UART or other peripheral |
| [memory-management.md](references/memory-management.md) | Heap schemes, static allocation, stack and heap monitoring |
| [multicore-and-debugging.md](references/multicore-and-debugging.md) | Multi-core and multi-processor designs, asserts, tracing |

## Version notes

The source book targets FreeRTOS around V10 to V11 on STM32 with vendor tools. Names and defaults change
between releases. Always verify against your own `FreeRTOSConfig.h` and the kernel documentation for:
recursive mutexes, indexed task notifications (V10.4.0 and later), the stream batching buffer (V11.1.0 and
later), SMP support, and the stack overflow hook signature.

## Sources

Synthesised from *Hands-On RTOS with Microcontrollers, 2nd ed.* (chapters 1, 4, 6 to 16). All wording and
code are original. Per-file attributions are at the end of each reference.
