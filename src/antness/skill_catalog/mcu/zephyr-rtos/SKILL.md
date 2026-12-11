---
name: zephyr-rtos
description: >-
  Expert guidance for building applications, drivers and board ports on Zephyr RTOS. Use when
  working with west workspaces and west.yml manifests, prj.conf / Kconfig symbols (CONFIG_*),
  devicetree sources and overlays (.dts, .dtsi, .overlay, bindings YAML), DT macros
  (DT_NODELABEL, DT_ALIAS, DT_PROP, DT_CHILD, GPIO_DT_SPEC_GET, DEVICE_DT_GET,
  DEVICE_DT_INST_DEFINE, DT_DRV_COMPAT), the device driver model, SYS_INIT and init levels,
  threads and kernel services (k_thread, k_sem, k_mutex, k_msgq, k_fifo, k_work, k_timer,
  k_poll), subsystems (logging, shell, zbus, settings, sensors, tracing), CONFIG_USERSPACE
  memory domains and syscalls, sysbuild/MCUboot, or board porting (board.yml, _defconfig,
  board.cmake, runners). Also use for errors such as "devicetree node not found",
  "undefined reference to __device_dts_ord", "MPU FAULT", "device not ready",
  "No such file or directory: zephyr/devicetree_generated.h", or when debugging why a
  CONFIG_ symbol or overlay "does nothing".
track: mcu
---

# Zephyr RTOS

