# Debugging and troubleshooting Zephyr

## Contents
- [The generated-artifact ladder](#the-generated-artifact-ladder)
- [Build-system errors](#build-system-errors)
- [Devicetree errors](#devicetree-errors)
- [Kconfig problems](#kconfig-problems)
- [Link errors](#link-errors)
- [Boot failures](#boot-failures)
- [Fatal errors and fault decoding](#fatal-errors-and-fault-decoding)
- [Stack overflows](#stack-overflows)
- [Runtime inspection](#runtime-inspection)
- [Footprint and memory analysis](#footprint-and-memory-analysis)
- [Flashing and debug-runner problems](#flashing-and-debug-runner-problems)
- [Useful build targets](#useful-build-targets)
- [Debug-friendly configuration](#debug-friendly-configuration)
- [A general method](#a-general-method)

## The generated-artifact ladder

Zephyr resolves configuration in stages, and **each stage leaves a file you can read**. When
something "doesn't work", walk the ladder instead of guessing:

| # | Artifact | Question it answers |
|---|---|---|
| 1 | build log (`west build` output) | which board/overlay/conf files were actually used? |
| 2 | `build/zephyr/.config` | did this `CONFIG_` symbol get set? |
| 3 | `build/zephyr/zephyr.dts` | does the node exist, is it `okay`, does the property have my value? |
| 4 | `build/zephyr/include/generated/zephyr/devicetree_generated.h` | does the macro exist with the mangled name I'm using? |
| 5 | `west build -t initlevels` | does the driver/`SYS_INIT` run, and in what order? |
| 6 | `build/zephyr/zephyr.map` | where did this symbol land, how big is it? |
| 7 | runtime (logs, shell, debugger) | now it is actually a code problem |

Most reported "Zephyr bugs" resolve at step 1–4. Reaching for GDB before reading `zephyr.dts` is
the single most common wasted hour.

**Always retest with `-p always`.** Stale CMake, Kconfig and devicetree caches cause a large
share of "my change had no effect" reports; `-p auto` is good for day-to-day but does not catch
everything (new files, new bindings, changed `BOARD_ROOT`).

## Build-system errors

| Symptom | Likely cause |
|---|---|
| `west: unknown command "build"` / "not in a west installation" | you are outside the workspace, or `.west/` is missing — run from inside the workspace |
| `CMake Error: Zephyr not found` | `ZEPHYR_BASE` unset and no workspace found; activate the venv and run from the workspace |
| `Board <x> not found` | board name typo, wrong hardware-model-v2 qualifiers, or `BOARD_ROOT` not pointing at a directory that *contains* `boards/` |
| Module's sources never compiled | missing `zephyr/module.yml`, or `EXTRA_ZEPHYR_MODULES` set after `find_package(Zephyr)` |
| Toolchain not found | `ZEPHYR_SDK_INSTALL_DIR` / `ZEPHYR_TOOLCHAIN_VARIANT` wrong, or the SDK lacks your architecture |
| Changes to `prj.conf`/overlay ignored | not pristine; or the file is not where Zephyr looks |
| Python import errors during configure | `west packages pip --install` not run in the active virtualenv |

`west build -b <board> app -- --trace-expand` and `--debug-find` give verbose CMake output when
the failure is in the configure stage and the message is unhelpful.

Mixing build directories across boards is a silent trap: always use `-d build_<board>`.

## Devicetree errors

**"node not found" / macro undefined.** Three checks, in this order:

1. Is the node in `build/zephyr/zephyr.dts` at all? If not, your overlay never applied — check
   the build log for `Found devicetree overlay:` and confirm the filename matches the board
   target name exactly.
2. Is `status = "okay"`?
3. Did you mangle the name correctly in C? `-`, `@` and `,` all become `_`
   (`vref-mv` → `vref_mv`, `channel@3` → `channel_3`, `zephyr,resolution` → `zephyr_resolution`).

**Property rejected by the binding.** The error names the node, the property and the binding
file. Either the property does not exist for that `compatible`, or the type is wrong
(`st,adc-prescaler = "four"` where an int is expected). Read the binding YAML — it is the schema.

**Required property missing.** Add it, or check whether the binding provides a `default:`.

**Phandle errors (`undefined node label`).** A typo in `&label`, or the referenced node lives in
a `.dtsi` that is not included for this board.

**Overlay seems to apply but the value is wrong.** List-valued properties (`pinctrl-0`, `gpios`,
`io-channels`) are **replaced wholesale**, not merged. Restating one entry drops the others.

**Unit-address/`reg` mismatch** (`channel@3` with `reg = <4>`) — fix the node name or the `reg`.

To script checks against the parsed tree, `build/zephyr/edt.pickle` can be loaded with Zephyr's
`python-devicetree` package.

## Kconfig problems

Three states in `.config`, three different diagnoses:

| | Meaning | Action |
|---|---|---|
| `CONFIG_X=y` | set | fine |
| `# CONFIG_X is not set` | symbol exists, value is `n` | a `depends on` is unmet — menuconfig, `/`-search, press `?` |
| absent entirely | symbol is invisible/undefined | the Kconfig defining it was never sourced, or the name is wrong |

Setting a symbol in `prj.conf` **does not** pull in its dependencies. Many driver symbols also
have `depends on DT_HAS_<COMPAT>_ENABLED`, so they stay off until the devicetree node is
`okay` — this is the number-one cause of "I set `CONFIG_FOO=y` and nothing happened".

Mis-spelled symbols produce a *warning*, not an error. Read the configure-stage warnings; it is
worth grepping the build log for `warning` on every CI build.

For precedence questions, the build log prints the exact merge sequence
(`Loaded configuration …`, `Merged configuration …`) — that list is authoritative.

## Link errors

**`undefined reference to __device_dts_ord_<N>`**
`DEVICE_DT_GET` on a node that no driver instantiated. Check, in order: node `status`,
`compatible` spelling vs the driver's `DT_DRV_COMPAT`, the driver's own Kconfig symbol, the
subsystem class symbol (`CONFIG_I2C=y` …). To identify node `<N>`, grep for `_ord_<N>` in
`devicetree_generated.h`.

**`region 'RAM'/'FLASH' overflowed by N bytes`**
Too much static data or code. Use `west build -t ram_report` / `rom_report` to find the
consumers; usual suspects are oversized thread stacks, large buffers, logging in immediate mode,
floating-point `printf`, and an over-enabled `_defconfig`.

**`undefined reference` to a kernel/subsystem function**
The subsystem's Kconfig is off. Zephyr compiles out what you did not enable.

**Duplicate `LOG_MODULE_REGISTER`**
Registered twice, or placed in a header. Use `LOG_MODULE_DECLARE` in the secondary files.

## Boot failures

If there is no output at all:

1. **Is the console configured?** `chosen { zephyr,console = &uartX; }`, the UART node `okay`,
   `CONFIG_SERIAL=y`, `CONFIG_CONSOLE=y`, `CONFIG_UART_CONSOLE=y`, and correct pinctrl.
2. **Is the baud rate right?** Garbled characters almost always mean the clock tree (HSE/PLL) is
   mis-configured, not the UART.
3. **Is the image where the bootloader expects it?** With MCUboot, `zephyr,code-partition` and
   the sysbuild signing step must agree.
4. **Attach the debugger** (`west debug`) and see where it stops. Reaching `z_cstart` but not
   `main` points at an init function faulting.
5. **A fault during `POST_KERNEL`/`APPLICATION` init** often means `CONFIG_MAIN_STACK_SIZE` is
   too small — those callbacks run on the main thread's stack, and enabling Bluetooth,
   networking or a filesystem can blow it before your code ever runs.
6. `west build -t initlevels` shows exactly which init entries exist and in what order; compare
   against where the debugger stopped.

If it boots but a driver is missing, check `device_is_ready()` on every device and log the
failure — a driver whose init returned an error still hands you a valid pointer.

## Fatal errors and fault decoding

```
E: ***** MPU FAULT *****
E:   Data Access Violation
E:   MMFAR Address: 0x20001234
E: r0/a1:  0x00000000  r1/a2:  0x20000abc  r2/a3:  0x00000004
E: r12/ip: 0x00000000  r14/lr: 0x0000a1b2
E: xpsr:  0x61000000
E: Faulting instruction address (r15/pc): 0x0000a1c4
E: >>> ZEPHYR FATAL ERROR 0: CPU exception on CPU 0
E: Current thread: 0x20000abc (worker)
```

Procedure:

1. **PC → source line:**
   `arm-zephyr-eabi-addr2line -e build/zephyr/zephyr.elf 0x0000a1c4`
   (use the `addr2line` from your SDK's toolchain, matching the architecture).
2. **LR → caller**, same command — gives you the call site.
3. **Faulting address** (`MMFAR`/`BFAR`): look it up in `build/zephyr/zephyr.map` to identify
   the object it belongs to. An address near zero is a NULL-pointer dereference; an address just
   past a buffer is an overrun; an address inside another thread's stack guard is a stack
   overflow.
4. **Current thread** names the culprit (needs `CONFIG_THREAD_NAME=y`).

Fault types and their usual meanings:

| Fault | Typical cause |
|---|---|
| **MPU FAULT / Data Access Violation** | user-mode thread outside its memory domain, or a stack-guard hit |
| **BUS FAULT** | access to a peripheral whose clock is not enabled, or an invalid address |
| **USAGE FAULT** | unaligned access, divide by zero, undefined instruction |
| **HARD FAULT** | escalated from one of the above, or a fault with the handler disabled |
| **Stack overflow** | `CONFIG_HW_STACK_PROTECTION` catching a guard-region write |
| `ASSERTION FAIL` | a kernel invariant broke — the message names the file and condition, often "called from ISR" |

Increase detail with `CONFIG_EXCEPTION_DEBUG=y` and `CONFIG_EXTRA_EXCEPTION_INFO=y`. A custom
`k_sys_fatal_error_handler()` lets you capture the fault to flash or a coredump before reboot.
`CONFIG_DEBUG_COREDUMP` produces a dump you can post-process with Zephyr's coredump scripts.

For user-mode-specific faults see `user-mode.md` — the fault *is* the isolation working, and the
question is which partition or object grant is missing.

## Stack overflows

The classic hard-to-find bug: a thread writes past its stack and corrupts whatever is next,
crashing somewhere unrelated later.

Prevention and detection:

```
CONFIG_HW_STACK_PROTECTION=y    # MPU guard region: clean fault at the point of overflow
CONFIG_MPU_STACK_GUARD=y
CONFIG_STACK_SENTINEL=y         # software canary for targets without an MPU
CONFIG_THREAD_ANALYZER=y
CONFIG_THREAD_ANALYZER_AUTO=y
CONFIG_THREAD_ANALYZER_USE_LOG=y
CONFIG_INIT_STACKS=y
```

Then read the periodic report, or `kernel stacks` from the shell, or call
`k_thread_stack_space_get()`. Exercise the *deepest* paths before trusting the numbers: deep call
chains, floating-point `printf`/`snprintf`, crypto, filesystem operations, and logging in
immediate mode are the usual peaks.

Remember the non-obvious stacks: `CONFIG_MAIN_STACK_SIZE` (which also carries driver/subsystem
init), `CONFIG_ISR_STACK_SIZE`, `CONFIG_IDLE_STACK_SIZE`,
`CONFIG_SYSTEM_WORKQUEUE_STACK_SIZE`, and each custom workqueue's stack. Under
`CONFIG_USERSPACE`, user stacks need more room than the equivalent supervisor stack because of
syscall frames and MPU alignment.

## Runtime inspection

**Shell** (`CONFIG_SHELL=y`) is the cheapest runtime debugger:

```
kernel threads     # every thread: state, priority, stack usage
kernel stacks      # stack high-water marks
kernel uptime
device list        # every device and whether it is ready
i2c scan i2c@...   # bus smoke test
gpio get/set
log backend ...    # change log levels at runtime (CONFIG_LOG_RUNTIME_FILTERING)
devmem             # peek/poke memory
```

`device list` is particularly good: it immediately separates "the driver never initialized" from
"the driver is fine and my code is wrong".

**Logging.** In deferred mode a message logged immediately before a crash may never be formatted.
When chasing a crash, switch to `CONFIG_LOG_MODE_IMMEDIATE=y` (accepting the larger stack use) or
fall back to `printk`.

**Debugger.** `west debug` starts the runner's GDB server and a GDB client;
`west debugserver` starts only the server if you want to attach your own front end;
`west attach` connects to a running target without resetting it. Inspecting a `struct device`'s
`config` and `data` fields shows which devicetree values the driver actually got and whether
initialization completed — often faster than reasoning about the build.

**Tracing.** When the question is *scheduling* ("why isn't this thread running", "where is the
CPU going", "how long does this ISR take"), logs and breakpoints distort what you are measuring.
Use the tracing subsystem (see `subsystems.md`): snapshot into a RAM ring buffer, dump it with
`dump binary value build/trace.bin *RecorderDataPtr`, and open it in Percepio View / Tracealyzer
/ SystemView.

## Footprint and memory analysis

```bash
west build -t ram_report      # static RAM by symbol and file
west build -t rom_report      # flash by symbol and file
west build -t puncover        # interactive browser incl. worst-case stack estimates
west build -t hardenconfig    # configuration choices that weaken a production build
```

Also useful: `build/zephyr/zephyr.map` for the authoritative placement, and
`arm-zephyr-eabi-nm --size-sort -S build/zephyr/zephyr.elf | tail -40` for the biggest objects.

Note that `ram_report` covers *static* allocation. Thread stacks appear as static buffers, but
peak *usage* needs the thread analyzer, and heap usage (`CONFIG_HEAP_MEM_POOL_SIZE`,
`k_malloc`) needs runtime measurement.

## Flashing and debug-runner problems

```bash
west flash --context          # which runners this board supports
west flash -r jlink           # pick a non-default runner
west flash --erase            # full chip erase; cures many "it flashed but behaves oddly" cases
west debug -r openocd
```

Common causes: probe drivers/permissions (udev rules on Linux), the board in a low-power or
locked state (mass-erase, or hold reset while connecting), readout protection enabled, another
process holding the probe (a stale GDB server or an IDE), wrong device/part argument in
`board.cmake`, and — on boards with a bootloader — flashing to the wrong offset because
`zephyr,code-partition` and the signing step disagree.

An SVD file loaded into the debugger gives decoded peripheral registers, which turns "the
peripheral doesn't work" into "the enable bit is clear because the clock gate is off". Worth the
setup time on any new bring-up.

## Useful build targets

```bash
west build -t usage          # list all available targets
west build -t menuconfig     # interactive Kconfig
west build -t guiconfig
west build -t hardenconfig
west build -t initlevels     # init order, SYS_INIT + devices
west build -t ram_report
west build -t rom_report
west build -t puncover
west build -t boards         # boards visible to this build
```

## Debug-friendly configuration

A `variants/debug.conf` worth keeping in every project:

```
CONFIG_ASSERT=y
CONFIG_ASSERT_LEVEL=2
CONFIG_LOG=y
CONFIG_LOG_DEFAULT_LEVEL=4
CONFIG_SHELL=y
CONFIG_THREAD_NAME=y
CONFIG_THREAD_ANALYZER=y
CONFIG_THREAD_ANALYZER_AUTO=y
CONFIG_INIT_STACKS=y
CONFIG_HW_STACK_PROTECTION=y
CONFIG_EXCEPTION_DEBUG=y
CONFIG_EXTRA_EXCEPTION_INFO=y
CONFIG_DEBUG_THREAD_INFO=y
CONFIG_NO_OPTIMIZATIONS=y        # only while stepping; it changes timing and footprint
```

`CONFIG_ASSERT=y` is the highest-value item: Zephyr asserts on most misuse (blocking calls from
an ISR, bad object state, invalid arguments) and converts a mysterious fault into a message
naming the file and condition. Leave it on for the whole development cycle.

`CONFIG_NO_OPTIMIZATIONS=y` makes stepping sane but changes timing — a race that disappears
under `-O0` is still a race. Confirm fixes with optimizations back on.

## A general method

1. **Reproduce deterministically**, and note which build (board, variant, commit) you are on.
2. **Classify the stage**: configure-time, compile/link-time, boot, or runtime. Each has its own
   evidence (artifact ladder, compiler output, boot log, fault dump).
3. **Read the generated artifacts** before reading your own code.
4. **Change one thing at a time**, pristine-rebuilding when configuration is involved.
5. **Bisect** — against your own history, or against Zephyr versions when an upgrade broke
   things (`west update` after changing the manifest revision makes this cheap).
6. **Compare with a working sample.** `samples/` and `tests/` are minimal, known-good uses of
   nearly every API; diffing your configuration against the sample's is often faster than
   reasoning from first principles.
7. **Write down the root cause**, not just the fix. Most Zephyr bugs are one of a small set of
   recurring shapes — stale build, missing Kconfig, node disabled, wrong context, undersized
   stack — and recognizing the shape next time is what makes you fast.
