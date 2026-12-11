# SPI Client Drivers

SPI controller/client roles, transfer model, device description, and DMA-safe buffers.

## SPI: controller, device, driver

| Struct | Role |
|---|---|
| `spi_controller` | the master. `num_chipselect`, `min/max_speed_hz`, `transfer_one` or `transfer_one_message`, `set_cs`, DMA channels, the message-pump kthread |
| `spi_device` | one slave: `chip_select`, `mode`, `max_speed_hz`, `bits_per_word`, `irq`, `cs_gpiod` |
| `spi_driver` | `probe`, `remove`, `shutdown`, `id_table`, `driver.of_match_table` |
| `spi_transfer` | one full-duplex segment: `tx_buf`, `rx_buf`, `len`, `cs_change`, `speed_hz`, `bits_per_word`, `delay` |
| `spi_message` | an atomic FIFO list of transfers; the bus is held for its duration |

**Rename to flag:** `struct spi_master` was renamed `struct spi_controller` (4.13). The old
name survived as a compatibility alias and `spi_device.master` as a compat field; newer
trees also renamed the allocation helpers (`spi_alloc_master` → `spi_alloc_host`,
`devm_spi_alloc_host`, and `spi_slave` → `spi_target`). Books and older vendor drivers use
the `master` spelling throughout. Controller-side only — client drivers rarely touch it.

Unlike I2C, **clock speed and mode are per device**, applied by the controller when that
chip select is asserted. Different chips on one SPI bus may run at wildly different rates.

Private data: `spi_set_drvdata()` / `spi_get_drvdata()`.

## SPI mode, speed and spi_setup()

Mode is `SPI_CPOL | SPI_CPHA` plus option bits:

| Mode | CPOL | CPHA | Idle clock | Sample edge |
|---|---|---|---|---|
| `SPI_MODE_0` | 0 | 0 | low | leading (rising) |
| `SPI_MODE_1` | 0 | 1 | low | trailing (falling) |
| `SPI_MODE_2` | 1 | 0 | high | leading (falling) |
| `SPI_MODE_3` | 1 | 1 | high | trailing (rising) |

Option bits: `SPI_CS_HIGH` (active-high chip select), `SPI_LSB_FIRST`, `SPI_3WIRE`
(half-duplex, shared data line), `SPI_NO_CS` (single slave, no CS toggling),
`SPI_CS_WORD`, `SPI_LOOP`, and the dual/quad bits for flash.

```c
spi->mode = SPI_MODE_0;
spi->bits_per_word = 8;
spi->max_speed_hz = min(spi->max_speed_hz, MY_MAX_HZ);
ret = spi_setup(spi);
if (ret)
    return ret;                 /* controller cannot do what you asked */
```

Check the return. `spi_setup()` fails when the controller does not support the requested
combination — 9-bit words, LSB-first, active-high CS and 3-wire are all commonly
unsupported — and silently ignoring that gives you garbage on the wire rather than an
error. It may sleep, so no atomic context. It must **not** be called while any message is
pending for that device: call it from probe, or from a quiesced path. `SPI_CS_HIGH` takes
effect immediately; other changes apply from the next transfer.

Never *raise* `max_speed_hz` past what DT declared — clamp with `min()`. The DT value
reflects the board's signal integrity, not just the chip's datasheet.

## SPI device tree binding

Slaves are children of the controller node; `reg` is the **chip-select index**, not an
address:

```dts
&ecspi1 {
    cs-gpios = <&gpio5 17 GPIO_ACTIVE_LOW>, <&gpio5 18 GPIO_ACTIVE_LOW>;
    #address-cells = <1>;
    #size-cells = <0>;

    can@0 {
        compatible = "microchip,mcp2515";
        reg = <0>;                      /* CS index */
        spi-max-frequency = <10000000>;
        interrupt-parent = <&gpio4>;
        interrupts = <29 IRQ_TYPE_LEVEL_LOW>;
    };
    adc@1 {
        compatible = "vendor,my-adc";
        reg = <1>;
        spi-max-frequency = <1000000>;
        spi-cpol;                       /* boolean presence properties */
        spi-cpha;
        spi-cs-high;
    };
};
```

Boolean (presence-only) properties: `spi-cpol`, `spi-cpha`, `spi-cs-high`, `spi-3wire`,
`spi-lsb-first`. Value properties: `spi-max-frequency`, `spi-tx-bus-width`,
`spi-rx-bus-width`, `spi-rx-delay-us`, `spi-tx-delay-us`. `cs-gpios` goes on the
**controller** node, in chip-select index order, and lets the controller use GPIOs when its
native CS lines are too few or behave wrongly; an empty entry (`<0>`) means "use native CS
for this index".

