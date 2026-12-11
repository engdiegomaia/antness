# Sharing one hardware peripheral among several tasks

How to turn a single peripheral (UART, SPI, I2C, a USB CDC/VCP link) into a service that multiple FreeRTOS tasks can call safely, using a stream buffer, an owner task, a mutex, and completion signalling.

## 1. The problem, in one example

The reference case is an MCU USB peripheral presented to the host as a Virtual COM Port (VCP): firmware calls a vendor CDC transmit function, the device controller talks to the host controller, Windows/Linux drivers expose it as a COM port, and a serial console reads it. The same shape applies to any peripheral that is slower than its callers and can only carry one transfer at a time.

The naive version calls the vendor transmit function directly from a task:

```c
CDC_Transmit_FS((uint8_t*)msgA, strlen(msgA));
CDC_Transmit_FS((uint8_t*)msgB, strlen(msgB));   // silently lost
```

The second call returns `USBD_BUSY` because the first transfer is still in flight, and the caller ignored the return value. On the host console, every second message is simply missing. Two separate defects are stacked here:

- the vendor API is **non-blocking and non-queuing** — it refuses rather than waits;
- the caller treated a status-returning API as if it were fire-and-forget.

Polling fixes correctness but not efficiency: retry with no delay burns CPU and power; retry with `vTaskDelay(n)` adds latency that is pure waste whenever the peripheral was actually free. Both scale badly once a second task wants the same peripheral.

## 2. Three strategies

| Strategy | Shape | Good when | Cost |
|---|---|---|---|
| Mutex-guarded direct access | Each caller takes a mutex, drives the peripheral itself, releases | Transfers are short and synchronous (an I2C register read, a small SPI frame); callers can afford to block for the whole transfer | Caller blocks for the full transfer duration; priority of the transfer is the caller's priority |
| Owner task + stream buffer/queue | Callers hand data to a buffer; one dedicated task owns the peripheral and drains the buffer | Transfers are long, asynchronous, or completion-interrupt driven (USB, UART TX, DMA) | One copy into the buffer; data can be dropped if the buffer is full |
| Per-caller buffer handoff | Caller passes ownership of a buffer (pointer + length) to the driver and gets it back on completion | Large payloads where a copy is too expensive | You must define ownership precisely; see §7 |

The chapter builds the second strategy and then hardens it for multiple writers. That is the pattern to reach for first on a transmit path with a completion interrupt.

## 3. The owner-task driver

Four pieces, created in the driver's `init()`:

```c
vcpTransmitStreamBuffer = xStreamBufferCreate(BUFFER_LEN, /*trigger*/ 1);
txDoneSem              = xSemaphoreCreateBinary();
xTaskCreate(txTask, "txTask", 256, NULL, configMAX_PRIORITIES - 1, &txTaskHandle);
```

- **Stream buffer** holds bytes waiting to go out. Trigger level `1` means a blocking receive wakes as soon as any byte is available, so the owner task never idles with data queued.
- **Binary semaphore** carries "the hardware finished the last transfer", given from the transfer-complete ISR callback.
- **Owner task at the highest priority**, so queued data leaves the buffer as fast as the peripheral allows and the buffer is kept empty for the next caller.

The owner task's loop is the whole driver:

```c
for (;;) {
    numBytes = xStreamBufferReceive(sb, tempBuffer, BUFFER_LEN, portMAX_DELAY);
    USBD_CDC_SetTxBuffer(&hUsbDeviceFS, tempBuffer, numBytes);  /* arm */
    USBD_CDC_TransmitPacket(&hUsbDeviceFS);                      /* start */
    xSemaphoreTake(txDoneSem, portMAX_DELAY);                    /* wait for ISR */
}
```

The completion ISR callback does only the give and the yield:

```c
void onTransmitComplete(void) {
    BaseType_t woken = pdFALSE;
    xSemaphoreGiveFromISR(txDoneSem, &woken);
    portYIELD_FROM_ISR(woken);
}
```

Set the peripheral interrupt's priority low enough (numerically high enough on Cortex-M) that `FromISR` API calls are legal from it — in the example, the USB OTG IRQ is lowered to priority 6. Getting this wrong produces a configASSERT trip or silent corruption, not a compile error.

**Startup ordering matters.** The owner task cannot install its completion callback until the vendor stack has finished enumerating, so it spins on the stack's handle with `vTaskDelay(1)` and only then sets an `initialized` flag. The send API spins on that same flag. Without it, callers fill and overflow the buffer during enumeration and the data is gone.

### Why a semaphore and not a task notification here

Task notifications are faster, but a stream-buffer API that blocks the calling task may change that task's notification state (stream buffers use notification index 0). A task that both blocks on `xStreamBufferReceive()` and uses `xTaskNotifyWait()` on index 0 will corrupt one with the other. From FreeRTOS v10.4.0 a notification *array* exists, so an index other than 0 is safe — verify against your FreeRTOS version and your `configTASK_NOTIFICATION_ARRAY_ENTRIES`.

