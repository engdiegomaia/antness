Queue semantics, sizing, by-value vs by-reference ownership, task notifications, and command-queue designs that decouple FreeRTOS modules from each other and from hardware.

## Queue model

A FreeRTOS queue is a thread-safe circular buffer with FIFO ordering by default (oldest item out first), plus built-in blocking: a task waiting on an empty queue sleeps until an item arrives, and a task sending to a full queue sleeps until a slot frees. Both waits take a timeout.

Create with length and item size fixed up front:

```c
QueueHandle_t xQueueCreate(UBaseType_t uxQueueLength,   /* number of slots */
                           UBaseType_t uxItemSize);     /* bytes per slot  */
```

RAM cost is roughly `uxQueueLength * uxItemSize` plus the queue control structure. The handle is `NULL` on failure — check it; a dynamically created queue can fail when the heap is exhausted.

The item parameter of send/receive is `void*`. The compiler cannot tell you that you passed the wrong type, or an address of a struct where an address of a *pointer* was expected. Type discipline is yours to maintain: one queue, one documented item type.

### Blocking behaviour table

| Situation | Sender (`xQueueSend`) | Receiver (`xQueueReceive`) |
|---|---|---|
| Space / item available | Completes immediately, no block | Completes immediately, no block |
| Queue full | Blocks up to timeout, then returns failure; item is **not** queued | n/a |
| Queue empty | n/a | Blocks up to timeout, then returns failure |
| `portMAX_DELAY` | Waits forever — no longer real-time | Waits forever |
| Timeout `0` | Pure poll, never blocks | Pure poll, never blocks |

Nothing is silently dropped by the queue itself. A failed send means *you* must decide the policy. Treat the return value as a required branch, not noise.

### Choosing a timeout

- Infinite waits are defensible on a receiver fed by a human-paced or bursty external interface (serial console, operator command link) where silence is normal.
- A receive timeout doubles as a staleness detector. A 10 Hz sensor feeding an algorithm that needs fresh data: a timeout slightly over 100 ms turns "sensor stopped" into a handled error instead of an algorithm quietly running on old data.
- Infinite waits on the *send* side are the more dangerous habit: the producer stalls behind a stuck consumer with no diagnostic. Prefer a bounded timeout plus an explicit failure action.
- Failure actions, pick deliberately per call site: drop the item (a dropped video frame is fine), count and report it, assert, enter a degraded mode, reboot, or trigger a safe shutdown. The right choice is a product decision, not a library default.

## Queues and priorities interact

Queue behaviour is not independent of scheduling. In a preemptive kernel, context goes to the highest-priority ready task, so the *shape* of queue occupancy follows from priorities.

| Arrangement | Observed behaviour |
|---|---|
| Receiver has higher priority than sender | Each sent item is consumed almost immediately; the queue stays near empty. Occupancy is a poor indicator of load. |
| Sender has higher priority than receiver | The sender runs until the queue is full and it blocks. The receiver then gets exactly one item out before the sender preempts it again to refill the slot. Throughput is fine, but the receiver only *processes* items while the sender is blocked or delayed. |

Consequence: a deep queue plus a fast producer means commands sit queued for seconds before execution. If a queue holds N items and the consumer handles one every T ms, worst-case command latency is about N*T. Pick length against the latency you can tolerate, not against "how much can I buffer".

### Sizing rules

- **Determinism of *when* a command runs** → short queue, often a single slot. One slot means the newest accepted command executes next.
- **Tolerance for bursts** → depth equal to the largest burst the producer can emit between consumer runs.
- **Determinism of *whether* a command ran** → queue depth cannot give you this. Add a protocol-level acknowledgement.
- Many producers, one consumer is a normal and useful topology (log sink, debug serial port, shared actuator). Many consumers on one queue is possible but means items are split arbitrarily between them — rarely what you want for commands.

Static allocation avoids heap entirely by supplying the storage yourself: `xQueueCreateStatic(len, itemSize, storageArray, &staticQueueStruct)`, where `storageArray` is a plain array of `len * itemSize` bytes used only by the kernel. Same handle, same semantics, failure essentially impossible at runtime.

## Pass by value

`xQueueSend`/`xQueueReceive` copy the item (internally via `memcpy`). After a successful send, the source variable is free to be reused or to go out of scope — the queue owns its copy. After a receive, the queue's copy is gone and the receiver owns the local copy.

