# Linux IRQ Framework

How to consume an interrupt in a device driver, and how to provide one as an irqchip/irqdomain.

## Contents
- [1. Getting an IRQ number](#1-getting-an-irq-number)
- [2. Choosing a request API](#2-choosing-a-request-api)
- [3. The two-part handler model](#3-the-two-part-handler-model)
- [4. Return values and shared lines](#4-return-values-and-shared-lines)
- [5. IRQF flags](#5-irqf-flags)
- [6. The dev_id cookie](#6-the-dev_id-cookie)
- [7. What you may do in hardirq context](#7-what-you-may-do-in-hardirq-context)
- [8. Enable/disable, locking, teardown](#8-enabledisable-locking-teardown)
- [9. Probe ordering traps](#9-probe-ordering-traps)
- [10. Wakeup IRQs and power management](#10-wakeup-irqs-and-power-management)
- [11. Observability: /proc/interrupts, affinity, RT priority](#11-observability-procinterrupts-affinity-rt-priority)
- [12. Provider side: struct irq_chip](#12-provider-side-struct-irq_chip)
- [13. irq_domain: hwirq to virq](#13-irq_domain-hwirq-to-virq)
- [14. Chained vs nested-threaded demultiplexing](#14-chained-vs-nested-threaded-demultiplexing)
- [15. Hierarchical domains and MSI](#15-hierarchical-domains-and-msi)
- [16. Shortcuts: regmap-irq and genirq generic chip](#16-shortcuts-regmap-irq-and-genirq-generic-chip)
- [17. Device Tree bindings](#17-device-tree-bindings)
- [18. Per-CPU interrupts, SGIs, IPIs](#18-per-cpu-interrupts-sgis-ipis)
- [19. Pitfalls](#19-pitfalls)

---

## 1. Getting an IRQ number

Linux never gives a driver the raw hardware IRQ line number. Each interrupt controller owns an
*IRQ domain* that translates its local `hwirq` into a system-wide *Linux virq*. Two different
controllers can both have `hwirq 3`; their virqs differ. Only virq is valid in `request_irq()`,
`free_irq()`, `/proc/interrupts`, and affinity files. Never hardcode a number from a datasheet
or an `#interrupts` cell into driver code.

| Bus / source | Call | Notes |
|---|---|---|
| platform/OF device | `platform_get_irq(pdev, index)` | Returns `< 0` on error and logs it; do not log again. |
| platform, optional IRQ | `platform_get_irq_optional(pdev, index)` | Silent; returns `-ENXIO` when absent. |
| by DT `interrupt-names` | `platform_get_irq_byname()` / `_byname_optional()` | Prefer when a device has several IRQs. |
| I2C client | `client->irq` | Filled by the I2C core from DT/ACPI; `0` or negative means none. |
| SPI device | `spi->irq` | Same idea. |
| firmware-agnostic | `fwnode_irq_get(fwnode, index)` / `_byname()` | Works for both DT and ACPI; prefer in new code. |
| raw OF node | `of_irq_get(np, index)` / `of_irq_get_byname()` | DT-only; returns `-EPROBE_DEFER` if the parent controller is not up yet. |
| GPIO line used as IRQ | `gpiod_to_irq(desc)` | Fails on GPIOs whose bank has no irqchip. |

`-EPROBE_DEFER` from any of these is not an error: return it from `probe()` unchanged so the
device is retried after the interrupt controller registers. Swallowing it produces a device that
silently never gets interrupts after a boot-order change.

## 2. Choosing a request API

```c
int request_threaded_irq(unsigned int irq, irq_handler_t handler,
                         irq_handler_t thread_fn, unsigned long flags,
                         const char *name, void *dev_id);
```

| API | Use when |
|---|---|
| `devm_request_threaded_irq()` | Default for a driver bound to a `struct device`. Freed automatically on unbind. |
| `devm_request_irq()` | Same, hardirq-only. Just a wrapper with `thread_fn == NULL`. |
| `request_threaded_irq()` | No `struct device`, or the IRQ must be freed before other devm resources. |
| `request_any_context_irq()` | The IRQ may come either from an MMIO controller or from a slow-bus GPIO expander and you cannot know which. The core picks hardirq or threaded for you; returns `IRQC_IS_HARDIRQ` or `IRQC_IS_NESTED` on success. A `devm_` variant exists. |
| `request_percpu_irq()` | Per-CPU interrupt (PPI, IPI, per-CPU timer). |

`request_irq()` is a thin wrapper over `request_threaded_irq()` in current kernels; there is no
separate "non-threaded" path to reason about.

## 3. The two-part handler model

Split work into a **top half** (hardirq, interrupts disabled on the local CPU, line masked on all
CPUs) and a **bottom half** (threaded handler, workqueue, tasklet, softirq).

```c
static irqreturn_t foo_hardirq(int irq, void *dev_id)
{
        struct foo *f = dev_id;

        f->status = readl(f->base + FOO_STATUS);
        if (!(f->status & FOO_IRQ_PENDING))
                return IRQ_NONE;              /* not ours: shared line */
        writel(FOO_IRQ_ACK, f->base + FOO_STATUS);  /* ack at device level */
        return IRQ_WAKE_THREAD;
}

static irqreturn_t foo_thread(int irq, void *dev_id)
{
        struct foo *f = dev_id;

        foo_process(f, f->status);            /* may sleep, may take a mutex */
        return IRQ_HANDLED;
}
```

Rules that fall out of this:

- `IRQ_WAKE_THREAD` only means anything when `thread_fn` is non-NULL; otherwise the core just warns.
- The threaded handler returns `IRQ_HANDLED` when done. `IRQ_HANDLED` from the hardirq means
  "fully handled, do not wake the thread".
- **Passing `handler == NULL`** makes the core install `irq_default_primary_handler()`, which only
  returns `IRQ_WAKE_THREAD`; the whole interrupt then runs in process context. This is the normal
  shape for an I2C/SPI device, because you cannot touch a slow bus from hardirq context.
- **The caveat that bites people:** with a NULL primary handler you *must* pass `IRQF_ONESHOT`
  (the request fails otherwise), and the core keeps the line masked at the controller until the
  thread returns — so you do not need to mask it yourself. With your *own* primary handler and no
  `IRQF_ONESHOT`, the controller unmasks as soon as the hardirq returns. On a **level-triggered**
  line whose device source you have not yet cleared, the interrupt re-fires immediately and you
  livelock in the hardirq. So: either mask/ack the device in your primary handler, or use
  `IRQF_ONESHOT`, and in either case clear the device condition before the threaded handler returns.
- Shared + threaded: you must supply a real primary handler that can answer "is this mine?", mask
  the device, and return `IRQ_WAKE_THREAD` — or return `IRQ_NONE` if the device is quiet.
- If the hardirq can finish within a few microseconds, skip the bottom half entirely.

## 4. Return values and shared lines

| Return | Meaning |
|---|---|
| `IRQ_NONE` | Not my device. The core moves to the next handler on the line. |
| `IRQ_HANDLED` | Serviced. From a hardirq with a threaded handler registered, it also means "do not wake the thread". |
| `IRQ_WAKE_THREAD` | Hardirq done, wake `thread_fn`. |

The core counts unhandled interrupts. If the overwhelming majority of recent interrupts on a line
return `IRQ_NONE` from every handler, genirq declares the line stuck, prints a diagnostic listing
the registered handlers, and disables it. A buggy "always return `IRQ_HANDLED`" handler hides this
safety net and turns a storm into a hang.

## 5. IRQF flags

| Flag | What it does / when |
|---|---|
| `IRQF_SHARED` | Line may be shared. *Every* handler on the line must set it, each must be able to say "not mine" (`IRQ_NONE`), and each needs a unique non-NULL `dev_id`. |
| `IRQF_ONESHOT` | Keep the line masked at the controller until the threaded handler finishes. Mandatory when `handler == NULL`. Also removes most locking between hardirq and thread, since they can never overlap. |
| `IRQF_TRIGGER_RISING/FALLING/HIGH/LOW` | Request a flow type explicitly. |
| `IRQF_NO_SUSPEND` | Line stays enabled across suspend. Affects the whole line, so avoid combining with `IRQF_SHARED`. |
| `IRQF_FORCE_RESUME` | Re-enable on resume even with `IRQF_NO_SUSPEND` set. |
| `IRQF_EARLY_RESUME` | Resume the IRQ during syscore resume rather than device resume. |
| `IRQF_COND_SUSPEND` | For a line shared between a no-suspend user and normal users. |
| `IRQF_NO_THREAD` | Never force-thread this handler; overrides the `threadirqs=` boot option. |
| `IRQF_TIMER` | Alias for `IRQF_NO_SUSPEND | IRQF_NO_THREAD`, for system timer interrupts. |
| `IRQF_NOBALANCING` | Exclude from IRQ balancing / affinity relocation. Only meaningful on SMP. |
| `IRQF_IRQPOLL` | Add to the irqpoll list used to recover from a misrouted interrupt. |
| `IRQF_PROBE_SHARED` | Caller expects sharing mismatches and does not want the core to complain loudly — used by probing code, rarely by a normal driver. |
| `IRQF_NO_AUTOEN` | Request the IRQ without enabling it; enable later with `enable_irq()`. Added in 5.15 — on older kernels use `irq_set_status_flags(irq, IRQ_NOAUTOEN)` *before* requesting. |

**Trigger type vs DT.** When the DT `interrupts` cell declares a sense (`IRQ_TYPE_LEVEL_LOW`, etc.),
the IRQ core configures the line from the firmware description at mapping time. Passing a
*different* `IRQF_TRIGGER_*` in the request overrides it and is almost always a bug — the two
descriptions disagree and whichever wins depends on the controller driver. Pass `0` for the trigger
bits when DT specifies the type, and let DT be the single source of truth. Requesting with no
trigger flag on a platform where firmware did not configure the line leaves it at whatever the
bootloader left behind.

## 6. The dev_id cookie

`dev_id` is passed back to both handlers and is what `free_irq(irq, dev_id)` uses to find the right
`struct irqaction` on a shared line. Consequences:

- Must be non-NULL and unique per registered handler on a shared line (registration is rejected otherwise).
- Must be the *same pointer* you later pass to `free_irq()`. Passing the driver's private struct
  (not `pdev` or a stack address) is the normal pattern and gives the handler its context for free.
- A `devm_`-requested IRQ freed with plain `free_irq()` leaves the devres entry behind; use
  `devm_free_irq()` if you really must free early.

## 7. What you may do in hardirq context

Forbidden: sleeping in any form. That rules out mutexes, `wait_event()`, `copy_to_user()` /
`copy_from_user()`, `schedule()`, allocations with anything other than `GFP_ATOMIC`, and any
regmap access over I2C or SPI (`regmap_read()` on an I2C regmap sleeps). MMIO regmap is fine.

Also keep in mind:

- The interrupt stack is small and fixed; long call chains risk overflow.
- Never re-enable interrupts inside a handler — that invites reentrancy the design assumes cannot happen.
- Only one pending interrupt per line is tracked. If the device raises five events while you are in
  the handler, you get one more interrupt, not five. Drain the FIFO / loop over status bits rather
  than assuming one interrupt equals one event.
- The same handler is never run concurrently with itself for the same line; you do not need reentrancy guards.

Locking rules between contexts:

| Shared between | Use |
|---|---|
| threaded handler + process context only | `mutex` |
| hardirq + process context | `spin_lock_irqsave()` in the process context; the hardirq itself needs only `spin_lock()` (it cannot be preempted) |
| hardirq + threaded handler, `IRQF_ONESHOT` set | often no lock needed — they cannot overlap |
| softirq/tasklet + process context | `spin_lock_bh()` (or the `_irqsave` variants) |
| two softirqs, or a softirq with itself on another CPU | plain `spin_lock()` |

## 8. Enable/disable, locking, teardown

| Call | Behaviour |
|---|---|
| `disable_irq(irq)` | Disables and **waits** for any in-flight handler, including the thread, to finish. Sleeps. |
| `disable_irq_nosync(irq)` | Disables without waiting. Safe from a handler. |
| `enable_irq(irq)` | Undoes one level of disable (nested/refcounted — balance them). |
| `synchronize_irq(irq)` | Wait for in-flight handlers without disabling. |
| `local_irq_save()/restore()` | Masks *all* interrupts on the current CPU. Blunt; only for very short critical sections, never as a substitute for per-line control. |

Two deadlocks to know:

- Calling `disable_irq()` from inside that IRQ's own handler deadlocks: it waits for the handler
  that is calling it. Use `disable_irq_nosync()` there.
- `free_irq()` waits for the handler to complete. If you call it while holding a lock the handler
  takes, you deadlock. Drop driver locks before `free_irq()`, and remember that devm teardown calls
  `free_irq()` for you at unbind time.

Before freeing, quiesce the device's own interrupt-enable bits. Otherwise the line can stay
asserted with no handler registered, producing spurious-IRQ messages and eventually a disabled line.

## 9. Probe ordering traps

The moment `devm_request_irq()` returns, the handler can run — including *before* `probe()`
returns, if the line is already asserted (common with level-triggered lines and a device the
bootloader left enabled). Therefore:

1. Allocate and zero the private struct, init spinlocks/mutexes/completions/workqueues, map MMIO,
   enable clocks and regulators, and put the device in a known state **first**.
2. Request the IRQ **last** in `probe()`.
3. If you must register the IRQ early (e.g. the irqchip must exist before children probe), request
   it with `IRQF_NO_AUTOEN` (or `IRQ_NOAUTOEN` on older kernels) and `enable_irq()` when ready.

The mirror-image trap on teardown: with devm, resources are released in reverse order of
acquisition, so an IRQ requested last is freed first — which is what you want. Mixing devm and
manual allocation breaks that ordering and is a common source of use-after-free in handlers.

## 10. Wakeup IRQs and power management

- `device_init_wakeup(dev, true)` marks the device wakeup-capable and creates the sysfs
  `power/wakeup` control.
- In `suspend()`, call `enable_irq_wake(irq)` when `device_may_wakeup(dev)`; call
  `disable_irq_wake(irq)` in `resume()`. These are refcounted and must balance.
- `enable_irq_wake()` ends up in the irqchip's `irq_set_wake` callback; a controller without one
  returns `-ENXIO` unless it sets `IRQCHIP_SKIP_SET_WAKE`.
- `IRQF_NO_SUSPEND` is a different mechanism: it keeps the line *armed during* suspend rather than
  arming it *as a wake source*. Do not use it to implement wakeup.

## 11. Observability: /proc/interrupts, affinity, RT priority

- `/proc/interrupts` — one row per virq: per-CPU counts, the controller name, the hwirq, the flow
  type, and the comma-separated `name` strings of every registered handler. A shared line shows
  several names. A count that never moves means the line is misrouted, the trigger type is wrong,
  or the device never enables its own interrupt.
- `/proc/irq/<virq>/smp_affinity` and `smp_affinity_list` — read/write the CPU mask. Blocked by
  `IRQF_NOBALANCING`, and per-CPU interrupts have no meaningful affinity.
- `/proc/irq/<virq>/effective_affinity` — what the controller actually programmed, which can be a
  single CPU even when the requested mask was wider.
- Threaded handlers appear as `irq/<virq>-<name>` kernel threads in `ps`. They start at a default
  real-time priority (roughly `MAX_USER_RT_PRIO/2`) and can be re-prioritised per thread with
  `chrt`. On **PREEMPT_RT**, nearly every handler is forced-threaded (`IRQF_NO_THREAD` and
  `IRQF_TIMER` opt out), so interrupt latency becomes a scheduling problem: the priority of
  `irq/N-foo` relative to your RT application decides who wins. Hardirq handlers on RT must be
  genuinely tiny, because they still run with interrupts disabled.

---

## 12. Provider side: struct irq_chip

An interrupt controller is a `struct irq_chip` plus an `irq_domain`. The core calls the chip
callbacks with a `struct irq_data *` that carries `irq` (virq), `hwirq`, `chip_data`, and the domain.

| Callback | Role |
|---|---|
| `irq_mask` / `irq_unmask` | Mask/unmask the source in hardware. Mandatory in practice. |
| `irq_ack` | Clear the pending bit. Called unconditionally by `handle_edge_irq()`, so edge controllers must provide it (even if empty). |
| `irq_eoi` | End-of-interrupt, used by `handle_fasteoi_irq()` flows (GIC-style). |
| `irq_enable` / `irq_disable` | Optional; default to `unmask`/`mask`. |
| `irq_set_type` | Program the flow type from `IRQ_TYPE_*`; also pick `handle_edge_irq` vs `handle_level_irq` here if the type is dynamic. |
| `irq_set_wake` | Arm/disarm this line as a wake source. |
| `irq_set_affinity` | SMP routing. |
| `irq_bus_lock` / `irq_bus_sync_unlock` | See below. |
| `ipi_send_single` / `ipi_send_mask` | Send IPIs (GIC and friends). |

**Slow-bus controllers (I2C/SPI GPIO expanders).** `irq_mask`/`irq_unmask` are invoked from the
core with a `raw_spinlock_t` held, so they *cannot* sleep — but reaching the chip requires a bus
transfer that does. The resolution is the bus-lock pair: `irq_bus_lock()` takes a driver mutex,
`irq_mask`/`irq_unmask` only update a shadow cache of the mask register in memory, and
`irq_bus_sync_unlock()` flushes the shadow to hardware over the bus and drops the mutex. Writing
the register directly from `irq_mask` on such a chip is a classic "scheduling while atomic" bug.
Set `IRQCHIP_MASK_ON_SUSPEND` / `IRQCHIP_SKIP_SET_WAKE` in `irq_chip.flags` as appropriate.

## 13. irq_domain: hwirq to virq

| Creator | Mapping | Use when |
|---|---|---|
| `irq_domain_create_linear()` | fixed-size table indexed by hwirq | the default; small, dense hwirq space (hundreds) |
| `irq_domain_create_tree()` | radix tree | hwirq numbers are sparse or very large |
| `irq_domain_create_simple()` | linear + optional pre-mapped legacy range | legacy/first-interrupt-number setups |

Older code uses `irq_domain_add_linear()/_add_tree()/_add_simple()`, which take a
`struct device_node *`; the `_create_` forms take a `struct fwnode_handle *` and are the
firmware-agnostic successors. The `_add_` forms are being phased out — check what your kernel
version still exports rather than assuming.

`struct irq_domain_ops`:

- `.map(d, virq, hwirq)` — called once per new mapping. Do
  `irq_set_chip_and_handler(virq, &my_chip, handle_level_irq /* or handle_edge_irq */)` and
  `irq_set_chip_data(virq, priv)` here. For a nested (threaded) child controller also call
  `irq_set_nested_thread(virq, 1)`.
- `.xlate(...)` — decode a DT interrupt specifier into `hwirq` + type. Use the stock helpers to
  match your `#interrupt-cells`: `irq_domain_xlate_onecell()` (1 cell, hwirq only),
  `irq_domain_xlate_twocell()` (2 cells, hwirq + `IRQ_TYPE_*`),
  `irq_domain_xlate_onetwocell()` (accepts either). Hierarchical domains use
  `.translate`/`.alloc`/`.free` instead.

Runtime helpers: `irq_create_mapping(domain, hwirq)` allocates a descriptor and invokes `.map`;
`irq_find_mapping(domain, hwirq)` looks up an existing virq in the hot path;
`generic_handle_irq(virq)` dispatches from an atomic (chained) parent; `handle_nested_irq(virq)`
dispatches from a threaded parent. Newer code often uses `generic_handle_domain_irq(domain, hwirq)`,
which folds the lookup and dispatch together.

## 14. Chained vs nested-threaded demultiplexing

| | Chained | Nested / threaded |
|---|---|---|
| Parent runs | in hardirq context | in a threaded handler |
| Register with | `irq_set_chained_handler_and_data(parent_virq, demux_fn, priv)` | `devm_request_threaded_irq(parent_virq, NULL, demux_thread, IRQF_ONESHOT, ...)` |
| Child dispatch | `generic_handle_irq()` / `generic_handle_domain_irq()` | `handle_nested_irq()` |
| Child mapping setup | `irq_set_chip_and_handler()` | plus `irq_set_nested_thread(virq, 1)` |
| Children may sleep | no | yes |
| Use for | SoC-internal, MMIO-accessible controllers (GPIO banks, PCIe INTx muxes) | GPIO expanders and PMICs behind I2C/SPI |

A chained demux handler must bracket its work with `chained_irq_enter(chip, desc)` and
`chained_irq_exit(chip, desc)`. These ack/mask the parent appropriately for its flow type (in
particular they deal with the fasteoi case), so omitting them produces either a missed interrupt
or a storm. A chained parent has no `struct irqaction`, so it never appears in `/proc/interrupts`
as a handler and cannot be shared — which is exactly why you do not use `request_irq()` for it.

Decision rule: if reaching the controller's status register is a memory read, chain it. If reaching
it means an I2C or SPI transfer, use a threaded demux with `handle_nested_irq()`.

## 15. Hierarchical domains and MSI

For stacked controllers (GIC → ITS → PCI/MSI, or GIC → wakeup-mux → GPIO), each level is a domain
in a parent/child stack created with `irq_domain_create_hierarchy()`. A single virq then has one
`irq_data` per level, chained through `irq_data->parent_data`; `.alloc`/`.free`/`.translate`
replace `.map`/`.xlate`, and a chip callback forwards to the parent with helpers such as
`irq_chip_mask_parent()`, `irq_chip_unmask_parent()`, `irq_chip_eoi_parent()` and
`irq_chip_set_affinity_parent()`. MSI/MSI-X is the main consumer: the PCI MSI domain allocates
descriptors in the parent (ITS/remapping unit), which programs the message address/data the device
writes to raise the interrupt. Consumers do not see this — `pci_alloc_irq_vectors()` plus
`pci_irq_vector()` yields an ordinary virq that `request_irq()` accepts. Platform MSI uses
`platform_msi_domain_alloc_irqs()`.

## 16. Shortcuts: regmap-irq and genirq generic chip

**regmap-irq** — for a typical I2C/SPI chip with status/mask registers, do not hand-write an
irqchip. Describe the registers in a `struct regmap_irq_chip` (status/mask/ack base addresses,
per-interrupt bit masks in a `regmap_irq[]` array, `init_ack_masked`, `ack_invert`, `use_ack`,
`irq_drv_data`), then call `devm_regmap_add_irq_chip(dev, regmap, parent_irq, irq_flags, irq_base,
chip, &data)`. The framework provides the threaded demux handler, the shadow mask cache, the
bus-lock pair and the domain. Children get their virq from `regmap_irq_get_virq(data, offset)`, or
the domain from `regmap_irq_get_domain()`. Typically requested with `IRQF_ONESHOT`. Field names and
the handling of multi-register banks have churned across 5.x/6.x (`num_regs`, `sub_reg_offsets`,
`mask_base` semantics) — check the `struct regmap_irq_chip` definition in your kernel tree.

**genirq generic chip** — for a simple MMIO controller whose mask/ack/enable are plain bit
operations on a few registers, `irq_alloc_domain_generic_chips()` plus
`irq_get_domain_generic_chip()` builds the domain and chip for you; wire the callbacks to the
prewritten `irq_gc_mask_set_bit`, `irq_gc_mask_clr_bit`, `irq_gc_ack_set_bit`, `irq_gc_unmask_enable_reg`
etc. instead of writing accessors by hand.

## 17. Device Tree bindings

Controller node:

```dts
gpio_expander: gpio@20 {
        compatible = "vendor,expander";
        reg = <0x20>;
        interrupt-controller;
        #interrupt-cells = <2>;          /* hwirq, IRQ_TYPE_* */
        interrupt-parent = <&gpio3>;
        interrupts = <7 IRQ_TYPE_LEVEL_LOW>;
};
```

Consumer node:

```dts
sensor@48 {
        compatible = "vendor,sensor";
        reg = <0x48>;
        interrupts-extended = <&gpio_expander 4 IRQ_TYPE_EDGE_FALLING>;
        interrupt-names = "data-ready";
};
```

- `interrupt-controller` marks a node as a controller; `#interrupt-cells` fixes the specifier width
  and must match the domain's `.xlate`.
- `interrupt-parent` is inherited down the tree; `interrupts` then uses that parent. Prefer
  `interrupts-extended`, which names the parent per entry and is the only way to express interrupts
  from two different controllers on one device. Do not use `interrupts` and `interrupts-extended`
  on the same node.
- `interrupt-names` lets a driver use `platform_get_irq_byname()` instead of index arithmetic.
- Type cells (`<dt-bindings/interrupt-controller/irq.h>`): `IRQ_TYPE_NONE` 0,
  `IRQ_TYPE_EDGE_RISING` 1, `IRQ_TYPE_EDGE_FALLING` 2, `IRQ_TYPE_EDGE_BOTH` 3,
  `IRQ_TYPE_LEVEL_HIGH` 4, `IRQ_TYPE_LEVEL_LOW` 8. ARM GIC uses three cells
  (`GIC_SPI`/`GIC_PPI`, number, flags) where the SPI number is the GIC ID minus 32.
- Level-triggered is the safer default for shared lines: the line stays asserted until every device
  is serviced, so no event is lost. Edge-triggered lines can lose an event when a second device
  asserts while the line is already active — there is no new edge.

## 18. Per-CPU interrupts, SGIs, IPIs

The ARM GIC splits its ID space: 0–15 are **SGIs** (software-generated, banked per CPU), 16–31 are
**PPIs** (private peripheral interrupts, e.g. the per-CPU architected timer), 32–1019 are **SPIs**
(shared peripheral interrupts — the ordinary device interrupts, unrelated to the SPI bus). The
distributor prioritises and routes; the per-CPU interface handles masking and preemption for its
core. Some controller registers are banked per CPU, so a core only sees its own configuration.

Per-CPU lines are requested with `request_percpu_irq()` and a `void __percpu *` cookie, then armed
on each CPU with `enable_percpu_irq()` (usually from a CPU hotplug callback). They have no
meaningful `smp_affinity`.

Linux uses SGIs as **IPIs** for rescheduling, cross-CPU function calls (`smp_call_function()`),
timer broadcast to idle CPUs, CPU stop on panic, wakeup of secondaries, and `irq_work` (running a
callback in hardirq context when no hardware interrupt is available). They show up as the `IPI*`
rows at the bottom of `/proc/interrupts`; a large and growing `Rescheduling interrupts` count is
normal scheduler load balancing, not a fault.

## 19. Pitfalls

- Treating a DT `interrupts` cell value as the Linux IRQ number. It is a hwirq inside one domain.
- `handler == NULL` without `IRQF_ONESHOT`: the request fails outright.
- Your own primary handler on a level line that neither acks the device nor sets `IRQF_ONESHOT`:
  the line re-asserts instantly and the CPU never leaves the handler.
- Passing an `IRQF_TRIGGER_*` that contradicts the DT type. Pass `0` and let DT decide.
- Returning `IRQ_HANDLED` unconditionally on a shared line — it masks a genuinely stuck line and
  starves the other devices' handlers.
- Writing an expander's mask register directly from `irq_mask()` instead of shadowing it and
  flushing in `irq_bus_sync_unlock()`.
- Forgetting `chained_irq_enter()`/`chained_irq_exit()` in a chained demux handler.
- `disable_irq()` from within its own handler, or `free_irq()` while holding a lock the handler takes.
- Requesting the IRQ before the data it touches is initialised.
- Regmap-over-I2C reads from a hardirq handler.
- Unbalanced `enable_irq()`/`disable_irq()` or `enable_irq_wake()`/`disable_irq_wake()` — both are refcounted.
- Assuming one interrupt per hardware event; always drain the status/FIFO in a loop.

Sources: Linux Device Driver Development, ch 3 (kernel core helpers: interrupts) and ch 13 (the kernel IRQ framework); Mastering Linux Device Driver Development, ch 1 (Linux kernel interrupt management).
