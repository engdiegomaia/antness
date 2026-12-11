Choosing storage and a filesystem for embedded Linux: NOR, NAND, managed flash, MTD, UBI, and read-only layouts.

## Contents

- [Storage types at a glance](#storage-types-at-a-glance)
- [NOR flash](#nor-flash)
- [NAND flash](#nand-flash)
- [Managed flash (SD, eMMC, UFS, USB)](#managed-flash-sd-emmc-ufs-usb)
- [Bootloader access](#bootloader-access)
- [MTD subsystem](#mtd-subsystem)
- [Flash translation layer duties](#flash-translation-layer-duties)
- [Filesystems for raw flash](#filesystems-for-raw-flash)
- [UBI and UBIFS](#ubi-and-ubifs)
- [Filesystems for managed flash](#filesystems-for-managed-flash)
- [Read-only and volatile layouts](#read-only-and-volatile-layouts)
- [Storage strategy](#storage-strategy)
- [Pitfalls](#pitfalls)

## Storage types at a glance

| Type | Capacity (typical) | Access | Reliability notes | Filesystem family |
|---|---|---|---|---|
| NOR | Small (MB range) | Byte/word read, memory-mapped, execute in place | Robust; erase cycles about 1 K to 1 M | JFFS2, UBIFS, SquashFS read-only |
| Raw NAND | MB to tens of GB | Page read and write, block erase, needs ECC | Bad blocks, bit flips; SLC best, TLC as few as ~1 K cycles | UBI plus UBIFS (JFFS2, YAFFS2 older) |
| Managed (eMMC, SD, UFS, USB) | Large | Block device with an on-chip controller | Quality varies; the controller hides the details | ext4, F2FS, SquashFS |

Robustness under power loss is the main selection criterion. The storage type constrains which
filesystems are safe.

## NOR flash

- Erase blocks (for example 128 KB); erase sets bits to 1; programmed per word.
- Memory-mapped, so a bootloader can run directly from it and a small system can use execute-in-place.
- Standard register interface: CFI. U-Boot and Linux have generic CFI drivers.
- Expensive per bit and low density, so it is used for bootloaders and small images.

## NAND flash

- Cell types: SLC (1 bit), MLC (2), TLC (3). More bits per cell means lower endurance and heavier ECC.
  Choose SLC when reliability matters.
- Erase blocks of 16 KB to 512 KB; read and write in pages (usually 2 or 4 KB); not byte addressable, so
  code and data are copied to RAM first.
- ECC: simple Hamming for SLC (one-bit correction), BCH or stronger for MLC/TLC, often in hardware.
- Each page has an out-of-band (OOB, spare) area for ECC and bad-block markers (roughly 64 bytes for a 2 KB
  page on SLC). Several parts of the system care about the OOB layout: boot ROM, bootloader, kernel MTD,
  filesystem and image tools. They must all agree, or the bootloader writes data the kernel cannot read.
- Factory bad blocks are normal (up to a couple of percent). Blocks can also fail later; drivers mark them bad.
- A NAND controller (usually in the SoC) needs drivers in both bootloader and kernel. The standard chip
  interface is ONFI.

## Managed flash (SD, eMMC, UFS, USB)

- A controller with a flash translation layer presents sectors like a disk, so ordinary filesystems work.
- SD/MMC cards: sectors of 512 bytes, 4-bit bus, preformatted FAT. Quality and firmware vary widely;
  question their use for deep-embedded, long-life storage, especially with FAT.
- eMMC: soldered MMC, 4- or 8-bit, intended for OS storage, usually unformatted. Common choice for products.
- UFS: soldered, high-speed serial, faster than eMMC, SCSI command set.
- USB flash drives: USB mass storage over a controller; mostly for data exchange.
- CompactFlash appears as an IDE disk; mostly historical.
- Linux drivers: `mmcblk` for MMC/SD/eMMC, `sd` for SCSI-like devices, `usb_storage` plus `sd` for USB.
- The FTL is hidden, so you cannot verify its behaviour; pick vendors you trust.

## Bootloader access

U-Boot needs a driver for each medium (see [bootloader-uboot-devicetree.md](bootloader-uboot-devicetree.md)):

- NOR: erase then `cp.b` from RAM to the flash address; `filesize` is set by the load command.
- NAND: the `nand` command with `erase`, `write` and `read`; reads files from JFFS2, YAFFS2 and UBIFS.
- MMC: `mmc read` and `mmc write` for raw data; reads FAT and ext4 files.

## MTD subsystem

MTD (Memory Technology Device) handles raw NOR and NAND. Three layers: core, chip drivers, user-level
interfaces.

**Partitioning** (choose one):

1. Kernel command line with `mtdparts` (needs `CONFIG_MTD_CMDLINE_PARTS`): chip id, then a list of
   `size(name)` entries; `ro` makes a partition read-only; `-` means the remainder.
2. Device tree partitions (the usual modern way).
3. Platform data `mtd_partition` (deprecated; only in old BSPs).

Check with `cat /proc/mtd`, `/sys/class/mtd/`, and `mtdinfo`.

**User interfaces:**

| Node | Use |
|---|---|
| `/dev/mtdN` (char, major 90) | Raw access: read, program, `ioctl` to erase and handle OOB |
| `/dev/mtdblockN` (block, major 31) | Block device with no bad-block handling, wear leveling or FTL; only for read-only filesystems on reliable flash |

**mtd-utils** (all use the char device): `flash_erase` (add `-j` for JFFS2 clean markers), `nanddump`,
`nandwrite` (skips bad blocks), `nandtest`, `mtdinfo`, plus the JFFS2 and UBI tools. For NOR you can
`cp` into the device; for NAND never use `cp`, because it fails at the first bad block. Use `nandwrite`.

Extras: `CONFIG_MTD_OOPS` with `console=ttyMTDN` stores oops and panic logs in an MTD partition;
`CONFIG_MTD_NAND_NANDSIM` simulates NAND in RAM, including bad blocks and bit flips, for testing.

## Flash translation layer duties

Needed because erase blocks are large, erase cycles are limited, and NAND has bad blocks:

| Duty | Reason |
|---|---|
| Sub-allocation | Filesystems prefer small units; flash erases big blocks |
| Garbage collection | Reclaims blocks with stale data |
| Wear leveling | Spreads erases across blocks |
| Bad-block handling | Avoids blocks marked bad |
| Robustness | Survives sudden power loss |

Where it lives: in the filesystem (JFFS2, YAFFS2, UBIFS), in the block layer (UBI), or in a device
controller (managed flash).

## Filesystems for raw flash

| Filesystem | Notes |
|---|---|
| JFFS2 | Log-structured, compresses, NOR or NAND. Mount time grows with partition size (the whole log is scanned; roughly seconds per MB on old hardware). Summary nodes help (about 2x to 5x faster mount for roughly 5% space). Writes are synchronous. Not the best choice today |
| YAFFS2 | Log-structured for NAND, faster mount and GC, no compression. Not in mainline Linux; needs patching. Image tool OOB layout can conflict with MTD |
| UBIFS on UBI | Current choice for raw NAND (and workable on NOR). Fast mount of the filesystem, write-back cache, journal |

JFFS2 workflow: `flash_erase -j` then mount (`mtd6`, not `/dev/mtd6`, or `/dev/mtdblock6`), or build an
image with `mkfs.jffs2` (erase block size, padding; omit clean markers for NAND) and `sumtool` for
summary nodes. Root on JFFS2 needs `rootfstype=jffs2` and an mtdblock root on the command line.

## UBI and UBIFS

UBI is a volume manager over an MTD partition. It maps physical erase blocks (PEB) to logical ones
(LEB), skips bad blocks, tracks erase counts and levels wear across all volumes in the partition. Putting
a static rootfs and a busy data area as two volumes in one MTD partition levels wear across both.

Runtime steps:

1. `ubiformat /dev/mtdN -s <min I/O size>` (preserves erase counts; use the page size if unsure).
2. `ubiattach` on the MTD device creates `/dev/ubiX` (attach time grows with PEB count; the fastmap option
   `CONFIG_MTD_UBI_FASTMAP` checkpoints the mapping to shorten it).
3. `ubimkvol` creates volumes (`/dev/ubiX_Y`); `ubinfo` shows capacity.
4. Mount UBIFS on the volume.

Capacity: each LEB is smaller than a PEB by two pages for UBI headers, and some blocks are reserved for
future bad blocks. Account for this when sizing images.

UBIFS properties: sub-allocation, garbage collection, on-flash index (fast mount), write-back cache
(call `fsync` or `fdatasync` at critical points), a journal with a 4 MB minimum so it suits only
bigger devices.

Image build is two steps: `mkfs.ubifs` (needs min I/O size `-m`, LEB size `-e`, max LEB count `-c`), then
`ubinize` with a config file describing volumes (one volume may be auto-resize); program the result with
`ubiformat -f` or from the bootloader. Root on UBIFS needs `ubi.mtd=` and `rootfstype=ubifs` with a
`root=ubiX:name` style argument. Verify exact syntax for your kernel.

SquashFS on NAND: enable `CONFIG_MTD_UBI_BLOCK` for a read-only block device per UBI volume.

## Filesystems for managed flash

| Filesystem | Notes |
|---|---|
| ext4 | Stable, journaled, fast recovery; common on eMMC. Journal adds writes; a non-removable battery device may drop it. Mount with `-o discard` or run `fstrim` periodically. Run non-interactive `fsck` before mounting user data |
| F2FS | Log-structured and flash-aware (merged in Linux 3.8); aligns to page and erase sizes; good write performance; no offline image tool at the time of the book |
| FAT (vfat) | Needed for exchange and some boot ROMs; prone to corruption; FAT32 volume limit 32 GB; exFAT has no mainline kernel driver and has licensing concerns |
| SquashFS | Read-only compressed; best ratio for immutable rootfs; must sit on reliable flash |

Build ext images offline with `genext2fs` (device table for permissions) then `tune2fs` to upgrade to ext4,
or use Buildroot and Yocto which do this.

**Discard/TRIM:** the controller's FTL does not know which sectors a deleted file freed. TRIM (SATA/SCSI)
or ERASE (MMC), exposed in Linux as discard, tells it. Check `/sys/block/<dev>/queue/discard_*`; zeros mean
unsupported.

**Find geometry:** vendors rarely publish page and erase block sizes. Tools such as flashbench infer them
by timing reads across power-of-two boundaries (a jump marks a page or erase-block edge).

## Read-only and volatile layouts

- Making rootfs read-only (`ro` on the command line, or SquashFS) removes accidental overwrites.
  Items that still need writes: `/etc/resolv.conf`, user/password files, `/var/lib`, `/var/log`. Solve with
  symlinks into tmpfs, a small writable partition, or an overlay.
- In Yocto, `IMAGE_FEATURES += "read-only-rootfs"`. Yocto already mounts `/run` and `/var/volatile` as
  tmpfs; Buildroot symlinks volatile `/var` paths into tmp.
- tmpfs for `/tmp` and volatile data: `mount -t tmpfs tmp_files /tmp -o size=...`. Always cap the size;
  the default limit is half of RAM.
- Running the whole rootfs from RAM (initramfs) means damage is not permanent.

## Storage strategy

Split data into three classes:

1. **Permanent read-write** (configuration, network settings, passwords, logs worth keeping): UBIFS on
   raw NAND, ext4 or F2FS on managed flash, JFFS2 on small NOR.
2. **Permanent read-only** (OS, application): any filesystem mounted `ro`, SquashFS to save space.
3. **Volatile**: tmpfs only.

Minimise writes (TLC may allow ~1 K erases), keep a recoverable boot path, and plan how the partitions
are updated (see [updates-and-ota.md](updates-and-ota.md)).

## Pitfalls

- Using `cp` to write NAND, or `mtdblock` for read-write filesystems.
- Mismatched OOB layout between bootloader, kernel and image tool.
- Formatting a UBI partition with `flash_erase` instead of `ubiformat` (loses erase counts).
- Not accounting for the LEB being smaller than the PEB when sizing UBIFS images.
- Uncapped tmpfs filling RAM.
- Trusting cheap SD cards or FAT for critical data.
- Leaving ext4 journal or `discard` decisions unexamined on write-limited media.
- Mounting JFFS2 with the wrong device name form (it wants `mtdN` or an mtdblock node).

Sources: Mastering Embedded Linux Development (4th ed.), ch 9 (flash memory, MTD, JFFS2, YAFFS2, UBI/UBIFS, managed flash filesystems, discard, read-only and tmpfs layouts). Exact command-line parameters for UBIFS root mounting are not reproduced from the book; verify against your kernel documentation.
