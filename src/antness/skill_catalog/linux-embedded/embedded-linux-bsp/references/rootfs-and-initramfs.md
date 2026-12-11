Hand-building a root filesystem (roll your own): layout, BusyBox, libraries, device nodes, initramfs, users, networking, images and NFS root.

## Contents

- [When roll-your-own makes sense](#when-roll-your-own-makes-sense)
- [Contents of a minimal root filesystem](#contents-of-a-minimal-root-filesystem)
- [Layout and permissions](#layout-and-permissions)
- [BusyBox and ToyBox](#busybox-and-toybox)
- [Libraries](#libraries)
- [Device nodes](#device-nodes)
- [proc, sysfs and mounting](#proc-sysfs-and-mounting)
- [initramfs](#initramfs)
- [init, users and services](#init-users-and-services)
- [Networking and name resolution](#networking-and-name-resolution)
- [Disk images and NFS root](#disk-images-and-nfs-root)
- [Pitfalls](#pitfalls)

## When roll-your-own makes sense

Building a root filesystem by hand is educational and occasionally right when RAM or storage is very
limited, for demos, or when requirements do not fit a build system. For real products use Buildroot or Yocto
(see [buildroot-and-yocto.md](buildroot-and-yocto.md)). Knowing the manual steps explains what those tools
automate.

## Contents of a minimal root filesystem

The kernel mounts a root filesystem either from an initramfs handed over by the bootloader or from the
block device in `root=`. Then it runs the first program (`init`), and its job is done.

A minimal system needs: `init`, a shell and utilities, daemons, shared libraries, configuration under `/etc`,
device nodes, `/proc` and `/sys` mounts, installed kernel modules if any, plus the application and its data.
The kernel only requires the program named by `init=`/`rdinit=`; layout otherwise follows the Filesystem
Hierarchy Standard by convention (`/bin`, `/sbin`, `/dev`, `/etc`, `/lib`, `/proc`, `/sys`, `/tmp`, `/usr`,
`/var`). `/sbin` differs from `/bin` only in not being on a non-root user's path.

## Layout and permissions

- Assemble the image in a staging directory on the host (the book uses `~/rootfs`).
- Every process has a UID and GIDs; root is UID 0. Each file has an owner, a group and a mode of three
  rwx triplets (owner, group, others), written in octal (644, 755, 600). A leading octal digit adds SUID (4),
  SGID (2) and sticky (1). `ping` is the classic SUID-root program.
- Restrict sensitive resources to root and run as few programs as root as possible; for example `/dev/mem`
  should be root-owned with mode 600.
- Staging files belong to you, not root, and `chown` needs root; working as root all the time is a bad idea.
  The fix is to set ownership when producing the image: `cpio --owner root:root`, a device table, or a copy
  of the tree with `chown -R 0:0`.

## BusyBox and ToyBox

- BusyBox implements about 50 or more essential utilities in a single binary of applets (over 300
  available, including init, shells and even `vi`). The `main` dispatches on `argv[0]`, so a symbolic link
  per applet (`/bin/cat -> busybox`) makes it behave like separate tools. It uses Kconfig/Kbuild; a default
  config builds to about 1,100 KB and you can trim applets.
- Build: set `CROSS_COMPILE`, configure (`defconfig` or `menuconfig`), set the install destination to your
  staging directory in menuconfig, `make`, `make install`.
- Shells available: bash, ash, hush. An interactive shell is for development; production often omits it.
- ToyBox is a smaller, BSD-licensed alternative that emphasizes POSIX compliance; Android uses it.

## Libraries

- Either link statically (large if there is more than a couple of programs), copy all shared libraries from
  the toolchain sysroot (simple, but a full glibc with locales is about 22 MB in the book's build; musl or
  uClibc-ng are much smaller), or cherry-pick.
- To cherry-pick, use `readelf -a <binary>` and look for "program interpreter" and "Shared library" lines,
  copy those files (following symlinks) from the sysroot, and repeat for each program.
- Plugin libraries loaded at run time (name service switch libraries) do not appear in `readelf` output.
- Strip symbol tables from binaries and libraries on the target image; the book saved about 28% on `libc`.

## Device nodes

Devices are files (except network interfaces). Block devices are mass storage, character devices are most
others. Create with `mknod <name> <c|b> <major> <minor>` (needs root; `-m` sets the mode). BusyBox needs only
`console` (mode 600) and `null` (mode 666) to boot. Better ways:

| Method | Notes |
|---|---|
| `devtmpfs` (`CONFIG_DEVTMPFS`, optionally `CONFIG_DEVTMPFS_MOUNT`) | Kernel creates nodes for devices it knows; the automount option does not apply to an initramfs |
| `mdev` (BusyBox) | `mdev -s` scans `/sys`; register as the hotplug helper for new devices; `/etc/mdev.conf` sets owner and mode |
| udev or systemd-udev | Full device manager on larger systems |
| Static `mknod` | No boot-time cost, so it can win when boot time is critical |

## proc, sysfs and mounting

`proc` exposes processes (`/proc/<pid>`), CPU and interrupt information, and tunables under `/proc/sys`.
`sysfs` presents the driver model. Both are pseudo filesystems formatted on the fly, and some files are
writable. Mount them early (`mount -t proc proc /proc`, `mount -t sysfs sysfs /sys`); without `/proc`, `ps`
does not work. Pseudo filesystems need a dummy device string. Install modules with `modules_install` into
`/lib/modules/<release>`; that couples kernel and root filesystem versions.

## initramfs

A compressed `cpio` archive (kernel needs `CONFIG_BLK_DEV_INITRD`). Three ways to provide it:

1. **Standalone archive** loaded by the bootloader (add a U-Boot header with `mkimage` if needed). Most
   flexible: mix and match kernel and ramdisk. Needs a bootloader that can load it.
2. **Embedded in the kernel** via `CONFIG_INITRAMFS_SOURCE` pointing at the archive. One file; rebuild the
   kernel after every change.
3. **Device table** given to `CONFIG_INITRAMFS_SOURCE` (`dir`, `nod`, `slink`, `file` lines with mode, UID
   and GID), which lets a non-root user create root-owned files and device nodes. The kernel script
   `gen_initramfs.sh` can generate the table from a directory and remap UIDs.

A quick boot uses `rdinit=/bin/sh` on the kernel command line; a script that mounts `/proc` and other things
before starting a shell is a handy rescue or hack. The older `initrd` format is needed only on uClinux.
Size check from the book: about 1.9 MB initramfs, 9.8 MB `Image.gz` and 1 MB U-Boot, so about 13 MB; shrink
by trimming the kernel, BusyBox, and using a smaller C library.

## init, users and services

- BusyBox `init` reads `/etc/inittab` (a default is built in). Entries run scripts at start (`sysinit` such
  as `/etc/init.d/rcS`, where you mount `proc` and `sysfs`; make it executable), start shells (a leading `-`
  makes a login shell with job control, so Ctrl+C works), and `respawn` daemons or `getty`.
  `syslogd -n` under `respawn` is the example logger (log in `/var/log/messages`).
- Users: `/etc/passwd` has seven colon-separated fields (name, hash or `x`, UID, GID, comment, home, shell);
  hashes live in `/etc/shadow` (mode 0600, nine fields); groups in `/etc/group`. An empty root password helps
  development and must not ship. A service account with shell `/bin/false` cannot log in. Run daemons as
  unprivileged users.
- Login prompt: start BusyBox `getty` from `inittab` with `respawn`.

## Networking and name resolution

- BusyBox `ifup`/`ifdown` read `/etc/network/interfaces` (static address or DHCP). DHCP needs a client
  (`udhcpc`) and its default script.
- glibc uses the name service switch (`/etc/nsswitch.conf`) to map users, hosts, services. Copy `networks`,
  `protocols`, `services` from a host, create `/etc/hosts` with at least loopback, and install the NSS plugin
  libraries.

## Disk images and NFS root

- Device-table tools make filesystem images without root: for example `genext2fs` with a table of
  exceptions on top of a staging directory (size in blocks), producing an ext2 image written with `dd` to
  the root partition. JFFS2 and UBIFS use analogous tools (see [flash-storage-and-filesystems.md](flash-storage-and-filesystems.md)).
- Boot with `root=/dev/mmcblkXpY`. Device numbering differs per board (on BeaglePlay eMMC is `mmcblk0` and
  the SD card `mmcblk1`).
- **NFS root** for rapid development: install an NFS server, export the staging directory in `/etc/exports`
  (`sync`, `no_subtree_check`, `no_root_squash`; no space before the options), enable `CONFIG_ROOT_NFS`, and
  pass `root=/dev/nfs nfsroot=<host>:<path> ip=<target ip>` on the command line. Edits on the host appear on
  the target instantly and logs are readable from the host. Ownership is a mess, so export a copy with
  `chown -R 0:0`.
- TFTP for the kernel plus NFS for the rootfs removes flashing from the edit-test loop.

## Pitfalls

- A kernel without `devtmpfs`/`CONFIG_BLK_DEV_INITRD` and an image that assumes them.
- Missing `console` node, so there is no output.
- Forgetting `/proc` and wondering why tools fail.
- Copying libraries but not the program interpreter.
- Everything owned by the developer's UID on the target.
- Shipping an empty root password.
- Rebuilding the initramfs but not the kernel when the archive is embedded.

Sources: Mastering Embedded Linux Development (4th ed.), ch 5 (building a root filesystem).