## 4. Stream buffers, message buffers, queues

| | Granularity | Reader/writer limit | Use for |
|---|---|---|---|
| Queue | Fixed-size items, copied | Many senders, many receivers | Commands, structs, low rates |
| Stream buffer | Arbitrary byte count, no framing | **One writer, one reader** | Byte streams: UART, VCP, logging |
| Message buffer | Whole messages only, length-prefixed | **One writer, one reader** | Variable-size framed messages |

Key distinctions:

- A queue is the only one of the three that is natively multi-writer. It is also the most expensive way to move individual bytes — CPU, code, RAM and bandwidth all scale badly at high baud rates.
- A stream buffer fixes the *wake* threshold at creation (`xTriggerLevelBytes`) and will hand back partial data. A message buffer, built on top of stream buffers, returns only complete messages and lets the size vary per receive call.
- "One writer, one reader" means one task **or** one ISR on each side. Breaking it is the whole subject of the next section.

Choose a message buffer when the receiver must not see a half-message; choose a stream buffer when the consumer is a byte pipe (a transmit path is, since it reassembles nothing).

## 5. Making the buffer safe for many writers

FreeRTOS's constraint is not advisory. To let several tasks feed one stream buffer, two things must hold simultaneously:

1. Sends are **serialized** — only one task inside `xStreamBufferSend()` at a time.
2. Sends are **non-blocking** — `xTicksToWait` must be 0.

Serialization is a mutex. The no-blocking rule is the hard part: it removes the natural way to wait for space, so you have to rebuild waiting outside the stream-buffer API.

### Atomicity of a message

A stream buffer carries bytes, not records. If two tasks each push a partial line, the consumer and ultimately the console see them interleaved. The fix is a contract in the send API: **all of the caller's bytes go in, or none do.** Check space first, inside the mutex, and only then send. That turns a byte stream into a sequence of atomic, contiguous, per-caller chunks without changing the primitive.

### Waiting for space without blocking in the send call

Add a second binary semaphore meaning "the buffer was emptied". The owner task gives it after every `xStreamBufferReceive()` (which drains the whole buffer, since it asks for `BUFFER_LEN` bytes). A sender that does not have room takes it with a timeout.

```c
int32_t send(uint8_t *buf, uint16_t len, TickType_t ticksToWait)
{
    if (xSemaphoreTake(sendMutex, ticksToWait) != pdPASS)
        return ERR_MUTEX_NOT_AVAILABLE;

    /* budget what is left of ticksToWait after the mutex wait (see below) */
    if (uxSemaphoreGetCount(bufEmptySem) == 1)
        xSemaphoreTake(bufEmptySem, 0);              /* force to 0 first */

    size_t space = xStreamBufferSpacesAvailable(sb);
    if (space < len && remaining > 0 &&
        xSemaphoreTake(bufEmptySem, remaining) == pdPASS)
        space = BUFFER_LEN;                          /* drained: all of it free */

    int32_t rc = (space >= len)
               ? (int32_t)xStreamBufferSend(sb, buf, len, 0)   /* must be 0 */
               : ERR_CANNOT_SEND;

    xSemaphoreGive(sendMutex);
    return rc;
}
```

Clearing the semaphore to 0 *before* reading the free space is what makes this a correct wait rather than a race: afterwards, a count of 1 can only mean the buffer was drained after the measurement.

The whole scheme rests on four invariants. Check that each still holds if you adapt it:

- while a sender holds the mutex, no other task adds to the buffer;
- exactly one task receives from the buffer;
- that task always drains the buffer completely;
- therefore, between measuring free space and blocking, the buffer's content can only stay the same or vanish — it can never shrink the available space.

Break the "always drains completely" invariant (e.g. receive a fixed small chunk) and the `space = BUFFER_LEN` assignment becomes a lie.

## 6. Timeouts: budget, report, and what callers do

The public API takes a `TickType_t ticksToWait` covering *both* internal blocking waits — the mutex and the space wait — not one each. Split it by sampling `xTaskGetTickCount()` before and after the mutex take and subtracting; handle tick-counter wraparound explicitly; clamp a negative remainder to 0. Pass `0` and `portMAX_DELAY` straight through rather than doing arithmetic on them.

That elapsed time is an approximation: it includes ISRs and preemption by higher-priority tasks, and its resolution is one tick, so it can overstate the block by nearly a tick. Fine for a budget, not for accounting.

**Report failure distinctly.** Return the byte count on success; return *different* negative codes for "could not get the mutex" and "could not get buffer space". A caller (and your performance counters) needs to know whether contention or throughput was the limit, because the remedies differ: a bigger timeout versus a bigger buffer or a faster drain.

