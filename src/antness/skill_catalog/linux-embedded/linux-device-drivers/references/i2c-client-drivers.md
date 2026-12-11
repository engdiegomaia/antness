# I2C Client Drivers

I2C client roles, transactions, address declaration, and driver lifecycle.

## I2C: the framework pieces

| Struct | Role |
|---|---|
| `i2c_adapter` | one physical bus segment (the controller). Driven by a *platform* driver |
| `i2c_algorithm` | the controller's `master_xfer`, `smbus_xfer`, `functionality` callbacks |
| `i2c_client` | one slave chip: `addr`, `flags`, `adapter`, `irq`, `dev` |
| `i2c_driver` | the chip driver: `probe`, `remove`, `id_table`, `driver.of_match_table` |
| `i2c_msg` | one segment of a transaction: `addr`, `flags`, `len`, `buf` |

`i2c_client.addr` holds the 7-bit address in the low 7 bits (the R/W bit is *not* part of
it). A 10-bit chip sets `I2C_CLIENT_TEN` in `flags` and `I2C_M_TEN` per message; most
controllers do not support 10-bit addressing, so check functionality first.

Unlike SPI, the bus clock is a property of the **segment**, not the device: every chip on
the adapter runs at whatever `clock-frequency` the controller node specifies (default
100 kHz when absent). One slow chip forces the whole bus down. Slaves may also stretch the
clock by holding SCL low; a few controllers handle stretching badly, which shows up as
sporadic `-ETIMEDOUT` or `-EREMOTEIO` under load rather than as a clean failure.

Private data: `i2c_set_clientdata(client, priv)` / `i2c_get_clientdata(client)`.

## API change: i2c_driver.probe and .remove

```
probe:  int probe(struct i2c_client *, const struct i2c_device_id *)   /* original */
     -> int probe_new(struct i2c_client *)                             /* added ~5.x */
     -> int probe(struct i2c_client *)                                 /* v6.3 onward */
        probe_new removed in v6.6

remove: int remove(struct i2c_client *)   ->  void remove(struct i2c_client *)
        (converted in the 6.x series; v6.1 in mainline — verify in your tree)
```

So in a current kernel:

```c
static int my_i2c_probe(struct i2c_client *client) { ... }
static void my_i2c_remove(struct i2c_client *client) { ... }
```

The books (4.19–5.10 era) show `.probe_new` as "the new way"; on ≥6.6 that field does not
exist and you assign the single-argument function to `.probe`. On a 5.10 BSP you need
`.probe_new`, or the two-argument `.probe`. If you need the matched ID data, use
`i2c_client_get_device_id(client)` or `device_get_match_data(&client->dev)` instead of the
old second parameter.

## I2C transfers: raw, helper and SMBus

`i2c_transfer(adapter, msgs, num)` is the primitive; everything else wraps it. Its key
property: **no STOP is emitted between the messages of one call** — the controller issues a
repeated START instead. That is exactly what a register read needs:

```c
u8 reg = REG_ADDR;
struct i2c_msg msgs[2] = {
    { .addr = client->addr, .flags = client->flags,             .len = 1,   .buf = &reg },
    { .addr = client->addr, .flags = client->flags | I2C_M_RD,  .len = n,   .buf = rx   },
};
ret = i2c_transfer(client->adapter, msgs, 2);   /* repeated START between the two */
```

If the chip's datasheet demands a real STOP between the address write and the data read,
issue **two separate `i2c_transfer()` calls** instead. Getting this backwards produces a
chip that returns stale or shifted data rather than an error.

| Flag | Meaning |
|---|---|
| `I2C_M_RD` | this message is a read |
| `I2C_M_TEN` | 10-bit slave address |
| `I2C_M_NOSTART` | skip the START + address for this message — concatenates it onto the previous one. Needs `I2C_FUNC_NOSTART`; most controllers lack it |
| `I2C_M_STOP` | force a STOP after this message even mid-transaction. Needs `I2C_FUNC_PROTOCOL_MANGLING` |
| `I2C_M_IGNORE_NAK`, `I2C_M_NO_RD_ACK` | protocol mangling for odd chips; same functionality gate |

`i2c_transfer()` returns the **number of messages transferred**, not a byte count. A short
return is a failure. `i2c_master_send()` / `i2c_master_recv()` are one-message wrappers and
return the **number of bytes**.

`i2c_msg.len` is `u16`, so a single message caps at 64 KiB — and many controllers cap far
lower.