Zephyr is not "an RTOS with a HAL on the side" — it is a build-time-configured platform. Almost
every meaningful decision (which drivers exist, which pins they use, which subsystems are linked,
what a thread's stack size is) is resolved before the compiler runs, by three cooperating systems:

| System | Answers | Inputs | Output |
|---|---|---|---|
| **west** | which repositories make up this project | `west.yml` | a populated workspace |
| **Kconfig** | which *software* is compiled in | `*_defconfig`, `prj.conf`, fragments | `.config`, `autoconf.h` |
| **Devicetree** | what *hardware* exists and how it is wired | `.dts`, `.dtsi`, `.overlay`, bindings | `zephyr.dts`, `devicetree_generated.h` |

The single most useful mental model: **Kconfig enables software, devicetree describes hardware,
west fetches code, CMake glues them.** Most confusing Zephyr failures are a role violation —
trying to configure a pin with Kconfig, trying to enable a subsystem from an overlay, or expecting
a runtime API to change something that was frozen at link time.

Second model: a driver is bound to a devicetree node at build time. A node with
`status = "okay"` and a `compatible` that some enabled driver claims produces a
`struct device` instance. No enabled driver, or `status = "disabled"`, and the instance
silently does not exist — which is why `DEVICE_DT_GET` on it fails to *link* rather than
returning NULL.

**Version note.** The reference material targets **Zephyr v4.4.x** with the Zephyr SDK 1.x.
Zephyr moves fast and renames things. Where a form changed recently it is flagged inline; when
you are unsure, check `docs.zephyrproject.org/<your-version>/` and the generated files in
`build/zephyr/` rather than trusting memory. Say "verify against your Zephyr version" instead of
guessing.

## Workflow

### Starting a new application
1. **Choose the topology first.** Application-centric (the app repo owns `west.yml`, Zephyr and
   modules land under `deps/`) is the right default for a product. See
   `references/west-and-project-structure.md`.
2. Create the canonical layout: `CMakeLists.txt`, `prj.conf`, `src/`, plus `boards/` for
   per-board overlays and conf fragments. Keep the app *outside* the Zephyr tree.
3. Build for a real board early (`west build -b <board> -p always`), even before writing logic —
   it validates toolchain, manifest and board support in one step.
4. Add hardware in devicetree (overlay), then enable its subsystem in Kconfig
   (`CONFIG_GPIO=y`, `CONFIG_ADC=y`, …). Both halves are required; one alone is a no-op.
5. Write application code against *subsystem APIs* (`gpio_pin_toggle_dt`, `adc_read`,
   `sensor_sample_fetch`) and *devicetree accessors* (`DT_ALIAS`, `GPIO_DT_SPEC_GET`), never
   vendor HAL calls or hardcoded addresses.

### Debugging "my change did nothing"
Work backwards through the pipeline; each stage has a generated artifact you can read:
1. `build/zephyr/.config` — did the symbol actually get set? (`# CONFIG_X is not set` means an
   unmet dependency silently dropped it.)
2. `build/zephyr/zephyr.dts` — is the node present, `status = "okay"`, with the property you set?
3. `build/zephyr/include/generated/zephyr/devicetree_generated.h` — is the macro there?
4. `west build -t initlevels` — is the driver/`SYS_INIT` running, and in what order?
5. Only then suspect your C code.
   Always re-check with a **pristine build** (`-p always`); stale CMake/Kconfig caches cause a
   large share of "it didn't take effect" reports. Details in
   `references/debugging-and-troubleshooting.md`.

### Writing a driver
Define `DT_DRV_COMPAT`, write the API struct, instantiate per-node with
`DT_INST_FOREACH_STATUS_OKAY(...)` + `DEVICE_DT_INST_DEFINE`, pick an init level/priority that
is *after* the things you depend on (buses, clocks, pinctrl), and never assume init order —
express it. See `references/driver-model.md`.

### Porting a board
Describe the hardware in `.dts`, declare the board in `board.yml` (hardware model v2, Zephyr
≥ 3.7), set the minimum viable `_defconfig`, wire runners in `board.cmake`, then prove it with
`samples/hello_world`, `samples/basic/blinky` and `tests/kernel/`.
See `references/board-porting.md`.

## Decision rules

| If you need to… | Use | Because |
|---|---|---|
| Enable a subsystem/driver class | Kconfig (`CONFIG_I2C=y`) | software presence is a Kconfig concern |
| Describe a pin, address, IRQ, bus speed | devicetree | hardware description is DT's job |
| Change a setting only on one board | `boards/<board>.conf` + `boards/<board>.overlay` | auto-detected by board name, keeps `prj.conf` portable |
| Group an optional feature set | a `.conf` fragment + `EXTRA_CONF_FILE` | keeps `prj.conf` readable; variants stay explicit |
| Refer to a peripheral from app code | `DT_ALIAS(...)` | aliases are the portability seam; node labels are board-specific |
| Refer to a standard system resource (console, flash, entropy, SRAM) | `/chosen` | reserved for well-known subsystem bindings |
| Get a device handle | `DEVICE_DT_GET(node)` + `device_is_ready()` | compile-time, no string lookup; `device_get_binding()` is legacy and depends on removed `label` properties |
| Pass fixed-size records between threads | `k_msgq` | kernel owns the storage; bounded, no allocation |
| Pass variable-size/large items | `k_fifo` with a reserved first word | pointer handoff, no copy — but you own allocation |
| Signal "something happened" | `k_sem` (count) or `k_event` (bitmask) | semaphores count occurrences; events express "any/all of these" |
| Protect shared data between threads | `k_mutex` | has priority inheritance; a semaphore does not |
| Wait on several sources at once | `k_poll` | avoids one-thread-per-source and busy polling |
| Move work out of an ISR | `k_work_submit` (system WQ) or a dedicated WQ | ISRs must be short; workqueues run in thread context |
| Run periodic work with hard-ish timing | `k_timer` + work item | timer handler runs in ISR context — defer the real work |
| Run code before `main()` | `SYS_INIT(fn, LEVEL, prio)` | ordered, linker-driven; `APPLICATION` level for app code |
| Isolate untrusted/buggy components | `CONFIG_USERSPACE` + memory domains | MPU/MMU-enforced; see `references/user-mode.md` |
| Add a bootloader / multi-image build | sysbuild (`west build --sysbuild`) | the supported way to build MCUboot + app together |

**Thread priority rule:** lower number = higher priority. Negative values are *cooperative*
(never preempted until they block or yield); zero and positive are *preemptive*. Use cooperative
only for short, genuinely indivisible sequences — a cooperative thread that loops without
blocking starves the whole system.

## Pitfalls

**Build / configuration**

- *Editing `.config` or using menuconfig and expecting it to stick.* Interactive tools write
  `build/zephyr/.config` only. A pristine rebuild discards it. Persist in `prj.conf`,
  `boards/<board>.conf` or a fragment. Use menuconfig's "save minimal config" (`D`) to see
  exactly which symbols differ from defaults, and copy only those.
- *`set(EXTRA_CONF_FILE ...)` after `find_package(Zephyr ...)`.* Zephyr reads these variables
  during `find_package`. Set them **before** it, or they are silently ignored — no warning.
  Same for `EXTRA_DTC_OVERLAY_FILE`, `EXTRA_ZEPHYR_MODULES`, `BOARD`, `SHIELD`.
- *A `CONFIG_` symbol you set shows as "not set".* Kconfig dropped it because a dependency is
  unmet. Setting a symbol does not pull in its dependencies. Find it in menuconfig and read the
  "Depends on" line; `prj.conf` cannot force a symbol whose `depends on` is false.
- *Assuming `prj.conf` always wins.* The merge order is board `_defconfig` → `prj.conf` →
  `boards/<board>.conf` → extra fragments; later overrides earlier, **but** `select`/`depends on`
  can still force a different final value. `.config` is the only truth.
- *Adding an application `Kconfig` file without `source "Kconfig.zephyr"`.* The app `Kconfig`
  replaces the tree root; omit that line and the entire Zephyr configuration disappears.
- *Forgetting a pristine build after adding a new `Kconfig`, binding, overlay, or module.*
  New files are discovered at CMake configure time, not at compile time.

**Devicetree**

- *Overlay "has no effect".* Four usual causes: the file is not where Zephyr looks
  (`boards/<board>.overlay` must match the **board target name exactly**), `app.overlay` is being
  shadowed (when a matching `boards/<board>.overlay` exists it takes precedence), you redefined a
  node from the root instead of extending it via `&label`, or you didn't rebuild pristine. The
  build log prints every overlay it found — read it.
- *Writing a property name that isn't in the binding.* The build fails — that's the binding doing
  its job. Conversely, a typo'd *node label* in `&foo { }` fails with a confusing phandle error.
- *Property name translation.* In C, `-` and `@` become `_`: `vref-mv` → `DT_PROP(n, vref_mv)`,
  `channel@3` → `DT_CHILD(n, channel_3)`, and vendor prefixes keep the comma→underscore rule
  (`zephyr,resolution` → `zephyr_resolution`).
- *Expecting devicetree to do anything at runtime.* It is all preprocessor. There is no DT parser
  in the image. Conditionals must be `#if DT_NODE_HAS_STATUS(node, okay)` / `DT_HAS_ALIAS`, not
  runtime checks.
- *`status = "okay"` without enabling the driver's Kconfig.* The node exists in `zephyr.dts`, the
  macros exist, but no `struct device` was ever instantiated → link error on `DEVICE_DT_GET`
  (`undefined reference to __device_dts_ord_<N>`). That error means "nothing claimed this node":
  check the Kconfig for the driver *and* that the `compatible` matches a driver's `DT_DRV_COMPAT`.
- *Inventing a vendor prefix in a `compatible`.* Prefixes are checked against the vendor-prefixes
  list and produce warnings. For a device with no real vendor, use a bare name (`"toto-led"`).

**Threads and kernel services**

- *Calling blocking APIs from an ISR.* `k_sleep`, `k_mutex_lock`, and any kernel call with a
  non-`K_NO_WAIT` timeout are forbidden in interrupt context. Safe from an ISR: `k_sem_give`,
  `k_msgq_put`/`k_fifo_put` with `K_NO_WAIT`, `k_work_submit`, `k_timer_start`. Guard with
  `k_is_in_isr()` if a helper is shared between contexts.
- *Treating `k_timer` handlers as thread code.* The expiry function runs in ISR context.
- *GPIO/`k_work` callbacks doing real work.* The GPIO callback runs in interrupt context — toggle
  a flag, give a semaphore, or submit work, nothing else.
- *Blocking inside a system-workqueue handler.* The system workqueue is shared with drivers and
  subsystems; a long or blocking handler stalls them all. Use a dedicated workqueue
  (`k_work_queue_start`) for anything slow.
- *Stack sizes guessed, never measured.* Stack overflow on Cortex-M without
  `CONFIG_HW_STACK_PROTECTION` corrupts neighbouring memory and manifests far from the cause.
  Enable `CONFIG_THREAD_ANALYZER` / `CONFIG_INIT_STACKS` and measure.
- *`CONFIG_MAIN_STACK_SIZE` too small after enabling a subsystem.* `POST_KERNEL`/`APPLICATION`
  init callbacks (Bluetooth, networking, filesystems) run on the **main thread's** stack.
  Enabling a big subsystem can overflow `main` before your code ever runs.
- *FIFO items without the reserved first word.* `k_fifo` uses the first word of each item for its
  linked list. Omit `void *reserved;` as the first struct member and the kernel silently
  overwrites your first field.
- *Using a semaphore as a mutex.* `k_sem` has no ownership and no priority inheritance, so it
  cannot avoid priority inversion. If one thread locks and the same thread unlocks a shared
  resource, use `k_mutex`.
- *Equal-priority preemptive threads assumed to share the CPU.* Without
  `CONFIG_TIMESLICING=y` + `CONFIG_TIMESLICE_SIZE`, two equal-priority threads only switch when
  one blocks.
- *`SYS_INIT` signature.* Since Zephyr 3.5 the callback is `int fn(void)`. Older code using
  `int fn(const struct device *dev)` will not compile on modern Zephyr — and the reverse on old
  trees. Flag this when porting examples.

**User mode**

- *Expecting `CONFIG_USERSPACE=y` alone to isolate anything.* Threads still need `K_USER`,
  globals still need to be placed in partitions (`K_APP_DMEM`/`K_APP_BMEM` or
  `zephyr_library_app_memory()`), and kernel objects still need
  `k_object_access_grant()`. Without those you get overhead and no isolation.
- *Forgetting `&z_libc_partition` in a Cortex-M domain.* User threads that call libc-backed
  functions (`printf`, `malloc`) fault without it.
- *Stack-allocated or dynamically created kernel objects in user mode.* Objects must be
  statically defined (or explicitly allocated as kernel objects) to be tracked and grantable.

## Review checklist

- [ ] App lives outside the Zephyr tree; `west.yml` pins revisions and uses `name-allowlist`
      rather than importing every module.
- [ ] No hardcoded register addresses, pin numbers, IRQ numbers or vendor HAL calls in app code.
- [ ] Board-specific values live in `boards/<board>.overlay` / `boards/<board>.conf`, not in
      `#ifdef CONFIG_BOARD_*` in C.
- [ ] Application code reaches hardware via `DT_ALIAS` (or `/chosen` for standard resources),
      not board-specific node labels.
- [ ] Every `DEVICE_DT_GET` result is checked with `device_is_ready()` before first use.
- [ ] Every subsystem API return code is checked — `gpio_pin_configure_dt`, `adc_read`,
      `i2c_write_read` all fail for real reasons.
- [ ] ISR and GPIO/timer callbacks are short, non-blocking, and defer work.
- [ ] Workqueue handlers that can block run on a dedicated queue, not the system queue.
- [ ] Shared mutable state is protected by `k_mutex` (not a raw semaphore) or avoided via
      message passing.
- [ ] Thread stack sizes justified by measurement, not by copy-paste; `CONFIG_THREAD_ANALYZER`
      used at least once.
- [ ] Logging uses `LOG_*` with a registered module, not `printk`, in anything beyond bring-up;
      log levels chosen so debug output is compiled out of release builds.
- [ ] Shell, tracing and test random generators (`CONFIG_TEST_RANDOM_GENERATOR`) are disabled in
      release configurations.
- [ ] Custom bindings live in `dts/bindings/` in the app/module, with `required:` and sensible
      `default:` values; nothing was added to Zephyr's own `Kconfig`/bindings.
- [ ] If `CONFIG_USERSPACE` is on: partitions, domains and `k_object_access_grant` are all
      present and a negative test (access outside the domain) was actually run.
- [ ] A pristine build passes, and `twister`/sample builds cover each supported board.

## Reference map

| File | Read it when |
|---|---|
| `references/west-and-project-structure.md` | Setting up or restructuring a workspace, writing/fixing `west.yml`, manifest imports and allowlists, modules (`module.yml`), freestanding vs workspace apps, CMake entry points, sysbuild/MCUboot |
| `references/kconfig.md` | A `CONFIG_` symbol isn't taking effect, merge/precedence questions, defining app Kconfig symbols, conditional compilation in C and CMake, menuconfig/guiconfig workflows, release vs debug configs |
| `references/devicetree.md` | Writing or debugging overlays, node/property syntax, bindings YAML, the DT macro API, aliases vs chosen, `pinctrl`, reading `zephyr.dts` and `devicetree_generated.h` |
| `references/driver-model.md` | Understanding or writing drivers: `struct device`, API tables, `DT_DRV_COMPAT`, `DEVICE_DT_INST_DEFINE`, init levels/priorities, `device_is_ready`, GPIO/ADC/I2C/SPI usage patterns, `*_dt_spec` helpers |
| `references/threads-and-kernel-services.md` | Threads, scheduling policies and priorities, timeouts, semaphores/mutexes/msgq/FIFO/events/pipes, `k_poll`, workqueues, timers, ISRs and ISR-safe APIs, stack sizing |
| `references/subsystems.md` | Logging, shell, zbus, settings/NVS, sensors, random/entropy, tracing (Percepio/SystemView), and the general "subsystem + Kconfig backend + DT device" pattern |
| `references/user-mode.md` | `CONFIG_USERSPACE`, memory partitions and domains, the syscall boundary, kernel object permissions, structuring an app into isolated modules |
| `references/board-porting.md` | Adding a new board or SoC: hardware model v2 layout, `board.yml`, `_defconfig`, `board.cmake`/runners, bring-up order, validating with samples and twister |
| `references/debugging-and-troubleshooting.md` | Decoding build and link errors, MPU/bus faults and stack traces, `west build -t` targets, memory/footprint reports, runtime inspection via shell, flashing/debug runner problems |

## Sources

- *Zephyr RTOS Cookbook* (Packt) — chapters 1–8: getting started and tooling, structuring and
  building applications with west, Kconfig, devicetree, the device driver model, system
  initialization and multithreading, Zephyr subsystems, and user mode. Targets Zephyr v4.4.x.
- *Embedded Systems Architecture, 2nd Edition* (Packt) — chapter 10, "Parallel Tasks and
  Scheduling", for general RTOS scheduling, synchronization, priority inversion/inheritance and
  privilege-separation concepts (not Zephyr-specific).
- Board porting, sysbuild, settings/sensor details and several version-change notes are not
  covered by the above and are written from general Zephyr practice — verify against the
  documentation for your Zephyr version.
