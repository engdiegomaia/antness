How to move data between MCU peripherals and FreeRTOS tasks: deferred interrupt handling, the `...FromISR` API family, Cortex-M interrupt-priority rules, and the polled / interrupt-driven / DMA driver models with their trade-offs.

## Contents

- [Tasks vs ISRs](#tasks-vs-isrs)
- [The `...FromISR` family and why it exists](#the-fromisr-family-and-why-it-exists)
- [`xHigherPriorityTaskWoken` and `portYIELD_FROM_ISR`](#xhigherprioritytaskwoken-and-portyield_from_isr)
- [Cortex-M interrupt priority rules](#cortex-m-interrupt-priority-rules)
- [Driver models](#driver-models)
- [Stream buffers and message buffers](#stream-buffers-and-message-buffers)
- [Zero-copy vs copy](#zero-copy-vs-copy)
- [Driver API shapes](#driver-api-shapes)
- [Intermittent streams](#intermittent-streams)
- [Linking the ISR](#linking-the-isr)
- [Vendor HAL and third-party drivers under an RTOS](#vendor-hal-and-third-party-drivers-under-an-rtos)
- [Pitfalls](#pitfalls)

## Tasks vs ISRs

Tasks and ISRs both give you concurrent execution paths, both run only when needed, both can preempt
other work, and both need synchronization when they share data. The differences are what shape driver
design:

| | Task | ISR |
|---|---|---|
| Brought into context by | the kernel's scheduler | the hardware (NVIC vectoring) |
| Stack | private, per task | one shared system stack for all ISRs (size it for nesting) |
| Arguments | yes (`void *pvParameters`) | none — read hardware state from registers instead |
| Duration | can be long; higher-priority work preempts it | must be short; it blocks tasks and lower-priority ISRs |
| FreeRTOS API | full API, may block | only the `...FromISR` subset, never blocks |
| Priority space | `configMAX_PRIORITIES` task priorities, kernel-managed | NVIC interrupt priorities, completely separate numbering |

Task priority and interrupt priority are unrelated axes. A task priority of 3 says nothing about which
ISR preempts which.

An ISR need not touch FreeRTOS at all. Configured above the syscall threshold (see below) and calling
no kernel API, it behaves exactly like a bare-metal handler — the kernel never sees it and its critical
sections cannot delay it. That is the escape hatch for interrupts whose timing cannot tolerate
RTOS-induced jitter. On cores without priority masking, critical sections disable *all* maskable
interrupts and this escape hatch does not exist; Cortex-M's priority architecture is what enables it.

## The `...FromISR` family and why it exists

Nearly every blocking API has an ISR-safe twin: `xQueueSendFromISR`, `xQueueReceiveFromISR`,
`xSemaphoreGiveFromISR`, `xSemaphoreTakeFromISR`, `xStreamBufferSendFromISR`,
`xStreamBufferReceiveFromISR`. They differ from the task versions in three ways:

1. **They never block.** There is no timeout parameter. A full queue makes `xQueueSendFromISR` return
   immediately with a failure; a taken semaphore makes `xSemaphoreTakeFromISR` return `pdFAIL`. An ISR
   has no task context to block, so blocking would deadlock the system.
2. **They take an extra out-parameter**, `BaseType_t *pxHigherPriorityTaskWoken`, described below.
3. **They are only legal from interrupts at or below the syscall priority threshold.**

Calling a non-ISR API from an ISR is not silently tolerated — FreeRTOS traps it through `configASSERT`.
Keep `configASSERT` enabled in development builds; it is the main line of defense for this class of bug.

## `xHigherPriorityTaskWoken` and `portYIELD_FROM_ISR`

An ISR that gives a semaphore or posts to a queue can unblock a task. That task may be higher priority
than whatever was running when the interrupt fired. The kernel does not switch to it on its own — the
ISR has to ask.

```c
void USART2_IRQHandler(void)
{
    BaseType_t xHigherPriorityTaskWoken = pdFALSE;   /* always init to pdFALSE */

    if (USART2->ISR & USART_ISR_RXNE_Msk) {
        uint8_t b = (uint8_t)USART2->RDR;            /* this read clears RXNE  */
        xQueueSendFromISR(rxQueue, &b, &xHigherPriorityTaskWoken);
    }

    portYIELD_FROM_ISR(xHigherPriorityTaskWoken);    /* last statement         */
}
```

Rules that follow from the mechanics:

- Initialize the flag to `pdFALSE` on entry. The API only ever sets it to `pdTRUE`; it never clears it.
- Pass it **by address** to the `...FromISR` call, and **by value** to `portYIELD_FROM_ISR`.
- If several `...FromISR` calls happen in one ISR, OR their results together (or reuse one variable
  across calls) and yield once, at the end.
- Call `portYIELD_FROM_ISR` as the last thing in the handler. Yielding mid-ISR wastes the rest of the
  handler's work on a context that is about to change.
- Omitting the yield is not a crash — it is latency. The unblocked task sits in the Ready state until
  the next tick or the next yield, which silently destroys the responsiveness you added the interrupt
  for in the first place.

A trace tool shows the effect clearly: the woken task goes Ready at the `...FromISR` call, and the
context switch happens in the gap after the ISR returns.

## Cortex-M interrupt priority rules

**Numerically lower is logically higher.** ARM defines 8 bits of priority per interrupt (0 highest,
255 lowest), but vendors implement only the upper bits — 4 bits (16 levels) is typical on STM32F7-class
parts. This inversion is the single most common source of confusion in Cortex-M RTOS work.

Because only the upper bits are implemented, the values in `FreeRTOSConfig.h` are left-shifted by
`8 - configPRIO_BITS`. Projects usually define readable unshifted helpers
(`configLIBRARY_LOWEST_INTERRUPT_PRIORITY`, `configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY`) and derive
the real `config...` macros from them. Those `configLIBRARY_*` names are project conventions, not
FreeRTOS kernel parameters.

| Setting | Meaning |
|---|---|
| `configKERNEL_INTERRUPT_PRIORITY` | Priority of the kernel's own ISRs (tick, PendSV). Set to the lowest priority so kernel work never delays application interrupts. |
| `configMAX_SYSCALL_INTERRUPT_PRIORITY` | The threshold. Interrupts at or below this logical priority may call `...FromISR` APIs, and may be masked during kernel critical sections. Interrupts logically above it are never masked by the kernel and must never call any FreeRTOS API. |

Some ports omit `configMAX_SYSCALL_INTERRUPT_PRIORITY` entirely because the MCU lacks the masking
hardware; it may also appear under the name `configMAX_API_CALL_INTERRUPT_PRIORITY` depending on
version — verify against your FreeRTOS version.

**Priority grouping.** The AIRCR `PRIGROUP` field splits each interrupt's priority byte into a
group (preemption) field and a sub-priority field. Interrupts sharing a group priority cannot preempt
each other; sub-priority only arbitrates who runs first among simultaneously pending ones. FreeRTOS's
masking logic reasons about preemption priority, so the safe configuration is **all implemented bits
assigned to group priority, none to sub-priority**. Set this before enabling interrupts, after the
vendor HAL's init (HAL init often sets its own grouping). On a 4-bit part with all bits in the group
field, you get 16 preemption levels and no sub-priorities; two interrupts at the same level resolve by
lower exception number first, without preempting each other.

**If you ignore the threshold:** an ISR above it is not masked during kernel critical sections, so it
can touch a kernel data structure while the kernel is halfway through modifying it. The corruption is
intermittent and shows up far from the cause. In practice the port layer's `configASSERT` usually
fires first, which is the good outcome.

**If you forget to set a priority at all:** NVIC priority registers reset to 0 — the *highest* logical
priority — so an interrupt enabled without `NVIC_SetPriority` sits above the threshold by default. Set
the priority before `NVIC_EnableIRQ`, always.

```c
/* ISR will call xQueueSendFromISR, so it must sit at or below the threshold.
   Threshold here is logical 5; 6 is numerically larger => logically lower => legal. */
NVIC_SetPriority(USART2_IRQn, 6);
NVIC_EnableIRQ(USART2_IRQn);
```

## Driver models

### Polled

The driver task spins on a status flag, reads the data register, and forwards the byte.

```c
while (1) {
    while (!(USART2->ISR & USART_ISR_RXNE_Msk)) { }   /* burns the CPU */
    uint8_t b = USART2->RDR;
    xQueueSend(rxQueue, &b, 0);
}
```

Trivial to write, catastrophic for CPU load: on a 9600-baud UART a polled receive task measured over
96% CPU. It also has to run at near-top priority to avoid dropping bytes, which starves everything
else. Keep polling for bringup, genuinely simple applications with nothing else to do, short transmit
bursts polling a TX-empty flag, and events so fast (ns–µs) that an interrupt handshake costs more than
the spin. Document any polling loop you keep.

### Interrupt-driven

One interrupt per byte (or per peripheral event). The ISR reads the data register — which on most
peripherals is what clears the interrupt flag — and hands the data to a task. The same 9600-baud
workload drops from >96% CPU to roughly 1.6%.

Two shapes, both valid:

- **Queue-based.** The ISR calls `xQueueSendFromISR` per byte. The queue is a ready-made ring buffer,
  and consumer tasks get a natural byte-at-a-time API. Cost: queue operations are expensive per byte.
  Measured on the book's hardware, a queue add ran about 7 µs, and a full round trip through the queue
  about 30 µs per byte, capping the practical throughput well below the UART's own maximum.
- **Buffer + semaphore.** The ISR writes into a plain array and signals a task with
  `xSemaphoreGiveFromISR` when the buffer is full; the task processes the whole buffer and gives back a
  "ok to fill" semaphore. Counterintuitively this makes the *ISR* slower (two semaphore calls per byte
  instead of one queue call — FreeRTOS implements semaphores on top of queues, so a semaphore is not a
  cheaper primitive here), but it makes the *consumer* dramatically cheaper: processing a 16-byte buffer
  once beat processing 16 bytes individually by roughly 14x in task CPU load.

The buffer+semaphore design has a sharp edge: the handshake must complete in the gap between two
arriving bytes, or the next byte is dropped.

### DMA

The DMA controller moves bytes between the peripheral data register and RAM with no CPU involvement;
an interrupt fires only at transfer completion. Configuration sketch (STM32 naming as an example —
stream/channel selection, `M0AR`/`M1AR`, double-buffer mode and the `CT` current-target bit are
ST-specific; other vendors expose equivalent concepts under different names):

- Peripheral address fixed (no increment), memory address incrementing.
- Direction peripheral-to-memory, byte-sized transfers.
- Transfer-complete interrupt enabled on the DMA stream, not on the UART.
- The DMA interrupt's NVIC priority still obeys the syscall threshold if its ISR calls kernel APIs.
- Enable DMA mode in the peripheral itself (e.g. the USART's `DMAR` bit); the DMA controller alone is
  not enough.

Same 9600-baud workload with a single 16-byte buffer: ISR load 0.09% (vs 1.84%), and the interrupt rate
falls from 960 Hz to 60 Hz because one interrupt now covers 16 bytes. Fewer interrupts also means fewer
context switches — negligible in a toy program, significant in a system with many tasks.

DMA is not free. Setting up a transfer costs CPU time, so for small transfers it can be slower than an
ISR. Internal bus bandwidth and the number of DMA channels/streams available to your peripherals are
real design constraints — check the reference manual and errata before committing to DMA for something
critical.

### Single-buffer DMA: the restart gap

With `DMA_NORMAL` mode, the transfer stops when the buffer fills and must be explicitly restarted. The
window from "transfer stops" to "transfer restarts" is dead time during which arriving bytes are lost.
That transfer-halted time is roughly ISR runtime + context switch + task runtime. Measured at about
0.070 ms, and with 10 bits on the wire per byte, that caps the usable line rate near 143 kbit/s — the
whole buffer must be consumed before the *next single byte* arrives.

### Circular / double-buffered DMA

Switch the stream to circular mode so it restarts itself, and give it two buffers. The controller fills
buffer A, raises transfer-complete, and immediately starts filling buffer B; the ISR drains A while B
fills, and they alternate indefinitely.

```c
/* in the DMA transfer-complete ISR: use the buffer the controller is NOT filling */
if (DMA1_Stream5->CR & DMA_SxCR_CT)   dmaBufferPtr = rxData1;  /* CT=1 => filling M1 */
else                                  dmaBufferPtr = rxData2;

n = xStreamBufferSendFromISR(streamBuffer, dmaBufferPtr,
                             DMA_BUFFER_LENGTH, &xHigherPriorityTaskWoken);
```

Now the deadline is "drain one buffer before the other one fills" rather than "before the next byte
arrives". With 16-byte buffers the measured upper bound rose from ~143 kbit/s to ~2.1 Mbit/s — about
15x — for essentially the same CPU load (ISR 0.13%, task 0.26%, idle 99.3%).

If your MCU has no explicit double-buffer mode, most DMA controllers offer circular mode with
half-transfer and full-transfer interrupts, which gives the same ping-pong over one array. Vendor HALs
may not support double-buffer mode at all (ST's `HAL_DMA_Start` explicitly disables it), so expect to
poke the registers after letting the HAL do the bulk of the setup.

### Decision table

| Situation | Model |
|---|---|
| Bringup, board verification, throwaway code | Polled |
| Nothing else for the CPU to do, no power budget | Polled |
| Event on the order of ns/µs, handshake costs more than the spin | Polled |
| Unknown-length or asynchronous byte stream, slow enough to afford tens of µs per interrupt | Interrupt + queue |
| Byte-at-a-time protocol parsing at low rates | Interrupt + queue |
| Known-length transaction, length known in advance | Buffer-based (ISR or DMA) |
| Large blocks arriving at once | Buffer-based (DMA) |
| High-rate continuous stream | Circular/double-buffered DMA + stream buffer |
| Want queue-like convenience at buffer-like cost | DMA + stream buffer or message buffer |
| Synchronous master-side bus (SPI, I²C) — byte count known, master clocks it | Block/DMA transfer |
| Asynchronous sources (UART, USB CDC, network stream, timer capture) | Queue-like at the lowest level |

## Stream buffers and message buffers

Stream buffers carry bytes from one writer to one reader — ISR-to-task or task-to-task — with arbitrary
lengths. They are implemented internally with task notifications, which makes them faster than a queue
or semaphore for the same job.

```c
streamBuffer = xStreamBufferCreate(STREAM_BUFFER_SIZE, TRIGGER_LEVEL);
/* reader: */
n = xStreamBufferReceive(streamBuffer, rxBuf, sizeof rxBuf, MAX_BLOCK_TIME);
```

Receive semantics, which are easy to get wrong:

- Block time zero: returns whatever is present, up to the requested maximum, immediately.
- Block time non-zero and bytes available >= trigger level: returns immediately.
- Block time non-zero and bytes available < trigger level: blocks until the trigger level is reached or
  the timeout expires, then returns whatever is there.

Constraints that come from the task-notification implementation:

- **Exactly one writer and one reader.** Two tasks cannot send to the same stream buffer concurrently;
  serialize them with a mutex and send with a block time of 0 so the notification state is not disturbed.
- A blocking stream-buffer call can change the calling task's notification state and value. On versions
  with indexed notifications it uses index 0 — verify which index your version uses before relying on
  notifications in the same task.
- **Data is copied, not referenced**, on both send and receive. Large buffers mean long `memcpy` inside
  the ISR. If the copy is too big for an ISR, signal a semaphore or direct task notification instead and
  copy in a high-priority task — but then you must guarantee that task is not starved, or data is lost.
- **Message buffers** sit on top of stream buffers and return whole messages rather than loose bytes,
  with the size chosen per receive call instead of fixed at creation time. Prefer them when the
  framing size varies.
- FreeRTOS v11.1.0 added a *stream batching buffer*, which blocks on a non-empty buffer until the trigger
  level is reached (a plain stream buffer returns immediately from a non-empty buffer). Verify
  availability against your FreeRTOS version.

## Zero-copy vs copy

- DMA straight into the application's buffer is the zero-copy path: the peripheral writes where the
  consumer reads, and the ISR only signals.
- Queues, stream buffers and message buffers all copy. That buys decoupling and a clean ring-buffer
  abstraction at the cost of CPU and RAM proportional to the data rate.
- Bigger DMA buffers mean fewer interrupts but more latency — data sits longer before anyone looks at
  it. Size the buffer to the latency budget, not to the available RAM.

## Driver API shapes

- **Blocking call backed by a semaphore / task notification.** `startReceiveDMA(buf, len)` then
  `xSemaphoreTake(rxDone, timeout)`. The caller reads like a synchronous function; the ISR gives the
  semaphore on completion. Good for transaction protocols with known length, and for a high-priority
  consumer task — it is woken once per message instead of once per byte, so it does not thrash the
  scheduler.
- **Streaming API over a queue or stream buffer.** The task loops on `xQueueReceive` /
  `xStreamBufferReceive` with a timeout. Good for open-ended input.
- Always verify completion against the hardware as well as the signal — e.g. check the DMA remaining-count
  register is zero — and handle the timeout branch by stopping and resynchronizing the transfer, not by
  ignoring it.
- Keep deserialization out of the ISR: receive a block, then parse it into a struct in the task and push
  the struct onto an application queue.

## Intermittent streams

Buffer-completion interrupts only fire when the buffer fills. A partially filled buffer with no further
traffic never signals — the driver appears to hang. Fixes at the peripheral level:

- **Idle-line detection**: the USART raises an interrupt when the line goes idle. Beware at high baud
  rates with inter-character gaps: you degenerate into an interrupt-per-character, with more overhead
  than a plain interrupt-driven driver.
- **Receive timeout**: the USART interrupts after N bit-times with no start bit. Costs extra latency
  before the data is processed.

Either one lets you cut the DMA transfer short and push the partial buffer onward. There is no
one-size-fits-all choice.

## Linking the ISR

The vector table entries are declared `.weak` and aliased to a default handler that is an infinite
loop. Defining a function with the exact handler name anywhere in the project overrides the weak symbol.

- Copy the handler name verbatim from the startup file. STM32 names embed the exact peripheral spelling:
  `USART2_IRQHandler` (with the S), `UART4_IRQHandler` (without).
- An application that becomes unresponsive after you enable an interrupt is the classic symptom of a
  misspelled handler name — you are spinning in the default handler.
- In C++, declare it `extern "C"` to defeat name mangling, and keep it out of any class.
- Put a breakpoint in a new ISR and confirm it is reached before debugging anything else.

## Vendor HAL and third-party drivers under an RTOS

Use as much vendor code as you are comfortable owning. HALs are genuinely good at peripheral
configuration (clock enable, GPIO alternate-function setup, baud/parity/stop-bit config, DMA stream
init), and vendor code generators are a useful reference when meeting a new chip. The friction appears
in the transaction layer:

- Vendor drivers may poll where you need interrupts or DMA.
- Hooking their interrupt callbacks can be awkward or inflexible, and they generally are not written
  with `xHigherPriorityTaskWoken` / `portYIELD_FROM_ISR` in mind — if a callback runs in ISR context and
  you call a `...FromISR` API from it, you still own the yield and the NVIC priority.
- They carry overhead for configurations you do not use; they must solve everyone's problem.
- You inherit their bugs, and patching them means maintaining a fork forever.
- Exotic configurations may be unsupported outright (double-buffered DMA is a concrete example).

Write bare-metal when you need to justify every line for quality or regulatory reasons, when the vendor
driver is broken, when speed matters, when the configuration is exotic, or as a learning exercise. Keep
higher-level code decoupled from the driver implementation so swapping between vendor and custom drivers
is not a rewrite — that decoupling is also what makes the upper layers testable in isolation.

## Pitfalls

- Enabling an interrupt before setting its NVIC priority — priority registers reset to 0, the highest
  logical priority, which is above the syscall threshold.
- Assuming a numerically higher priority number means a more urgent interrupt. It is the opposite.
- Leaving priority-grouping bits assigned to sub-priority, so FreeRTOS's preemption-priority reasoning
  no longer matches the hardware. Also re-check grouping after HAL init, which may change it.
- Calling a blocking API (`xQueueSend`, `xSemaphoreTake`) from an ISR instead of the `FromISR` variant.
- Forgetting `portYIELD_FROM_ISR`, or calling it before the rest of the handler finishes.
- Not initializing `xHigherPriorityTaskWoken` to `pdFALSE`, or passing it by value where an address is
  required.
- Failing to clear the interrupt source. Some peripherals clear a flag as a side effect of reading the
  data register; others need an explicit write to a clear register. A flag left pending re-enters the
  ISR forever.
- Ignoring error flags (overrun, framing, noise, parity). An uncleared overrun stalls reception, and
  overrun is exactly what happens when the consumer is too slow.
- Putting application logic in an ISR. It blocks every task and every lower-priority interrupt, it is
  hard to test, and it produces a codebase full of nearly-identical handlers that behave subtly
  differently.
- Sizing a single-buffer DMA driver without computing the restart gap, then losing bytes at a rate that
  looks like a flaky cable.
- Using a single stream buffer with more than one writer or more than one reader.
- Relying on a buffer-completion interrupt for traffic that can stop mid-buffer.
- Copying a large DMA buffer into a stream buffer inside the ISR when the copy no longer fits in the
  inter-buffer deadline.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 10 (drivers and ISRs), ch 11 (more efficient drivers and ISRs).
