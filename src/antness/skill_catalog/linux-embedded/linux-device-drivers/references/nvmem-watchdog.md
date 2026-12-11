# NVMEM and watchdog drivers

Two small, self-contained subsystems: non-volatile memory cells (eFuses, EEPROM, OTP) and
watchdog timers.

## Contents
- [Part 1 — NVMEM](#part-1--nvmem)
  - [Provider driver](#provider-driver)
  - [Device tree: cells](#device-tree-cells)
  - [Consumer API](#consumer-api)
  - [Userspace](#nvmem-userspace)
  - [NVMEM pitfalls](#nvmem-pitfalls)
- [Part 2 — Watchdog](#part-2--watchdog)
  - [Driver structure](#driver-structure)
  - [Timeout bookkeeping and hardware limits](#timeout-bookkeeping-and-hardware-limits)
  - [Taking over a running watchdog](#taking-over-a-running-watchdog)
  - [nowayout and magic close](#nowayout-and-magic-close)
  - [Pretimeout and governors](#pretimeout-and-governors)
  - [Restart handler](#restart-handler)
  - [Userspace interface](#watchdog-userspace-interface)
  - [Watchdog pitfalls](#watchdog-pitfalls)

---

# Part 1 — NVMEM

NVMEM abstracts small non-volatile storage that holds *configuration*, not a filesystem:
SoC eFuses/OTP (i.MX OCOTP, TI efuse), I2C EEPROMs (`at24`), RTC scratch registers, MTD
partitions exposed as cells. Typical payloads: MAC addresses, ADC/sensor calibration, board
revision and serial number, secure-boot key hashes.

The value of the framework is that the *provider* (how to read the bytes) and the *consumer*
(what the bytes mean) are decoupled, and the offsets live in the device tree rather than being
hardcoded in a driver.

## Provider driver

```c
static int my_nvmem_read(void *priv, unsigned int offset, void *val, size_t bytes)
{
        struct my_otp *otp = priv;
        /* read `bytes` starting at `offset` into val */
        return 0;        /* 0 on success, negative errno on failure */
}

static struct nvmem_config cfg = {
        .name       = "my-otp",
        .dev        = dev,
        .owner      = THIS_MODULE,
        .word_size  = 4,
        .stride     = 4,
        .size       = otp_size_bytes,
        .read_only  = true,
        .reg_read   = my_nvmem_read,
        .reg_write  = my_nvmem_write,   /* omit for read-only */
        .priv       = otp,
        .type       = NVMEM_TYPE_OTP,
};
nvmem = devm_nvmem_register(dev, &cfg);
```

| Field | Meaning |
|---|---|
| `word_size` | Smallest addressable unit the hardware reads/writes |
| `stride` | Alignment required of `offset` — a 4-byte-strided fuse bank rejects unaligned cell offsets |
| `size` | Total bytes |
| `read_only` | Exposes the sysfs blob read-only and rejects writes |
| `root_only` | Restrict the sysfs blob to root — use for key material |
| `type` | `NVMEM_TYPE_EEPROM`, `_OTP`, `_BATTERY_BACKED`, `_FRAM`, `_UNKNOWN` |

If the storage is already behind a regmap, you can hand regmap to the NVMEM core instead of
writing `reg_read`/`reg_write` — check which helper your tree provides.

Newer kernels added fields around DT cell discovery (`add_legacy_fixed_of_cells`,
`no_of_node`) and the `nvmem-layouts` mechanism for cells whose offsets are discovered at
runtime (e.g. a U-Boot environment blob). Verify these against your kernel version before
relying on them.

## Device tree: cells

Provider side — child nodes name the cells:

```dts
ocotp: efuse@30350000 {
        compatible = "fsl,imx8mm-ocotp", "syscon";
        reg = <0x30350000 0x10000>;
        #address-cells = <1>;
        #size-cells = <1>;

        mac_address: mac-address@90 {
                reg = <0x90 6>;
        };
        board_rev: board-rev@a0 {
                reg = <0xa0 1>;
                bits = <4 4>;          /* bit offset, bit width, for sub-byte cells */
        };
};
```

Consumer side:

```dts
&fec1 {
        nvmem-cells = <&mac_address>;
        nvmem-cell-names = "mac-address";
};
```

## Consumer API

```c
cell = devm_nvmem_cell_get(dev, "calibration");
if (IS_ERR(cell))
        return dev_err_probe(dev, PTR_ERR(cell), "no calibration cell\n");

buf = nvmem_cell_read(cell, &len);     /* caller owns buf */
if (IS_ERR(buf))
        return PTR_ERR(buf);
...
kfree(buf);
```

- `nvmem_cell_read()` returns a freshly allocated buffer — `kfree()` it. Forgetting is a
  common leak.
- `nvmem_cell_read_u8/u16/u32/u64()` avoid the allocation for scalar cells.
- `nvmem_cell_write()` for writable providers.
- Whole-device access: `nvmem_device_get()` / `nvmem_device_read()` when you need arbitrary
  offsets rather than named cells.
- Expect `-EPROBE_DEFER` when the provider has not probed yet; propagate it, do not retry in
  a loop.

Often you write **no consumer code at all**: `of_get_mac_address()` /
`device_get_mac_address()` already pull the MAC from an `nvmem-cells` entry, and several
subsystems do the same for calibration data.

## NVMEM userspace

```
/sys/bus/nvmem/devices/<name>/nvmem     binary blob, offset = byte address
```

```sh
hexdump -C /sys/bus/nvmem/devices/imx-ocotp0/nvmem | head
dd if=/sys/bus/nvmem/devices/.../nvmem bs=1 skip=144 count=6 | hexdump -C
```

Newer kernels can also expose individual cells as files under the device directory — verify
availability in your tree.

## NVMEM pitfalls

- **Fuses are write-once.** Test write paths on a sacrificial board; a wrong offset burns a
  part permanently.
- Bit and byte ordering of packed cells is provider-specific. A MAC address stored
  byte-reversed in fuses is common; check against a known-good unit rather than assuming.
- `stride`/`word_size` mismatches silently truncate reads of unaligned cells.
- Secrets readable by any user because `root_only` was not set.
- Reading a cell in probe before the provider exists — handle the deferral.

---

# Part 2 — Watchdog

A watchdog resets the board if software stops feeding it. On an embedded product it is often
the only thing standing between a hung kernel and a dead field unit, so the details matter.

## Driver structure

```c
static const struct watchdog_info my_ident = {
        .options  = WDIOF_SETTIMEOUT | WDIOF_KEEPALIVEPING | WDIOF_MAGICCLOSE |
                    WDIOF_CARDRESET,
        .identity = "my SoC watchdog",
};

static const struct watchdog_ops my_ops = {
        .owner       = THIS_MODULE,
        .start       = my_start,
        .stop        = my_stop,          /* omit if the hardware cannot be stopped */
        .ping        = my_ping,
        .set_timeout = my_set_timeout,
        .get_timeleft = my_get_timeleft,
        .restart     = my_restart,
};

wdd->info = &my_ident;
wdd->ops  = &my_ops;
wdd->min_timeout = 1;
wdd->max_hw_heartbeat_ms = 128000;
wdd->parent = dev;
wdd->timeout = DEFAULT_TIMEOUT;
watchdog_set_drvdata(wdd, st);
watchdog_init_timeout(wdd, timeout_param, dev);
watchdog_set_nowayout(wdd, nowayout);
watchdog_stop_on_reboot(wdd);
watchdog_stop_on_unregister(wdd);
return devm_watchdog_register_device(dev, wdd);
```

`watchdog_init_timeout(wdd, timeout_param, dev)` resolves the timeout from, in order: the
module parameter, the `timeout-sec` device tree property, and the driver default — so a board
can set the timeout in DT without a code change.

## Timeout bookkeeping and hardware limits

Set **either** `max_timeout` (hardware can reach this directly) **or**
`max_hw_heartbeat_ms` (the longest interval the hardware supports between pings).

If userspace requests a timeout longer than `max_hw_heartbeat_ms`, the core does not fail —
it keeps a kernel worker pinging the hardware on behalf of userspace until the *logical*
timeout expires. This surprises people: a 60-second requested timeout on hardware with a
2-second maximum works, but the hardware is now being fed by a kernel worker, so a hung
kernel thread that still lets workqueues run will not trigger a reset. Know which guarantee
you actually have.

`get_timeleft` is optional but worth implementing — it makes `WDIOC_GETTIMELEFT` useful for
diagnosing a feeder that is running late.

## Taking over a running watchdog

Very common on SoCs where the bootloader enables the watchdog. If the driver registers
without telling the core the hardware is already counting, there is a window between
bootloader and userspace in which nobody feeds it and the board resets mid-boot.

The fix: set the "hardware is running" status in probe (`set_bit(WDOG_HW_RUNNING,
&wdd->status)`) before registering. The core then pings the device itself from a worker until
userspace opens `/dev/watchdog` and takes over, and never leaves a gap. Verify the exact
flag/helper name in your tree.

The converse also matters: if the hardware cannot be stopped, do not provide `.stop`, and
the core will keep feeding it rather than pretending it is off.

## nowayout and magic close

Closing `/dev/watchdog` normally **stops** the watchdog — which means a crashed userspace
daemon disarms the very protection it was there to provide. Two mechanisms address this:

- **Magic close**: the daemon must write the character `V` immediately before closing to
  request a clean stop. Any other close leaves the watchdog running. Advertise with
  `WDIOF_MAGICCLOSE`.
- **nowayout** (`CONFIG_WATCHDOG_NOWAYOUT`, the `nowayout` module parameter, or
  `watchdog_set_nowayout()`): once started, the watchdog can never be stopped, even by magic
  close. This is what you want on a shipped product.

## Pretimeout and governors

Some hardware raises an interrupt a configurable interval *before* the reset. The core routes
it to a pretimeout governor (`CONFIG_WATCHDOG_PRETIMEOUT_GOV`): `noop`, `panic` (take a crash
dump before the reset), or `printk`. Call `watchdog_notify_pretimeout(wdd)` from the
interrupt handler. Combined with pstore/ramoops this is how you capture *why* the field unit
reset.

## Restart handler

Implementing `.restart` registers the watchdog as a system restart handler, so `reboot` uses
it. On SoCs with no reliable software reset path this is often the only thing that reboots
the board. Restart handlers have priorities — set `wdd->restart_priority` deliberately if the
platform has several (a PMIC reset usually outranks a watchdog reset).

## Watchdog userspace interface

```
/dev/watchdog, /dev/watchdog0 ...
/sys/class/watchdog/watchdog0/{state,timeout,pretimeout,timeleft,bootstatus,nowayout,identity}
```

- Writing any byte to the device pings it; `V` is the magic-close request.
- Opening the device **starts** the watchdog.

| ioctl | Use |
|---|---|
| `WDIOC_GETSUPPORT` | Fill `struct watchdog_info` |
| `WDIOC_KEEPALIVE` | Ping |
| `WDIOC_SETTIMEOUT` / `WDIOC_GETTIMEOUT` | Seconds |
| `WDIOC_SETPRETIMEOUT` / `WDIOC_GETPRETIMEOUT` | Pretimeout seconds |
| `WDIOC_GETTIMELEFT` | Seconds remaining |
| `WDIOC_GETBOOTSTATUS` | `WDIOF_CARDRESET` set ⇒ the last reset was a watchdog reset |
| `WDIOC_SETOPTIONS` | `WDIOS_DISABLECARD` / `WDIOS_ENABLECARD` |

`WDIOC_GETBOOTSTATUS` (and `bootstatus` in sysfs) is extremely valuable in the field: it
distinguishes "someone pulled the power" from "software hung". Log it at every boot.

The usual feeder is systemd (`RuntimeWatchdogSec=` in `system.conf`, which also handles the
magic-close convention) or `watchdogd` from busybox / the `watchdog` package.

For an external watchdog chip toggled by a GPIO, use the in-tree `gpio-wdt` driver with
`compatible = "linux,wdt-gpio"`, `gpios`, `hw_algo` (`toggle` or `level`) and
`hw_margin_ms` — do not write a new driver.

## Watchdog pitfalls

- A gap between bootloader and userspace because the driver did not declare the hardware
  already running.
- Shipping without `nowayout`, so a crashed daemon silently disables the watchdog.
- A timeout longer than the hardware supports, giving a false sense of coverage because a
  kernel worker is doing the feeding.
- Not stopping or not feeding the watchdog across system suspend — the board resets while
  asleep. Decide deliberately which behaviour you want and implement the PM callbacks.
- Feeding the watchdog from a thread that would still run during the failure you are trying
  to detect. Feed it from the layer whose health actually matters.
- Ignoring `bootstatus` and losing the only evidence of field resets.

Sources: *Mastering Linux Device Driver Development*, chapters 12–13. This reference is an original domain-knowledge synthesis rather than a direct summary of those chapters; verify APIs and subsystem behavior against the target kernel.