## SPI message/transfer model

```c
u8 tx[2] = { REG_ID, 0 };
u8 rx;
struct spi_transfer t[2] = {
    { .tx_buf = tx,  .len = 1 },
    { .rx_buf = &rx, .len = 1 },
};
struct spi_message m;

spi_message_init(&m);
spi_message_add_tail(&t[0], &m);
spi_message_add_tail(&t[1], &m);
ret = spi_sync(spi, &m);
```

Rules:

- A message is atomic: CS is asserted before the first transfer and released after the
  last; no other message touches the bus in between.
- Transfers run in FIFO order. `cs_change = 1` on a non-final transfer deasserts CS
  *after* it — needed by chips that latch a command on the CS edge. On the *last* transfer
  it means "leave CS asserted", an optimisation for back-to-back messages to the same chip.
- **SPI is always full duplex.** `len` is the length of the transfer, and `tx_buf` and
  `rx_buf` (when both present) describe the same `len` bytes going out and coming in
  simultaneously. A NULL `tx_buf` or `rx_buf` does not make it half duplex; the core
  substitutes the controller's `dummy_tx` (zero-filled) or `dummy_rx` (discarded). Reading
  N bytes therefore costs N clocked bytes out as well.
- Per-transfer `speed_hz` and `bits_per_word` override the `spi_device` defaults; 0 means
  "use the device default".
- **Delay field change:** `spi_transfer.delay_usecs` (a `u16`) was superseded by
  `struct spi_delay delay` (5.5-era), which carries a value plus a unit
  (`SPI_DELAY_UNIT_USECS`, `_NSECS`, `_SCK`). `delay_usecs` was later removed. Set
  `t.delay.value` / `t.delay.unit` on a modern tree; books show `delay_usecs`. Likewise
  `cs_change_delay` and `word_delay` are `struct spi_delay`.
- Once submitted, the message and its buffers belong to the core until completion. Do not
  touch, free or reuse them before then.

Convenience wrappers for the common cases — prefer them over hand-building messages:

| Helper | Does |
|---|---|
| `spi_write(spi, buf, len)` | one write transfer, synchronous |
| `spi_read(spi, buf, len)` | one read transfer, synchronous |
| `spi_write_then_read(spi, txbuf, n_tx, rxbuf, n_rx)` | the register-read idiom in one call. It bounces through an internal buffer, so the caller's buffers need not be DMA-safe — but it is size-limited (small, `SPI_BUFSIZ`-bounded) and falls back to a kmalloc |
| `spi_sync_transfer(spi, xfers, num)` | build + submit a message from an array of transfers |
| `spi_w8r8()`, `spi_w8r16()`, `spi_w8r16be()` | write one command byte, read 1–2 back |

`spi_message_alloc(ntrans, GFP_KERNEL)` / `spi_message_free()` allocate a message with its
transfers attached when you want to keep one around for the driver's lifetime instead of
rebuilding it per I/O.

## Synchronous vs asynchronous submission

| | `spi_sync()` | `spi_async()` |
|---|---|---|
| Context | may sleep — process context only | any context, including atomic |
| Blocks | yes, until complete, no timeout | no, returns immediately |
| Completion | buffers safe to touch when it returns | only after `msg->complete` has been called |
| Callback context | n/a | **cannot sleep** — it runs from the message pump / IRQ path |

`spi_sync()` is implemented on top of `spi_async()` plus a completion. Since ~4.0, when the
queue is empty `spi_sync()` runs the pump in the caller's context, saving a context switch.

For `spi_async()`: `msg->status` is undefined until the callback fires, then holds 0 or a
negative errno. No further message for that device is processed until the callback returns,
so keep it short — no sleeping allocation, no mutex, no `spi_sync()` from inside it.
`spi_async()` existing does not make it the right default; use `spi_sync()` unless you are
genuinely submitting from a context that cannot block.

## DMA-safe buffers

A controller using DMA maps your `tx_buf`/`rx_buf` directly. Two things make a buffer
unsafe:

1. **The kernel stack.** It may be vmalloc'd (`CONFIG_VMAP_STACK`, default on many arches),
   so it is not physically contiguous and `virt_to_phys()` on it is wrong. Stack buffers
   also share cache lines with live stack data.
2. **Cache-line sharing.** On a non-coherent ARM SoC, DMA mapping invalidates or cleans
   whole cache lines. If your RX buffer shares a cache line with another struct member, the
   invalidate on completion destroys that neighbour's value — a corruption that appears
   only under DMA, only on some boards, and often only occasionally.

