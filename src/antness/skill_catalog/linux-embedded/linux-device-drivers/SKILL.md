---
name: linux-device-drivers
description: >-
  Write, review, debug and port Linux kernel device drivers for embedded SoCs (ARM/ARM64,
  i.MX, TI AMx, Rockchip, STM32MP, Qualcomm, RISC-V). Use when the task involves kernel
  modules, Kbuild/Kconfig, out-of-tree builds, probe/remove, platform/I2C/SPI/PCI drivers,
  device tree bindings and of_*/fwnode/device_property APIs, regmap, MFD/syscon, the common
  clock framework, pinctrl and gpiod, IRQs (request_threaded_irq, irq domains, chained
  handlers), DMA (dma-mapping, dmaengine), char devices and ioctl ABIs, IIO, input, ALSA SoC,
  V4L2/media controller, NVMEM, watchdog, runtime and system PM, or kernel debugging —
  dmesg oopses, "Unable to handle kernel NULL pointer dereference", -EPROBE_DEFER, driver
  never probes, scheduling while atomic, KASAN, lockdep, ftrace, dynamic debug. Also covers
  modernising dated driver code (i2c probe signature, platform remove returning void, legacy
  integer GPIO, setup_timer, pci_enable_msi).
track: linux-embedded
---

# Linux device drivers for embedded SoCs

A driver is a lifecycle, not a program. Almost everything that goes wrong in kernel driver
work is an ordering or context problem: a resource acquired before the thing it depends on,
an interrupt that fires before probe finished, a sleeping call in atomic context, a teardown
that runs in the wrong order, a buffer touched while the device owns it. The senior
engineer's mental model is therefore:

- **The driver core owns the lifecycle.** You write `probe` and `remove`; the core decides
  when. Your job is to acquire resources in dependency order, tolerate resources not being
  ready (`-EPROBE_DEFER`), and unwind exactly in reverse.
- **Hardware description lives in the device tree, policy in the driver, mechanism in a
  subsystem.** If your driver contains board-specific constants, they are in the wrong file.
  If it exposes a bespoke ioctl ABI for a sensor, it is in the wrong subsystem.
- **Context determines the API.** Hard IRQ, softirq/tasklet, threaded IRQ, process context
  and `*_noirq` PM callbacks each permit a different set of calls. Most crash reports are
  this rule being broken.
- **Reuse the framework.** The kernel already has regmap, gpiod, dmaengine, regmap-irq,
  iio, vb2, dmaengine-pcm. Hand-rolled equivalents are the reviewable defect.
- **Upstream style is the quality bar**, even for code that will never be submitted: it is
  what makes the driver survive the next kernel rebase.

Read the relevant file in `references/` before writing or reviewing code in that subsystem —
the per-subsystem traps are specific and this router deliberately does not repeat them.

## Workflow

### Writing a new driver
1. **Find the subsystem first.** Sensor → IIO; button/touch → input; audio → ASoC; camera →
   V4L2; register map on I2C/SPI → regmap (+ MFD if multi-function); clock/pin/GPIO provider
   → the matching framework. A new char device with a custom ioctl ABI is a last resort — it
   is a permanent ABI commitment.
2. **Check whether a generic driver already covers it** (`gpio-keys`, `spidev`-style generic
   nodes, `simple-audio-card`, `at24`, `gpio-wdt`, `syscon`). A device tree node is cheaper
   than a driver.
3. **Write the binding before the code.** A YAML schema in
   `Documentation/devicetree/bindings/`, validated with `make dt_binding_check` and
   `make dtbs_check`. The binding is ABI; the driver is not.
4. **Skeleton**: `module_*_driver()`, `of_match_table` + `MODULE_DEVICE_TABLE(of, ...)`,
   `probe`/`remove`, private struct allocated with `devm_kzalloc()`.
5. **Acquire resources in dependency order** in probe: regulators → clocks → resets → pinctrl
   (usually automatic) → memory/regmap → GPIOs → **IRQ last**. Register with the subsystem
   as the final step.
6. **Build out of tree first** for iteration speed, then move in-tree with a Kconfig entry.
7. **Test the unbind path** (`echo dev > /sys/bus/.../unbind`), not just load/unload — it is
   where leaks and use-after-free live.
8. Run `checkpatch.pl --strict` and the relevant compliance tool (`v4l2-compliance`,
   `iio` ABI checks) before calling it done.