SMBus is a *subset* of I2C: an I2C controller can serve SMBus chips, but an SMBus-only
controller cannot serve arbitrary I2C traffic. When the chip speaks SMBus semantics, use
the SMBus helpers (`i2c_smbus_read_byte_data`, `_write_byte_data`, `_read_word_data`,
`_read_block_data`, `_read_i2c_block_data`, …). They return `s32`: a negative errno on
failure, otherwise the read value (or 0 for writes). Because the value and the error share
a return type, `if (ret < 0)` is the only correct test — never `if (ret)`.

The core emulates SMBus over `master_xfer` when the adapter has no `smbus_xfer`, so SMBus
helpers work on plain I2C controllers too. SMBus block reads are limited to 32 bytes.

## Adapter functionality checks

```c
if (!i2c_check_functionality(client->adapter, I2C_FUNC_SMBUS_BYTE_DATA))
    return -EOPNOTSUPP;
```

Do this at the top of probe, before touching the chip. It matters because adapters differ
enormously: a bit-banged `i2c-gpio` adapter, an SMBus-only PMIC controller, or a
multiplexed segment may lack 10-bit addressing (`I2C_FUNC_10BIT_ADDR`), block transfers
(`I2C_FUNC_SMBUS_BLOCK_DATA`), `I2C_FUNC_NOSTART`, or protocol mangling. Without the check
your driver fails at the first transfer with a confusing errno instead of refusing to bind
with a clear one. User space does the equivalent via `ioctl(fd, I2C_FUNCS, &funcs)`.

## I2C device tree binding and instantiation

Clients are children of the controller node. Two required properties:

```dts
&i2c2 {
    clock-frequency = <400000>;     /* applies to the whole segment */

    rtc@68 {                        /* node name = generic class, not the part number */
        compatible = "nxp,pcf8523";
        reg = <0x68>;               /* 7-bit address, no R/W bit */
    };
    eeprom@50 {
        compatible = "atmel,24c512";
        reg = <0x50>;
        interrupt-parent = <&gpio4>;
        interrupts = <29 IRQ_TYPE_LEVEL_LOW>;
    };
};
```

Node *names* should be the generic device class (`rtc`, `eeprom`, `temperature-sensor`,
`gpio`) with the address as unit-address; the specific part goes in `compatible`. Matching
tries `of_match_table` first, then falls back to `id_table`.

Runtime instantiation, when DT is not an option (hot-plugged daughterboards, enumerated
backplanes):

| API | Notes |
|---|---|
| `i2c_new_client_device(adap, &board_info)` | current API; returns `ERR_PTR` on failure |
| `i2c_new_dummy_device(adap, addr)` | reserves a second address with a stub client |
| `i2c_new_ancillary_device(client, "name", default_addr)` | for chips answering on several addresses; reads an optional `reg` override from DT so the board can relocate the secondary address |
| `i2c_unregister_device()` | tear down any of the above |
| ~~`i2c_new_device()`~~, ~~`i2c_new_dummy()`~~ | **removed** (they returned NULL on error). The books still use them; they will not compile on a modern tree |
| `/sys/bus/i2c/devices/i2c-N/new_device`, `delete_device` | shell-level instantiation: `echo my-chip 0x50 > new_device` |

## I2C from user space

`i2c-dev` exposes each adapter as `/dev/i2c-N`. Useful ioctls: `I2C_FUNCS` (capabilities),
`I2C_SLAVE` / `I2C_SLAVE_FORCE` (set target address), `I2C_TENBIT`, `I2C_RDWR` (combined
transaction via `struct i2c_rdwr_ioctl_data`), `I2C_SMBUS`. Plain `read()`/`write()` work
after `I2C_SLAVE` but always emit a STOP.

`i2c-tools` wraps all of this: `i2cdetect -l` lists adapters, `i2cdetect -y N` scans a bus,
`i2cget`/`i2cset` poke registers, `i2ctransfer` does combined messages.

**Warning about scanning a live bus.** `i2cdetect` probes addresses by issuing real
transactions (quick-write or read-byte). On a bus carrying a PMIC, a write-protected
EEPROM, or anything with write-triggered side effects, that can brick the board or corrupt
data — which is why the tool prints a confirmation prompt and refuses some address ranges.
Prefer `i2cdetect -y -r N` (read-byte probing) when you must, skip reserved addresses, and
never scan a bus whose PMIC you have not identified. `I2C_SLAVE_FORCE` deliberately
overrides the in-use check that protects a kernel-bound chip; use it only when you know no
driver owns that address.

Sources: *Linux Device Driver Development*, chapter 8.
