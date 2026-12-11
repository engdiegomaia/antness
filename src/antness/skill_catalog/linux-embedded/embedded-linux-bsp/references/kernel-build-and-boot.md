Choosing a kernel, Kconfig/Kbuild, building images, device trees and modules, booting, the kernel command line, and bringing Linux up on a new board.

## Contents

- [What the kernel does](#what-the-kernel-does)
- [Choosing a kernel](#choosing-a-kernel)
- [Source layout](#source-layout)
- [Kconfig](#kconfig)
- [Configuring](#configuring)
- [Modules or built in](#modules-or-built-in)
- [Kbuild and build outputs](#kbuild-and-build-outputs)
- [Booting on target boards](#booting-on-target-boards)
- [From kernel start to user space](#from-kernel-start-to-user-space)
- [Kernel messages and command line](#kernel-messages-and-command-line)
- [Porting to a new board](#porting-to-a-new-board)
- [Pitfalls](#pitfalls)

## What the kernel does

Three jobs: manage resources, interface with hardware, and provide an API of useful abstraction to user
space. User programs run at low privilege; the C library turns POSIX calls into system calls (a trap or
software interrupt switches to kernel mode), which dispatch to the memory manager, filesystems, drivers and
so on. Linux is only the kernel; the GNU or BusyBox user space around it is separate. That separation (as
opposed to BSD's single code base) lets you choose the init system, C library and package format.

## Choosing a kernel

- Release cadence is every 8 to 12 weeks: a two-week merge window, then weekly `-rc` releases up to about
  `-rc7` or `-rc8`. Version numbering since 3.0 no longer encodes stable or development.
- After release a kernel moves to the stable tree (point releases `x.y.z`) but is maintained only until the
  next mainline release. **Long-term** (LTS) kernels are maintained for two or more years, with at least
  one per year. The book lists 6.6, 6.1, 5.15, 5.10, 5.4 and 4.19 as long-term at its writing, the oldest
  being close to six years old. For a product you must maintain for years, base on the latest LTS.
- Mainline supports only a subset of devices well. For other SoCs you often need a vendor kernel. Prefer
  vendors that upstream their changes: check kernel mailing list and commit activity. Some vendors release a
  single code drop and move on.
- Licensing: GPL v2, so source must be made available. The COPYING file has Linus's note that user-space
  programs calling via system calls are not derivative works. Kernel modules are debated; the accepted
  practice is that the GPL does not necessarily apply, expressed by `MODULE_LICENSE`. This is not legal
  advice; take it to a lawyer.

## Source layout

Main directories: `arch` (per architecture), `drivers`, `include`, `kernel` (scheduler, locking, timers),
`mm`, `fs`, `net`, `scripts` (includes the device tree compiler), `tools` (perf and others), `Documentation`.
A device driver lives under `drivers`, not under an architecture `mach-*` directory. The 6.6 tree has over
81,000 source files.

## Kconfig

- Kconfig declares options, Kbuild builds. The same system is used by U-Boot, BusyBox, Barebox and
  crosstool-NG.
- The architecture's `Kconfig` is sourced from the top level, so you must set `ARCH` when configuring, it
  decides `SRCARCH`, and the menu layout differs per architecture. `ARCH` is a subdirectory of `arch`
  (`i386` and `x86_64` both use `arch/x86`).
- Option types: `bool` (set or undefined), `tristate` (built in, module, or off), `int`, `hex`, string.
  `depends on` hides an option unless a dependency is set; `select` is a reverse dependency that forces
  others on.
- Results go in `.config` and, at build time, `include/generated/autoconf.h`.

## Configuring

- Front ends: `menuconfig` (needs ncurses, flex, bison), `xconfig`, `gconfig`. `*` means built in, `M`
  means module.
- Start from a defconfig (`make ARCH=arm64 defconfig` for a generic 64-bit Arm kernel, or the vendor's file
  in the BSP) instead of a blank sheet.
- `oldconfig` carries a `.config` to a newer kernel and asks about new options; it also validates a hand
  edited file.
- The modified `.config` is part of your BSP: put it under version control.
- Set `CONFIG_LOCALVERSION` to mark your build; `make kernelversion` and `make kernelrelease` show the
  version, `make prepare` refreshes it.

When approaching an unfamiliar kernel, first establish whether the board depends on a vendor tree or
is supported by mainline, then identify the maintained baseline. The handbook's kernel survey and
QEMU/Raspberry Pi exercises are useful for learning configuration and build flow, but their board
commands and release assumptions are examples rather than portable instructions. Use QEMU or another
supported emulator to practice configuration and boot investigation before involving physical hardware.

## Modules or built in

Embedded hardware is usually fixed, so many embedded kernels have no modules: modules create a version
coupling between kernel and root filesystem that can break boot if only one is updated. Use modules when you
have proprietary modules, to defer non-essential drivers and shorten boot, or when many drivers could be
loaded and memory is tight.

## Kbuild and build outputs

- Each directory's Makefile uses `obj-y` (always built in) and `obj-$(CONFIG_FOO)` (built in when `y`,
  module when `m`, skipped when unset).
- Typical command: `make ARCH=arm64 CROSS_COMPILE=<prefix>- -j<n> <target>`, with an out-of-tree `O=`
  build directory. Add `V=1` to see full commands when a build fails.
- Always produced first: `vmlinux` (ELF, with symbols if `CONFIG_DEBUG_INFO=y`, for debuggers; `size` shows
  text, data, bss) and `System.map` (symbols).
- Bootable images: `Image` (raw binary), `zImage` (compressed, self-extracting on 32-bit Arm), `uImage`
  (zImage plus U-Boot header). U-Boot can load a compressed `Image.gz` on 64-bit Arm; most other
  bootloaders need `zImage`. AArch64 provides no decompressor, so the bootloader must decompress an
  `Image.gz`.
- Targets: `dtbs` (device trees to `.dtb`), `modules`, `modules_install` with `INSTALL_MOD_PATH=<staging
  rootfs>` (default is the host's `/lib/modules`, which you do not want). Modules install to
  `/lib/modules/<release>` inside the root filesystem.
- Clean with `clean`, `mrproper` (also removes config) or `distclean`.

## Booting on target boards

Details are device specific. Patterns from the book's three platforms:

- **Raspberry Pi 4:** proprietary Broadcom firmware (bootloader in SPI EEPROM) reads files from a FAT32
  first partition. `config.txt` (for example `enable_uart=1`, `arm_64bit=1` to load `kernel8.img`) and a
  one-line `cmdline.txt` (`console=serial0,115200 console=tty1` and so on). Vendor kernel fork used, because
  it tracks hardware support.
- **BeaglePlay:** boot via U-Boot; load `Image`, the `.dtb`, set `bootargs` (for example `console=ttyS2`)
  and `booti`/`bootm`. Without a `console=` for the right UART you see nothing after "Starting kernel...".
- **QEMU:** use a generic virtual machine type; exit with Ctrl+A then x.
- Without a root filesystem every one ends in a kernel panic ("VFS: Unable to mount root fs").

## From kernel start to user space

`rest_init()` in `init/main.c` creates PID 1 running `kernel_init()`. If an initramfs exists it runs
`/init` (override with `rdinit=`), which should mount the real root. Otherwise `prepare_namespace()` mounts
the `root=` device (for example `/dev/mmcblk0p1`) and tries `/sbin/init`, `/etc/init`, `/bin/init`, then
`/bin/sh` (override with `init=`). A panic is an unrecoverable kernel error; set `panic=<seconds>` to
reboot after a delay.

## Kernel messages and command line

- `printk` levels 0 (most severe) to 7 (debug). Messages go to a ring buffer of size
  `2^CONFIG_LOG_BUF_SHIFT` (`dmesg` shows it) and to the console when the level is below the console log
  level (default 7, so debug is hidden).
- The command line comes from U-Boot's `bootargs`, the device tree, or the kernel config. Frequently used
  parameters: `console=`, `root=`, `rootfstype=`, `rootwait` (needed when the device appears late, for
  example USB/MMC), `rootdelay=`, `ro`/`rw`, `init=`, `rdinit=`, `panic=`, `debug`, `quiet`, `lpj=`.
- `lpj=<value>` presets `loops_per_jiffy` to skip the roughly 250 ms delay-loop calibration, valid only for
  fixed hardware and clock settings.
- The full list is in `Documentation/admin-guide/kernel-parameters.txt`.

## Porting to a new board

If the new board is close to an existing one, the change is small: copy the board's `.dts` to a new name,
adjust the model and changed hardware, add the `.dtb` to the directory's Makefile (conditional on the SoC
option), `make dtbs`, and boot with the new blob. x86 detects most hardware at run time; PowerPC groups code
under `platforms`; 32-bit Arm has per-SoC `mach-*` directories (messy), while 64-bit Arm relies on device
trees. Completely new hardware needs drivers; see the `linux-device-drivers` skill.

## Pitfalls

- Missing `ARCH` or `CROSS_COMPILE`, building a native kernel by accident.
- Running `modules_install` without `INSTALL_MOD_PATH`.
- A vendor kernel with thousands of unmerged patches and no update plan.
- No `console=` or wrong UART, so a working kernel looks dead.
- Forgetting `rootwait` for a slowly enumerated root device.
- Kernel and modules from different builds.
- Treating `.config` as disposable rather than a tracked BSP file.

Sources: *Mastering Embedded Linux Development*, 4th ed., ch 4 (kernel selection, configuration, build,
boot and porting); *Embedded Linux Essentials Handbook*, ch 3 (kernel role and types, configuration,
build/loading, modules and drivers).
