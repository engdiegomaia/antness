# Kernel modules and the kernel build system

Covers configuring and cross-building a kernel for an embedded ARM target, the Kbuild/Kconfig
plumbing, the anatomy of a loadable module, parameters, symbol exports and autoloading, and the
error-handling / logging / style conventions that upstream reviewers enforce.

## Contents
- [Toolchain and ARCH/CROSS_COMPILE](#toolchain-and-archcross_compile)
- [Configuration workflow](#configuration-workflow)
- [Building image, DTBs and modules](#building-image-dtbs-and-modules)
- [Installing modules](#installing-modules)
- [Module skeleton](#module-skeleton)
- [Module metadata and licensing](#module-metadata-and-licensing)
- [Kbuild: out-of-tree](#kbuild-out-of-tree)
- [Kbuild: in-tree](#kbuild-in-tree)
- [Module parameters](#module-parameters)
- [Symbol exports and dependencies](#symbol-exports-and-dependencies)
- [Autoloading: MODULE_DEVICE_TABLE, depmod, modalias](#autoloading-module_device_table-depmod-modalias)
- [Refcounting and unload safety](#refcounting-and-unload-safety)
- [Error-handling idiom](#error-handling-idiom)
- [Message printing](#message-printing)
- [Coding style, checkpatch, upstream hygiene](#coding-style-checkpatch-upstream-hygiene)
- [Pitfalls](#pitfalls)

## Toolchain and ARCH/CROSS_COMPILE

Cross-tool prefix convention is `arch[-vendor][-os]-abi`. Only the compiler and binutils get the
`CROSS_COMPILE` prefix; `make`, `bison`, host tools do not.

| Target | ARCH | CROSS_COMPILE |
|---|---|---|
| 32-bit ARM, hard float | `arm` | `arm-linux-gnueabihf-` |
| 64-bit ARM | `arm64` | `aarch64-linux-gnu-` |
| native x86-64 | unset | unset |

`ARCH` for 64-bit ARM is **`arm64`**, matching `arch/arm64/`. Some older material writes
`ARCH=aarch64`; that does not name a directory under `arch/` and will not work — `aarch64` is only
the toolchain/GCC backend name. `gnueabi` vs `gnueabihf` picks soft-float vs hardware FP ABI; mixing
a hard-float userspace with a soft-float toolchain gives link failures, not a graceful fallback.

Not every GCC builds every kernel. Old kernels fail on new GCC (new warnings promoted to errors,
changed inline semantics) and vice versa. Upstream also supports Clang/LLVM builds now
(`make LLVM=1`), which many SoC vendors use for CI; `CROSS_COMPILE` is then only used to pick the
target triple via `--target`.

Export the variables once per shell rather than repeating them. Mixing a configure step run without
`ARCH` and a build step run with it silently produces a `.config` for the host architecture.

## Configuration workflow

```
export ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu-
make O=build defconfig          # or <soc>_defconfig / your own
make O=build menuconfig         # curses UI; nconfig and xconfig also exist
make O=build savedefconfig && mv build/defconfig arch/arm64/configs/myboard_defconfig
```

- Never start from scratch; start from a defconfig known to boot on the SoC. 32-bit ARM ships one
  per family (e.g. the i.MX6/7 multi-platform defconfig); arm64 ships one large `defconfig` plus
  per-vendor fragments. Vendor BSPs usually add their own.
- `savedefconfig` emits the *minimal* diff from Kconfig defaults. Commit that, not the full
  `.config` — a full `.config` is noisy and rots across kernel bumps.
- Option kinds: bool (`y`/n), tristate (`y`/`m`/n), string, hex, int. A disabled option appears as a
  comment line, not `=n`, in `.config`.
- Migrating an old `.config` to a newer tree: `make oldconfig` (prompt per new symbol),
  `olddefconfig` (take defaults silently — what CI should use), `oldnoconfig`/`make KCONFIG_ALLCONFIG`
  variants to answer n.
- Config fragments scale better than editing `.config` by hand:
  `make defconfig && ./scripts/kconfig/merge_config.sh -O build build/.config my_frag.cfg`.
  Yocto's `kernel-yocto` class consumes fragments the same way.

`O=<dir>` keeps the tree clean and lets several configs share one source checkout. Pass it to
*every* make invocation in the sequence — an `O=` build and a non-`O=` build of the same tree will
fight over generated files.

Worth enabling while developing drivers:

| Option | Why |
|---|---|
| `IKCONFIG` + `IKCONFIG_PROC` | `.config` readable at runtime via `/proc/config.gz`; the only portable way to check what a shipped image enabled |
| `KALLSYMS` | symbolic names in oops/backtraces instead of raw addresses |
| `PRINTK_TIME` | timestamps on dmesg lines, essential for probe-order and latency questions |
| `DEBUG_FS` | gpio/clk/regmap/pinctrl/irq introspection under `/sys/kernel/debug` |
| `DYNAMIC_DEBUG` | enable `pr_debug`/`dev_dbg` per file/line at runtime |
| `FTRACE`, `FUNCTION_GRAPH_TRACER` | call-graph tracing of probe/IRQ paths |
| `MAGIC_SYSRQ` | post-crash control over a wedged board |
| `DEBUG_INFO` (+ `DEBUG_INFO_DWARF*`) | needed for gdb/kgdb and `pahole`; costs build time and disk |
| `PROVE_LOCKING`, `DEBUG_ATOMIC_SLEEP`, `KASAN` | catch driver locking/sleep/memory bugs early; development images only |

## Building image, DTBs and modules

Default `all` target on arm/arm64 pulls `vmlinux`, the compressed image, `modules`, `dtbs`.

| Artifact | Path | Note |
|---|---|---|
| `vmlinux` | tree root | unstripped ELF — for gdb/objdump, not for booting |
| `Image` | `arch/arm64/boot/` | uncompressed; what arm64 bootloaders normally take |
| `zImage` | `arch/arm/boot/` | 32-bit ARM compressed self-extracting image |
| `Image.gz`, `uImage` | same dir | gz for some arm64 loaders; `uImage` needs `LOADADDR=` and `mkimage` |
| `*.dtb` | `arch/<arch>/boot/dts/...` | arm64 nests per vendor, e.g. `dts/freescale/` |
| `*.ko` | beside their sources | scattered across the tree, which is why `modules_install` exists |

Parallelism: `-j$(nproc)` or a bit above. Targets can be invoked individually (`make dtbs` is the
fast loop when you are only editing device tree). `make dtbs_check` validates DTs against the
YAML bindings schema — run it before posting a new binding.

## Installing modules

```
make INSTALL_MOD_PATH=$ROOTFS modules_install          # modules
make INSTALL_PATH=$ROOTFS/boot install                 # image, where supported
```

`INSTALL_MOD_PATH` prefixes `/lib/modules/<kernelrelease>/`. Omitting it on a cross build installs
into the *host's* `/lib/modules` — a classic way to corrupt a workstation. Yocto and Buildroot set
it for you. Add `INSTALL_MOD_STRIP=1` to strip debug info from the installed `.ko` files, which
often dominates rootfs size.

`modules_install` runs `depmod` and generates, next to the `kernel/` directory:

| File | Purpose |
|---|---|
| `modules.dep[.bin]` | module → dependency list; what `modprobe` walks |
| `modules.alias[.bin]` | modalias pattern → module; drives hotplug autoloading |
| `modules.builtin[.bin]` | what is compiled in, so `modprobe` does not fail on a built-in |
| `modules.symbols[.bin]` | `symbol:<name>` → owning module |

If `/lib/modules/<ver>` does not match `uname -r` on the target, `modprobe` finds nothing. Keep the
module tree, the kernel image and `CONFIG_LOCALVERSION` in lockstep; `vermagic` mismatch is the
usual cause of "invalid module format".

## Module skeleton

```c
#include <linux/module.h>
#include <linux/init.h>

static int __init mymod_init(void)
{
	pr_info("loaded\n");
	return 0;              /* nonzero aborts the load, insmod reports the errno */
}

static void __exit mymod_exit(void)
{
	pr_info("unloaded\n");
}

module_init(mymod_init);
module_exit(mymod_exit);

MODULE_DESCRIPTION("one-line description");
MODULE_AUTHOR("Name <mail>");
MODULE_LICENSE("GPL v2");
```

`__init` places code in `.init.text`, freed after init runs — but only for **built-in** code. For a
loadable module the section is discarded at the end of `init_module()`. `__exit` code is dropped
entirely when the module is built in or when `MODULE_UNLOAD` is off. Consequence: a pointer stored
from `__init` code into a structure that lives past init is a use-after-free; same for calling an
`__init` function from a probe path. `__initdata`/`__exit_p()` exist for the data-side equivalents.

init/exit run **once per module**, not once per device. A driver's per-device work belongs in
`probe()`/`remove()`, which the bus core calls on each match. So in practice almost no real driver
writes `module_init` by hand — it uses the bus helper macro that expands to the register/unregister
pair:

| Bus | Macro |
|---|---|
| platform | `module_platform_driver(drv)` |
| I2C | `module_i2c_driver(drv)` |
| SPI | `module_spi_driver(drv)` |
| PCI | `module_pci_driver(drv)` |
| USB | `module_usb_driver(drv)` |
| any, generic | `module_driver(drv, reg, unreg)` |

Use these unless the init function genuinely has extra work (registering two drivers, a class, a
chardev region). Hand-rolled init/exit that only registers one driver is a review comment.

## Module metadata and licensing

`MODULE_*` macros write `tag=value` pairs into `.modinfo`, which `modinfo` reads without loading the
module. `MODULE_INFO(tag, "value")` is the generic form.

`MODULE_LICENSE` is not documentation — it changes behaviour:

- A non-GPL-compatible (or missing) license string taints the kernel (`TAINT_PROPRIETARY_MODULE`),
  and most maintainers will ignore bug reports from a tainted kernel.
- `EXPORT_SYMBOL_GPL()` symbols are **only linkable from GPL-compatible modules**; a mismatched
  license turns into "Unknown symbol ... (err -2)" at load time, not a compile error. Most modern
  subsystem APIs are GPL-only exports, so in practice an out-of-tree driver that is not GPL cannot
  use them.
- Accepted strings live in `include/linux/module.h`. `"GPL"` means GPL v2 or later, `"GPL v2"` means
  v2 only — the strings do not say what their names suggest, so copy them exactly.
- Modern trees also expect an SPDX identifier comment on line 1 of every source file
  (`// SPDX-License-Identifier: GPL-2.0`) and it must agree with `MODULE_LICENSE`.
- `MODULE_DESCRIPTION()` is now mandatory upstream — missing it produces a modpost warning.

## Kbuild: out-of-tree

Out-of-tree builds can only produce loadable modules; there is no way to link into `vmlinux` from
outside the tree. They require a *prepared* kernel build directory (full source tree you built, or
the distro's `linux-headers-$(uname -r)`), matching the target kernel exactly.

```make
obj-m += mydrv.o
mydrv-y := main.o regs.o            # only if more than one .c

KDIR ?= /lib/modules/$(shell uname -r)/build

all modules modules_install clean help:
	$(MAKE) -C $(KDIR) M=$(CURDIR) $@
```

- `-C $(KDIR)` runs the kernel's own Makefile; `M=` points it back at your directory.
- `obj-m`/`obj-y`/`obj-` select loadable / built-in / not built. `obj-$(CONFIG_FOO)` is the in-tree form.
- The `<module>-y` list names the objects linked into one `.ko`. Listing two names in `obj-m` builds
  two separate modules.
- Flags: `ccflags-y`, `asflags-y`, `ldflags-y`; `CFLAGS_file.o` for a single object. `$(src)` is your
  source dir, `$(obj)` the output dir — use `-I$(src)/include`, never a relative `-I`.
- `obj-y += subdir/` recurses into that directory's Kbuild/Makefile.
- If both `Kbuild` and `Makefile` exist in a directory, only `Kbuild` is read.
- Cross-build: `make -C $KDIR M=$PWD ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- modules`.
  In Yocto, `KERNEL_SRC` is exported for you by `module.bbclass`; name your variable that way to
  drop straight into a recipe.
- Out-of-tree modules install under `.../extra/` and, on recent kernels, are flagged
  `TAINT_OOT_MODULE`. They also need `Module.symvers` from the target kernel build if they consume
  symbols exported by other out-of-tree modules.

## Kbuild: in-tree

Three edits, in the subsystem directory that fits the driver (`drivers/iio/...`, `drivers/char/...`):

1. `Kconfig` — add the symbol:
   ```
   config MYDRV
   	tristate "One-line prompt shown in menuconfig"
   	depends on I2C && OF
   	select REGMAP_I2C
   	help
   	  Longer description. Say M here to build as a module called mydrv.
   ```
   `depends on` hides the option until the prerequisite is met; `select` force-enables another symbol
   and bypasses *its* dependencies — only select symbols with no further `depends on`, or you create
   unsatisfiable configs. `default m` in a new driver is almost always wrong upstream; leave it off.
2. `Makefile` — `obj-$(CONFIG_MYDRV) += mydrv.o`. The `.o` base name must match the `.c` name.
3. `arch/<arch>/configs/<board>_defconfig` — add `CONFIG_MYDRV=m` (or `=y`), or set it via
   menuconfig and re-run `savedefconfig`.

A driver that must be available before any filesystem is mounted (storage, clock, pinctrl, the
console UART, anything the rootfs depends on) has to be `=y` or be present in an initramfs.

## Module parameters

```c
#include <linux/moduleparam.h>

static int timeout_ms = 500;
module_param(timeout_ms, int, 0444);
MODULE_PARM_DESC(timeout_ms, "transfer timeout in milliseconds");

static int chans[4];
static int nchans;
module_param_array(chans, int, &nchans, 0644);
```

- Types: `bool`, `invbool`, `charp`, `byte`, `short`, `ushort`, `int`, `uint`, `long`, `ulong`.
  `module_param_named()` decouples the exposed name from the variable; `module_param_array()` fills
  a count variable.
- The third argument is the mode of `/sys/module/<mod>/parameters/<name>`. Use plain octal
  (`0444`, `0644`) — the `S_IRUGO`/`S_IWUSR` spellings are legacy and checkpatch flags them. `0`
  means no sysfs file at all.
- Writable parameters are changed live by writing the sysfs file; your code must tolerate the value
  changing at any time (no caching the value at probe, no unlocked use).
- Built-in modules take parameters from the kernel command line as `<modname>.<param>=<value>`
  (e.g. `usbcore.authorized_default=0`). The module name is `KBUILD_MODNAME`, i.e. the `.ko` base
  name, not the source file name when they differ.
- `modinfo foo.ko` lists `parm:` lines, license, `depends:` and `vermagic:` without loading anything.
- Parameters are a debugging convenience, not a configuration mechanism. Board-specific values
  belong in the device tree; per-device tunables belong in sysfs/debugfs attributes on the device.

## Symbol exports and dependencies

- `EXPORT_SYMBOL(sym)` — visible to any module. `EXPORT_SYMBOL_GPL(sym)` — GPL-compatible modules
  only. `EXPORT_SYMBOL_NS[_GPL](sym, NS)` adds a namespace that importers must opt into with
  `MODULE_IMPORT_NS(NS)`; used to fence off APIs meant for one subsystem. (Newer trees spell the
  namespace as a string literal — verify against your kernel version.)
- Only exported symbols are linkable from a module; built-in code can reach any non-static symbol.
  A driver needing a non-exported symbol is a design smell — the right fix is usually a subsystem
  API, not an export.
- Module B depending on A simply means B references a symbol A exported. `depmod` scans
  `/lib/modules/<ver>/` and records this in `modules.dep`.
- `insmod /path/to/x.ko` loads exactly that file and fails if a dependency is missing — fine during
  development. `modprobe x` resolves and loads dependencies first, by name, from the installed
  module tree; use it in production and in init scripts. `modprobe -r` unloads unused dependencies
  too; `rmmod` does not.
- `lsmod` / `/proc/modules` show name, size, use count, and the users. `/proc/modules` additionally
  shows load state and base address (zeroed for unprivileged readers).
- Boot-time loading of modules with no hardware trigger: one module name per line in
  `/etc/modules-load.d/*.conf` (handled by `systemd-modules-load.service`). Options go in
  `/etc/modprobe.d/*.conf` as `options <mod> <param>=<val>`, and `blacklist <mod>` suppresses
  autoloading.

## Autoloading: MODULE_DEVICE_TABLE, depmod, modalias

Hotplug autoloading only works if the driver declares the IDs it matches:

```c
static const struct of_device_id mydrv_of_match[] = {
	{ .compatible = "vendor,mydrv" },
	{ }
};
MODULE_DEVICE_TABLE(of, mydrv_of_match);
```

`MODULE_DEVICE_TABLE` makes modpost emit the alias patterns into `.modinfo`; `depmod` collects them
into `modules.alias`. The kernel then emits a `MODALIAS=` uevent when a device appears, udev calls
`modprobe` with it, and modprobe pattern-matches the alias file. Omit the macro and the driver still
works with a manual `insmod` but will never autoload — a very common bug in vendor BSP drivers.

Same pattern for `i2c`, `spi`, `usb`, `pci`, `platform`, `acpi` tables. For DT-probed I2C/SPI
devices declare **both** the `of_device_id` table and the `i2c_device_id`/`spi_device_id` table:
I2C/SPI modaliases historically come from the device name, not the compatible string, so a
DT-instantiated device may be announced as `i2c:<name>`. Check `/sys/class/.../modalias` and
`/sys/bus/<bus>/devices/*/modalias` on the target to see what is actually being requested.

## Refcounting and unload safety

The kernel refuses to unload a module whose reference count is nonzero, which is why `rmmod` of a
driver with an open `/dev` node fails with `EBUSY`. `CONFIG_MODULE_UNLOAD` must be on for unloading
at all; `CONFIG_MODULE_FORCE_UNLOAD` adds `rmmod -f`, which bypasses the check and is a crash
waiting to happen — leave it off on production images.

`try_module_get(THIS_MODULE)` / `module_put()` take and release a reference from code that hands a
callback or an object to another subsystem. In driver code you rarely call these yourself: a
`file_operations` with `.owner = THIS_MODULE` makes the VFS do it on `open()`, and most subsystem
registration APIs (`cdev_init`, `*_register` with an `.owner` field, the `module_*_driver` macros)
set the owner for you. Forgetting `.owner` is how a module gets unloaded while its code is still
executing. Note `try_module_get` *can fail* (returns false) while the module is being torn down —
check its return value rather than assuming success.

## Error-handling idiom

Return `-E<ERR>` (negative) from kernel functions; errno values are in
`include/uapi/asm-generic/errno{-base,}.h`. Choosing a precise code matters — it propagates to
userspace as `errno` for syscall paths. `-EPROBE_DEFER` is the special one on probe paths: it tells
the driver core "a resource I need isn't ready, retry me later" and must be returned, not logged as
an error.

Unwind with reverse-ordered `goto` labels, named after what they undo, moving only forward:

```c
ret = clk_prepare_enable(priv->clk);
if (ret)
	return ret;

ret = request_irq(irq, handler, 0, name, priv);
if (ret)
	goto err_disable_clk;

ret = register_thing(priv);
if (ret)
	goto err_free_irq;

return 0;

err_free_irq:
	free_irq(irq, priv);
err_disable_clk:
	clk_disable_unprepare(priv->clk);
	return ret;
```

Prefer `devm_*` allocations/resources (`devm_kzalloc`, `devm_clk_get`, `devm_request_irq`,
`devm_platform_ioremap_resource`) so most of this unwinding disappears — but do not mix devm and
manual cleanup for the same object, and remember devm release runs *after* `remove()`, so ordering
against hardware shutdown still needs care.

For functions returning pointers, encode errors with `ERR_PTR(-ENOMEM)` and test with `IS_ERR()` /
`IS_ERR_OR_NULL()`, extracting with `PTR_ERR()`; `PTR_ERR_OR_ZERO()` is the common shorthand in
probe. Returning bare `NULL` loses the reason. Kernel style: a function named as a command returns
`0`/`-errno`; a function named as a predicate returns bool.

## Message printing

`printk()` is the low-level API; new code uses the leveled wrappers.

| Context | API |
|---|---|
| plain module, no device | `pr_emerg/alert/crit/err/warn/notice/info/debug` |
| driver bound to a `struct device` | `dev_err/warn/info/dbg(dev, ...)` — prefixes bus and device name |
| network driver | `netdev_err/warn/info/dbg(ndev, ...)` |

Prefer `dev_*` in anything with a `struct device`: the automatic `bus:devname:` prefix is what makes
multi-instance driver logs readable. `dev_err_probe(dev, ret, fmt, ...)` is the modern probe-path
helper — it logs, stays quiet for `-EPROBE_DEFER`, and returns `ret`, replacing a three-line
if/log/return.

- A message is printed to the console when its level is numerically lower than the current console
  loglevel. Inspect with `cat /proc/sys/kernel/printk` (current, default, minimum, boot-time
  default); change with `echo <n> > /proc/sys/kernel/printk`, `dmesg -n <n>`, or `loglevel=` /
  `ignore_loglevel` on the command line. Everything reaches the ring buffer regardless, so `dmesg`
  shows more than the console did.
- `#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt` before the first include adds a per-module prefix to
  every `pr_*`; `"%s: " fmt, __func__` is the other common choice. It does not affect `dev_*`.
- `pr_debug`/`dev_dbg` compile to nothing unless `DEBUG` is defined in that file, *or*
  `CONFIG_DYNAMIC_DEBUG` is on — then they are controlled at runtime per file, line, function or
  module: `echo 'module mydrv +p' > /sys/kernel/debug/dynamic_debug/control`, or
  `mydrv.dyndbg=+p` on the command line. Prefer this over hand-rolled debug-level module params.
- Rate-limit anything reachable from an interrupt or a hot path (`dev_err_ratelimited`,
  `printk_ratelimited`) — a log flood from an IRQ storm will wedge the console.
- `printk` is safe from atomic context: it never blocks; if it cannot take the console lock it
  buffers and returns, and the lock holder flushes. It is still slow enough to change timing and
  hide races, so trace points / ftrace beat printf-debugging for timing-sensitive bugs.

## Coding style, checkpatch, upstream hygiene

- Style is `Documentation/process/coding-style.rst`: tabs (width 8), 8-column indent, soft 80-column
  limit, K&R braces with the function's opening brace on its own line, no typedefs for structs, no
  camelCase, one declaration per line. Deep indentation is treated as evidence the function should
  be split.
- Run `scripts/checkpatch.pl --strict -g HEAD` (or `--file` on a source file) before posting. It
  catches style, deprecated APIs (`printk` without a level, `S_IRUGO`, `strlcpy`, `simple_strtoul`),
  missing SPDX lines and missing `MODULE_DESCRIPTION`. Treat its output as advisory for pre-existing
  code and mandatory for lines you add.
- `clang-format` with the in-tree `.clang-format` handles most mechanical formatting;
  `scripts/Lindent` is the older option.
- Extra static analysis worth running on a new driver: `make C=1` (sparse — endianness and address-
  space annotations, `__iomem`/`__user` misuse), `make W=1`, `make COMPILE_TEST=y` builds for other
  architectures, and `scripts/coccicheck`.
- Submission hygiene: one logical change per patch; DT binding (YAML, `make dt_binding_check`) in its
  own patch *before* the driver; `Signed-off-by:` per the Developer Certificate of Origin; subject
  prefixed with the subsystem (`iio: adc: ...`); send with `git send-email` to the maintainers
  `scripts/get_maintainer.pl` names, with the list on Cc. Changelogs go below the `---`.
- Do not add new entries under `drivers/staging/` expecting a free pass; and never carry a driver
  out-of-tree long-term if upstreaming is an option — unexported-symbol breakage and vermagic churn
  are a permanent tax.

## Pitfalls

- Setting `ARCH`/`CROSS_COMPILE` for the build but not for `defconfig`/`menuconfig`: you configure
  for the host and build for the target.
- `ARCH=aarch64` instead of `ARCH=arm64`.
- Running `modules_install` without `INSTALL_MOD_PATH` on a cross build, overwriting host modules.
- Module tree version not matching `uname -r`, or `CONFIG_LOCALVERSION`/`LOCALVERSION_AUTO` changing
  `vermagic` between builds — "invalid module format" / "version magic mismatch".
- Missing `MODULE_DEVICE_TABLE`: driver works with `insmod`, never autoloads.
- Missing `.owner = THIS_MODULE` on `file_operations`: module can be unloaded under an open fd.
- Mismatched `MODULE_LICENSE` against `EXPORT_SYMBOL_GPL` consumers: unknown-symbol failures at load
  time, not at compile time.
- `__init` function or data referenced after init completes.
- `select` in Kconfig on a symbol that itself has `depends on`, producing unbuildable configs.
- Treating `-EPROBE_DEFER` as an error and logging it: deferred probes are normal and the log fills
  with false alarms. Use `dev_err_probe`.
- Expecting out-of-tree builds to produce a built-in module — they cannot.
- Forgetting that writable module parameters change under you at runtime.

Sources: Linux Device Driver Development, ch 1 (introduction to kernel development) and ch 2
(Linux kernel module basic concepts).
