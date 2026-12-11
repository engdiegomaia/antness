Boot sequence, what a bootloader hands to the kernel, device tree essentials, and working with U-Boot (build, commands, environment, images, porting).

## Contents

- [What a bootloader does](#what-a-bootloader-does)
- [Boot stages](#boot-stages)
- [Handing over to the kernel](#handing-over-to-the-kernel)
- [Device tree essentials](#device-tree-essentials)
- [Building U-Boot](#building-u-boot)
- [Getting the first image onto a board](#getting-the-first-image-onto-a-board)
- [U-Boot commands and environment](#u-boot-commands-and-environment)
- [Loading and booting](#loading-and-booting)
- [Porting U-Boot to a new board](#porting-u-boot-to-a-new-board)
- [Falcon mode](#falcon-mode)
- [Pitfalls](#pitfalls)

## What a bootloader does

Two jobs: bring the system up just far enough, and load the kernel. A maintenance mode (usually a serial
console) for updating boot configuration and images, and diagnostics, is a subsidiary job. After the kernel
runs, the bootloader's memory is reclaimed.

At reset only one CPU core, some on-chip SRAM and a few basic peripherals work. DRAM is not configured and
storage controllers (NAND, MMC) are not initialized.

## Boot stages

Older systems mapped NOR flash at the reset vector, so the bootloader ran in place, initialized DRAM, copied
itself and loaded the kernel. With other storage it becomes a multi-stage, SoC-specific sequence:

| Stage | Where it runs | Role |
|---|---|---|
| ROM code | On-chip, vendor proprietary | Loads a small piece of code from preprogrammed locations (NAND pages, SPI flash, MMC sectors or a named file such as `MLO`, or a serial/USB/Ethernet byte stream used for factory loading) into SRAM. Cannot initialize DRAM |
| SPL (secondary program loader) | SRAM (4 KB to a few hundred KB) | Sets up the memory controller and essentials, then loads the next stage into DRAM. Minimal or no user interaction. May contain vendor binary blobs |
| TPL/full bootloader (for example U-Boot proper) | DRAM | Command line, scripts, loads kernel (plus device tree and initramfs) |

Some SoCs add steps (for example secure firmware and separate small cores: the book's BeaglePlay flow uses
a Cortex-R5F SPL bundled with vendor security firmware, Trusted Firmware-A for the Cortex-A53, then
U-Boot SPL and proper). Always read the board's boot-flow document.

## Handing over to the kernel

The bootloader must pass: a pointer to hardware configuration information and a pointer to the kernel
command line. Details are architecture specific. Optionally it passes the location of an initial RAM disk
(initramfs) and a device tree blob. The command line is an ASCII string that tells Linux, among other
things, where the root filesystem is.

History: PowerPC passed a board-info pointer and 32-bit Arm passed ATAGS plus a machine number, which led to
board-specific kernels and platform data. Device trees (Arm from Linux 3.8, 2013) let one kernel binary
serve many boards.

## Device tree essentials

- A device tree is static data describing hardware, not code. It is loaded by the bootloader and passed to
  the kernel (or bundled with it).
- Source `.dts` and include files `.dtsi`; compiled with `dtc` into a binary `.dtb`. `dtc` checks only basic
  syntax and gives poor error messages. Complex trees should be built through the kernel build system,
  which also runs the C preprocessor so constants can be shared.
- Structure: a root node `/` with child nodes; each node has a name (optionally `name@address`) and
  properties.
- `compatible` is matched by the kernel against driver match tables (`of_device_id`) to bind a driver.
  `device_type` gives the class. `reg` is address and size in 32-bit cells; the number of cells comes from
  `#address-cells` and `#size-cells` in an ancestor (defaults are 1, but state them explicitly).
- Connections between nodes use labels and phandles: for example `interrupt-parent` and `interrupts` refer
  to an interrupt controller whose `#interrupt-cells` defines the specifier format. Bindings documents are in
  the kernel's `Documentation/devicetree/bindings`.
- SoC-family `.dtsi` files declare peripherals as `status = "disabled"`; the board file references a node by
  label (`&mmc1`) and overrides properties (`status = "okay"`, pin control, regulator). Layering avoids
  duplication across board variants.
- Treat the `.dts` as part of the BSP you receive from a vendor.

## Building U-Boot

- Clone the Git repository and check out a release tag. `configs/` holds more than a thousand board
  defconfigs; board documents are under `doc/board`. Use `make <board>_defconfig`, then `make menuconfig`.
- Set `ARCH` and `CROSS_COMPILE`. Modern SoCs can need several builds with different toolchains (32-bit
  for small cores, 64-bit for the main CPU) plus vendor firmware images combined by a vendor image tool.
- Output files: `u-boot` (ELF for debuggers), `u-boot.bin` (raw), `u-boot.img` (with U-Boot header),
  `u-boot.srec`; board-specific SPL images as documented for that SoC.
- Where the book used a vendor fork rather than mainline because board support was new, it advises using the
  same repository and commit as the documentation. Prefer mainline when the board is supported.

## Getting the first image onto a board

With a JTAG debug interface you can load U-Boot into RAM and have it program flash; details are board
specific. With a boot ROM that can boot from SD, serial or USB, copy the images to a prepared SD card
(partition table with a FAT boot partition and an ext4 partition). Triple-check the device name when
partitioning a card (`lsblk`); mistaking the host disk is a real hazard, so use a script with sanity checks.

## U-Boot commands and environment

- Serial command line; `help`, `help <command>`. Numbers default to hexadecimal. The simple default shell has
  no line editing; the Hush shell can be configured for a richer interpreter.
- Environment: `name=value` pairs. `setenv name value` (no `=`), `printenv`, `saveenv`. Storage options: raw
  flash blocks (often with a redundant copy), a reserved sector range or `uboot.env` file on eMMC/SD, or
  EEPROM.
- `bootcmd` runs automatically after `bootdelay` seconds; any key interrupts. Chain commands with
  semicolons (escaped with `\` when set interactively).

Before changing a boot flow, separate the SoC's immutable boot ROM stage from the mutable bootloader
you build. Identify which stage initializes DRAM, which image format each stage expects, and the
handoff contract to the next stage. Use the serial console to inspect environment variables and
command availability; a board's U-Boot configuration determines which commands and drivers exist.
For a new board, begin with the closest supported defconfig and adapt board integration only after
confirming the target's actual boot-media and ROM requirements. Custom U-Boot commands are appropriate
when a product has a stable, board-specific operation that is awkward to express as a boot script;
keep recovery and manufacturing access available while doing so.

## Loading and booting

- U-Boot tags blobs with a 64-byte header made by `mkimage` (from `u-boot-tools`): architecture, OS, type,
  compression, load address, entry point, name.
- Load from storage: `mmc rescan`, then `fatload mmc <dev>:<part> <addr> <file>` (device counted from zero,
  partition from one). Choose a RAM address that is not used by U-Boot.
- Load over the network with TFTP: run a TFTP daemon on the host (UDP 69, allow it through firewalls) and use
  static addresses for simplicity. This gives fast iteration while developing.
- Flash: `nand read`, `nand write` and similar commands for raw flash.
- `bootm <kernel addr> <ramdisk addr> <dtb addr>`; use `-` for a missing initramfs when a dtb exists.

## Porting U-Boot to a new board

Starting from the nearest existing board (a custom board "Nova" derived from BeaglePlay in the book):

1. Copy the defconfig to `configs/<board>_defconfig` and change the target option.
2. Add `board/<vendor>/<board>/` with `Kconfig`, `MAINTAINERS`, `Makefile` and board C code; hook the Kconfig
   into `arch/<arch>/Kconfig`.
3. Copy the board header in `include/configs/` (named by the board's `SYS_CONFIG_NAME`) and adjust the guard
   macro, prompt and target option.
4. Configure with `menuconfig` (environment location, default `bootcmd`), build, test, and capture the
   changes as a patch.
Also add the device tree for the board if the vendor's does not match.

## Falcon mode

The SPL can load a kernel directly and skip the full U-Boot: no user interaction or scripts, faster boot.
The book does not cover configuration details.

## Pitfalls

- Expecting DRAM or storage to work in ROM code or early SPL.
- Mixing SPL and full-U-Boot images from different builds.
- Loading the kernel to an address that overlaps U-Boot or the device tree.
- Forgetting `saveenv`, or storing the environment in a place the board cannot write.
- Using the wrong toolchain (32-bit vs 64-bit) for a particular stage.
- Typos in a `.dts` that `dtc` accepts and the kernel silently ignores.
- Partitioning the wrong block device.

Sources: *Mastering Embedded Linux Development*, 4th ed., ch 3; *Embedded Linux Essentials Handbook*,
ch 2 (boot flow, U-Boot drivers and environment, command interface, build and board adaptation).