```c
typedef struct {
    uint8_t  cmdNum;
    float    red, green, blue;
} LedCmd;

static QueueHandle_t cmdQueue;

cmdQueue = xQueueCreate(4, sizeof(LedCmd));
configASSERT(cmdQueue != NULL);

LedCmd cmd = { .cmdNum = CMD_SET_INTENSITY, .red = 20.f, .green = 0.f, .blue = 100.f };
if (xQueueSend(cmdQueue, &cmd, pdMS_TO_TICKS(100)) != pdTRUE) {
    /* queue stayed full for 100 ms — drop, count, or escalate */
}
```

Composite items beat enumerating every combination. Three LEDs with on/off states is 8 enum values; eight LEDs is 256. A struct of bitfields or scalars plus an operating parameter (a delay, a mode) collapses that explosion and carries a complete, self-describing command in one slot.

Use by value when the item is small — a handful of words. Copies are cheap, there is no lifetime question, and no task can corrupt an item already in flight.

## Pass by reference

If the item is large, every send and every receive copies the whole thing, and the queue's storage is `length * sizeof(item)`. Queue pointers instead:

```c
cmdQueue = xQueueCreate(8, sizeof(LedCmd *));   /* 4 bytes per slot on Cortex-M */

const LedCmd *p = &g_presetCmd;                  /* stable storage */
xQueueSend(cmdQueue, &p, portMAX_DELAY);         /* address OF THE POINTER */

/* receiver */
LedCmd *next;
xQueueReceive(cmdQueue, &next, portMAX_DELAY);
useBrightness(next->red);                        /* dereference */
```

A 264-byte struct, 8 slots: ~2 KB of queue storage and a 264-byte copy per operation by value, versus 32 bytes of storage and a 4-byte copy by reference.

### The cost you pay for that

- **Lifetime.** The pointed-to object is the only instance in the system. It must stay allocated and unmodified from the moment it is queued until the receiver has finished with it. Stack-local buffers in the sender are the classic bug: the frame is gone before the receiver dereferences. Use globals/statics, a pool, or dynamic allocation.
- **Ownership must be stated.** By value, ownership transfers with the copy and the question never arises. By reference, decide and document: does the receiver become the owner and free the block, or does the sender retain ownership and recycle it after a completion signal? Unowned pointers leak or double-free.
- **Type confusion is unchecked.** `&struct` and `&pointer` both compile. Only the item size differs, and the kernel will happily copy the wrong four bytes.
- **Immutable shared data sidesteps all of it.** If the queued pointers reference `const` objects that never change (fixed presets, lookup tables), there is no ownership question — nothing to free, nothing to mutate.

### Decision rule

| Item size | Mutability | Choose |
|---|---|---|
| Up to ~16–32 bytes | anything | By value |
| Large, immutable/const | shared read-only | By reference, no ownership protocol needed |
| Large, mutable, single consumer | producer hands off | By reference, consumer owns and releases |
| Large, mutable, needed by producer afterwards | shared | By reference plus an explicit done-signal, or redesign to by value |

## Task notifications

Every task carries a notification state (pending / not-pending) and a 32-bit notification value in its TCB. Another task can set that value; the task itself can block waiting for it. No separate kernel object is allocated, which saves RAM, and the operation costs noticeably fewer cycles than a queue or semaphore — the FreeRTOS figure cited is roughly 35–45% faster. Verify the exact number against your FreeRTOS version and port.

```c
#define RED_LED_MASK   0x00000001u
static TaskHandle_t recvTaskHandle;

xTaskCreate(recvTask, "recv", STACK_SIZE, NULL, tskIDLE_PRIORITY + 2, &recvTaskHandle);

/* sender */
xTaskNotify(recvTaskHandle, RED_LED_MASK, eSetValueWithOverwrite);

/* receiver */
uint32_t value;
xTaskNotifyWait(0 /* bits to clear on entry */,
                0 /* bits to clear on exit  */,
                &value, portMAX_DELAY);
```

Actions (`eNotifyAction`): `eNoAction` (signal only), `eSetBits`, `eIncrement`, `eSetValueWithOverwrite`, `eSetValueWithoutOverwrite`. `eSetBits` and `eIncrement` make a notification serve as an event-flag group or a counting semaphore. `eSetValueWithoutOverwrite` fails if the previous value is still unread — so with that action the return value actually matters; with `eSetValueWithOverwrite` the call always succeeds.

