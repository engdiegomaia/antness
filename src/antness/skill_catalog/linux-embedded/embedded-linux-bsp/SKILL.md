---
name: embedded-linux-bsp
description: Build, bring up and maintain an embedded Linux board support package (BSP) and image from source. Use whenever the user mentions Buildroot, Yocto, OpenEmbedded, BitBake, bblayers.conf, local.conf, MACHINE, recipes, .bbappend, devtool, meta layers, cross toolchains and cross-compiling, U-Boot (SPL, bootcmd, mkimage, fw_setenv), device tree overlays (.dtbo), kernel defconfig and menuconfig, building zImage or Image, initramfs or rootfs creation, BusyBox, systemd or SysV init units, MTD, UBI, UBIFS, SquashFS, eMMC or NAND layout, A/B or OTA updates (Mender, SWUpdate, RAUC, OSTree), read-only rootfs, CPUFreq, suspend or runtime PM, or "how do I get Linux booting on this board". Also use for choosing between Buildroot and Yocto, porting to a new board, and reviewing an image build.
track: linux-embedded
---

# Embedded Linux BSP and image building

Practical guidance for taking a board from "no software" to a reproducible, updatable Linux image.
Vendor-neutral. Details live in `references/`. For writing kernel drivers use `linux-device-drivers`;
for profiling and tracing a running system use `embedded-linux-perf-debug` once available.

## When to use this skill

- Choosing or setting up Buildroot or Yocto, writing layers, recipes and images.
- Building a toolchain, U-Boot, kernel, device tree and root filesystem, and booting them.
- Customizing a vendor BSP without forking it (overlays, `.bbappend`, `BR2_EXTERNAL`, devtool).
- Choosing flash layout and filesystem; making a rootfs read-only; building images for NAND or eMMC.
- Designing init, services, watchdogs, field updates and rollback.
- Power management settings (CPUFreq, idle, runtime PM, suspend).

## Workflow: bring-up order

1. **Pick the build approach** (table below) and the kernel and Yocto or Buildroot release. Prefer an LTS.
2. **Start from the vendor or reference BSP** that already boots your SoC. Prove its stock image boots first.
3. **Get a console.** Serial first; most failures are diagnosed from the boot log.
4. **Bootloader:** confirm boot stages, load the kernel, device tree and rootfs, and understand where the
   environment is stored. See [bootloader-uboot-devicetree.md](references/bootloader-uboot-devicetree.md).
5. **Kernel and device tree:** configure from the board defconfig, build image, dtb and modules.
   See [kernel-build-and-boot.md](references/kernel-build-and-boot.md).
6. **Root filesystem:** minimal first (BusyBox), then your services.
   See [rootfs-and-initramfs.md](references/rootfs-and-initramfs.md) and [init-systems.md](references/init-systems.md).
7. **Customize in your own layer or external tree**, never in the vendor tree.
   See [customizing-images-and-overlays.md](references/customizing-images-and-overlays.md).
8. **Decide storage and update strategy early** (flash type, partitions, A/B, rollback).
   See [flash-storage-and-filesystems.md](references/flash-storage-and-filesystems.md) and
   [updates-and-ota.md](references/updates-and-ota.md).
9. **Then tune:** boot time, size, power. See [power-management.md](references/power-management.md).
10. **Make it reproducible:** pinned layer revisions or a saved defconfig, a CI build, license manifest.

## Buildroot or Yocto?

| Situation | Choose |
|---|---|
| Small rootfs (single-digit MB), one product, small team or newcomers | Buildroot |
| Fast first build, simple mental model (Makefiles and Kconfig) | Buildroot |
| Many machines or product variants, vendor BSP layers, SDK, runtime packages, custom distro | Yocto |
| Need long incremental builds to stay cheap through the shared state cache | Yocto |
| Limited build hardware | Buildroot |

Both can produce a flashable image; Buildroot often needs a rebuild when configuration changes, Yocto
costs more disk, RAM and learning time. See [buildroot-and-yocto.md](references/buildroot-and-yocto.md).

## Core rules

### Toolchain and build

- Match the toolchain to the target CPU, FPU and ABI; mismatched float ABI shows up as "not found" at exec time.
- Pick the C library deliberately (glibc for features and systemd, musl or uClibc-ng for size).
- Cross-compile with the sysroot and `pkg-config` pointing at the target, never at the host.
- Use the build system's toolchain for everything so libraries and headers stay consistent.
  See [toolchains-and-cross-compiling.md](references/toolchains-and-cross-compiling.md).

### Bootloader and kernel

- Know the stage chain (ROM, SPL, U-Boot, kernel) and where each stage is stored.
- The kernel needs the right device tree and command line (`console=`, `root=`, `rootfstype=`, `rw/ro`).
- Boot from a known-good device tree; change one thing at a time and keep the serial log.
- Prefer modules for rarely used drivers, built-in for what the rootfs needs to mount.
- Keep your patches as patch files in a layer or external tree, not edits to a checkout.

