How to find drivers and reach GPIO, LEDs, I2C and SPI from user space on a bring-up image, plus how drivers expose interfaces. Writing kernel drivers is in the `linux-device-drivers` skill.

## Contents

- [Driver model basics](#driver-model-basics)
- [Discovering what is loaded](#discovering-what-is-loaded)
- [Finding a driver for your hardware](#finding-a-driver-for-your-hardware)
- [GPIO](#gpio)
- [LEDs](#leds)
- [I2C](#i2c)
- [SPI](#spi)
- [Choosing an interface for your own driver](#choosing-an-interface-for-your-own-driver)
- [Pitfalls](#pitfalls)

## Driver model basics

Drivers keep to "mechanism, not policy": they expose hardware, user space decides what to do (for
example udev loads modules on hotplug).

| Type | User-space handle | Identification |
|---|---|---|
| Character | Device node in `/dev` | Major selects the driver, minor selects the instance |
| Block | Device node, filesystem on top | Major selects the driver, minor ranges cover devices and partitions (for example eight per MMC device) |
| Network | Interface name (`eth0`, `wlan0`), no node | Configured with `ip`, used through sockets |
| Pseudo-filesystem | Files in sysfs, debugfs, procfs | Driver-defined attributes |

Device nodes come from `devtmpfs`, from udev or mdev, or from `mknod` for static nodes. Major numbers are
12 bits and minors 20 bits. The standard list is in `Documentation/admin-guide/devices.txt`.

## Discovering what is loaded

- `/proc/devices`: character and block drivers by major number (does not show how many instances).
- `ip link` (or `ip a`): network interfaces.
- `lsusb`, `lspci`: bus devices.
- **sysfs** shows objects as directories, attributes as files and relationships as symlinks:
  - `/sys/devices`: the hardware topology by bus (`system`, `virtual`, `platform` always exist).
  - `/sys/class`: software view by driver class (`tty`, `net`, `input`, `leds`, ...). Each instance
    links to its device; `device` and `subsystem` links point to hardware and class, and a `dev`
    attribute holds `major:minor`, which udev uses to create nodes.
  - `/sys/block`: one directory per block device.
- Many attributes are writable and tune the driver at runtime.

## Finding a driver for your hardware

Prefer mainline drivers. Vendor-supplied drivers are often binary blobs or built for a different kernel
version. Search the kernel tree for the chip name and the device tree bindings before writing anything,
check a newer kernel or the vendor's kernel fork, and only write your own driver when nothing exists
(for example an FPGA-connected custom device).

## GPIO

`gpiolib` is the in-kernel infrastructure; GPIOs come from SoC banks (often 32 per register), PMICs and I2C
or SPI expanders, behind a pin mux.

The book uses the legacy sysfs interface (`CONFIG_GPIO_SYSFS`):

1. Find the chip: `/sys/class/gpio/gpiochipN` with `base` and `ngpio`.
2. Export a line: write its number to `export`; this creates `gpioN/`.
3. `direction` (`in`/`out`), `value` (0/1), `active_low` to invert, `edge` (`none`, `rising`, `falling`,
   `both`) for interrupts, `unexport` to release.
4. To wait for edge interrupts without polling, open `value`, register it with `epoll` for `EPOLLPRI`
   and block in `epoll_wait` (better scaling than `select` or `poll`).

**Dated:** the sysfs GPIO interface is deprecated in favour of the GPIO character device
(`/dev/gpiochipN`, used through libgpiod and tools such as `gpioinfo`, `gpioget`, `gpioset`, `gpiomon`).
Use the character device for new work and verify what your kernel supports. Bit-banging buses from user
space rarely gives better than millisecond timing without a real-time kernel.

## LEDs

The `leds` class (`CONFIG_LEDS_CLASS`, drivers in `drivers/leds/`) is richer than raw GPIO. Files under
`/sys/class/leds/<name>/`:

- `brightness`: 0 to `max_brightness` (non-zero is simply on if there is no dimming).
- `trigger`: selected event shown in brackets (`none`, `heartbeat`, `timer`, disk activity, `cpu`, ...).
  Choose `none` to drive it by brightness. `timer` adds delay on/off files; hardware timers blink without
  CPU load.
- LED names come from the device tree; escape colons in shell paths with a backslash.

## I2C

- Two-wire master/slave bus with 7-bit addresses (112 usable). One node per controller: `/dev/i2c-N`
  (needs `i2c-dev`).
- `i2c-tools`: `i2cdetect`, `i2cdump`, `i2cget`, `i2cset`. `i2cdetect` can leave a device or bus in a bad
  state, so avoid probing blindly on production hardware.
- Typical transaction: write a register address byte, then read or write data bytes. Programs use `ioctl`
  on the node to select the slave address. Check device data-sheet endianness when assembling multi-byte values.
- If a kernel driver already owns the device, user-space access conflicts with it.

## SPI

- Faster (tens of MHz), four wires, full duplex, one chip select per device.
- Enable `CONFIG_SPI_SPIDEV` for generic nodes named `spidev<bus>.<cs>`, controlled with `ioctl`.
  Examples are under `Documentation/spi/`. The device must be described in the device tree for spidev
  binding; check current kernel rules about the compatible string.

## Choosing an interface for your own driver

| Mechanism | Use for |
|---|---|
| Byte stream (`read`/`write`) | Serial-style devices |
| `ioctl` | Commands with arguments that do not fit a stream |
| sysfs attributes | Preferred for small configuration and status values |
| `mmap` | Direct access to buffers or registers |
| `fasync`/signals (`kill_fasync`) | Notify user space |
| debugfs | Debug-only data |
| procfs | Deprecated for new code unless process related |
| netlink | Kernel to user messaging via sockets |

Follow the principle of least astonishment. A minimal character driver registers a major, creates a device
class and devices so udev can make nodes, and fills a `file_operations` table with open, release, read
and write. Build it as an out-of-tree module against your target's kernel (see
[kernel-build-and-boot.md](kernel-build-and-boot.md)).

## Pitfalls

- Assuming a class directory exists because the driver registered a major only; class and device creation
  is what lets udev make nodes.
- Using deprecated sysfs GPIO in new designs.
- Hard-coding GPIO numbers that shift between kernels (numbers depend on controller probe order).
- Probing an I2C bus with `i2cdetect` on a live system.
- Mixing user-space and kernel access to the same peripheral.

Sources: *Mastering Embedded Linux Development*, 4th ed., ch 11 (drivers and user-space device access: driver types, sysfs, GPIO, LEDs, I2C, SPI, driver interfaces, minimal driver). GPIO character-device guidance is added as the modern replacement; verify against your kernel. Chapter 12's add-on-board prototyping workflow is covered separately in [linux-add-on-board-prototyping.md](../../hardware-board-bringup/references/linux-add-on-board-prototyping.md).
