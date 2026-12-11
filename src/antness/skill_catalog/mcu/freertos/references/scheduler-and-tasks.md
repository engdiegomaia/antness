How FreeRTOS schedules tasks, how to create them, and the startup failures people hit first.

## Contents

- [Why an RTOS instead of a super-loop](#why-an-rtos-instead-of-a-super-loop)
- [Real-time vocabulary](#real-time-vocabulary)
- [Scheduling model](#scheduling-model)
- [Task states](#task-states)
- [Creating tasks](#creating-tasks)
- [Delays](#delays)
- [Startup failures](#startup-failures)
- [Pitfalls](#pitfalls)

## Why an RTOS instead of a super-loop

A super-loop runs every job in one `while(1)`. Its weaknesses are structural:

- An event is noticed only when the loop comes back around, so detection delay and jitter grow with the
  total work in the loop.
- Any job that takes longer than the shortest deadline breaks that deadline.
- The usual workaround is "ISR sets a flag, the loop finishes the work". It works for small systems but
  couples every job's timing to every other job.

An RTOS gives each job its own stack and priority. Tasks can be preempted, can run longer than a tick, and
can block with a time limit. The time-bounded blocking call is the real differentiator: the call is
guaranteed to return within the time you gave it, which is what makes deadline handling designable.

Rough selection ladder: hardware only, then bare metal, then an RTOS, then a full OS. Move up only when
complexity (many concurrent activities, networking, file systems, middleware) justifies the cost.
Safety-certified RTOS variants exist for regulated products.

## Real-time vocabulary

| Term | Meaning |
|---|---|
| Hard real-time | A missed deadline is a system failure |
| Firm real-time | A late result is useless but not catastrophic |
| Soft real-time | A late result is degraded but still of some value |

Real-time means predictable, not fast. An RTOS does not make a deadline succeed; it makes the failure
visible in bounded time.

## Scheduling model

- Fixed-priority preemptive scheduling is the normal configuration (`configUSE_PREEMPTION`). The highest
  priority Ready task always runs.
- Tasks of equal priority share the CPU in round-robin time slices when `configUSE_TIME_SLICING` is set.
- Higher number means higher task priority (the opposite of Cortex-M interrupt priorities; see
  [isr-and-drivers.md](isr-and-drivers.md)).
- `configMAX_PRIORITIES` bounds the range. Keep it small; each level costs RAM.
- The tick comes from SysTick. On Cortex-M the port's SysTick handler (`xPortSysTickHandler`) advances the
  tick and pends PendSV, which performs the context switch.
- Starvation: a task that never blocks starves every lower-priority task. A spinning high-priority task is
  the classic cause of "my low-priority task never runs".
- The Idle task runs at `tskIDLE_PRIORITY` (0) and exists so the scheduler always has something to run.
  `configIDLE_SHOULD_YIELD` controls whether it yields to equal-priority application tasks.
- Tickless idle stops the periodic tick while idle to save power. Verify port support for your MCU.
- The scheduler is not one monolithic block: API calls such as `vTaskDelay` run scheduler code in the
  caller's context.

## Task states

| State | Meaning |
|---|---|
| Running | Currently executing |
| Ready | Could run, waiting for a higher-priority task to yield or block |
| Blocked | Waiting for a time or an event (delay, queue, semaphore, notification) |
| Suspended | Not scheduled until explicitly resumed |

A Blocked task costs no measurable CPU. Most of RTOS design is arranging for tasks to be Blocked on the
right event rather than Ready and polling.

## Creating tasks

| API | Memory | Notes |
|---|---|---|
| `xTaskCreate` | Stack and TCB from the FreeRTOS heap | Can fail if the heap is too small |
| `xTaskCreateStatic` | Caller supplies stack and TCB buffers | Needs `configSUPPORT_STATIC_ALLOCATION`; cannot fail for lack of heap, but returns NULL if a buffer is NULL |
| `xTaskCreateRestricted` | MPU-protected task | MPU port only; needs linker symbols and region setup |

Units trip people up:

- The stack depth argument is in words, not bytes (4 bytes per word on Cortex-M).
- `configTOTAL_HEAP_SIZE` is in bytes.
- `configMINIMAL_STACK_SIZE` is in words.

Task functions never return. If a task is finished, it must call `vTaskDelete(NULL)`. Deleting a task under
heap_1 does not give its memory back (see [memory-management.md](memory-management.md)).

```c
static void blinkTask(void *arg)
{
    (void)arg;
    for (;;) {
        toggleLed();
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

BaseType_t ok = xTaskCreate(blinkTask, "blink", 256 /* words */, NULL, 2, NULL);
configASSERT(ok == pdPASS);
vTaskStartScheduler();   /* should never return */
```

## Delays

- `vTaskDelay(n)` blocks for n ticks counted from the call. Because the call lands somewhere inside a tick,
  the real delay is between n-1 and n ticks.
- A loop that does work and then calls `vTaskDelay` has a period of work time plus delay, which drifts. For a
  fixed period use `vTaskDelayUntil`, which measures from the previous wake time. Verify the name against
  your version; older code uses `vTaskDelayUntil`'s predecessor.
- Convert with `pdMS_TO_TICKS()`; do not hard-code tick counts that assume a 1 ms tick.
- Busy-wait "delays" (a `lookBusy` loop) keep the task Ready and burn CPU. Use them only to simulate load.

## Startup failures

Two symptoms with the same usual cause, a heap that is too small:

- `xTaskCreate` returns `errCOULD_NOT_ALLOCATE_REQUIRED_MEMORY` (not `pdPASS`).
- `vTaskStartScheduler()` returns. This happens when the scheduler cannot create the Idle task, or the timer
  task when timers are enabled.

Checklist:

1. Compare `configTOTAL_HEAP_SIZE` with the sum of stacks plus kernel objects.
2. Check that the heap region does not overlap other linker sections.
3. Check `configASSERT` is defined, so failures stop at the cause.
4. Install `vApplicationMallocFailedHook` (`configUSE_MALLOC_FAILED_HOOK`).

## Pitfalls

- Treating the stack depth as bytes and getting a tiny stack that overflows silently.
- A high-priority task that polls instead of blocking, starving everything below it.
- Assuming `vTaskDelay(1)` waits a full millisecond.
- Returning from a task function.
- Calling `vTaskStartScheduler()` and writing code after it that is expected to run.
- Putting heavy work in the highest-priority task "to be safe". Priority should reflect deadline urgency.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 1 (real-time basics), ch 4 (super-loop), ch 6 (RTOS tasks and scheduling), ch 7 (task creation and startup).