**What the caller does on timeout** is a policy decision the driver must not make for it: drop and count (telemetry, logging), retry with a longer budget (commands), or escalate. The one thing it must not do is ignore the return value — that is exactly the bug in §1.

### Measured effect of the timeout (two tasks, 1 KB buffer, USB VCP)

| Max wait | Outcome |
|---|---|
| `0` | Unusable. Depending on payload size and inter-send delay, only ~3–67% of calls succeeded; the rest failed on the mutex or on space. |
| `100` ticks | Under 0.5% dropped; worst observed call duration 48–101 ticks. |
| `portMAX_DELAY` | Nothing dropped. |

Treat the numbers as order-of-magnitude for one board and one host, not as a spec. The lesson generalizes: with multi-writer stream buffers you are *forced* to pass 0 to `xStreamBufferSend()`, so if you do not add an external wait, your drop rate is whatever contention happens to be.

End-to-end throughput is not under firmware control alone — it also depends on how fast the host drains the port. A VCP's host-side buffer and how promptly the console application reads it both bound the rate.

## 7. Buffer ownership and copies

The driver above copies twice: caller buffer → stream buffer → owner task's temp buffer. That is the price of the decoupling, and at these sizes it is usually the right trade.

If you remove a copy by handing the driver a pointer instead (per-caller buffer handoff, or buffers drawn from a pool), you take on the ownership rules yourself. Write them down before coding:

- Who may touch the buffer between submit and completion? Nobody but the driver.
- How does the caller learn it is free again — return of the call, a semaphore, a notification, a callback?
- What happens on timeout: does the driver still hold the pointer? A buffer freed by a timed-out caller while a DMA engine is still reading it is silent memory corruption.
- If the buffer comes from a pool, who returns it, and is the return path still taken on the error paths?

Note the example sidesteps the stack cost rather than the copy: each task's send buffer is `static`, not a local, because a 1 KB local per task would have to be paid for in every task's stack.

## 8. Vendor HAL and middleware re-entrancy

Vendor USB/CDC, SPI and I2C stacks are generally written for a single-threaded, bare-metal caller. Assume nothing is re-entrant until you have read the code.

- Confirm which functions may be called from more than one task at a time. In the example the answer is "none" — the single owner task is the only caller, which is a large part of why the design is safe.
- Standard-library calls can be unsafe too; the examples avoid `sprintf()` in tasks because it may not be thread-safe under FreeRTOS. Check your toolchain's reentrancy configuration before relying on it.
- Completion callbacks may be missing. The example had to patch the vendor CDC source to get a transmit-complete hook; newer library versions ship one (`CDC_TransmitCplt_FS`). Prefer the stock hook when it exists so you are not maintaining a fork of vendor code for the life of the product.
- Any vendor API that returns a busy/error status is telling you it has no queue of its own. That status is the signal to build one.
- Keep the hardware-touching code behind your own narrow interface, so swapping vendor driver for hand-rolled driver does not ripple into application tasks.

## 9. Design checklist

- One task owns the peripheral; everything else talks to it through your API.
- Owner task priority above its callers, so the buffer drains and the wait-for-space signal is meaningful.
- Completion comes from an ISR via `...FromISR` + `portYIELD_FROM_ISR`, at an interrupt priority that permits FreeRTOS API calls.
- Multi-writer stream buffer ⇒ mutex + `xTicksToWait == 0` + an external space-wait.
- All-or-nothing send semantics, so messages cannot interleave.
- One timeout budget across every internal block, split and clamped.
- Distinct error codes per failure mode, and counters per code so you can tune buffer size versus timeout with data.
- An initialization gate so sends before the stack is up fail loudly instead of silently dropping.

## Pitfalls

- **Ignoring a driver's return status.** The peripheral tells you it is busy and the message disappears; nothing asserts.
- **Blocking send on a multi-writer stream buffer.** It "works" in test and corrupts under load; FreeRTOS's single-writer rule is a correctness requirement, not a style note.
- **Partial writes.** Sending whatever fits leaves truncated messages and interleaved output from two tasks. Check space first, then send all or nothing.
- **Measuring free space outside the mutex,** or before clearing the drained-signal — both are races with the owner task, which can preempt you anywhere.
- **Assuming the stream buffer is partially drained.** The wait-for-space trick is valid only because the receive empties it completely.
- **Mixing stream-buffer blocking with `xTaskNotifyWait()` on index 0** in the same task.
- **Interrupt priority too high for FreeRTOS API calls** in the completion ISR.
- **Spinning instead of blocking** to cope with a busy peripheral: no delay burns power, a long delay adds latency, and neither scales to two callers.
- **Tick-count arithmetic without wraparound handling** in a timeout budget.
- **Trusting vendor middleware to be re-entrant** because it compiled.
- **Sizing the buffer or the timeout by guesswork.** Instrument success, mutex-failure and space-failure counts, reset them after startup transients, and tune from the numbers.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 12 (sharing hardware peripherals among tasks).
