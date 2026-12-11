# Power management: runtime PM and system sleep

Two independent mechanisms with separate callbacks. Implementing one does not give you the
other, and assuming it does is the most common PM bug in driver reviews.

## Contents
- [The two mechanisms](#the-two-mechanisms)
- [Runtime PM model](#runtime-pm-model)
- [The probe/remove recipe](#the-proberemove-recipe)
- [Autosuspend](#autosuspend)
- [Runtime PM from sysfs](#runtime-pm-from-sysfs)
- [Generic power domains](#generic-power-domains)
- [System sleep states and phases](#system-sleep-states-and-phases)
- [dev_pm_ops and the modern macros](#dev_pm_ops-and-the-modern-macros)
- [Runtime PM meets system sleep](#runtime-pm-meets-system-sleep)
- [Wakeup sources](#wakeup-sources)
- [Debugging](#debugging)
- [Pitfalls](#pitfalls)

## The two mechanisms

| | Runtime PM | System sleep |
|---|---|---|
| Scope | One device | Whole system |
| Trigger | Device idle while the system runs | User/kernel requests suspend |
| Callbacks | `.runtime_suspend` / `.runtime_resume` / `.runtime_idle` | `.suspend` / `.resume` (+ late/noirq variants) |
| Userspace running? | Yes | No, frozen |
| Policy | Per-device, `/sys/.../power/control` | `/sys/power/state` |

A device that runtime-suspends cleanly can still break system suspend, because the sleep path
runs in a different context with different constraints.

## Runtime PM model

The core tracks, per device: a **usage count**, an **active children count**, and a
**disable depth**. A device may be runtime-suspended only when usage count is zero, no active
children remain, and runtime PM is enabled for it.

| Call | Meaning |
|---|---|
| `pm_runtime_enable()` / `pm_runtime_disable()` | Allow/forbid runtime PM for this device (nests) |
| `pm_runtime_set_active()` / `pm_runtime_set_suspended()` | Tell the core the device's *current* hardware state without calling callbacks |
| `pm_runtime_resume_and_get()` | **Preferred**: bump usage count and resume; on error the usage count is dropped for you |
| `pm_runtime_get_sync()` | Same, but leaves the usage count incremented on failure — a leak that silently pins the device active forever. Treat its use as a bug to fix |
| `pm_runtime_get_noresume()` | Bump the count without resuming (when you know it is already active) |
| `pm_runtime_put()` | Drop the count, schedule an idle check asynchronously |
| `pm_runtime_put_sync()` | Drop and run the suspend path synchronously |
| `pm_runtime_put_autosuspend()` | Drop and start the autosuspend timer |
| `pm_runtime_mark_last_busy()` | Reset the autosuspend timer |

Every register access must be bracketed:

```c
ret = pm_runtime_resume_and_get(dev);
if (ret < 0)
        return ret;
value = readl(st->base + REG);
pm_runtime_mark_last_busy(dev);
pm_runtime_put_autosuspend(dev);
```

Touching a runtime-suspended device's registers is an imprecise external abort or a silent
read of 0xFFFFFFFF, depending on the SoC. It is the classic "works until PM is enabled" bug.

Returning `-EBUSY` from `.runtime_suspend` is legitimate — use it when the hardware turns out
to still have work pending.

Newer kernels have been consolidating the `mark_last_busy` + `put_autosuspend` pair into
single helpers; verify what your tree offers before using the two-call idiom or its
replacement.

## The probe/remove recipe

Getting the order wrong permanently skews the core's counters and silently disables PM for
the device, which is hard to notice because nothing fails loudly.

```c
/* probe, after the hardware is powered and usable */
pm_runtime_set_active(dev);          /* hardware IS on right now */
pm_runtime_enable(dev);
pm_runtime_get_noresume(dev);        /* hold it active for the rest of probe */
... register with the subsystem ...
pm_runtime_put_autosuspend(dev);     /* release; let it idle */

/* remove — exact mirror */
pm_runtime_get_sync(dev);            /* make sure it is on while we tear down */
... unregister ...
pm_runtime_disable(dev);
pm_runtime_set_suspended(dev);
pm_runtime_put_noidle(dev);
... power the hardware off by hand ...
```

Key points:
- `pm_runtime_set_active()` before `pm_runtime_enable()`, because the core otherwise assumes
  the device starts suspended and will not call `.runtime_resume` before your first access.
- If the bootloader left the device off, use `pm_runtime_set_suspended()` instead and let the
  first `resume_and_get()` power it up.
- After `pm_runtime_disable()` the callbacks no longer run, so the driver is responsible for
  the final power-down itself.
- `devm_pm_runtime_enable()` exists in newer kernels and handles the disable on unbind —
  it removes a whole class of unbalanced-teardown bugs. Verify availability.

## Autosuspend

Worth it when resume is expensive (PLL relock, firmware reload) and traffic is bursty.

```c
pm_runtime_set_autosuspend_delay(dev, 1000);   /* ms */
pm_runtime_use_autosuspend(dev);
```

Without autosuspend, a device doing one transaction per millisecond spends all its time in
suspend/resume transitions and gets slower and hotter than if PM were off.

## Runtime PM from sysfs

```
/sys/devices/.../power/control              "auto" (PM allowed) or "on" (pinned active)
/sys/devices/.../power/runtime_status       active | suspended | suspending | resuming | error
/sys/devices/.../power/runtime_active_time
/sys/devices/.../power/runtime_suspended_time
/sys/devices/.../power/autosuspend_delay_ms
```

`echo on > control` is the first diagnostic when a device misbehaves only sometimes: if the
problem disappears, your runtime PM callbacks are wrong. `runtime_status = error` means a
callback returned a hard error and the core gave up on the device.

## Generic power domains

Many SoCs gate whole power islands. `power-domains = <&pd NODE_ID>` in DT attaches the device
to a genpd; the domain powers up when any device in it resumes and down when all are
suspended. Consequences for a driver author:

- Your clocks and regulators may be owned by the domain, not by you.
- The domain cannot power down unless **every** device in it is runtime-suspended — one
  driver that pins itself active defeats PM for an entire island.
- `/sys/kernel/debug/pm_genpd/pm_genpd_summary` shows domain states and their devices.

## System sleep states and phases

| State | `/sys/power/state` | Notes |
|---|---|---|
| suspend-to-idle | `freeze` | Freeze processes, idle the CPUs. Always available |
| standby | `standby` | Shallow platform state, not on all SoCs |
| suspend-to-RAM | `mem` | Depth selected by `/sys/power/mem_sleep` (`s2idle` vs `deep`) |
| hibernate | `disk` | Rare on embedded |

Phases, in order: `prepare` → `suspend` → `suspend_late` → `suspend_noirq`, then the mirror
`resume_noirq` → `resume_early` → `resume` → `complete`.

- `*_noirq` runs with interrupts disabled on that device's IRQ. No sleeping on another
  device, no `GFP_KERNEL` allocation that could block, no I2C transfers unless the controller
  explicitly supports it.
- `*_late` / `*_early` run after/before the driver core has done its clock and domain work —
  use them when you must act after children are already down.
- Userspace is frozen throughout, so anything depending on a userspace helper will hang.

## dev_pm_ops and the modern macros

```c
static int my_runtime_suspend(struct device *dev) { ... }
static int my_runtime_resume(struct device *dev)  { ... }
static int my_suspend(struct device *dev)         { ... }
static int my_resume(struct device *dev)          { ... }

static const struct dev_pm_ops my_pm_ops = {
        SYSTEM_SLEEP_PM_OPS(my_suspend, my_resume)
        RUNTIME_PM_OPS(my_runtime_suspend, my_runtime_resume, NULL)
};

static struct platform_driver my_driver = {
        .driver = { .name = "my", .pm = pm_ptr(&my_pm_ops), },
};
```

**API modernisation to flag:** the older `SET_SYSTEM_SLEEP_PM_OPS()` / `SET_RUNTIME_PM_OPS()`
/ `UNIVERSAL_DEV_PM_OPS()` macros required `#ifdef CONFIG_PM` guards or `__maybe_unused` on
every callback. The newer `SYSTEM_SLEEP_PM_OPS()` / `RUNTIME_PM_OPS()` together with
`DEFINE_SIMPLE_DEV_PM_OPS()` / `DEFINE_RUNTIME_DEV_PM_OPS()` and `pm_ptr()` / `pm_sleep_ptr()`
let the compiler drop the unused code without preprocessor noise. Books and older in-tree
drivers show the old spelling; both work, but new code should use the new one. Verify which
exist in your tree.

For the `_late`/`_noirq` variants there are matching `NOIRQ_SYSTEM_SLEEP_PM_OPS()` and
`LATE_SYSTEM_SLEEP_PM_OPS()` helpers.

## Runtime PM meets system sleep

At system suspend time the device may already be runtime-suspended. Your `.suspend` callback
must not blindly touch registers.

For simple devices the standard shortcut is:

```c
static const struct dev_pm_ops my_pm_ops = {
        SYSTEM_SLEEP_PM_OPS(pm_runtime_force_suspend, pm_runtime_force_resume)
        RUNTIME_PM_OPS(my_runtime_suspend, my_runtime_resume, NULL)
};
```

`pm_runtime_force_suspend()` runs your runtime-suspend callback if the device is active and
leaves the core's bookkeeping consistent; `pm_runtime_force_resume()` restores it. Calling
`my_runtime_suspend(dev)` directly from `.suspend` is wrong: the usage counters and
`runtime_status` are then out of sync with reality, and the device never runtime-suspends
again after the first system resume.

When you need extra work at system suspend (saving more state, enabling wake), write a real
`.suspend` that checks `pm_runtime_status_suspended(dev)` before touching hardware.

## Wakeup sources

```c
device_init_wakeup(dev, true);       /* probe: this device CAN wake the system */

/* suspend */
if (device_may_wakeup(dev))          /* userspace policy says it MAY */
        enable_irq_wake(st->irq);
else
        disable_irq(st->irq);
```

- `device_init_wakeup()` creates `/sys/devices/.../power/wakeup`; userspace (or the
  `wakeup-source` DT property plus the subsystem) decides whether it is enabled.
- `enable_irq_wake()` / `disable_irq_wake()` are reference counted — balance them.
- `dev_pm_set_wake_irq()` / `dev_pm_set_dedicated_wake_irq()` let the core do the
  enable/disable around suspend for you, which is less error-prone.
- `/sys/kernel/debug/wakeup_sources` shows which source aborted or caused a wake — the first
  place to look when the board wakes immediately or refuses to sleep.

**`IRQF_NO_SUSPEND` is not a wake flag.** It means "keep this interrupt enabled across the
noirq phases" (for timers, IPIs, shared lines with such users). It does **not** arm the
hardware to wake the system, and combining it with `enable_irq_wake()` on the same line is
a documented inconsistency the core will complain about. Use `enable_irq_wake()` for waking,
`IRQF_NO_SUSPEND` only when the interrupt genuinely must keep firing during suspend.

## Debugging

| Tool | Use |
|---|---|
| `echo on > /sys/devices/.../power/control` | Does the bug disappear without runtime PM? |
| `/sys/power/pm_test` (`core`, `platform`, `processors`, `devices`, `freezer`) | Exercise part of the suspend path and come straight back — isolates which phase breaks |
| `initcall_debug` + `dmesg` | Per-device suspend/resume timing; finds the device that takes 2 seconds to resume |
| `no_console_suspend` | Keep console output through the suspend path |
| `CONFIG_PM_DEBUG`, `CONFIG_PM_ADVANCED_DEBUG` | Extra sysfs and verbose logging |
| `/sys/kernel/debug/wakeup_sources` | Who woke us / who blocks sleep |
| `/sys/kernel/debug/pm_genpd/pm_genpd_summary` | Which domain failed to power down and why |

A suspend aborted by a device prints `PM: Device <name> failed to suspend: error -N` — that
device's `.suspend` returned an error, and the whole system stays up.

## Pitfalls

- `pm_runtime_get_sync()` without handling its error-path count leak; use
  `pm_runtime_resume_and_get()`.
- Register access outside a get/put pair.
- Missing `pm_runtime_set_active()` in probe, so the first access assumes a suspended device
  that is actually on (or the reverse).
- `pm_runtime_disable()` missing in remove — the device is gone but the core still has it
  enabled.
- Calling the runtime callbacks directly from system-sleep callbacks.
- Allocating with `GFP_KERNEL`, taking a mutex, or doing an I2C transfer in a `_noirq`
  callback.
- Assuming userspace helpers or a filesystem are available during suspend.
- Enabling wake on an IRQ whose controller is itself powered off in the target sleep state —
  verify in hardware which wake sources the SoC's deepest state actually supports.
- Leaving a clock or regulator enabled in `.runtime_suspend`, so the power island never gates
  and the measured idle current never drops.

Sources: *Mastering Linux Device Driver Development*, chapter 10. This reference is an original domain-knowledge synthesis rather than a direct summary of that chapter; verify APIs and subsystem behavior against the target kernel.
