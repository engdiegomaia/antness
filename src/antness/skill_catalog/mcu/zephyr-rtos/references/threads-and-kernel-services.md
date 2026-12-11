# Threads, scheduling and kernel services

## Contents
- [Boot and execution contexts](#boot-and-execution-contexts)
- [Creating threads](#creating-threads)
- [Priorities and scheduling policies](#priorities-and-scheduling-policies)
- [Timeouts: `k_timeout_t`](#timeouts-k_timeout_t)
- [Blocking, sleeping, suspending](#blocking-sleeping-suspending)
- [Data passing](#data-passing)
- [Synchronization](#synchronization)
- [Waiting on several things: `k_poll`](#waiting-on-several-things-k_poll)
- [Workqueues](#workqueues)
- [Timers](#timers)
- [ISRs and what is ISR-safe](#isrs-and-what-is-isr-safe)
- [Stacks and sizing](#stacks-and-sizing)
- [Design guidance](#design-guidance)
- [Pitfalls](#pitfalls)

## Boot and execution contexts

After `z_cstart()` runs the `EARLY` and `PRE_KERNEL_*` init levels, the kernel switches to the
**main thread**, which then runs `POST_KERNEL` init, prints the boot banner, runs `APPLICATION`
init, starts statically defined threads, and finally calls `main()`.

Three execution contexts exist, and the rules differ in each:

| Context | Can block? | Notes |
|---|---|---|
| Thread | yes | the normal place for application code |
| ISR | **no** | includes `k_timer` expiry handlers and GPIO callbacks |
| Pre-kernel init | no kernel services at all | `PRE_KERNEL_1/2` init functions |

`k_is_in_isr()` tells you where you are; use it in helpers shared between contexts.

When `main()` returns, its thread terminates but the system keeps running — other threads, the
idle thread, and interrupts continue. Returning from `main()` is a perfectly normal way to end
setup-only code.

## Creating threads

**Statically** (preferred for threads that always exist):

```c
#define STACK_SIZE 1024
#define PRIORITY   5

static void worker(void *p1, void *p2, void *p3)
{
        ARG_UNUSED(p1); ARG_UNUSED(p2); ARG_UNUSED(p3);
        while (1) { ... }
}

K_THREAD_DEFINE(worker_tid, STACK_SIZE, worker, NULL, NULL, NULL,
                PRIORITY, 0 /* options */, 0 /* start delay ms, K_TICKS_FOREVER = don't start */);
```

The stack is allocated at build time and the thread is started automatically during system
initialization. Passing `K_TICKS_FOREVER` as the delay creates it without starting it; call
`k_thread_start(worker_tid)` later.

**Dynamically** (when existence or parameters depend on runtime state):

```c
K_THREAD_STACK_DEFINE(worker_stack, STACK_SIZE);
static struct k_thread worker_data;

k_tid_t tid = k_thread_create(&worker_data, worker_stack,
                              K_THREAD_STACK_SIZEOF(worker_stack),
                              worker, NULL, NULL, NULL,
                              PRIORITY, 0, K_NO_WAIT);
k_thread_name_set(tid, "worker");   /* needs CONFIG_THREAD_NAME */
```

Use `K_THREAD_STACK_DEFINE` + `K_THREAD_STACK_SIZEOF` — a plain `uint8_t[]` has the wrong
alignment and, under `CONFIG_USERSPACE`, the wrong size (MPU regions have alignment
requirements). `K_KERNEL_STACK_DEFINE` is the variant for supervisor-only threads and is smaller
when userspace is enabled.

Thread options: `K_USER` (start in user mode), `K_INHERIT_PERMS` (inherit the creator's kernel
object permissions), `K_ESSENTIAL` (termination triggers a fatal error), `K_FP_REGS` (save
floating-point context).

A thread ends by returning from its entry function or calling `k_thread_abort()`. Aborting a
thread that holds a mutex leaves that mutex locked forever — prefer cooperative shutdown via a
flag or an event.

## Priorities and scheduling policies

**Lower number = higher priority.** The range splits at zero:

```
-CONFIG_NUM_COOP_PRIORITIES … -1   cooperative
 0 … CONFIG_NUM_PREEMPT_PRIORITIES-1   preemptive
```

| Policy | Opt in by | Behaviour | Use for |
|---|---|---|---|
| **Preemptive** | priority ≥ 0 | the scheduler switches away the instant a higher-priority thread becomes ready | almost all application threads |
| **Cooperative** | priority < 0 | runs until it blocks, yields (`k_yield()`), or exits — cannot be preempted by *any* thread | short, genuinely indivisible sequences: a protocol state machine, a critical hand-off |
| **Timeslicing** | `CONFIG_TIMESLICING=y` + `CONFIG_TIMESLICE_SIZE` | round-robin among *equal-priority preemptive* threads | several peers of equal importance |

Without timeslicing, two equal-priority preemptive threads only switch when one blocks — a
common surprise when a "parallel" design turns out to be strictly serial.

Cooperative threads are not immune to interrupts; they are immune to *thread* preemption. A
cooperative thread that loops without blocking starves the entire system including the idle
thread, which breaks power management and watchdog feeding.

Useful calls: `k_thread_priority_set/get`, `k_current_get()`, `k_yield()`,
`k_sched_lock()/k_sched_unlock()` (a short scheduler-disable region — prefer a mutex).

Assign priorities by *deadline*, not by importance: the thread with the tightest timing
requirement gets the higher priority (the rate-monotonic intuition). A "very important" thread
that only runs once per second should not outrank a 1 ms control loop.

## Timeouts: `k_timeout_t`

Every blocking kernel API takes a `k_timeout_t`. It is an opaque struct — construct it with the
macros, never with a raw integer:

| Macro | Meaning |
|---|---|
| `K_NSEC(n)`, `K_USEC(n)`, `K_MSEC(n)`, `K_SECONDS(n)`, `K_MINUTES(n)`, `K_HOURS(n)` | relative delay |
| `K_TICKS(n)` | system ticks |
| `K_NO_WAIT` | return immediately; never blocks |
| `K_FOREVER` | block indefinitely |

Resolution is bounded by `CONFIG_SYS_CLOCK_TICKS_PER_SEC`: with the common 100 Hz default,
`K_MSEC(1)` rounds up to one 10 ms tick. If you need finer granularity, raise the tick rate
(costs interrupts/power) or use a hardware timer/counter driver. Timeouts are also a *minimum* —
a higher-priority thread can delay your wakeup.

For absolute deadlines and drift-free periodic work, use `K_TIMEOUT_ABS_MS()` or compute the next
wakeup from `k_uptime_get()` rather than repeatedly sleeping a fixed amount (which accumulates
drift equal to the processing time each cycle).

## Blocking, sleeping, suspending

```c
k_sleep(K_MSEC(500));   /* yields the CPU; returns remaining time if woken early */
k_msleep(500);          /* convenience wrapper */
k_busy_wait(50);        /* microseconds, spins — does NOT yield; only for hardware timing */
k_yield();              /* give up the CPU to equal-or-higher priority ready threads */
```

`k_thread_suspend(tid)` / `k_thread_resume(tid)` remove a thread from the ready queue with no
timeout attached. They are rarely the right tool in application code: real designs block on a
synchronization object with `K_FOREVER`, which is the same effect plus a reason and a wake-up
path. Reach for explicit suspend/resume only when there is genuinely no event to wait on.

`k_busy_wait()` is not a sleep — it burns CPU at the current priority. Use it only for sub-tick
hardware delays, never as a poor man's `k_sleep`.

## Data passing

| Primitive | Transfers | Storage | Blocking | Use when |
|---|---|---|---|---|
| `k_msgq` | fixed-size items, **copied** | kernel-owned ring buffer, bounded | both ends can block or use `K_NO_WAIT` | the default: bounded, no allocation, no lifetime questions |
| `k_fifo` / `k_lifo` | **pointers** to caller-allocated items | caller's | get can block | large or variable-size items, zero-copy |
| `k_queue` | pointers, general form | caller's | yes | the primitive behind FIFO/LIFO |
| `k_stack` | `uintptr_t` values | fixed array | yes | simple handle/token pools |
| `k_pipe` | byte stream | kernel buffer | yes | streaming bytes rather than records |
| `k_mbox` | messages with metadata, sync or async | mixed | yes | rarely needed; prefer msgq/zbus |

**Message queue** — copying means the sender can reuse its buffer immediately and the receiver
owns a private copy. That removes an entire class of lifetime bugs:

```c
struct sample { uint32_t ts; int16_t value; };
K_MSGQ_DEFINE(sample_q, sizeof(struct sample), 8, 4);   /* 8 items, 4-byte alignment */

/* producer (ISR-safe with K_NO_WAIT) */
if (k_msgq_put(&sample_q, &s, K_NO_WAIT) != 0) {
        /* queue full: drop, overwrite with k_msgq_purge, or count the loss — decide explicitly */
}

/* consumer */
struct sample s;
k_msgq_get(&sample_q, &s, K_FOREVER);
```

Useful: `k_msgq_num_used_get()`, `k_msgq_num_free_get()`, `k_msgq_purge()`,
`k_msgq_peek()`.

**FIFO** — passes pointers, so there is no copy and no fixed item size, but **the kernel uses the
first word of each item for its linked list**:

```c
struct item {
        void *reserved;     /* MANDATORY first member */
        int a, b;
};

K_FIFO_DEFINE(item_fifo);

struct item *p = k_malloc(sizeof(*p));      /* needs CONFIG_HEAP_MEM_POOL_SIZE */
p->a = 1; p->b = 2;
k_fifo_put(&item_fifo, p);

struct item *q = k_fifo_get(&item_fifo, K_FOREVER);
process(q);
k_free(q);
```

Omit `reserved` and the kernel silently overwrites your first field — a corruption bug that
looks like anything but what it is. A FIFO is also unbounded, so a fast producer and a slow
consumer exhaust the heap instead of applying backpressure. Prefer `k_msgq` unless you need
zero-copy or variable size; if you do use a FIFO, allocate from a fixed-size `k_mem_slab` rather
than a general heap so exhaustion is bounded and detectable.

## Synchronization

**Semaphore** — a counter. Signalling, not mutual exclusion.

```c
K_SEM_DEFINE(data_ready, 0, 1);   /* initial count, limit */

k_sem_give(&data_ready);                        /* ISR-safe */
k_sem_take(&data_ready, K_FOREVER);
k_sem_reset(&data_ready);
```

Initial count 0 with limit 1 is the classic binary "event happened" signal, including the
ISR-to-thread hand-off. A counting semaphore (limit > 1) tracks a resource pool.

**Mutex** — ownership plus **priority inheritance**.

```c
K_MUTEX_DEFINE(cfg_lock);

k_mutex_lock(&cfg_lock, K_FOREVER);
/* critical section — keep it short */
k_mutex_unlock(&cfg_lock);
```

Only the owning thread may unlock. Recursive locking by the owner is allowed and counted. Not
usable from an ISR. Priority inheritance is the reason a mutex, not a binary semaphore, is the
correct tool for shared data: without it, a low-priority holder can be preempted by unrelated
medium-priority threads while a high-priority thread waits — *priority inversion*, potentially
unbounded. Inheritance temporarily raises the holder to the waiter's priority so it can finish
and release.

**Condition variable** — `k_condvar_wait(&cv, &mutex, timeout)` / `k_condvar_signal` /
`k_condvar_broadcast`, for "wait until this predicate over shared state becomes true". Always
re-test the predicate in a loop after waking.

**Event** — a 32-bit set of flags, with any/all semantics:

```c
K_EVENT_DEFINE(sys_events);
#define EVT_NET BIT(0)
#define EVT_SENSOR BIT(1)

k_event_post(&sys_events, EVT_NET);                              /* ISR-safe */
uint32_t got = k_event_wait(&sys_events, EVT_NET | EVT_SENSOR,
                            false /* reset first */, K_FOREVER);  /* any-of */
k_event_wait_all(&sys_events, EVT_NET | EVT_SENSOR, false, K_FOREVER);
```

Events express "which of these happened" in one object, where semaphores would need one each.
They do not count occurrences — two posts of the same bit look like one.

**Choosing:** signal an occurrence → semaphore; protect shared state → mutex; wait for a
combination of conditions → event; wait on heterogeneous objects → `k_poll`; move data →
message queue.

## Waiting on several things: `k_poll`

```c
struct k_poll_event events[2];

k_poll_event_init(&events[0], K_POLL_TYPE_SEM_AVAILABLE,
                  K_POLL_MODE_NOTIFY_ONLY, &irq_sem);
k_poll_event_init(&events[1], K_POLL_TYPE_MSGQ_DATA_AVAILABLE,
                  K_POLL_MODE_NOTIFY_ONLY, &cmd_q);

k_poll(events, ARRAY_SIZE(events), K_FOREVER);

if (events[0].state == K_POLL_STATE_SEM_AVAILABLE) { k_sem_take(&irq_sem, K_NO_WAIT); }
if (events[1].state == K_POLL_STATE_MSGQ_DATA_AVAILABLE) { k_msgq_get(&cmd_q, &c, K_NO_WAIT); }
/* reset state to K_POLL_STATE_NOT_READY before reusing the array */
```

Supported types include semaphores, FIFOs/queues, message queues, pipes and
`k_poll_signal`. `k_poll` lets one thread serve several event sources without busy polling and
without one thread per source — the standard shape for a dispatcher/worker thread.
`k_poll_signal_raise()` is the general-purpose "something happened" source and is ISR-safe.

## Workqueues

A workqueue is a thread that executes submitted work items in order. The pattern exists so that
ISRs, timers and callbacks can hand heavy processing to thread context without creating a
dedicated thread for every small job.

```c
struct operation {
        int event_id;
        int value;
        struct k_work work;      /* embed the work item */
};

static void op_handler(struct k_work *work)
{
        struct operation *op = CONTAINER_OF(work, struct operation, work);
        LOG_INF("event %d value %d", op->event_id, op->value);
}

static struct operation op1 = { .event_id = 1, .value = 10 };

k_work_init(&op1.work, op_handler);
k_work_submit(&op1.work);        /* system workqueue; ISR-safe */
```

`CONTAINER_OF()` recovers the enclosing struct from the `k_work *` the handler receives — this is
how a work item carries its own payload without globals or lookup tables.

Delayable work (the modern replacement for the pre-2.6 `k_delayed_work`):

```c
static struct k_work_delayable poll_work;

k_work_init_delayable(&poll_work, poll_handler);
k_work_schedule(&poll_work, K_MSEC(100));     /* schedule if not already scheduled */
k_work_reschedule(&poll_work, K_MSEC(100));   /* always reset the delay */
k_work_cancel_delayable_sync(&poll_work, &sync);
```

Dedicated workqueue — use one whenever handlers can block or run long:

```c
K_THREAD_STACK_DEFINE(wq_stack, 2048);
static struct k_work_q my_wq;

static const struct k_work_queue_config cfg = { .name = "my_wq", .no_yield = false };
k_work_queue_start(&my_wq, wq_stack, K_THREAD_STACK_SIZEOF(wq_stack), 5, &cfg);
k_work_submit_to_queue(&my_wq, &op1.work);
```

Rules:

- The **system workqueue is shared with drivers and subsystems**. A blocking or slow handler
  there stalls Bluetooth, networking, sensors and anything else using it. Size
  `CONFIG_SYSTEM_WORKQUEUE_STACK_SIZE` accordingly, and move real work to your own queue.
- Resubmitting an item that is already queued is a no-op (`k_work_submit` returns 0 and does not
  double-queue); if you need every event processed, use a message queue, not a work item.
- Handlers run sequentially on one thread — they serialize with each other, which can be a
  feature (implicit mutual exclusion) or a bottleneck.
- The `k_work` API was redesigned in Zephyr 2.6 (`k_delayed_work`, `k_work_q_start`,
  `k_work_submit_to_queue` signatures all changed). Old sample code will not compile.

## Timers

```c
static void expiry(struct k_timer *t)   /* ISR CONTEXT */
{
        k_work_submit(&sample_work);
}
static void stop_fn(struct k_timer *t) { }

K_TIMER_DEFINE(sample_timer, expiry, stop_fn);

k_timer_start(&sample_timer, K_MSEC(100) /* first */, K_MSEC(100) /* period */);
k_timer_stop(&sample_timer);
uint32_t missed = k_timer_status_get(&sample_timer);   /* expirations since last check */
k_timer_status_sync(&sample_timer);                    /* block until next expiry */
```

The expiry function runs in **interrupt context** on most architectures — it must not block.
Periodic timers do not drift relative to the tick source, which makes them better than
`while(1){ work(); k_sleep(period); }` for anything rate-sensitive.

Time sources: `k_uptime_get()` (ms, 64-bit), `k_uptime_get_32()`, `k_cycle_get_32()` /
`k_cycle_get_64()` plus `k_cyc_to_ns_floor64()` for fine measurement.

## ISRs and what is ISR-safe

Connect an interrupt at build time:

```c
IRQ_CONNECT(DT_IRQN(NODE), DT_IRQ(NODE, priority), my_isr, DEVICE_DT_GET(NODE), 0);
irq_enable(DT_IRQN(NODE));
```

**Safe from an ISR:** `k_sem_give`, `k_event_post`, `k_work_submit`/`k_work_schedule`,
`k_msgq_put`/`k_msgq_get` with `K_NO_WAIT`, `k_fifo_put`, `k_timer_start`/`stop`,
`k_poll_signal_raise`, `k_uptime_get`, `printk` (slow — avoid), `LOG_*` in deferred mode.

**Forbidden from an ISR:** `k_sleep`, `k_busy_wait` beyond a few µs, `k_mutex_lock`,
`k_thread_suspend` on self, any call with a non-`K_NO_WAIT` timeout, anything that could block.
Zephyr asserts on most of these when `CONFIG_ASSERT=y` — which is a strong argument for keeping
asserts on during development.

Other interrupt tools: `irq_lock()`/`irq_unlock(key)` for a very short global critical section,
`k_sched_lock()`/`k_sched_unlock()` to prevent thread preemption without masking interrupts
(cheaper for the system than `irq_lock`), and `CONFIG_ISR_STACK_SIZE` for the shared ISR stack.

The universal shape: ISR acknowledges the hardware, captures the minimum state, signals, returns.

## Stacks and sizing

Every thread, the ISR stack, the idle thread and each workqueue has its own stack. Overflow on
an MPU-less target corrupts neighbouring memory and crashes somewhere unrelated.

Tools:

| Symbol / API | What it gives |
|---|---|
| `CONFIG_THREAD_ANALYZER` (+ `_AUTO`, `_USE_LOG`) | periodic per-thread stack high-water marks |
| `CONFIG_INIT_STACKS` | fills stacks with a pattern so usage can be measured |
| `k_thread_stack_space_get()` | programmatic high-water mark |
| shell `kernel threads` / `kernel stacks` | live inspection |
| `CONFIG_HW_STACK_PROTECTION` / `CONFIG_MPU_STACK_GUARD` | MPU guard region → clean fault instead of corruption |
| `CONFIG_STACK_SENTINEL` | software canary for targets without an MPU |
| `west build -t ram_report` / `rom_report` / `puncover` | static footprint and worst-case stack analysis |

Method: start generously (1–2 KB), enable the analyzer, exercise the deepest path (deep call
chains, `printf` with floats, crypto, filesystem, logging), then trim to the measured peak plus
a real margin. Note the paths you did *not* exercise. Stack usage with `CONFIG_LOG` is much
higher in immediate mode than deferred mode, and `printf`/`snprintf` with floating point is
frequently the single biggest consumer.

Remember: `CONFIG_MAIN_STACK_SIZE` must cover not just `main()` but every `POST_KERNEL` and
`APPLICATION` init callback, since those run on the main thread.

## Design guidance

- Prefer **message passing over shared memory**. A `k_msgq` between a producer and a consumer
  needs no lock and has no race.
- Keep the number of threads small. Each costs a stack and a scheduling decision; a workqueue
  plus a few event sources often replaces five threads.
- One owner per resource. If exactly one thread touches a device, no lock is needed at all.
- Decide the overflow policy for every queue *when you create it*: block, drop newest, drop
  oldest, or count and report. "It'll never fill up" is not a policy.
- Hold locks across the shortest possible region, never across a blocking call you do not
  control, and never take two locks in two different orders (deadlock).
- Derive priorities from deadlines; document why each thread has the priority it does.
- Validate the real behaviour with tracing (`references/subsystems.md`) rather than reasoning
  about it — scheduling intuition is unreliable.

## Pitfalls

- **Blocking calls in an ISR / timer handler / GPIO callback.** The three most common sources of
  mysterious faults.
- **Long or blocking work on the system workqueue**, stalling drivers and subsystems.
- **FIFO structs without the reserved first word.** Silent corruption.
- **Semaphore used where a mutex belongs.** No ownership, no priority inheritance, unbounded
  priority inversion.
- **Equal-priority threads expected to timeslice** without `CONFIG_TIMESLICING`.
- **Cooperative threads that never block**, starving everything including the idle thread.
- **Guessed stack sizes.** Measure once; the number is rarely what you expected.
- **`CONFIG_MAIN_STACK_SIZE` left at default** after enabling Bluetooth/networking/filesystems.
- **Unbounded FIFO + heap allocation** instead of a bounded `k_msgq` or `k_mem_slab`:
  backpressure disappears and the failure mode is heap exhaustion under load.
- **`k_busy_wait()` used as a delay.** It burns CPU at your priority and blocks lower-priority
  work entirely.
- **Drift from `k_sleep(period)` in a loop.** Use a periodic `k_timer` or absolute timeouts.
- **Old `k_delayed_work` / `k_work_q_start` code** copied from pre-2.6 examples.
- **Aborting threads that hold locks.** Prefer a cooperative stop flag or an event.