Safe patterns:

```c
struct my_priv {
    struct spi_device *spi;
    ...
    u8 buf[4] ____cacheline_aligned;   /* own cache line(s), kmalloc'd with the struct */
};
```

or a dedicated `kmalloc()`/`devm_kmalloc()` allocation per buffer (kmalloc'd memory is
physically contiguous and cache-line aligned for small sizes). Never a `static` buffer
shared between devices, and never a buffer in a struct that also holds spinlocks or state
written during the transfer. The same constraint applies to I2C controllers that DMA, which
is why the book examples `kzalloc()` their I2C read buffer rather than using the stack.

`spi_message.is_dma_mapped` (caller pre-maps and fills `tx_dma`/`rx_dma`) exists in older
trees and has been removed in newer ones; do not reach for it — let the controller map.

## spidev

`spidev` exposes a slave as `/dev/spidevB.C` (bus, chip select) for user-space access —
fine for prototyping and for talking to a slave microcontroller, useless once you need the
chip's interrupt or any kernel framework (IIO, hwmon, netdev, MTD).

`read()`/`write()` are half duplex and deassert CS between calls. For full duplex or
composite transfers use `ioctl(fd, SPI_IOC_MESSAGE(n), xfers)` with `struct
spi_ioc_transfer` (the user-space twin of `spi_transfer`). Settings come from
`SPI_IOC_WR_MODE` / `_RD_MODE`, `SPI_IOC_WR_MAX_SPEED_HZ`, `SPI_IOC_WR_BITS_PER_WORD`,
`SPI_IOC_WR_LSB_FIRST`.

**`compatible = "spidev"` is rejected upstream** and logs a warning. `spidev` is a Linux
implementation detail, not a description of hardware, and the device tree describes
hardware. Put the real part's compatible string in DT (`"semtech,sx1301"`,
`"rohm,dh2228fv"`, …) and either add it to spidev's match table or bind manually via
sysfs `driver_override` / `bind`. Boards that shipped `compatible = "spidev"` break on
kernel upgrades.

## How not to write these drivers

Distilled anti-patterns:

- Writing a `platform_driver` for a chip that hangs off I2C or SPI. Platform drivers are
  for devices on no real bus.
- Treating `platform_get_irq()` returning 0 as "no interrupt", and converting its error to
  a fixed `-EINVAL`, which destroys `-EPROBE_DEFER`.
- Accessing the chip at the very top of probe without `i2c_check_functionality()`, then
  blaming the chip when a bit-banged adapter fails.
- Testing SMBus helpers with `if (ret)` — a successfully read nonzero byte looks like an
  error.
- Building a register read as two `i2c_transfer()` calls (STOP in between) when the
  datasheet requires a repeated START, or vice versa.
- Reaching for `i2c_transfer()` + hand-built `i2c_msg` arrays when
  `i2c_smbus_read_byte_data()` or `spi_write_then_read()` says the same thing in one line.
- Giving a SPI transfer a buffer on the stack, or inside a struct next to a mutex.
- Calling `spi_setup()` while a message is in flight, or ignoring its return value.
- Doing real work (allocation, locking, another transfer) inside a `spi_async()` completion
  callback, which runs where it cannot sleep.
- Non-devm resource acquisition with error paths that unwind in the wrong order — or
  `devm_*` acquisition plus a `remove()` that frees it again.
- Keeping board-file `platform_device_register()` and `platform_data` for a board that has
  a device tree.
- Copying a books-era driver wholesale into a 6.x tree without fixing the `probe`/`remove`
  signatures, `i2c_new_device()`, `delay_usecs` and `spi_master`.
- Shipping `compatible = "spidev"` in a production device tree.

## Pitfalls

- Match order means the *name* fallback can bind a driver you did not intend. Keep
  `driver.name` specific and always provide `of_match_table`.
- Missing `MODULE_DEVICE_TABLE()` costs you module autoloading, with no error anywhere.
- `i2cdetect` on a live bus issues real transactions and can corrupt or brick a PMIC or
  EEPROM. Identify the bus first.
- One slow I2C chip drags the whole segment's `clock-frequency` down; SPI does not have
  this problem because speed is per device.
- SPI reads clock out as many bytes as they read in. Budget bus time accordingly.
- `i2c_transfer()` returns a message count; `i2c_master_send()` returns a byte count. A
  short return is an error in both cases.
- `spi_sync()` has no timeout and sleeps uninterruptibly. A wedged controller hangs the
  caller.

Sources: *Linux Device Driver Development*, chapter 9.