### Root filesystem and init

- Minimum viable rootfs: init, shell, libraries, `/dev`, `/proc`, `/sys`, `/tmp`, and a login path.
- BusyBox init for a handful of daemons; systemd when you need dependencies, supervision and watchdogs
  and can afford the size and a glibc toolchain.
- Run services under a supervisor, enable the hardware watchdog, and make a panic reboot.
- Never hand-edit a rootfs that a build system generates; change the recipe or overlay.

### Storage and updates

- Raw NAND: UBI plus UBIFS; managed flash (eMMC, SD): ext4 or F2FS; immutable OS: SquashFS plus a small
  writable area.
- Make the OS partition read-only and keep mutable data on its own partition.
- Choose an atomic update path (A/B image, or OSTree) with boot-count rollback and signed images.
  Updating files in place on a field device is a bug waiting to happen.
- Plan for writes: wear, discard or TRIM, and power-cut recovery.

### Power

- Frequency scaling alone does not save energy; voltage does. Measure at the supply.
- Enable tickless idle, make sure idle drivers and runtime PM exist, and configure wake sources before
  using suspend.

## Review checklist

- [ ] Build is reproducible: pinned layer or package revisions, saved defconfig, documented host setup
- [ ] Customizations live in your layer, external tree or overlay, with patches as files
- [ ] Layer branches all match the same Yocto release
- [ ] Toolchain ABI, libc and kernel headers match what is on the target
- [ ] Console log captured; kernel command line and device tree reviewed
- [ ] Rootfs read-only where possible; writable data isolated; tmpfs sizes capped
- [ ] Init supervises critical services; watchdog and panic reboot configured
- [ ] Update path is atomic, signed, rollback-tested, and power-cut tested
- [ ] Flash layout accounts for UBI or controller overhead, bad blocks and wear
- [ ] Licenses collected (`legal-info` in Buildroot, license manifest in Yocto) and open-source obligations noted
- [ ] Debug and development extras (SSH keys, empty root password, debug packages) removed from release images

## Reference map

| File | Read when |
|---|---|
| [toolchains-and-cross-compiling.md](references/toolchains-and-cross-compiling.md) | Choosing or inspecting a toolchain, ABI and libc, cross-compiling Autotools or CMake projects |
| [bootloader-uboot-devicetree.md](references/bootloader-uboot-devicetree.md) | Boot stages, U-Boot commands and environment, device tree essentials, porting U-Boot |
| [kernel-build-and-boot.md](references/kernel-build-and-boot.md) | Choosing, configuring and building a kernel, modules, boot parameters, porting to a new board |
| [rootfs-and-initramfs.md](references/rootfs-and-initramfs.md) | Building a root filesystem by hand, BusyBox, device nodes, initramfs, NFS root |
| [buildroot-and-yocto.md](references/buildroot-and-yocto.md) | Choosing a build system; Buildroot layout; Yocto layers, recipes, devtool, distro, debugging, BitBake syntax |
| [customizing-images-and-overlays.md](references/customizing-images-and-overlays.md) | Adding a peripheral, device tree overlays, custom app, kernel and U-Boot patches in Yocto and Buildroot |
| [flash-storage-and-filesystems.md](references/flash-storage-and-filesystems.md) | NOR, NAND, eMMC, MTD, UBI/UBIFS, ext4, F2FS, SquashFS, read-only layouts |
| [updates-and-ota.md](references/updates-and-ota.md) | A/B and recovery updates, OSTree, rollback, Mender, SWUpdate, RAUC, OTA design and security |
| [init-systems.md](references/init-systems.md) | BusyBox init, System V, systemd units, restart and watchdog supervision |
| [userspace-hardware-access.md](references/userspace-hardware-access.md) | Discovering drivers, sysfs, GPIO, LEDs, I2C, SPI from user space; driver interface choices |
| [power-management.md](references/power-management.md) | CPUFreq, CPUIdle, tickless, runtime PM, suspend, measuring power |

## Version notes

Source books target roughly Linux 5.x to 6.x, Yocto 5.0 (scarthgap), Buildroot 2024.02 and systemd 255.
Interfaces change: Yocto override syntax (colon form since about 3.4), sysfs GPIO (superseded by the GPIO
character device), systemd option names, U-Boot environment handling, and devtool behaviour. Verify
against your own release before copying a command.

## Sources

Synthesised from *Mastering Embedded Linux Development, 4th ed.* (chapters 1 to 11, 13 and 14) and *Embedded
Linux Essentials Handbook* (chapters 2 to 7 for U-Boot, kernel fundamentals, overlays, Yocto and Buildroot customization). All wording is
original; per-file attributions are at the end of each reference. Not covered here: Python packaging,
containers and CI, process and memory internals, and tracing and profiling tools (see the planned
`embedded-linux-perf-debug` skill).