### When notifications do not substitute for a queue

| Property | Queue | Task notification |
|---|---|---|
| Capacity | N items of arbitrary size | Exactly one 32-bit value |
| Buffering | Yes, FIFO | None — a second notify overwrites or is refused |
| Sender blocking when "full" | Yes, with timeout | Never blocks; data is lost or the call fails |
| Receivers | Any task may receive | Exactly one, identified by task handle |
| Senders | Any number | Any number, but they race on one slot |
| RAM | Dedicated object | None beyond the TCB |

The disqualifying cases, concretely: anything that needs to *queue up* (commands, samples, log lines) will silently lose items under `eSetValueWithOverwrite`. Anything with more than one potential consumer cannot use notifications, because the storage lives inside one specific task. Anything whose producer must apply back-pressure loses that too — the notifier never blocks. Notifications fit "wake this one task, optionally with a small status word or a bitmask of flags": ISR-to-task handoff, completion signalling, event flags.

## Command queues as interfaces

A queue is a module boundary. Two tasks that share only a queue handle, an item size and an agreed item format have almost no other coupling, and either side's internals can be rewritten without touching the other.

**Put parsed meaning in the queue, not wire bytes.** Strip framing — headers, delimiters, CRCs, escape sequences — in the decoder. Convert representations there too (ASCII digits to numbers, raw 0–255 to engineering units). The queue then holds a clean payload struct. This saves queue RAM, makes the consumer simpler, and is what makes the next two properties possible.

Sketch of the shape:

```
[ driver ISR ] -> stream buffer -> [ decoder task ] -> command queue -> [ executor task ] -> HAL iface
   wire bytes        raw bytes         framing/CRC        parsed struct       state machine
```

A stream buffer is the right structure between an ISR and the decoder when the unit of transfer is a variable number of bytes: `xStreamBufferSendFromISR()` from the driver, `xStreamBufferReceive()` in the decoder, which can pull one byte to hunt for a start delimiter and then the rest of a fixed-length frame in a single call. Note the constraint: a stream buffer supports a single designated reader (and a single writer); more than one requires external synchronization such as a mutex.

### Retargeting the same queue

Because the queued item carries no protocol residue, the producer side is replaceable wholesale:

- Swap the binary framed decoder for a CSV/ASCII line parser — it just fills the same struct and calls `xQueueSend`.
- Swap the physical layer: USB, UART, SPI, I2C, CAN, Ethernet. The consumer never learns which.
- Feed the same queue from a non-serial source entirely (a button handler, a scheduler, a self-test).
- Feed it from several producers at once. Multiple writers into one queue is already safe.

The consumer side is equally replaceable: as long as the item format keeps its meaning, you can rewrite the executor's state machine, change how a mode behaves, or drop an abstraction layer, and only the file that *creates* the task and queue needs editing.

### Keeping the consumer off the hardware

Pair the queue interface with an abstract actuator interface so the executor depends on neither the wire nor the chip. A struct of `const` function pointers is the usual lightweight form in C:

```c
typedef void (*PwmDutyFn)(float dutyCyclePercent);   /* 0.0 .. 100.0 */
typedef struct { const PwmDutyFn SetDutyCycle; } iPWM;

/* one per channel, in the hardware-specific file */
iPWM BluePWM = { .SetDutyCycle = SetBlueDuty };
```

`const` members mean the pointers are fixed at initialization: they cannot be overwritten later, and a single NULL check at task start suffices for the whole run. Wrapping the pointer in a struct rather than passing it bare leaves room to add operations later and lets you hand the consumer one pointer instead of several.

Pass the queue handle *and* the interfaces in as task arguments rather than reaching for globals:

```c
typedef struct {
    QueueHandle_t ledCmdQueue;
    iPWM *redPWM, *greenPWM, *bluePWM;
} CmdExecArgs;

void LedCmdExecution(void *Args) {
    CmdExecArgs args = *(CmdExecArgs *)Args;   /* local copy; pointers can't move */
    ...
}
```

This makes multiple independent instances of the same task possible, and porting to different actuator hardware becomes a matter of reimplementing the leaf functions only.

