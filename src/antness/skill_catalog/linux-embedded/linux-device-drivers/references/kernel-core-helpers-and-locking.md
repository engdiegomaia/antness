# Kernel core helpers: locking, waiting, time, deferred work, kthreads

Decision rules for picking the right primitive in a driver, and the ordering/context rules that make the choice safe.

## Contents
- [Execution contexts](#execution-contexts)
- [Spinlocks](#spinlocks)
- [PREEMPT_RT implications](#preempt_rt-implications)
- [Mutexes, semaphores, trylock](#mutexes-semaphores-trylock)
- [Choosing a lock](#choosing-a-lock)
- [Deadlock and lockdep](#deadlock-and-lockdep)
- [RCU in one page](#rcu-in-one-page)
- [Reference counting](#reference-counting)
- [Wait queues](#wait-queues)
- [Completions](#completions)
- [Sleeping and busy-wait delays](#sleeping-and-busy-wait-delays)
- [Poll-until-timeout helpers](#poll-until-timeout-helpers)
- [Time: jiffies, HZ, ktime](#time-jiffies-hz-ktime)
- [Clocksource, clockevent, tick device](#clocksource-clockevent-tick-device)
- [Low-resolution timers](#low-resolution-timers)
- [High-resolution timers](#high-resolution-timers)
- [Deferred work: softirq, tasklet, workqueue](#deferred-work-softirq-tasklet-workqueue)
- [Kernel threads](#kernel-threads)
- [Teardown ordering](#teardown-ordering)
- [Pitfalls](#pitfalls)

## Execution contexts

Everything below hinges on one question: *can this code block?*

| Context | May sleep | Typical code |
|---|---|---|
| Process context (syscall, ioctl, probe, kthread, workqueue, threaded IRQ) | yes | file ops, `copy_to_user`, `kmalloc(GFP_KERNEL)`, mutexes, regmap over I2C/SPI |
| Hard IRQ handler | no | top half, `IRQ_WAKE_THREAD` |
| Softirq / tasklet / timer callback | no | legacy bottom halves |
| Holding a spinlock, or any `preempt_disable()` section | no | critical sections |
| hrtimer callback (default hard mode) | no | runs in hard-irq context |

"May not sleep" means: no mutex/semaphore/`down()`, no `msleep`/`usleep_range`, no `wait_event*`,
no `GFP_KERNEL` allocation, no `copy_to_user`/`copy_from_user` (it can fault and block), no
regmap/I2C/SPI transfer that waits for a bus, no `request_firmware`. Use `GFP_ATOMIC` only where
you genuinely have no choice — it eats the emergency pool and fails more often.

Rules of thumb:

- Design for a *known* context instead of testing at runtime. `in_interrupt()` / `in_atomic()`
  answer "am I in an interrupt?" but not "is preemption disabled under me?", and the kernel
  discourages context-sniffing for control flow. Keep them for diagnostics only.
- Sprinkle `might_sleep()` at the top of any function that may block. With
  `CONFIG_DEBUG_ATOMIC_SLEEP=y` it screams with a backtrace the first time someone calls you from
  atomic context — far cheaper than debugging the resulting lockup.
- Preemption is counted, not boolean: `preempt_count` is per-CPU and increments on every
  `spin_lock*()`/`preempt_disable()`. `spin_unlock()` decrements and, at zero, is a preemption
  point that may call `schedule()`. So nested locks only re-enable preemption at the outermost
  unlock.
- Disabling interrupts does **not** by itself guarantee atomicity: code inside can still call
  something that invokes the scheduler. Even `printk()` touches a lock.

## Spinlocks

A spinlock is held by a *CPU*, not by a task. Contenders busy-spin, so hold times must be
microseconds. Taking one disables preemption on the local CPU.

```c
static DEFINE_SPINLOCK(foo_lock);            /* static, preferred */
spin_lock_init(&priv->lock);                 /* dynamic, when embedded in a struct */
```

Pick the variant by *who else* takes the same lock:

| Other holders of this lock | Use |
|---|---|
| Only process context, on an SMP box | `spin_lock()` / `spin_unlock()` |
| Also a softirq/tasklet/timer | `spin_lock_bh()` / `spin_unlock_bh()` |
| Also a hard IRQ handler, and you *know* IRQs are on | `spin_lock_irq()` / `spin_unlock_irq()` |
| Also a hard IRQ handler, context unknown | `spin_lock_irqsave()` / `spin_unlock_irqrestore()` |
| You are *inside* the IRQ handler | plain `spin_lock()` is enough on that CPU, but use `_irqsave` if the lock is shared with process context |

Why `_irqsave` is the default answer: `spin_lock()` alone deadlocks if the IRQ handler on the same
CPU tries to take the lock the preempted task holds — the handler spins forever on a lock nobody
can release. `spin_lock_irq()` fixes that but unconditionally *enables* IRQs on unlock, so if
interrupts were already off when you locked, you silently turn them back on. `_irqsave`/`_irqrestore`
save and restore the flag, which is correct from any context; that is why driver code uses it
almost everywhere.

Note the asymmetry in naming: it is `spin_lock_irqsave(lock, flags)` and
`spin_unlock_irqrestore(lock, flags)` — `flags` is an `unsigned long` declared by the caller and
passed by value to lock (it is a macro) and by value to unlock.

Reader/writer spinlocks (`rwlock_t`, `read_lock`/`write_lock`) exist but are rarely the right
answer in new code: they are not fair, writers can starve, and for read-mostly data RCU is better.

`spin_trylock()` returns non-zero on success, 0 if already held, without spinning. Use it when you
can genuinely do something else on failure — not as a way to avoid thinking about lock ordering.

## PREEMPT_RT implications

On `CONFIG_PREEMPT_RT` (merged into mainline over the 6.x series) the meanings change:

| Type | Mainline | PREEMPT_RT |
|---|---|---|
| `spinlock_t`, `rwlock_t` | spin, preemption off | **sleeping** locks (rtmutex-backed), preemptible |
| `raw_spinlock_t` | spin, preemption off | unchanged: truly atomic, non-preemptible |
| `local_irq_save()` in a `spinlock_t` section | disables IRQs | does not disable hard IRQs |
| Most `request_irq()` handlers | run in hard-irq context | forced threaded |

Consequences for driver code you want to be RT-clean:

- Do not assume `spin_lock_irqsave()` gives you an atomic, interrupt-free section. If you truly
  need that (low-level IRQ controller, clocksource, console), use `raw_spinlock_t` — and keep the
  section tiny, because raw sections add directly to system latency.
- Code that sleeps is *allowed* inside a `spinlock_t` section on RT, but it is not allowed on
  mainline — so never rely on it.
- Prefer threaded IRQ handlers (`devm_request_threaded_irq`, `IRQF_ONESHOT`) over hard-irq work.
  They behave the same on both configurations.

## Mutexes, semaphores, trylock

A mutex is held by a *task*; contenders sleep. `struct mutex` is itself built on a wait queue plus
an internal spinlock.

```c
static DEFINE_MUTEX(my_mutex);               /* static */
mutex_init(&priv->lock);                     /* dynamic, in probe */
```

| Function | Sleep state | Returns |
|---|---|---|
| `mutex_lock()` | `TASK_UNINTERRUPTIBLE` | void |
| `mutex_lock_interruptible()` | `TASK_INTERRUPTIBLE` | 0, or `-EINTR` if a signal arrived |
| `mutex_lock_killable()` | `TASK_KILLABLE` | 0, or `-EINTR` on a fatal signal |
| `mutex_trylock()` | never sleeps | 1 on success, 0 if held |

In a syscall path reachable from user space, prefer `mutex_lock_interruptible()` and propagate
`-ERESTARTSYS`; an uninterruptible wait on a device that never answers produces an unkillable
process in D state.

Hard rules the kernel enforces (some only with debug options on):

- One owner at a time; only the owner unlocks. No recursive locking, no double unlock.
- Initialise via the API only — never `memset` or copy a mutex, never re-init a held one.
- Do not exit a task holding a mutex; do not free memory containing a held lock.
- Never take a mutex in hard IRQ, softirq, tasklet or timer context.
- `mutex_trylock()` is the one exception to "mutexes are owner-tracked" that may be called from
  atomic context — but it still must not be *unlocked* from a different task, so avoid it there.

Counting semaphores (`struct semaphore`, `down`/`up`, `down_interruptible`) still exist but are
legacy for mutual exclusion; use a mutex. Reach for `rw_semaphore` (`down_read`/`down_write`) when
you have a genuinely read-heavy structure held across sleeping operations.

## Choosing a lock

| Question | Answer |
|---|---|
| Is the data touched from a hard IRQ handler? | spinlock, `_irqsave` |
| Is it touched from softirq/tasklet/timer? | spinlock, `_bh` from process context |
| Does the critical section sleep (I2C/SPI transfer, `copy_*_user`, `kmalloc(GFP_KERNEL)`, firmware)? | mutex — a spinlock is simply illegal here |
| Very short, pure-memory critical section, no sleeping, SMP contention? | spinlock is cheaper than a mutex (no task switch) |
| Read-mostly, readers must be fast and lock-free? | RCU |
| Just a counter or flag? | `atomic_t` / `atomic64_t` / `refcount_t`, or a bitop — no lock at all |
| Only need "did I win the race to do this once?" | `atomic_cmpxchg`, or `test_and_set_bit` |

## Deadlock and lockdep

- Define a lock order and document it next to the struct definition. Every path must take locks in
  the same order; ABBA deadlocks are the single most common driver locking bug.
- Mixing lock classes has an order too: never take a mutex while holding a spinlock (it sleeps).
  The reverse — spinlock inside mutex — is fine.
- Build test kernels with `CONFIG_PROVE_LOCKING=y`, `CONFIG_DEBUG_ATOMIC_SLEEP=y`,
  `CONFIG_DEBUG_MUTEXES=y`, `CONFIG_DEBUG_SPINLOCK=y`. Lockdep learns lock ordering at runtime and
  reports a "possible circular locking dependency" the first time two orders are observed — it does
  not need the deadlock to actually happen. Also enable `CONFIG_DEBUG_LOCK_ALLOC`.
- If you allocate locks dynamically in several instances of the same driver, lockdep groups them by
  the *call site* of the init, which is usually what you want; use `lockdep_set_class()` only when
  you genuinely have nested instances of the same class (e.g. a bus that mounts another instance of
  itself).
- `CONFIG_DEBUG_ATOMIC_SLEEP` catches "BUG: sleeping function called from invalid context" with the
  offending backtrace — your first stop for mystery lockups in new driver code.

## RCU in one page

RCU is for read-mostly data where readers must be cheap and must never block writers.

```c
rcu_read_lock();
p = rcu_dereference(gp);          /* publish-subscribe: pairs with rcu_assign_pointer() */
if (p)
        use(p->field);            /* p is valid only inside this read section */
rcu_read_unlock();
```

Writer side: build the new object fully, `rcu_assign_pointer(gp, new)` to publish it, then
`synchronize_rcu()` (sleeps until every pre-existing reader has finished) or `call_rcu(&old->rcu,
free_cb)` (asynchronous) before freeing the old one.

When RCU beats an rwlock: readers take no atomic operations and no cache-line ping-pong, and a
reader never blocks a writer. The cost is on the writer (deferred free, `synchronize_rcu()` can take
many milliseconds) and the structural constraint that readers must tolerate seeing the old version.
In classic RCU the read-side section cannot sleep, and `rcu_dereference()` outside
`rcu_read_lock()` triggers a lockdep splat when `CONFIG_PROVE_RCU=y`. For lists, use the
`_rcu` variants (`list_add_rcu`, `list_for_each_entry_rcu`, `list_del_rcu`).

## Reference counting

| Type | Use |
|---|---|
| `atomic_t` | general counters, flags, statistics |
| `refcount_t` | object lifetimes — saturates instead of wrapping, and warns on 0→1 "resurrect" and on increment-after-free; `refcount_dec_and_test()` returns true when it hit zero |
| `struct kref` | the canonical object-lifetime idiom: `kref_init`, `kref_get`, `kref_put(&obj->ref, release_fn)` — `release_fn` is called exactly once |

Use `refcount_t`, not `atomic_t`, for anything that controls a free. The whole point is that a
refcount overflow turns into a use-after-free, and `refcount_t` is built to make that loud.
`kref` is `refcount_t` plus the release callback convention.

## Wait queues

```c
static DECLARE_WAIT_QUEUE_HEAD(my_wq);       /* static */
init_waitqueue_head(&priv->wq);              /* dynamic */
```

The condition is re-evaluated by the macro before sleeping and again on every wakeup, so a wakeup
that arrives before you sleep is not lost — but only if the waker sets the condition *before*
calling `wake_up*()`. That ordering is the whole contract.

| Macro | Sleep state | Return |
|---|---|---|
| `wait_event(wq, cond)` | uninterruptible | void |
| `wait_event_interruptible(wq, cond)` | interruptible | 0, or `-ERESTARTSYS` if signalled |
| `wait_event_killable(wq, cond)` | killable | 0, or `-ERESTARTSYS` |
| `wait_event_timeout(wq, cond, jiffies)` | uninterruptible | 0 if timed out with cond false; otherwise jiffies remaining (at least 1) |
| `wait_event_interruptible_timeout(...)` | interruptible | 0 on timeout, `-ERESTARTSYS` if signalled, else jiffies remaining |

**Always check the return value of the interruptible variants.** A signal makes
`wait_event_interruptible()` return with the condition still false; code that proceeds to touch
"the data that must now be ready" dereferences garbage. This is a classic production crash:
send any signal to a thread blocked in your `ioctl()` and the box panics.

```c
ret = wait_event_interruptible_timeout(priv->wq, priv->done, msecs_to_jiffies(500));
if (ret < 0)
        return ret;             /* signalled */
if (ret == 0)
        return -ETIMEDOUT;      /* hardware never answered */
/* only here is priv->done guaranteed true */
```

Wakeups:

- `wake_up()` wakes one *exclusive* waiter plus all non-exclusive ones; `wake_up_all()` wakes
  everything. `wake_up_interruptible*()` only touches waiters in interruptible sleep.
- Exclusive waiters (`wait_event_interruptible_exclusive()`, or
  `prepare_to_wait_exclusive()` in a hand-rolled loop) are queued at the tail and woken one at a
  time. Use them when any single waiter can consume the event — e.g. N readers on one FIFO — to
  avoid the thundering herd where every waiter wakes, re-checks, finds nothing and sleeps again.
- `wake_up*()` never sleeps and is safe from an IRQ handler.
- Timeouts are in jiffies: `msecs_to_jiffies()`, `usecs_to_jiffies()`. Resolution is one jiffy, so
  `usecs_to_jiffies(200)` rounds up to 1 — never expect sub-jiffy accuracy here.

## Completions

Use a completion when you are waiting for *one specific thing to finish* (a DMA transfer, a
firmware handshake) rather than for a condition to become true.

```c
init_completion(&priv->xfer_done);           /* or DECLARE_COMPLETION(name) */
reinit_completion(&priv->xfer_done);         /* before each reuse — not init_completion() */
start_dma();
if (!wait_for_completion_timeout(&priv->xfer_done, msecs_to_jiffies(100)))
        return -ETIMEDOUT;
```

- Order does not matter: completing before anyone waits is fine, the waiter returns immediately.
- `complete()` wakes one waiter, `complete_all()` wakes all. Both use `spin_lock_irqsave()`
  internally, so signalling from an IRQ handler is safe.
- `wait_for_completion()` is uninterruptible and internally uses `spin_lock_irq()`, so it must not
  be called from an IRQ handler or with IRQs disabled. Prefer
  `wait_for_completion_interruptible_timeout()` or `_killable_timeout()` on user-reachable paths;
  the plain form can hang a process forever on broken hardware.
- Return values: `_timeout` variants return 0 on timeout and remaining jiffies otherwise;
  `_interruptible`/`_killable` return `-ERESTARTSYS` when signalled.
- Reusing a completion requires `reinit_completion()`, which resets only the `done` counter;
  calling `init_completion()` again re-initialises the wait queue head under live waiters.

## Sleeping and busy-wait delays

`#include <linux/delay.h>`

| API | Context | When |
|---|---|---|
| `ndelay(n)`, `udelay(n)`, `mdelay(n)` | atomic **or** process | busy-wait; burns CPU |
| `usleep_range(min, max)` | process only | ~10 µs to ~20 ms |
| `msleep(ms)` | process only | ≥ 10 ms |
| `msleep_interruptible(ms)` | process only | same, abortable by a signal |
| `fsleep(us)` | process only | convenience wrapper that picks udelay/usleep_range/msleep by magnitude |

Decision rules:

- In atomic context you have no choice: `udelay()`/`ndelay()`. Keep it under ~10 µs; anything longer
  belongs in deferred work.
- `usleep_range()` beats `msleep()` for short waits because `msleep()` is jiffy-backed: with
  `HZ=100` (the common ARM default) a `msleep(1)` can cost 10–20 ms. `usleep_range()` uses hrtimers
  and its `min`/`max` window lets the kernel coalesce your wakeup with a nearby one — give it a real
  range (e.g. `usleep_range(1000, 1500)`), not `usleep_range(1000, 1000)`, which defeats the point.
- `mdelay()` is almost always a bug in disguise: a millisecond-scale busy-wait. Refactor to
  `msleep()` unless you are provably in atomic context, in which case rethink the design.
- `ndelay()` precision does not exist on many embedded SoCs; it is a lower bound at best.

## Poll-until-timeout helpers

For "wait for this status bit" loops, do not hand-roll a `while` with `udelay`. Use:

```c
#include <linux/iopoll.h>
ret = readl_poll_timeout(priv->base + STATUS, val, val & READY, 100, 10000);
/* sleeps ~100 µs between polls, gives up after 10 ms, returns -ETIMEDOUT */
```

- `readl_poll_timeout()` sleeps between polls (`usleep_range`) — process context only.
- `readl_poll_timeout_atomic()` uses `udelay()` — safe in atomic context, keep the timeout short.
- `regmap_read_poll_timeout()` / `regmap_read_poll_timeout_atomic()` are the regmap equivalents;
  for I2C/SPI-backed regmaps only the sleeping form makes sense.
- All take `(addr/map, val, cond, sleep_us, timeout_us)`, assign the last read into `val`, and
  return 0 or `-ETIMEDOUT`. They re-check the condition once after the timeout, so a slow bus does
  not produce a spurious failure.

## Time: jiffies, HZ, ktime

- `jiffies` increments `HZ` times per second. `HZ` is `CONFIG_HZ`: commonly 100 on ARM, 250 on x86,
  sometimes 1000. Never hardcode a tick duration; convert with `msecs_to_jiffies()` and friends.
- `jiffies` is `unsigned long` and **wraps** (≈ 49.7 days at HZ=1000 on 32-bit, and the kernel
  deliberately boots it close to wrap to flush out bugs). Never compare with `<` or `>`:

```c
if (time_after(jiffies, deadline))        /* correct, wrap-safe */
if (jiffies > deadline)                   /* broken across wrap */
```
  Also available: `time_before()`, `time_after_eq()`, `time_before_eq()`, and `_eq`/64-bit variants
  `time_after64()` etc. for `get_jiffies_64()`.
- `ktime_t` is a scalar 64-bit nanosecond value. Helpers: `ktime_get()` (monotonic),
  `ktime_get_boottime()` (includes suspend), `ktime_get_real()` (wall clock, can jump),
  `ktime_get_ns()`, `ms_to_ktime()`, `ns_to_ktime()`, `ktime_add()`, `ktime_sub()`, `ktime_to_ns()`.
  For timestamping driver events, use monotonic or boottime — wall time can go backwards.
- `sched_clock()` returns nanoseconds since boot, fast but less accurate than the clocksource; it
  is what timestamps `printk()`.

## Clocksource, clockevent, tick device

Three distinct roles, often backed by three different hardware timers on an SoC:

| Concept | Role | Inspect |
|---|---|---|
| **clocksource** | free-running monotonic counter, feeds the timekeeper | `/sys/devices/system/clocksource/clocksource0/{available,current}_clocksource` |
| **clockevent** | programmable "interrupt me at time T", usually per-CPU | `/sys/devices/system/clockevents/clockeventN/current_device` |
| **tick device** | software wrapper over a clockevent providing the periodic or one-shot tick | one per CPU, plus a `broadcast` entry |

- Drivers live in `drivers/clocksource/`; a single IP block often registers both roles.
- High-resolution timers need at least two timers: one clocksource, one (ideally per-CPU) clockevent.
- The **broadcast** device is an always-on timer used to wake CPUs whose local timers stop in deep
  idle (`CLOCK_EVT_FEAT_C3STOP`). If the SoC has no always-on timer, the kernel registers an
  hrtimer-backed pseudo-device (`bc_hrtimer`), which means one CPU must stay in a shallow idle state
  to relay wakeups — a real power-management cost worth knowing when profiling idle on a new board.
- Switching `current_clocksource` by hand is a debugging tool, not a fix: the kernel already picks
  the highest-rated source.
- Tickless (`CONFIG_NO_HZ*`) plus `CONFIG_HIGH_RES_TIMERS` is what lets an idle CPU sleep past the
  next periodic tick. Without a high-resolution hardware timer, hrtimers silently degrade to
  jiffy resolution — so "my hrtimer is only accurate to 10 ms" is usually a platform timer problem,
  not an API problem.

## Low-resolution timers

Jiffy-granular, callback runs in **softirq context** — it may not sleep.

```c
static void my_cb(struct timer_list *t)
{
        struct my_priv *priv = timer_container_of(priv, t, timer); /* older: from_timer() */
        ...
}

timer_setup(&priv->timer, my_cb, 0);
mod_timer(&priv->timer, jiffies + msecs_to_jiffies(500));
```

- `timer_setup()` replaced `setup_timer()` in 4.15; the callback now takes `struct timer_list *`
  instead of an `unsigned long` cookie. Pass context by embedding the timer in your private struct
  and recovering it with `container_of` — `from_timer()` is the historical wrapper, renamed to
  `timer_container_of()` in recent kernels. Verify the spelling against your kernel version.
- `mod_timer()` both arms an inactive timer and re-arms a pending one; prefer it to `add_timer()`.
  It returns 0 if the timer was inactive, 1 if it was pending. Calling it from inside the callback
  is safe and is how you build a periodic timer.
- `timer_pending()` tells you whether it is armed.
- **Deletion:** `del_timer()` only dequeues — the callback may still be running on another CPU, so
  freeing the containing object right after it is a use-after-free. `del_timer_sync()` additionally
  waits for any running callback to finish. Use the `_sync` form in `remove()`/`disconnect()`
  essentially always. It sleeps, so it is process-context only, and you must not hold a lock the
  callback also takes or you deadlock.
- Naming note: recent kernels renamed these to `timer_delete()` / `timer_delete_sync()`, with
  `del_timer*()` kept as deprecated wrappers and later removed. Check which names your tree has.
- A timer that re-arms itself must be stopped by a flag the callback checks *before* re-arming;
  otherwise `del_timer_sync()` races with the re-arm forever. Set `priv->shutting_down = true`,
  then `timer_delete_sync()`.

## High-resolution timers

```c
#include <linux/hrtimer.h>
static enum hrtimer_restart my_hr_cb(struct hrtimer *t)
{
        hrtimer_forward_now(t, ms_to_ktime(5));
        return HRTIMER_RESTART;          /* or HRTIMER_NORESTART */
}
```

- Modern setup is `hrtimer_setup(&priv->hrt, my_hr_cb, CLOCK_MONOTONIC, HRTIMER_MODE_REL)`, which
  replaced the `hrtimer_init()` + assign `.function` pattern in the 6.x series. Older code does
  `hrtimer_init(...); priv->hrt.function = my_hr_cb;`. Verify which your kernel provides.
- Arm with `hrtimer_start(&priv->hrt, ktime, mode)`; `mode` must match the init mode
  (`HRTIMER_MODE_REL` vs `_ABS`, plus `_PINNED` to keep it on the queuing CPU).
- Clock ids: `CLOCK_MONOTONIC` (default choice), `CLOCK_BOOTTIME` (counts suspend),
  `CLOCK_REALTIME` (jumps with settimeofday — rarely what a driver wants).
- **The callback runs in hard-IRQ context** by default: no sleeping, no mutexes, no `GFP_KERNEL`.
  The `HRTIMER_MODE_*_SOFT` variants run it in softirq context instead — still atomic. If you need
  to sleep, have the callback kick a workqueue or a kthread.
- Periodic mode: return `HRTIMER_RESTART` *after* calling `hrtimer_forward_now()` (or
  `hrtimer_forward()` with `hrtimer_get_expires()` for drift-free periods). `hrtimer_forward*()`
  only updates the expiry; it does not requeue — returning `HRTIMER_RESTART` does.
- Cancel with `hrtimer_cancel()` (waits for a running callback; sleeps, process context only).
  `hrtimer_try_to_cancel()` returns -1 if the callback is executing and never blocks.

## Deferred work: softirq, tasklet, workqueue

| Mechanism | Context | Can sleep | Use in a driver? |
|---|---|---|---|
| softirq | atomic | no | **no** — statically allocated at compile time, only ~10 slots, reserved for net/block/timer/RCU core |
| tasklet | atomic | no | **no** — deprecated, scheduled for removal |
| workqueue | process | yes | yes, the default answer |
| threaded IRQ | process | yes | yes, when the work is "finish servicing this interrupt" |
| kthread | process | yes | when you need a long-lived loop |

**Softirqs.** Worth understanding because everything else sits on them. Priority is the enum index
(lower = earlier). They run with IRQs enabled but preemption off; the same softirq can run
concurrently on different CPUs, so shared data needs real locking. `__do_softirq()` loops at most
`MAX_SOFTIRQ_RESTART` (10) times or `MAX_SOFTIRQ_TIME` (2 ms), then defers the rest to the per-CPU
`ksoftirqd/N` thread — which is why high `ksoftirqd` CPU usage means the system is drowning in
softirq work. Inspect with `cat /proc/softirqs`. Drivers should not call `open_softirq()`.

**Tasklets.** Built on `HI_SOFTIRQ`/`TASKLET_SOFTIRQ`. The same tasklet never runs concurrently
with itself (so no self-locking needed), but two different tasklets do. They are deprecated:
**use a threaded IRQ or a workqueue instead.** If you must read old code: `tasklet_init(t, func,
data)` with a `void (*)(unsigned long)` handler is the legacy form; `tasklet_setup(t, callback)`
(5.9+) drops the `data` argument and passes `struct tasklet_struct *` so you can `container_of()`
out to your private struct. `tasklet_schedule()`/`tasklet_hi_schedule()` queue, `tasklet_kill()`
stops — and if the tasklet re-arms itself, you must block that first, same as timers.

**Workqueues.** The one you should actually use.

```c
INIT_WORK(&priv->work, my_work_fn);                  /* or INIT_DELAYED_WORK */
schedule_work(&priv->work);                          /* system_wq */
queue_delayed_work(priv->wq, &priv->dwork, msecs_to_jiffies(200));
```

- Handler signature is `void fn(struct work_struct *work)`; recover your object with
  `container_of()`, and for delayed work go through `to_delayed_work(work)` first.
- **Shared queue vs your own.** `schedule_work()`/`schedule_delayed_work()` use the global
  `system_wq`. That is right for short work. Allocate your own with `alloc_workqueue()` when your
  work is long-running (you would otherwise delay unrelated users), needs a specific flag, or needs
  ordering. The legacy `create_workqueue()` / `create_singlethread_workqueue()` are deprecated
  wrappers — use `alloc_workqueue()` / `alloc_ordered_workqueue()`.

| Flag | Meaning |
|---|---|
| `WQ_UNBOUND` | not pinned to the submitting CPU; scheduler may rebalance. Good for long or CPU-heavy work, and avoids keeping a CPU out of idle |
| `WQ_HIGHPRI` | separate high-priority worker pool (lower nice). Work here should not block much |
| `WQ_MEM_RECLAIM` | reserves a rescuer thread so the queue makes progress under memory pressure. **Required** if the work can run on the memory-reclaim path (block/FS/storage drivers) — otherwise a `GFP_KERNEL` allocation inside the work can deadlock the whole queue |
| `WQ_FREEZABLE` | frozen on suspend/hibernate. Do *not* set it if the work participates in suspend/resume itself |
| `WQ_CPU_INTENSIVE` | excluded from concurrency accounting; execution regulated by the scheduler |

  `max_active` caps simultaneously-running items per CPU; `alloc_ordered_workqueue()` is unbound
  with `max_active == 1`, i.e. strict FIFO — the replacement for both
  `create_singlethread_workqueue()` and `create_freezable_workqueue()`.
- `queue_work()` returns false if the item was already queued — a second `schedule_work()` on a
  pending item does **not** queue it twice. If each event must be processed, use a list plus a
  spinlock and have the handler drain it, not one work item per event.
- Cancellation: `cancel_work_sync()` / `cancel_delayed_work_sync()` wait for completion and
  guarantee the work is neither pending nor running on any CPU on return — even if it requeued
  itself. `cancel_delayed_work()` is asynchronous and may return while the handler still runs.
  `flush_work()` waits without cancelling. `flush_scheduled_work()` flushes work you did not submit
  and is deprecated — cancel your own items instead.

## Kernel threads

Use a kthread when you need a persistent loop rather than discrete work items (a polling monitor, a
state machine servicing a device).

```c
priv->task = kthread_run(my_thread_fn, priv, "mydrv-%d", id);
if (IS_ERR(priv->task))
        return PTR_ERR(priv->task);

static int my_thread_fn(void *data)
{
        while (!kthread_should_stop()) {
                wait_event_interruptible(priv->wq,
                                         priv->pending || kthread_should_stop());
                ...
        }
        return 0;
}
```

- `kthread_create()` creates it parked; `kthread_run()` creates and wakes it. `kthread_stop()` sets
  the should-stop flag, wakes the thread and waits for it to return — so the loop must check
  `kthread_should_stop()` and must not be blocked in an uninterruptible wait that nothing will end.
  Include the should-stop test in the wait condition, as above.
- Kthreads ignore signals by default; `-ERESTARTSYS` from a wait means `kthread_stop()` was called
  or someone explicitly signalled it.
- `kthread_worker` / `kthread_queue_work()` give you a dedicated single-threaded work queue with
  predictable scheduling — useful when you want workqueue semantics but your own thread, e.g. to set
  a real-time priority with `sched_setscheduler()`.
- For CPU-affine work, `kthread_bind()` after `kthread_create()`, before the first wake.

## Teardown ordering

In `remove()` / `disconnect()` / the devm release path, unwind in this order — getting it wrong is
the most common source of oops-on-rmmod:

1. Stop the hardware from generating new events (mask interrupts in the device, disable the clock
   source of the activity).
2. `free_irq()` / let devm free it — no new bottom halves can be queued after this.
3. Set your shutdown flag so self-re-arming timers and self-requeuing work stop re-arming.
4. `timer_delete_sync()` / `hrtimer_cancel()`.
5. `cancel_delayed_work_sync()` / `cancel_work_sync()` for every work item.
6. `kthread_stop()`.
7. `destroy_workqueue()` (it drains pending work first) — after, not before, you have cancelled the
   items that might requeue.
8. Free memory.

`devm_add_action_or_reset()` is the clean way to hook a non-devm cleanup (cancelling work, stopping
a thread) into the managed unwind, so it runs in reverse registration order even on a probe error
path.

## Pitfalls

- **Sleeping in atomic context.** The top offenders: `mutex_lock()` in a timer or hrtimer callback,
  `copy_to_user()` while holding a spinlock (it can fault and block), `kmalloc(GFP_KERNEL)` in an
  IRQ handler, a regmap read over I2C from a hard-irq handler. `CONFIG_DEBUG_ATOMIC_SLEEP` catches
  all of these.
- **Work still queued at unload.** `cancel_work_sync()` every item before freeing the struct that
  contains it. A work item holding a pointer into freed driver data is a textbook use-after-free.
- **Timer re-arming itself during teardown.** `del_timer_sync()` in a loop against a self-re-arming
  timer never converges. Gate the re-arm on a flag you set first.
- **Ignoring `wait_event_interruptible()`'s return value.** A signal returns early with the
  condition false; proceeding as if data is ready panics the box.
- **`spin_lock()` where `spin_lock_irqsave()` was needed.** Works fine until the IRQ fires on the
  same CPU, then hangs — often only under load, on one board, after hours.
- **`init_completion()` instead of `reinit_completion()`** on reuse, re-initialising the wait queue
  under live waiters.
- **Stack usage.** Kernel stacks are small and fixed (8 KB or 16 KB per task depending on
  architecture and `CONFIG_THREAD_SIZE`). No large local arrays, no deep recursion, no
  multi-kilobyte structs on the stack — `kmalloc` them. Enable `CONFIG_FRAME_WARN` and
  `CONFIG_DEBUG_STACKOVERFLOW` while developing.
- **No floating point in the kernel.** FPU/SIMD state is not saved across kernel entry; using
  `float`/`double` corrupts user-space FP state or faults. Use fixed-point integer maths, or the
  `div_s64`/`div64_u64`/`DIV_ROUND_CLOSEST` helpers. 64-bit division on 32-bit ARM needs
  `do_div()`/`div_u64()`, not `/`, or you get a link error for `__aeabi_uldivmod`.
- **`printk()` is safe in atomic context** (it never blocks; it buffers if it cannot take the
  console lock) — but it still costs time and can perturb the timing bug you are chasing. Prefer
  tracepoints or `trace_printk()` for hot paths.
- **Assuming jiffy accuracy.** `msecs_to_jiffies(1)` at `HZ=100` is one tick, i.e. up to 10 ms late.
  Anything needing better than a tick belongs on an hrtimer or `usleep_range()`.

Sources: *Linux Device Driver Development* (Madieu), ch. 3 "Dealing with Kernel Core Helpers";
*Mastering Linux Device Driver Development* (Madieu), ch. 1 "Linux Kernel Concepts for Embedded
Developers".