### Debugging an existing driver
Start from the symptom, not the code. The triage table in `references/debugging.md` maps
symptoms to first moves. The three highest-yield checks on an embedded board:
`/sys/kernel/debug/devices_deferred`, `/sys/kernel/debug/clk/clk_summary`, and the pinctrl
debugfs files — "my peripheral is silent" is usually an unmuxed pad or a gated clock, not a
driver logic error.

### Reviewing
Walk the probe path top to bottom asking "what happens if this fails?", then walk remove
bottom to top asking "is this the exact mirror?". Then check every callback for its execution
context. The checklist below is the short form.

### Porting / modernising
Books, vendor BSPs and Stack Overflow answers are full of pre-5.x APIs. See
[Modern-API hazards](#modern-api-hazards). When a vendor BSP will not build on a newer
kernel, the fix is almost always one of those table rows — not a rewrite.

## Decision rules

| If | Choose | Because |
|---|---|---|
| Register access over I2C/SPI/MMIO | regmap | Caching, endianness, debugfs dumps, bus-agnostic chip logic, regmap-irq for free |
| Chip with several unrelated functions | MFD parent + `mfd_cell` children | Each function lands in its own subsystem instead of one monolith |
| Shared SoC control registers poked by two drivers | syscon | Two independent `ioremap()`s of the same block is a race by construction |
| Work must sleep (I2C, mutex, allocation) | threaded IRQ or workqueue | Hard IRQ context forbids sleeping |
| Work is short and register-only | hard IRQ handler | A thread switch costs more than the work |
| New deferred work | workqueue or threaded IRQ, not tasklet | Tasklets are on the way out |
| Lock held across a sleeping call | mutex | Spinlocks forbid sleeping (and become sleeping locks under PREEMPT_RT) |
| Lock shared with a hard IRQ handler | `spin_lock_irqsave()` | Otherwise the handler deadlocks against the holder |
| Mostly-read data, rare updates | RCU | No reader-side cost |
| Buffer handed to a DMA engine | `dma_alloc_coherent()` / `dma_map_single()` on a `kmalloc`ed buffer | Stack, `vmalloc` and struct-embedded buffers are not DMA-safe |
| Descriptor ring (periodic, audio-style) | `dmaengine_prep_dma_cyclic()` | No per-period re-arming |
| Resource lifetime == device lifetime | `devm_*` | Removes the unwind ladder, and the error paths are where bugs hide |
| Resource must outlive the device, or needs ordered teardown | manual alloc, or `devm_add_action_or_reset()` | devres frees in reverse registration order, which may not be the order you need |
| GPIO line in a new driver | `gpiod_*` descriptor API | The integer API is deprecated and ignores DT polarity |
| GPIO behind an I2C/SPI expander | `gpiod_*_cansleep()` | The non-cansleep variants warn or BUG on such chips |
| Reading a DT property in a new driver | `device_property_*` / `fwnode_*` | Same code works for DT and ACPI |
| A resource is not ready yet in probe | return `-EPROBE_DEFER` via `dev_err_probe()` | The core retries; swallowing it gives a half-initialised device |
| Exposing driver internals | debugfs | sysfs is ABI you must support forever |
| Exposing a stable value to userspace | sysfs attribute group via `.dev_groups` | `device_create_file()` in probe races with the udev `KOBJ_ADD` event |
| Polling a hardware status bit | `readl_poll_timeout()` / `regmap_read_poll_timeout()` | Hand-rolled loops forget the timeout |
| Short wait < ~10 ms in process context | `usleep_range()` | `msleep()` rounds up to the timer tick; `udelay()` burns the CPU |

## Pitfalls

**Probe and lifecycle**
- Requesting the IRQ before the state it touches is initialised. An interrupt can fire on the
  very next instruction — especially on a shared line or a level-triggered line left asserted
  by the bootloader. Request the IRQ last, or request it disabled (`IRQ_NOAUTOEN`).
- Swallowing `-EPROBE_DEFER` (e.g. `if (IS_ERR(clk)) clk = NULL;`). The device then runs
  without its clock instead of being retried. Propagate it; `dev_err_probe()` logs it quietly.
- Mixing `devm_` and manual allocation for related objects, then freeing manually — devres
  frees again at unbind. Pick one model per object.
- `devm_` memory handed to something that outlives the device (a kthread, a timer, another
  subsystem's cached pointer) — a use-after-free the moment the device unbinds.
- Teardown that is not the mirror of setup: releasing the region before `cdev_del()`,
  destroying the class before the devices, freeing the workqueue while work is still queued.
- `cancel_work_sync()` / `del_timer_sync()` / `dmaengine_terminate_sync()` omitted, so a
  callback runs against freed memory after remove.
- Assuming probe order. Anything that depends on another driver must handle deferral.

**Context and concurrency**
- Sleeping in atomic context: `regmap` over I2C from a hard IRQ handler, `clk_prepare_enable()`
  under a spinlock, `GFP_KERNEL` in an interrupt, `copy_to_user()` while holding a spinlock.
  `CONFIG_DEBUG_ATOMIC_SLEEP` catches these; without it they are silent until they are not.
- `spin_lock()` instead of `spin_lock_irqsave()` on a lock an interrupt handler also takes.
- `disable_irq()` from inside that IRQ's own handler — it waits for the handler to finish.
- `free_irq()` while holding a lock the handler takes — `free_irq()` waits for the handler.
- Forgetting that a `spi_async`/dmaengine completion callback runs in atomic context.
- Under PREEMPT_RT, spinlocks sleep and threaded IRQs are the norm; code that assumed
  otherwise breaks. Say so explicitly if the target is an RT kernel.

**Hardware access**
- Dereferencing an `ioremap()`ed pointer directly instead of `readl()`/`writel()`. The
  compiler is entitled to reorder, merge or elide the access.
- `readl_relaxed()` where the ordering guarantee was actually needed (before a doorbell write,
  after a DMA completion flag).
- Touching registers of a runtime-suspended device: an external abort or 0xFFFFFFFF reads.
- Posted writes: `writel()` returns before the device sees it. Read back when you must know.
- DMA from a buffer on the stack, in `vmalloc` space, or sharing a cacheline with other data.
- Touching a streaming-mapped buffer between `dma_map_*()` and `dma_unmap_*()` without the
  `dma_sync_*` ownership calls.
- `pci_set_master()` forgotten — DMA silently does nothing.

**Device tree and bindings**
- Inventing properties instead of reusing standard ones (`clocks`, `resets`, `dmas`,
  `nvmem-cells`, `*-gpios`, `pinctrl-*`).
- Encoding board wiring in the driver instead of DT, with the orientation/polarity/offset
  then differing per board.
- Legacy integer GPIO mixed with gpiod on the same line, so DT `GPIO_ACTIVE_LOW` is applied
  once, twice, or not at all.
- Binding changed incompatibly after shipping. DT is ABI; old DTBs must keep working.

**Error handling and logging**
- `printk`/`pr_err` where `dev_err` would have identified the instance.
- Error paths that log and continue, leaving the device half-configured.
- `%p` expected to print an address (hashed since 4.15) — use `%pe` for error pointers,
  `%pOF` for DT nodes.
- `IS_ERR` vs `NULL` confusion: `devm_clk_get_optional()` returns `NULL` for "absent",
  `ERR_PTR` for "failed". Checking the wrong one hides real failures.

## Modern-API hazards

Books, vendor BSPs and most online examples predate these. Check the kernel version of the
tree you are building against before copying any of them; where a version is given it is the
commonly cited one and worth verifying for your tree.

| Old form (common in older material) | Current form |
|---|---|
| `i2c_driver.probe(client, id)`, then `probe_new(client)` | Single-argument `probe(client)` (converted in 6.3; `probe_new` removed in ~6.6) |
| `i2c_driver.remove` returning `int` | returns `void` (~5.18) |
| `i2c_new_device()`, `i2c_new_dummy()` | `i2c_new_client_device()`, `i2c_new_dummy_device()` |
| `platform_driver.remove` returning `int`; the `remove_new` transition | `remove` returns `void` in current kernels (6.11-era completion); match your tree |
| `<linux/gpio.h>` integer API: `gpio_request`, `gpio_set_value`, `of_get_named_gpio` | `<linux/gpio/consumer.h>` descriptor API: `devm_gpiod_get*`, `gpiod_set_value*` |
| `/sys/class/gpio` from userspace | `/dev/gpiochipN` + libgpiod (and v1→v2 API break in libgpiod itself) |
| `of_property_read_*` only | `device_property_*` / `fwnode_property_*` for firmware-agnostic code |
| `setup_timer()` with a `data` argument | `timer_setup()` + `from_timer()` |
| `tasklet_init()` with `data` | `tasklet_setup()`; better still, a threaded IRQ or workqueue |
| `strlcpy()` | `strscpy()` |
| `ioremap_nocache()` | `ioremap()` (already uncached) |
| manual `devm_ioremap_resource(dev, platform_get_resource(...))` | `devm_platform_ioremap_resource()` |
| `pci_enable_msi()` / `pci_enable_msix_range()` | `pci_alloc_irq_vectors()`; `PCI_IRQ_LEGACY` renamed `PCI_IRQ_INTX` |
| `pci_alloc_consistent()` / `pci_map_single()` | `dma_alloc_coherent()` / `dma_map_single()` |
| `dma_request_slave_channel()` | `dma_request_chan()` |
| `pm_runtime_get_sync()` without fixing the error-path count | `pm_runtime_resume_and_get()` |
| `SET_SYSTEM_SLEEP_PM_OPS()` + `__maybe_unused` | `SYSTEM_SLEEP_PM_OPS()` / `DEFINE_SIMPLE_DEV_PM_OPS()` + `pm_ptr()` |
| `sprintf()` in a sysfs `show()` | `sysfs_emit()` |
| `class_create(THIS_MODULE, name)` | `class_create(name)` (owner argument dropped in 6.4) |
| `input_polled_dev` / `input_allocate_polled_device()` | `input_setup_polling()` on a plain `input_dev` (old API removed) |
| ASoC `SND_SOC_DAIFMT_CBM_CFM` (master/slave) | `SND_SOC_DAIFMT_CBP_CFP` (provider/consumer) |
| ASoC `digital_mute()`, `cpu_dai_name` strings | `mute_stream()`, `SND_SOC_DAILINK_DEFS`/`_REG` |
| `v4l2_async_notifier_*` | `v4l2_async_nf_*` |
| `.txt` device tree bindings | YAML schemas + `make dt_binding_check` / `dtbs_check` |

If you cannot confirm when something changed, say so and tell the user to verify against
their kernel version rather than asserting a release number.

## Review checklist

- [ ] Resources acquired in dependency order; IRQ requested last or with auto-enable off.
- [ ] Every probe error path unwinds correctly (or everything is `devm_`, consistently).
- [ ] `-EPROBE_DEFER` propagated, logged with `dev_err_probe()`.
- [ ] `remove` is the exact mirror of `probe`; all async work cancelled synchronously.
- [ ] No `devm_` memory escaping the device lifetime.
- [ ] Every callback audited for execution context; no sleeping call in atomic context.
- [ ] Locks: right type, right irq variant, consistent ordering, documented what each protects.
- [ ] All MMIO through `readl`/`writel` (or regmap); barriers where ordering matters.
- [ ] DMA buffers allocated DMA-safely; mapping direction and sync calls correct;
      `dma_mapping_error()` checked.
- [ ] Hardware description in DT, with a YAML binding that passes `dt_binding_check`;
      no board constants in the driver.
- [ ] `of_match_table` + `MODULE_DEVICE_TABLE` present so the module auto-loads.
- [ ] Uses the right subsystem; no new ad-hoc ioctl ABI without a hard justification.
- [ ] Any new userspace ABI (sysfs, ioctl, DT property) is documented and
      forward-compatible; fixed-width types and explicit padding in ioctl structs.
- [ ] Logging uses `dev_*`, no leftover debug `printk`, debug output behind `dev_dbg`.
- [ ] PM: runtime PM counters balanced, system sleep callbacks present if the device needs
      them, no register access while suspended.
- [ ] Builds clean with `W=1`; `checkpatch.pl --strict` clean; `sparse` (`C=1`) clean for
      `__iomem`/`__user` annotation errors.
- [ ] Tested unbind/rebind, not just insmod/rmmod.
- [ ] Subsystem compliance tool run where one exists (e.g. `v4l2-compliance`).

## Reference map

| File | Read it when |
|---|---|
| `references/modules-and-build.md` | Kconfig/Kbuild, cross-compiling, out-of-tree vs in-tree, module params, symbol exports, autoloading, error-handling and logging idioms, checkpatch/upstream hygiene |
| `references/kernel-core-helpers-and-locking.md` | Choosing a lock, spinlock irq variants, RCU, wait queues, completions, delays, timers/hrtimers, workqueues, tasklets, kthreads, PREEMPT_RT implications |
| `references/char-devices.md` | `/dev` nodes, `cdev` vs misc device, `file_operations`, copy_to/from_user, poll, designing an ioctl ABI you will not regret |
| `references/device-model-and-devicetree.md` | DT syntax, bindings and YAML schemas, compatible/status/phandles, `of_*` vs `device_property_*`, bus/device/driver matching, deferred probe, kobject/sysfs attributes |
| `references/platform-devices.md` | Platform driver matching and lifecycle, resources, device instantiation, and probe/remove behavior |
| `references/i2c-client-drivers.md` | I2C client/controller roles, transfer APIs, SMBus, address declaration, and bus-specific pitfalls |
| `references/spi-client-drivers.md` | SPI roles, modes, transfer/message model, asynchronous submissions, and DMA-safe buffers |
| `references/memory-and-dma.md` | kmalloc vs vmalloc, GFP flags, devres, `ioremap` and MMIO accessors, barriers, coherent vs streaming DMA, dmaengine, mapping memory to userspace |
| `references/regmap-mfd-syscon.md` | `regmap_config` fields, volatile/precious, caching and suspend/resume, regmap-irq, MFD cells, syscon and simple-mfd |
| `references/irq-framework.md` | `request_threaded_irq`, IRQF flags, IRQF_ONESHOT, shared lines, writing an irqchip, irq domains, chained vs nested handlers, per-CPU IRQs |
| `references/pinctrl-and-pinmux.md` | Pin muxing, pad configuration, pinctrl states and consumers, device tree representation, and pinctrl debugging |
| `references/gpio-consumer-api.md` | Descriptor-based GPIO consumers, polarity, sleepable lines, GPIO-to-IRQ, deprecated integer API, and libgpiod |
| `references/gpio-controller-drivers.md` | `gpio_chip` providers, `gpio_irq_chip`, controller bindings, GPIO hogs, and provider pitfalls |
| `references/clocks-ccf.md` | `clk_prepare` vs `clk_enable`, rate propagation surprises, `assigned-clock-*`, writing a clock provider, `clk_summary`, `clk_disable_unused` |
| `references/iio.md` | ADC/DAC/sensor drivers, channel specs and scan types, scale/offset ABI, triggered buffers, IIO events, libiio and in-kernel consumers |
| `references/input.md` | Keys, touchscreens, `input_sync()`, multi-touch protocol B, polled input devices, reusing `gpio-keys`/`adc-keys`, evdev |
| `references/alsa-soc.md` | Codec/platform/machine drivers, DAI formats and clock provider/consumer, kcontrols and TLV, DAPM graphs, dmaengine PCM, simple-audio-card, debugging silence |
| `references/v4l2-media.md` | Capture bridge drivers, videobuf2 contracts, sub-devices, V4L2 async and DT graph endpoints, media controller and `media-ctl`, the userspace capture loop, `v4l2-compliance` |
| `references/power-management.md` | Runtime PM counters and the probe/remove recipe, autosuspend, system sleep phases, `dev_pm_ops` macros, wakeup sources vs `IRQF_NO_SUSPEND`, PM debugging |
| `references/pci.md` | PCIe endpoint drivers, BARs, `pci_set_master`, MSI/MSI-X, PCI DMA, and embedded host-bridge/link-training bring-up |
| `references/nvmem-watchdog.md` | eFuse/EEPROM cells and MAC/calibration data; watchdog drivers, timeout emulation, nowayout, taking over a bootloader-started watchdog, `bootstatus` |
| `references/debugging.md` | Any "it does not work" question: symptom triage table, dynamic debug, debugfs trees, oops decoding, debug Kconfig, ftrace, pstore/ramoops, kgdb |

## Sources

Distilled from *Linux Device Driver Development* (all chapters: kernel development setup,
module basics, core helpers, char devices, device tree, device/driver model, platform
devices, I2C, SPI, memory allocation, DMA, regmap, IRQ framework, Linux device model, IIO,
pinctrl/GPIO, input) and *Mastering Linux Device Driver Development* (all chapters: kernel
concepts and interrupt management, regmap, MFD/syscon, common clock framework, ALSA SoC
codec/platform/machine drivers, V4L2 and media controller, V4L2 from userspace, power
management, PCI, NVMEM, watchdog, kernel debugging), combined with current upstream kernel
practice. Where the books predate an API change, the current form is given above and the
older spelling is flagged. The IIO, input, CCF, ASoC, V4L2, power management, PCI,
NVMEM/watchdog, and debugging references are explicitly labelled as original domain-knowledge
syntheses rather than direct summaries of their cited chapters.
