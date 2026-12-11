# Debugging Linux kernel drivers on embedded targets

Logging, dynamic debug, debugfs, oops decoding, debug Kconfig, ftrace, and a symptom-to-first-move
triage table.

## Contents
- [Triage table](#triage-table)
- [Printing](#printing)
- [Dynamic debug](#dynamic-debug)
- [debugfs](#debugfs)
- [Existing debugfs trees worth knowing](#existing-debugfs-trees-worth-knowing)
- [Oops and panic analysis](#oops-and-panic-analysis)
- [Decoding to a source line](#decoding-to-a-source-line)
- [Failure flavours](#failure-flavours)
- [Debug Kconfig options](#debug-kconfig-options)
- [ftrace](#ftrace)
- [Surviving a crash: earlycon and pstore](#surviving-a-crash-earlycon-and-pstore)
- [Live system introspection](#live-system-introspection)
- [kgdb and JTAG](#kgdb-and-jtag)

## Triage table

| Symptom | First move |
|---|---|
| Driver never probes | Is the module loaded? Does `compatible` match? Check `/sys/kernel/debug/devices_deferred` and grep dmesg for `-517`/`EPROBE_DEFER` |
| Probe returns an error you cannot see | Convert error paths to `dev_err_probe()`; enable dynamic debug for the module |
| Device probes, no data | `clk_summary` (is the clock running?), pinctrl debugfs (is the pad muxed?), regmap debugfs (do registers read back?), then a scope |
| Random memory corruption | KASAN; audit DMA buffer allocation (stack/vmalloc/struct-embedded buffers) |
| Hang under load | lockdep + `CONFIG_DETECT_HUNG_TASK`; ftrace `function_graph` on the suspect path |
| "scheduling while atomic" / silent instability | `CONFIG_DEBUG_ATOMIC_SLEEP` |
| Works until PM is enabled | `echo on > /sys/devices/.../power/control` to confirm, then audit the get/put bracketing |
| Board resets in the field, no logs | pstore/ramoops + watchdog `bootstatus` |
| Boots then dies before the console comes up | `earlycon` + `keep_bootcon` |
| Interrupt storm / no interrupts | `/proc/interrupts` (count rising? at all?), trigger type in DT vs `IRQF_TRIGGER_*` |

## Printing

Prefer `dev_*` over `pr_*` inside a driver: it automatically prefixes the bus and device name,
so logs from two instances of the same driver are distinguishable.

```c
#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt   /* before any includes that use it */

dev_err(dev, "transfer failed: %d\n", ret);
dev_dbg(dev, "reg %#x = %#x\n", reg, val);
dev_err_ratelimited(dev, "overrun\n");         /* in an interrupt path */
print_hex_dump_bytes("rx: ", DUMP_PREFIX_OFFSET, buf, len);
```

Levels, highest to lowest: `emerg`, `alert`, `crit`, `err`, `warn`, `notice`, `info`, `debug`.
`/proc/sys/kernel/printk` holds `current default minimum boot-default`; the first number is
the console level. `dmesg -n 8` or `loglevel=8` on the command line raises it.

`dev_err_probe()` is the modern idiom for probe error paths:

```c
st->clk = devm_clk_get(dev, NULL);
if (IS_ERR(st->clk))
        return dev_err_probe(dev, PTR_ERR(st->clk), "failed to get clock\n");
```

It logs, returns the error, and deliberately stays quiet (debug level) for `-EPROBE_DEFER`,
so a deferred probe does not spam the log on every retry.

Format specifiers that matter in kernel code:

| Specifier | Prints |
|---|---|
| `%p` | **Hashed** pointer — since 4.15, raw addresses are not printed. Old examples that "print the address" now show a stable-but-meaningless value |
| `%px` | Real address. Use only deliberately; it is an information leak |
| `%pK` | Address, subject to `kptr_restrict` |
| `%pe` | Symbolic error name from an `ERR_PTR` (`-EPROBE_DEFER` instead of `-517`) |
| `%pOF` / `%pOFn` | Device tree node full name / node name |
| `%pR` / `%pr` | `struct resource` |
| `%pS` / `%pF` | Symbol name for a code address |
| `%pa` | `phys_addr_t` / `dma_addr_t` (size varies by config — never use `%x`) |

## Dynamic debug

The highest-value tool for a driver that misbehaves only at boot or only occasionally.
Requires `CONFIG_DYNAMIC_DEBUG`. Every `pr_debug()`/`dev_dbg()` becomes individually
switchable at runtime with no recompile.

```sh
# enable every debug print in one module
echo 'module my_driver +p' > /sys/kernel/debug/dynamic_debug/control
# one file, one function, one line
echo 'file drivers/iio/adc/my_adc.c +p'      > .../control
echo 'func my_probe +p'                      > .../control
echo 'file my_adc.c line 120-160 +p'         > .../control
# add context flags: f=function, l=line, m=module, t=thread id
echo 'module my_driver +pflmt' > .../control
# off again
echo 'module my_driver -p' > .../control
```

For code that runs before you have a shell, use the boot/module parameter:

```
my_driver.dyndbg="+p"           # module parameter
dyndbg="module my_driver +p"    # kernel command line, for built-in code
```

`cat /sys/kernel/debug/dynamic_debug/control` lists every callsite and its current flags.

## debugfs

sysfs is ABI and must stay stable; **debugfs is not**, which makes it the right place for
driver-internal state, register dumps and bring-up knobs.

```c
d = debugfs_create_dir(dev_name(dev), NULL);
debugfs_create_x32("ctrl_shadow", 0400, d, &st->ctrl);
debugfs_create_regset32("regs", 0400, d, &st->regset);
```

`debugfs_create_*` never returns a fatal error you need to check — the API is designed so you
can ignore failures. Use the `devm_` variants where available so the directory disappears on
unbind.

## Existing debugfs trees worth knowing

| Path | Tells you |
|---|---|
| `clk/clk_summary` | Clock tree, rates, enable/prepare counts, orphans |
| `pinctrl/*/pinmux-pins`, `pins`, `pingroups` | Which pad is muxed to which function and who claimed it |
| `regmap/<dev>/registers` | Live register dump (respects readable/precious callbacks) |
| `gpio` | Requested lines and their consumers |
| `asoc/<card>/dapm/*` | Audio widget power states |
| `devices_deferred` | Drivers waiting on `-EPROBE_DEFER` and what they wait for |
| `dynamic_debug/control` | Every debug callsite |
| `wakeup_sources` | Who blocks or causes a wake |
| `pm_genpd/pm_genpd_summary` | Power domain states |
| `tracing/` | ftrace (also mounted at `/sys/kernel/tracing`) |

## Oops and panic analysis

Anatomy of an ARM64 oops:

```
Unable to handle kernel NULL pointer dereference at virtual address 0000000000000018
Mem abort info: ...
CPU: 1 PID: 412 Comm: modprobe Tainted: G           O       6.1.0 #1
Hardware name: My Board (DT)
pc : my_probe+0x48/0x1f0 [my_driver]
lr : platform_probe+0x68/0xd8
sp : ffff800008a13a20
x29: ...  x28: ...
Call trace:
 my_probe+0x48/0x1f0 [my_driver]
 platform_probe+0x68/0xd8
 really_probe+0xbc/0x2c8
 ...
```

Read it in this order:

1. **The first line** — NULL deref (offset tells you which struct member), "paging request"
   (wild pointer / use-after-free), "unhandled fault", or an alignment/external abort (often
   a register access with the clock or power off).
2. **`pc`** — `symbol+offset/size`. This is what you decode to a source line.
3. **`Tainted`** — `O` out-of-tree module, `G`/`P` proprietary, `E` unsigned, `W` previous
   warning, `D` previous oops (so this may be a *consequence*, not the root cause), `C` staging.
   A `D` taint means scroll up: an earlier crash is the real one.
4. **`Comm` / `PID`** — which process context, or `swapper` / an IRQ context.
5. **Call trace** — the path in. On ARM64 the trace is generally reliable; on ARM32 entries
   marked with `?` are stale stack values, not real frames.

## Decoding to a source line

Easiest first:

```sh
# live system or a saved log, with vmlinux available
scripts/decode_stacktrace.sh vmlinux /path/to/kernel/source < oops.txt
```

For a module, when you only have the `.ko` and `symbol+offset`:

```sh
# offset is the +0x48 part of my_probe+0x48/0x1f0
aarch64-linux-gnu-objdump -dS --start-address=... my_driver.ko | less
# or, with CONFIG_DEBUG_INFO:
aarch64-linux-gnu-addr2line -e my_driver.ko -f -i <offset-of-symbol-plus-delta>
```

Prerequisites: build with `CONFIG_DEBUG_INFO` (and `CONFIG_DEBUG_INFO_DWARF*`), and **keep
the unstripped `vmlinux` and `.ko`** that matches the running kernel byte for byte. A
stripped module or a rebuilt kernel makes the offsets meaningless. `CONFIG_KALLSYMS` gives
you the symbol names in the trace in the first place.

If you must map a raw runtime address in a module by hand, the module's text base is in
`/sys/module/<name>/sections/.text`; subtract it from the faulting address to get the file
offset.

## Failure flavours

| Message | Meaning |
|---|---|
| **Oops** | A fault the kernel caught. The offending task is killed; the kernel limps on, tainted. Not trustworthy afterwards |
| **Panic** | Unrecoverable, or `panic_on_oops=1`. System stops |
| **BUG()/WARN_ON()** | Explicit assertion. `WARN` continues and taints; `BUG` is fatal |
| **Hung task** | A task in `D` state for >120 s (`CONFIG_DETECT_HUNG_TASK`). Usually a lock held by someone blocked on I/O |
| **Soft lockup** | A CPU spun in kernel mode >20 s without scheduling — a loop that never exits, often waiting on a status bit |
| **Hard lockup** | A CPU did not take a timer interrupt — interrupts disabled too long, or a spinlock deadlock |
| **RCU stall** | A CPU stayed in an RCU read-side critical section or did not pass a quiescent state |
| **scheduling while atomic / BUG: sleeping function called from invalid context** | A sleeping call under a spinlock or in a hard IRQ |

## Debug Kconfig options

| Option | Catches | Cost |
|---|---|---|
| `CONFIG_DEBUG_KERNEL` | Umbrella, enables the rest | none |
| `CONFIG_DEBUG_INFO` | Enables oops decoding | build size only |
| `CONFIG_DEBUG_ATOMIC_SLEEP` | Sleeping in atomic context | low |
| `CONFIG_PROVE_LOCKING` (lockdep) | Deadlocks and IRQ-safety violations *before* they happen | moderate |
| `CONFIG_DEBUG_SPINLOCK` / `_MUTEXES` | Uninitialised or wrongly used locks | low |
| `CONFIG_DEBUG_OBJECTS` (+ `_TIMERS`, `_WORK`) | Freeing a still-queued timer or work item | moderate |
| `CONFIG_SLUB_DEBUG_ON` | Slab redzone, poison, use-after-free | moderate |
| `CONFIG_KASAN` | Out-of-bounds and use-after-free with exact allocation backtraces | high (2–3× slowdown, large memory) |
| `CONFIG_KFENCE` | Same class of bug, sampled; cheap enough for a production-ish build | very low |
| `CONFIG_UBSAN` | Undefined behaviour (shifts, overflow, misalignment) | low–moderate |
| `CONFIG_DEBUG_PAGEALLOC` | Use-after-free at page granularity | high |
| `CONFIG_DETECT_HUNG_TASK` | Tasks blocked too long | negligible |
| `CONFIG_MAGIC_SYSRQ` | Emergency control over serial | negligible |
| `CONFIG_PANIC_ON_OOPS`, `panic=N` | Turn a limping system into a clean reset + pstore record | — |

A sensible development BSP leaves on: `DEBUG_KERNEL`, `DEBUG_INFO`, `DEBUG_ATOMIC_SLEEP`,
`PROVE_LOCKING`, `DEBUG_OBJECTS_TIMERS/WORK`, `DETECT_HUNG_TASK`, `MAGIC_SYSRQ`, and KFENCE.
Turn on KASAN for a dedicated corruption hunt.

lockdep deserves special mention: it proves lock-ordering and IRQ-context correctness from
observed acquisitions, so it reports a potential deadlock the first time it sees an inverted
order — long before the race actually bites in the field. Run your driver under it once.

## ftrace

```sh
cd /sys/kernel/tracing          # or /sys/kernel/debug/tracing
cat available_tracers

# which functions are being called, filtered to your module
echo function_graph > current_tracer
echo 'my_*'         > set_ftrace_filter
echo my_probe       > set_graph_function
echo 1 > tracing_on ; modprobe my_driver ; echo 0 > tracing_on
cat trace
```

`function_graph` prints a call tree with per-function durations — the fastest way to find
which call inside a 3-second probe is the slow one.

Tracepoints (static, stable, cheap):

```sh
echo 1 > events/irq/enable
echo 1 > events/regmap/enable
echo 1 > events/sched/sched_switch/enable
cat trace_pipe
```

The `irq`, `sched`, `regmap`, `dma_fence`, `i2c`, `spi`, `clk` and `power` event families
cover most driver questions without adding a single `printk`.

`trace_printk()` writes into the trace buffer much faster than `printk` and with timestamps
that line up with the tracepoints — ideal for instrumenting a race. It prints a loud banner
and taints the kernel on purpose: it is a debugging tool, never something you ship.

From userspace, `echo "marker" > trace_marker` interleaves application events with kernel
trace. `trace-cmd record`/`report` and KernelShark give a GUI; `perf` and eBPF/bpftrace are
the heavier alternatives when you need aggregation rather than a raw timeline.

## Surviving a crash: earlycon and pstore

- `earlycon` (or `earlyprintk` on older ARM) plus `keep_bootcon` gets console output from the
  earliest boot, before the real serial driver probes — essential when the board dies before
  any normal log appears.
- **pstore/ramoops** reserves a chunk of RAM that survives a warm reset and stores the last
  oops/panic/console output there. After reboot it appears under `/sys/fs/pstore/`. On a
  field unit that reboots mysteriously this is often the only evidence you will ever get.
  Configure it with a `ramoops` reserved-memory node in DT plus `CONFIG_PSTORE_RAM`.
- Magic SysRq over serial: `b` reboot, `c` crash (force a dump), `t` task list,
  `w` blocked tasks, `l` backtrace all CPUs, `m` memory info. Works when userspace is wedged.

## Live system introspection

| Path | Use |
|---|---|
| `dmesg -w` | Follow the log |
| `/proc/interrupts` | Per-IRQ, per-CPU counts and the registered name |
| `/proc/iomem`, `/proc/ioports` | Who claimed which physical range |
| `/proc/device-tree/` | The live DT; `dtc -I fs -O dts /proc/device-tree` dumps it as source |
| `/sys/bus/*/devices`, `/sys/bus/*/drivers` | What bound to what; `bind`/`unbind` to re-probe without a reboot |
| `/sys/kernel/debug/devices_deferred` | Drivers stuck waiting for a resource |
| `/proc/modules`, `lsmod`, `modinfo` | Module state, dependencies, parameters |
| `/sys/module/<m>/parameters/` | Live module parameters |

Unbind/rebind (`echo <dev> > /sys/bus/platform/drivers/<drv>/unbind`, then `bind`) re-runs
probe without rebooting — the single biggest iteration-speed win during bring-up, and it also
exercises your remove path, which is where most leaks hide.

## kgdb and JTAG

`kgdboc=ttyS0,115200` plus `kgdbwait` stops the kernel early and waits for gdb on the serial
port; `CONFIG_KGDB`, `CONFIG_KGDB_SERIAL_CONSOLE` and `CONFIG_KGDB_KDB` for the built-in
debugger shell. Breaking into the kernel stops all CPUs, so timing-dependent bugs change
behaviour under it.

kgdb needs a working kernel and a working serial driver. When the failure is earlier than
that — SoC bring-up, a hang in early assembly, an MMU fault before the console — a JTAG probe
is the only option, and it also lets you inspect the state of a CPU that is hard-locked.

Sources: *Mastering Linux Device Driver Development*, chapter 14; *Linux Device Driver Development*, chapter 2. This reference is an original domain-knowledge synthesis rather than a direct summary of those chapters; verify tools and kernel behavior against the target version.