A floating-point duty cycle in a percentage range is one way to decouple the interface from a timer's bit depth; an integer type in fixed units is usually the better production choice because its representation is consistent and it serializes without surprises.

### What you gain, and what it costs

| Benefit | Mechanism |
|---|---|
| Decoupling | Shared contract is only (item format, queue depth) |
| Flexibility | Either end rewritable; any number of producers; physical layer irrelevant |
| Testability | The queue is an injection point — feed synthetic commands to exercise the consumer with no hardware, or drain the queue to validate a producer |
| Documentation pressure | A queue forces you to decide what information is actually required and in what format; that is harder to skip than it is with a plain function call |

Costs: extra RAM for queue storage, a copy on each hop, added latency proportional to queue depth, and more files/indirection to read. An extensible design that does not fit in the available flash and RAM is not a good design. Choose the depth and the number of layers against the real requirement.

### Receive-with-timeout as a periodic tick

A consumer that must also do periodic work does not need a second task or timer. Block on the queue with a finite timeout and treat the timeout branch as the periodic slot:

```c
for (;;) {
    if (xQueueReceive(q, &cmd, pdMS_TO_TICKS(250)) == pdTRUE) {
        applyCommand(&cmd);          /* new command arrived */
    } else if (mode == CMD_BLINK) {
        toggleBlinkPhase();          /* 250 ms elapsed with no command */
    }
}
```

This keeps command latency at zero while giving a coarse periodic beat for free. The period is in ticks; convert with `pdMS_TO_TICKS()` rather than assuming a 1 kHz tick.

## ISR interaction

From an interrupt, use the `...FromISR` variants (`xQueueSendFromISR`, `xStreamBufferSendFromISR`, `xTaskNotifyFromISR`). They differ in three ways that matter: they never block (a full queue means immediate failure, so check the return), they take a `BaseType_t *pxHigherPriorityTaskWoken` which you must initialize to `pdFALSE` and then pass to `portYIELD_FROM_ISR()` before returning, and they may only be called from interrupts whose priority is logically no higher than `configMAX_SYSCALL_INTERRUPT_PRIORITY` (name and exact semantics are port- and version-specific — verify against your FreeRTOS version and `FreeRTOSConfig.h`).

## Not covered here

Queue sets, `xQueueOverwrite`, `xQueuePeek` and `xQueueSendToFront` are part of the FreeRTOS API but are outside the material this file is drawn from; consult the FreeRTOS reference manual for your version before using them.

## Pitfalls

- **Ignoring the return value of `xQueueSend`.** A full queue plus an unchecked return is a silent data loss path that appears only under load.
- **`portMAX_DELAY` on a producer.** Converts a slow consumer into a hung producer with no symptom to trace.
- **Depth chosen for comfort.** A long queue plus a fast producer means commands execute seconds after they are issued. Latency is depth times service time.
- **Queueing a pointer to a stack variable.** The frame disappears; the receiver reads garbage, intermittently, usually under timing changes.
- **Unstated ownership of referenced data.** Both ends free it, or neither does. Decide at design time and write it down.
- **Passing `&struct` where `&pointer` is expected (or vice versa).** `void*` means the compiler is silent. The item size is the only clue.
- **Reusing one queue for two item types.** The item size is fixed at creation; mixed types either truncate or misalign. Use separate queues, or a tagged union sized to the largest member.
- **Reaching for task notifications to carry a command stream.** One 32-bit slot, no buffering, one receiver. The second command overwrites the first with `eSetValueWithOverwrite` and nothing reports it.
- **Multiple readers on a stream buffer.** Only one designated reader is supported; more requires a mutex around access.
- **Putting framing bytes into the queue item.** Couples the consumer to the wire format and forfeits the ability to retarget the producer.
- **Assuming a tick is a millisecond.** Convert with `pdMS_TO_TICKS()`; a raw tick count silently changes meaning if `configTICK_RATE_HZ` changes.
- **Unchecked queue handle after creation.** Dynamic creation fails when the heap is exhausted, and the failure surfaces much later as a hard fault inside a send.

Board- and toolchain-specific details in the source material (STM32 timers/PWM, STM32CubeIDE, USB CDC virtual COM port) are examples only; the queue and notification semantics above are vendor-neutral.

Sources: Hands-On RTOS with Microcontrollers (2nd ed.), ch 9 (intertask communication), ch 13 (loose coupling with queues).
