How to synchronize FreeRTOS tasks and protect shared data: binary and counting semaphores, priority inversion and priority inheritance, mutexes, race conditions and atomicity, and software timers.

## Contents

- [Pick the right primitive](#pick-the-right-primitive)
- [Semaphores](#semaphores)
- [Why not poll a flag](#why-not-poll-a-flag)
- [Time-bounding: the timeout is the point](#time-bounding-the-timeout-is-the-point)
- [Priority inversion](#priority-inversion)
- [Mutexes and priority inheritance](#mutexes-and-priority-inheritance)
- [Keeping critical sections short](#keeping-critical-sections-short)
- [Race conditions and atomicity](#race-conditions-and-atomicity)
- [Software timers](#software-timers)
- [Pitfalls](#pitfalls)

## Pick the right primitive

Tasks run in parallel by default: nothing relates them in time unless you explicitly synchronize
them. That is the whole problem these primitives solve.

| Need | Use | Why |
|---|---|---|
| "Event X happened, wake up" | Binary semaphore | One side only gives, the other only takes |
| "At most N users of a pooled resource" | Counting semaphore | Count = number of free instances |
| "Only one task touches this data/peripheral at a time" | Mutex | Binary semaphore + priority inheritance |
| "Run this short thing periodically / once, later" | Software timer | No task stack, no `vTaskDelay()` blocking of the caller |

Decision rule: **signalling → semaphore, mutual exclusion → mutex.** A binary semaphore *can*
provide mutual exclusion, but it has no concept of task priority and will produce priority
inversion. Reserve plain semaphores for resource protection only in special cases, such as
protection shared with an ISR (ISR-safe `...FromISR` variants exist; a task cannot block an ISR).

## Semaphores

Mental model: a semaphore is a sign-bearer. It signals that something happened, or hands out
tickets for a limited resource. Typical uses: an ISR signalling that peripheral data is ready for
a task; a task waiting at a rendezvous until others catch up; capping simultaneous users of a
restricted resource (sockets, TCP sessions, pool buffers).

### Counting semaphores

Created with a maximum count and an initial count; normally both are set to the number of
available resources. `take` decrements, `give` increments. Taking when the count is 0 leaves the
count unchanged and blocks the caller until a give arrives (or the timeout expires).

```c
// 3 simultaneous TCP sessions is all the RAM allows
SemaphoreHandle_t semPtr = xSemaphoreCreateCounting(3 /*max*/, 3 /*initial*/);
configASSERT(semPtr != NULL);

if (xSemaphoreTake(semPtr, pdMS_TO_TICKS(100)) == pdPASS) {
    openSession();
    // ... use the session ...
    closeSession();
    xSemaphoreGive(semPtr);          // return the ticket
} else {
    // no session free in time -> take the alternative action
}
```

The semaphore enforces nothing by itself: it is a **convention**. A task that uses the resource
without taking the semaphore first is not stopped by anything. You get two things at once: a hard
cap on resource usage, and a *time-bounded* way to ask for one.

### Binary semaphores

A binary semaphore is a counting semaphore with a maximum count of 1, used for synchronization.
One side only gives, the other only takes.

```c
SemaphoreHandle_t semPtr;            // file-scope: must outlive any one function

void producerTask(void *arg) {
    for (;;) {
        doWork();
        xSemaphoreGive(semPtr);      // signal
    }
}

void consumerTask(void *arg) {
    for (;;) {
        if (xSemaphoreTake(semPtr, portMAX_DELAY) == pdPASS) {
            handleEvent();           // note: does NOT give the semaphore back
        }
    }
}
```

The consumer deliberately never gives the semaphore back. If it did, its next take would succeed
immediately and the loop would free-run instead of being paced by the producer's signal.

Store the handle where every user can see it; a handle local to a function goes out of scope on
return. Blocking on a semaphore is essentially free — a waiting task consumes no measurable CPU,
and will not run until the semaphore is available even if it is the highest-priority task.

## Why not poll a flag

The bare-metal alternative — a `volatile` global flag and `while (!flag);` — produces identical
externally observable behaviour and ruinous CPU usage. In the book's measurement the polling task
burned roughly 70% of the CPU to do exactly what a semaphore did at ~0.01%.

Polling also makes correctness depend on priority: had the signalling task been *lower* priority
than the spinning poller it would have been starved. Inserting `vTaskDelay(1)` into the poll loop
drops the load to around 5%, at the cost of up to one tick of latency — still a worse solution.

`volatile` tells the compiler the value can change at any time, that the memory location (not a
cached register copy) must be read, and that it may not optimize the variable away. It does **not**
make an access atomic.

## Time-bounding: the timeout is the point

```c
BaseType_t xSemaphoreTake(SemaphoreHandle_t xSemaphore, TickType_t xTicksToWait);
```

- `xTicksToWait` is in ticks. Use `pdMS_TO_TICKS()` or `ms/portTICK_PERIOD_MS` rather than raw numbers.
- `0` → return immediately if unavailable.
- Returns `pdPASS` if taken in time, `pdFAIL`/`pdFALSE` otherwise.

An RTOS does **not** guarantee the operation succeeds in time. It guarantees only that the call
returns within the time you specified. That return is your chance to react.

`portMAX_DELAY` means "wait forever" only when `INCLUDE_vTaskSuspend` is 1 in `FreeRTOSConfig.h`.
With it at 0, `portMAX_DELAY` is just a very large tick count (on a 1 ms tick, tens of days).
Verify that setting in your own config before relying on an indefinite wait.

Decide what a timeout means for your system: a log line, a degraded mode, or an emergency shutdown.
The one unacceptable answer is "touch the shared resource anyway." If nobody knows the consequence
of the missed deadline, that is the discussion to have before writing the `else` branch.

## Priority inversion

Semaphores have no notion of priority. That breaks down when a high-priority task waits on a
semaphore held by a low-priority one.

Three tasks: A (high), B (medium), C (low). A and C share a resource guarded by a binary semaphore.

1. C takes the semaphore and starts work.
2. A preempts, tries to take the same semaphore, and blocks.
3. B preempts C — B is higher priority than C and does not need the semaphore at all.
4. B runs to completion, then C finally finishes and gives the semaphore back.
5. Only now does A run.

A, the highest-priority task in the system, waited for **two** lower-priority tasks. C holding the
resource was unavoidable; B running ahead of A was not. The priorities are effectively inverted.

Measured on hardware with a 200 ms take timeout, the high-priority task missed its deadline roughly
30% of the time. Demoting the medium task below C made the misses vanish — a useful diagnostic: if
reshuffling priorities around the *non-sharing* task removes your timeouts, this is your bug.

## Mutexes and priority inheritance

A FreeRTOS mutex is a binary semaphore plus **priority inheritance**. When the scheduler sees a
high-priority task blocking on a mutex held by a lower-priority task, it temporarily raises the
holder's priority, and restores it when the mutex is given back. B can no longer cut in front.

```c
SemaphoreHandle_t mutexPtr = xSemaphoreCreateMutex();   // starts available: no initial give
configASSERT(mutexPtr != NULL);

if (xSemaphoreTake(mutexPtr, pdMS_TO_TICKS(200)) == pdPASS) {
    /* critical section - keep it short */
    xSemaphoreGive(mutexPtr);
} else {
    /* deliberate fallback for the missed deadline */
}
```

Differences from `xSemaphoreCreateBinary()` worth internalizing:

- A mutex is created already available; no priming `xSemaphoreGive()`.
- A mutex is meant to be taken and given back by the *same* task. A binary semaphore used for
  signalling is given by one side and taken by another, and is not given back.
- When several tasks are blocked on a mutex, it goes to the highest-priority one that can run — not
  to whoever asked first. Expect a high-priority task to acquire it twice in a row while a
  lower-priority requester keeps waiting.

Swapping the semaphore for a mutex in that example removed the high-priority task's timeouts
entirely and raised both tasks' acquisition rates by roughly 50-60%. The low-priority task's own
timeout rate was unchanged: when *it* waits on a holder, the two designs behave identically.

Priority inheritance is a mitigation, not a cure. Elevating the holder is harmless if it holds the
resource briefly and a real problem if it does not. Keep the take timeout and a meaningful
fallback, and do timing analysis if deadlines are tight.

`configUSE_MUTEXES` must be enabled for mutex APIs; recursive mutexes have their own config option
and `...Recursive` API family. Neither is covered by this source — verify both against your
FreeRTOS version's documentation before relying on them.

## Keeping critical sections short

"Critical section" here means the region guarded by the mutex. (This source does not cover
`taskENTER_CRITICAL()`/interrupt masking or `vTaskSuspendAll()`/`xTaskResumeAll()` scheduler
suspension — check your FreeRTOS version's docs for those and their trade-offs.)

Why short matters:

- The resource is available to other tasks more of the time, so their timeouts actually succeed.
- A low-priority holder spends less time at an inherited high priority, perturbing less of the system.
- Less jitter in how fast high-priority tasks can react to events.

Refactoring rule: compute first, then lock only around the store or load.

```c
/* instead of holding the mutex across the whole computation */
uint32_t v = performSomeOperation(unprotectedInput);
uint32_t result = callAnotherFunction(v);

if (xSemaphoreTake(mutexPtr, timeout) == pdPASS) {
    protectedData = result;          // critical section is one assignment
    xSemaphoreGive(mutexPtr);
}
```

This is a real trade-off, not just an optimization: a wider locked region is easier to reason about
and harder to get wrong; a tight one is faster but the concurrent interactions get subtle. Prefer
the simpler version when you cannot convince yourself the tight one is correct.

Improper synchronization is also how you get deadlock, the other classic failure mode alongside
priority inversion. Practical guards: bound every acquire with a timeout, handle the failure, and
keep the number of locks a task holds at once as small as possible.

## Race conditions and atomicity

A race condition is a timing or sequencing error in how tasks access a shared resource. For memory,
the result is invalid data read or stored. Shared structs and shared hardware peripherals are the
two most common victims.

```c
typedef struct { uint16_t X, Y, Z; } AccelReadings;
AccelReadings sharedData;
```

A writer updating X, Y, Z field by field can be preempted mid-update; a reader then gets a mix of
old and new samples, which for correlated axis data is simply wrong. Fix: make each side's access
atomic with the same mutex — and wrap the **reads** too, not just the writes. A lock on the writer
alone protects nothing.

An operation is atomic if it is guaranteed to complete before another task accesses the data, i.e.
no context switch can land inside it. Two levels:

| Level | Mechanism | Example |
|---|---|---|
| Primitive | A single instruction that is inherently atomic | A `uint32_t` load/store on Cortex-M |
| High-level | A mutex-guarded critical section spanning many instructions | The X/Y/Z struct update |

On Cortex-M, aligned `uint32_t` reads and writes are atomic — they cannot be split by an ISR or a
context switch — which is why a single `volatile uint32_t` flag can be shared without a lock.
Confirm the guarantee for your architecture and word size (for Cortex-M, the ARMv7-M Architecture
Reference Manual's atomicity section) rather than assuming it.

Be wary of "this looks atomic so no lock is needed" reasoning that rests on library or kernel
internals. The book's own example skips a lock on an LED write because the STM32 HAL documents that
call as atomic — a vendor-specific detail, and an argument hard to prove in general. A mutex costs
speed; it buys certainty that does not depend on a speculative reading of someone else's internals.

## Software timers

Software timers let you schedule work without a dedicated task and without coupling to a specific
MCU's hardware timer peripherals (which differ per MCU and take longer to bring up). The same
application code then ports to any platform the RTOS supports.

Configured in `FreeRTOSConfig.h` (verify names/defaults against your version):

| Option | Meaning |
|---|---|
| `configUSE_TIMERS` | Must be 1 for the timer API to exist |
| `configTIMER_TASK_PRIORITY` | Priority of the timer service task |
| `configTIMER_QUEUE_LENGTH` | Depth of the command queue to that task |
| `configTIMER_TASK_STACK_DEPTH` | Stack shared by *all* timer callbacks |

**Every callback runs in the timer service task** (`Tmr Svc` in the trace tools). Two consequences:

- Locals in your callback come out of the timer task's stack — that is why the stack depth is yours
  to size.
- All callbacks are serialized. A long one delays every other timer.

Treat a timer callback like an ISR: short, non-blocking, no deliberate delays.

```c
void oneShotCallback(TimerHandle_t xTimer)  { BlueLed.Off(); }
void repeatCallback (TimerHandle_t xTimer)  { toggleGreenLed(); }

TimerHandle_t oneShot = xTimerCreate("oneShot", pdMS_TO_TICKS(2200),
                                     pdFALSE,          /* auto-reload off: fires once */
                                     NULL,             /* timer ID */
                                     oneShotCallback);
TimerHandle_t repeat  = xTimerCreate("repeat",  pdMS_TO_TICKS(500),
                                     pdTRUE,           /* auto-reload: fires forever */
                                     NULL, repeatCallback);
configASSERT(oneShot != NULL && repeat != NULL);
xTimerStart(oneShot, 0);
xTimerStart(repeat, 0);
```

For an auto-reload timer the period is both the delay to the first call and the interval between
calls. Timers can be modified, restarted and deleted after creation, and can be created statically
to avoid the FreeRTOS heap (as with static task creation).

Good fits:

- Periodic lightweight action — e.g. an auto-reload callback that gives a semaphore to a reporting
  task, keeping the heavy work in a real task.
- A one-shot deferred action, when `vTaskDelay()` would wrongly block the calling task.

Limits to design around:

| Limit | Consequence |
|---|---|
| Jitter | Callback timing depends on interrupts and higher-priority tasks; tune `configTIMER_TASK_PRIORITY`, balanced against the rest of the system |
| Single priority | Every callback runs at the one timer-task priority |
| Resolution | No finer than the FreeRTOS tick (commonly 1 ms) — use a hardware timer when you need better |

## Pitfalls

- Declaring a semaphore/mutex handle local to a function. It goes out of scope and other tasks
  cannot see it. Check the handle against `NULL` after creation.
- Giving back a binary semaphore used for signalling. The next take succeeds instantly and the
  consumer free-runs instead of waiting for the producer.
- Using a binary semaphore for mutual exclusion between tasks of different priority. That is the
  textbook recipe for priority inversion; use a mutex.
- Blocking forever (`portMAX_DELAY`) in code with a real deadline — and assuming it means "forever"
  without checking `INCLUDE_vTaskSuspend`.
- An empty or missing `else` after a timed `xSemaphoreTake()`. The timeout exists so you can react;
  proceeding to use the resource anyway defeats the whole mechanism.
- Locking writes but not reads of a shared struct. The reader still sees torn, half-updated data.
- Holding a mutex across a long computation, I/O, or any `vTaskDelay()`.
- Assuming `volatile` makes a multi-field or multi-word access atomic. It does not; it only
  constrains the compiler.
- Doing real work (or anything blocking) in a software timer callback. It runs on the shared timer
  task and stalls every other timer.
- Polling a flag in a tight loop instead of blocking. It works, and it can cost most of your CPU.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 8 (protecting data and synchronizing tasks).
