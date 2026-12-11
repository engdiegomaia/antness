# Regmap, MFD and Syscon

Bus-agnostic register access (regmap), multi-function device decomposition (MFD), and shared SoC control-register regions (syscon).

## Contents
- [Why regmap exists](#why-regmap-exists)
- [Initialising a regmap](#initialising-a-regmap)
- [struct regmap_config field by field](#struct-regmap_config-field-by-field)
- [Access predicates: writeable / readable / volatile / precious](#access-predicates-writeable--readable--volatile--precious)
- [The register cache](#the-register-cache)
- [Suspend/resume cache choreography](#suspendresume-cache-choreography)
- [Register access API](#register-access-api)
- [regmap_field: named bitfields](#regmap_field-named-bitfields)
- [Polling a status bit](#polling-a-status-bit)
- [Locking and context rules](#locking-and-context-rules)
- [debugfs](#debugfs)
- [regmap-irq](#regmap-irq)
- [MFD](#mfd)
- [MFD device tree binding](#mfd-device-tree-binding)
- [Syscon](#syscon)
- [simple-mfd](#simple-mfd)
- [Pitfalls](#pitfalls)

## Why regmap exists

Before regmap, every I2C/SPI/MMIO chip driver open-coded its own "read register N,
write register N" helpers, each with its own locking, its own endianness handling and
its own shadow-copy hacks. Regmap (`CONFIG_REGMAP`, `<linux/regmap.h>`, introduced in
3.1 for ASoC codecs) factors that out: the driver describes the register layout once in
a `struct regmap_config`, picks a bus-specific init call, and from then on the chip logic
is written entirely in `regmap_read()` / `regmap_write()` / `regmap_update_bits()`.
The same driver body then works for an I2C part and its SPI twin — only the init call
differs.

Regmap also gives you, for free: register-range validation, a write-back/read cache,
endianness and padding conversion, locking, a debugfs view, and a whole interrupt-chip
implementation (regmap-irq).

## Initialising a regmap

Do it in probe, before anything touches a register. `regmap_config` must be fully
populated first — regmap copies it, but fields consulted at init (cache, defaults,
endianness) are only read once.

| Bus | Init call | Kconfig |
|---|---|---|
| I2C | `devm_regmap_init_i2c(client, &cfg)` | `CONFIG_REGMAP_I2C` |
| SPI | `devm_regmap_init_spi(spi, &cfg)` | `CONFIG_REGMAP_SPI` |
| MMIO | `devm_regmap_init_mmio(dev, base, &cfg)` | `CONFIG_REGMAP_MMIO` |
| MMIO + clock gating | `devm_regmap_init_mmio_clk(dev, clk_id, base, &cfg)` | `CONFIG_REGMAP_MMIO` |
| SPMI | `devm_regmap_init_spmi_base/_ext(...)` | `CONFIG_REGMAP_SPMI` |
| 1-Wire | `devm_regmap_init_w1(dev, &cfg)` | `CONFIG_REGMAP_W1` |

`base` for MMIO is whatever `devm_platform_ioremap_resource()` (modern) or
`devm_ioremap_resource()` returned. All return `ERR_PTR()` on failure — test with
`IS_ERR()`, never `NULL`. Non-devm variants (`regmap_init_*`) require `regmap_exit()`
in remove; prefer the devm forms.

## struct regmap_config field by field

| Field | Meaning / when you need it |
|---|---|
| `reg_bits` | Mandatory. Width of a register *address* in bits (8 for most I2C parts, 16 for larger ones, 32 for MMIO). |
| `val_bits` | Mandatory. Width of a register *value* in bits. |
| `reg_stride` | Valid addresses must be a multiple of this. 0 means 1. MMIO with 32-bit registers uses 4. Misaligned access returns `-EINVAL`. |
| `max_register` | Highest legal address. Anything above it fails with `-EIO`. Also bounds the debugfs dump — set it. |
| `pad_bits` | Padding bits between address and value on the wire; the address is shifted left by this much when formatting. |
| `read_flag_mask` / `write_flag_mask` | OR'd into the top byte of the address. This is the classic SPI "bit 7 of the first byte selects read vs write" convention, and the I2C auto-increment bit on some parts. Set `read_flag_mask = 0x80` (or `write_flag_mask`, per datasheet) instead of hand-mangling every address. |
| `reg_format_endian` / `val_format_endian` | `REGMAP_ENDIAN_DEFAULT` / `_BIG` / `_LITTLE` / `_NATIVE`. Buses have sane defaults (SPI/I2C big-endian, MMIO native), so only set these when the chip disagrees with its bus. Getting this wrong shows up as byte-swapped values on multi-byte registers only. |
| `use_single_read` / `use_single_write` | Split bulk operations into single-register transactions for parts that do not auto-increment. Older kernels had one combined `use_single_rw`; it was split into the two fields in the 5.x series — if you are porting an old driver, expect the rename. |
| `can_multi_write` | The device accepts a multi-write (address/value pairs) in one transaction. Without it, `regmap_multi_reg_write()` degrades to individual writes. |
| `reg_read` / `reg_write` | Custom accessors for chips whose protocol is not plain bus read/write (paged access, odd framing). Rarely needed. |
| `fast_io` | Use a spinlock instead of a mutex. MMIO ("no bus") only — see locking below. |
| `disable_locking`, `lock`/`unlock`, `lock_arg` | Suppress or replace regmap's internal locking. |
| `wr_table` / `rd_table` / `volatile_table` / `precious_table` | Range-table alternative to the four callbacks: a `regmap_access_table` with `yes_ranges`/`no_ranges` arrays of `regmap_range`. Use tables for sparse-but-contiguous maps, callbacks for anything computed. |
| `ranges` / `num_ranges` | `regmap_range_cfg` entries for paged/windowed devices, where a selector register picks which physical page a virtual address window maps to. |
| `reg_defaults`, `num_reg_defaults` | Power-on reset values (see cache). |
| `reg_defaults_raw`, `num_reg_defaults_raw` | Same, but as a raw block in device format rather than `{reg, def}` pairs. |
| `cache_type` | See cache section. Defaults to `REGCACHE_NONE`. |
| `name` | Shows up in debugfs; set it when a device has several regmaps, otherwise the directories collide. |

## Access predicates: writeable / readable / volatile / precious

Four optional callbacks of the form `bool fn(struct device *dev, unsigned int reg)`.
A `switch` with case ranges is the idiomatic implementation.

- **`writeable_reg`** — consulted before every write. False means the write fails with
  `-EIO` without touching the bus. Catches driver bugs and stops you writing read-only
  status registers.
- **`readable_reg`** — same for reads. Write-only registers return false here.
- **`volatile_reg`** — *"the hardware can change this behind the cache's back."* Return
  true and regmap always goes to the device; return false and regmap considers the
  register cacheable, so a read may be answered from RAM and a write may be deferred.
  **Every status, data, FIFO, counter and interrupt register must be volatile**, or with
  caching enabled your driver will read a stale value forever and the device will look
  hung. If you enable a cache and the driver stops seeing interrupts or ADC samples,
  this callback is the first thing to check.
- **`precious_reg`** — *"reading this register has a side effect."* The archetype is a
  read-to-clear interrupt status register: a speculative read by the core would silently
  discard a pending event. Marking it precious blocks all internally generated reads
  (debugfs dumps, cache warm-up); only explicit driver reads are allowed. Precious
  implies you also want it volatile.

Without a `volatile_reg` callback and without `volatile_table`, regmap treats registers
as volatile or not depending on whether a cache is configured at all — be explicit.

## The register cache

| `cache_type` | Storage | Use when |
|---|---|---|
| `REGCACHE_NONE` | none (default) | Device is small, all-volatile, or MMIO where access is already cheap |
| `REGCACHE_FLAT` | flat array indexed by register | Small dense address space; fastest lookup, memory ∝ `max_register` |
| `REGCACHE_RBTREE` | red-black tree of register blocks | Large or sparse address space; the long-standing default choice |
| `REGCACHE_MAPLE` | maple tree | Newer replacement for RBTREE with better scaling — **verify it exists in your kernel** before using it; it is not present in 4.19/5.4-era trees |

`REGCACHE_COMPRESSED` (LZO-backed) appears in older headers and older books. It has
been removed from mainline — **treat it as unavailable and verify against your tree**
rather than copying it out of an old driver.

`reg_defaults` is an array of `{reg, def}` power-on-reset values. With a cache enabled,
a read of a register present in that array that has not been written since reset is
answered from the array with no bus traffic; a write updates both hardware and the
cache entry. `reg_defaults_raw` is the same information as an opaque block in device
format. Both are ignored when `cache_type` is `REGCACHE_NONE`. If you enable a cache
without defaults, regmap builds the cache structure anyway and populates it lazily
(reading the device once per register, which is why precious registers must be flagged).

Cache control helpers:

| Call | Effect |
|---|---|
| `regcache_cache_only(map, true)` | Reads/writes hit only the cache; nothing reaches the bus |
| `regcache_mark_dirty(map)` | Mark all cached entries as needing write-back |
| `regcache_sync(map)` | Write every dirty cache entry back to hardware |
| `regcache_sync_region(map, min, max)` | Same, limited to an address range |
| `regcache_cache_bypass(map, true)` | Ignore the cache entirely for the next accesses — used to read actual silicon state while a cache exists |
| `regcache_drop_region(map, min, max)` | Discard cached entries so the next read refetches |

## Suspend/resume cache choreography

The ordering matters and is a common source of "device comes back dead after resume":

```c
static int foo_suspend(struct device *dev)
{
    struct foo *f = dev_get_drvdata(dev);

    regcache_cache_only(f->map, true);   /* 1: stop touching the bus */
    regcache_mark_dirty(f->map);         /* 2: everything needs replay */
    regulator_disable(f->vdd);           /* 3: now it is safe to kill power */
    return 0;
}

static int foo_resume(struct device *dev)
{
    struct foo *f = dev_get_drvdata(dev);

    regulator_enable(f->vdd);            /* 1: power and wait for reset */
    regcache_cache_only(f->map, false);  /* 2: allow bus traffic again */
    return regcache_sync(f->map);        /* 3: replay the dirty state */
}
```

`cache_only(true)` must precede `mark_dirty()` and the power-down, otherwise late
writes go to a chip that is about to lose power. On resume, `cache_only(false)` must
precede `regcache_sync()` or the sync has nowhere to write. `regcache_sync()` skips
entries that already match the known defaults, so it is cheap; use
`regcache_sync_region()` when only part of the map needs replaying.

## Register access API

| Call | Notes |
|---|---|
| `regmap_read(map, reg, &val)` | Single register; may come from cache |
| `regmap_write(map, reg, val)` | Single register |
| `regmap_write_bits(map, reg, mask, val)` | Always writes, even if unchanged |
| `regmap_update_bits(map, reg, mask, val)` | Read/modify/write. Bits set in `mask` take their value from `val`. Skips the write if nothing changed |
| `regmap_update_bits_check(map, reg, mask, val, &changed)` | As above, and tells you whether hardware was actually written |
| `regmap_set_bits()` / `regmap_clear_bits()` / `regmap_test_bits()` | Convenience wrappers; `test_bits` returns 1/0/negative errno. Verify availability on older trees |
| `regmap_bulk_read/write(map, reg, val, val_count)` | `val_count` *registers* starting at `reg`, in the CPU's native value size; regmap does the endianness conversion |
| `regmap_raw_read/write(map, reg, val, val_len)` | `val_len` *bytes* in raw device format, no conversion, cache bypassed. Use only when you genuinely need the wire format (firmware blobs). Not supported on all bus types — verify |
| `regmap_multi_reg_write(map, seq, num)` | Array of `struct reg_sequence {reg, def, delay_us}` — scattered addresses, optional per-write delay. Ideal for an init table |

Bulk vs raw is the distinction people get wrong: **bulk is value-oriented** (count is
in registers, values are host-endian `unsigned int`/`u8`/`u16` as appropriate),
**raw is byte-oriented** (count is in bytes, no byte-swapping, no cache).

A `reg_sequence` init table plus one `regmap_multi_reg_write()` in probe replaces
dozens of hand-written writes and lets you express the datasheet's required delays.

## regmap_field: named bitfields

When a driver does `regmap_update_bits(map, REG, MASK, val << SHIFT)` in twenty
places, hoist the shift/mask into a field:

```c
static const struct reg_field foo_fields[] = {
    [F_ENABLE] = REG_FIELD(FOO_CTRL, 0, 0),   /* reg, lsb, msb */
    [F_GAIN]   = REG_FIELD(FOO_CTRL, 4, 6),
};

/* in probe */
ret = devm_regmap_field_bulk_alloc(dev, map, foo->f, foo_fields,
                                   ARRAY_SIZE(foo_fields));
/* later */
regmap_field_write(foo->f[F_GAIN], 3);
regmap_field_read(foo->f[F_ENABLE], &on);
```

Single fields use `devm_regmap_field_alloc(dev, map, reg_field)`. Fields handle the
shifting, so the value you pass is the logical field value, not a pre-shifted one.
`reg_field` also has `id_offset`/`id_size` for indexed banks of identical fields.

## Polling a status bit

Do not open-code a `while (!ready) { regmap_read(); usleep_range(); }` loop with a
hand-rolled timeout — it almost always gets the "read once more after timeout" race
wrong:

```c
unsigned int val;

ret = regmap_read_poll_timeout(map, FOO_STATUS, val,
                               val & FOO_STATUS_READY,
                               1000 /* sleep_us */, 100000 /* timeout_us */);
if (ret)          /* -ETIMEDOUT, or the read's own error */
    return ret;
```

The macro sleeps between reads, so it is only valid in sleepable context. Atomic
variants exist (`regmap_read_poll_timeout_atomic`) for `fast_io` MMIO regmaps; verify
availability in your tree.

## Locking and context rules

Regmap takes its own lock on every operation: a mutex normally, a spinlock when
`fast_io` is set. `fast_io` is for MMIO/"no bus" regmaps only — an I2C or SPI transfer
sleeps, so a spinlock there is a bug.

**Regmap operations on I2C/SPI devices sleep and therefore cannot be called from hard
IRQ context.** This is the single most common regmap mistake: a `request_irq()` handler
that calls `regmap_read()` on an I2C PMIC will scream (or deadlock) the moment it fires.
Use `request_threaded_irq()` with the work in the thread_fn and `IRQF_ONESHOT`, or let
regmap-irq do it for you.

If the caller already holds the lock that protects the device (common in MFD parents
that serialise their children), either set `disable_locking` — asserting that the regmap
is externally serialised or single-threaded — or supply `lock`/`unlock`/`lock_arg` to
reuse your own lock. Nested regmap locking without this is a textbook deadlock.

## debugfs

With `CONFIG_DEBUG_FS` (and regmap's debugfs support) built in, each regmap appears
under `/sys/kernel/debug/regmap/<dev>/`:

| File | Contents |
|---|---|
| `name` | Driver/regmap name (`nodev` for `dummy-*` entries with no devtmpfs node) |
| `registers` | `addr: value` dump of the whole map |
| `access` | Per-register `readable writeable volatile precious` as `y`/`n` |
| `range` | Paged-device range configuration, when `ranges` is used |

The dump honours `readable_reg`/`rd_table` and `precious_reg`/`precious_table`, so
precious registers are not read on your behalf — that is exactly why you mark them.
Directory names come from the device name; entries that start with `dummy-` belong to
regmaps with no associated character device (typical for syscon nodes) and the suffix
is the DT node name, which is how you map a `dummy-avs-monitor@fd5d2000` entry back to
its device tree node.

## regmap-irq

For the very common chip that has a block of interrupt status/mask/ack registers behind
I2C or SPI, regmap-irq (`drivers/base/regmap/regmap-irq.c`) implements the whole irqchip
— domain, threaded parent handler, per-child mask/unmask/ack/wake/type — from a
declarative description. **It is entirely threaded**, so children are nested IRQs and
their handlers may sleep.

```c
static const struct regmap_irq foo_irqs[] = {
    [FOO_IRQ_ALARM] = { .reg_offset = 0, .mask = BIT(1) },
    [FOO_IRQ_TICK]  = { .reg_offset = 0, .mask = BIT(2) },
    [FOO_IRQ_OVER]  = { .reg_offset = 1, .mask = BIT(0) },
};

static const struct regmap_irq_chip foo_irq_chip = {
    .name        = "foo",
    .status_base = FOO_REG_EVENT_A,
    .mask_base   = FOO_REG_MASK_A,
    .ack_base    = FOO_REG_EVENT_A,   /* write-1-to-clear status */
    .num_regs    = 2,
    .irqs        = foo_irqs,
    .num_irqs    = ARRAY_SIZE(foo_irqs),
};

ret = devm_regmap_add_irq_chip(dev, map, client->irq,
                               IRQF_ONESHOT | IRQF_TRIGGER_LOW,
                               0 /* irq_base: 0 = dynamic/linear domain */,
                               &foo_irq_chip, &foo->irq_data);
```

`struct regmap_irq` describes one child: `reg_offset` selects which register in the
bank, `mask` the bit within it. `struct regmap_irq_chip` describes the bank:

| Field | Meaning |
|---|---|
| `status_base` | Base of the status registers; `regmap_irq.reg_offset` is added to it |
| `mask_base` | Base of the mask registers (set bit = masked, in the usual convention) |
| `unmask_base` | For chips with *separate* set-mask and clear-mask registers |
| `ack_base` | Acknowledge registers; often the same address as status for write-1-to-clear |
| `wake_base` | Wake-enable registers; 0 means wakeup unsupported |
| `type_base` | Edge/level type configuration registers |
| `num_regs` | Registers per bank (how many are bulk-read per interrupt) |
| `irq_reg_stride` | Stride for non-contiguous register banks |
| `mask_writeonly` | Mask register cannot be read back; use write rather than read-modify-write |
| `init_ack_masked` | Acknowledge all masked interrupts once at init, clearing stale state |
| `use_ack` | Use `ack_base` even when its value is 0 |
| `handle_pre_irq` / `handle_post_irq` / `irq_drv_data` | Hooks for chips (some MAX77xxx PMICs) that require a global mask to be set before servicing and cleared after |

**Inversion flags are a moving target.** Older kernels carry `mask_invert`,
`ack_invert`, `wake_invert`, `type_invert` booleans. The regmap-irq code was reworked
in the 6.x series: `.mask_invert` was dropped in favour of expressing the same hardware
with `.unmask_base`, and per-IRQ type configuration moved from the flat
`type_rising_mask`/`type_falling_mask` fields into a `struct regmap_irq_type` member.
**Check `include/linux/regmap.h` in your target kernel before copying any example**;
this is the part of regmap-irq that most often fails to compile after an uprev.

`devm_regmap_add_irq_chip()` allocates a `regmap_irq_chip_data`, creates a linear
(or legacy, if `irq_base > 0`) IRQ domain whose `map` marks each child as a nested
thread, and registers `regmap_irq_thread()` on the parent IRQ with `IRQF_ONESHOT`.
That thread bulk-reads the status bank, masks against each `regmap_irq`, and calls
`handle_nested_irq()` for each set bit.

Children get their Linux IRQ number with
`regmap_irq_get_virq(irq_data, index)` — `index` is the position in the `irqs[]` array.
A gpiochip built on such a part implements `.to_irq` with exactly that call.
`regmap_irq_get_domain()` returns the domain, which you hand to `devm_mfd_add_devices()`
so sub-device IRQ resources are translated automatically.

## MFD

A device is an MFD when one physical chip contains several functionally unrelated
blocks that belong to *different* kernel subsystems — a PMIC with regulators, an RTC,
a watchdog, a GPIO controller and an onkey input device is the canonical case. They
share a bus address, a register map and usually one interrupt line, but no single
subsystem can own them.

The split:

- **Core driver** in `drivers/mfd/`. Probes on the bus (I2C/SPI/platform), creates the
  regmap, sets up regmap-irq, then registers one platform device per function.
- **Function drivers** in their own subsystem directories (`drivers/rtc/`,
  `drivers/regulator/`, …), each a platform driver that sees only its own slice.

Each function is a `struct mfd_cell`:

| Field | Role |
|---|---|
| `name` | Platform device name — matches `platform_driver.driver.name` |
| `id` | Instance id; ignored when `PLATFORM_DEVID_AUTO` is used |
| `of_compatible` | Compatible string of the *child DT node*, used to bind the cell to a sub-node |
| `resources` / `num_resources` | Named `IORESOURCE_MEM` / `IORESOURCE_IRQ` entries, expressed relative to the parent |
| `platform_data` / `pdata_size` | Non-DT configuration for the child |
| `suspend` / `resume` | Optional per-cell PM hooks |

Register them with:

```c
devm_mfd_add_devices(dev, PLATFORM_DEVID_AUTO, foo_cells,
                     ARRAY_SIZE(foo_cells),
                     NULL /* mem_base */,
                     0    /* irq_base, ignored when domain is set */,
                     regmap_irq_get_domain(foo->irq_data));
```

`id` is `PLATFORM_DEVID_AUTO` for automatic numbering or `PLATFORM_DEVID_NONE` to
honour each cell's `id`. `mem_base`, if given, is the parent resource that each cell's
`IORESOURCE_MEM` entries are offset from. **`domain` is the important one**: for every
`IORESOURCE_IRQ` in a cell, the MFD core calls `irq_create_mapping(domain, res.start)`,
so the cell's resource carries the *regmap-irq index* and the child receives a real
virq. The child then just does `platform_get_irq_byname(pdev, "ALM")` and
`devm_request_threaded_irq()` — it never learns that the interrupt came from an I2C
status register. IRQ resources translated this way must be single-entry
(`start == end`); ranges cannot be mapped.

Children reach the parent's register map with:

```c
struct regmap *map = dev_get_regmap(pdev->dev.parent, NULL);
```

(or `dev_get_drvdata(pdev->dev.parent)` when the parent exposes a richer private
struct, e.g. several regmaps). The second argument is the regmap `name`; `NULL` picks
the parent's single/default one, which is why naming matters on multi-regmap parents.

**Sub-devices with their own bus addresses.** Some I2C MFDs answer on several
addresses (PMIC at 0x58, RTC at 0x59, …). The MFD core only ever creates *platform*
devices, so the core driver must create a dummy I2C client per extra address and build
a regmap on top of it. Modern API: `devm_i2c_new_dummy_device(dev, adapter, addr)`,
which returns `ERR_PTR()` on failure and is auto-released. The old `i2c_new_dummy()`
returned `NULL` on failure and had to be paired with `i2c_unregister_device()` in
remove; it was replaced by `i2c_new_dummy_device()` in the 5.2 era.

## MFD device tree binding

Declare the parent under its bus node and each function as a child node. Resources the
children use are usually subsets of the parent's, which is exactly why the nesting is
natural:

```dts
&i2c3 {
    pmic: pmic@58 {
        compatible = "dlg,da9062";
        reg = <0x58>;
        interrupt-parent = <&gpio6>;
        interrupts = <11 IRQ_TYPE_LEVEL_LOW>;
        interrupt-controller;
        #interrupt-cells = <2>;

        regulators {
            buck1 { regulator-name = "BUCK1"; /* ... */ };
        };

        rtc { compatible = "dlg,da9062-rtc"; };
        watchdog { compatible = "dlg,da9062-watchdog"; };
    };
};
```

A child node binds when its `compatible` matches both the cell's `of_compatible` *and*
an entry in the function driver's `of_match_table` (or, without DT compatibles, when
`cell.name` matches `platform_driver.driver.name`). Prefer compatible matching: one
platform driver frequently serves several chip variants, so name matching becomes
ambiguous. The parent carries `interrupt-controller` + `#interrupt-cells` because
regmap-irq's domain uses `irq_domain_xlate_onetwocell`, letting children elsewhere in
the tree reference its interrupts by phandle.

## Syscon

Some SoC register blocks are a grab-bag of unrelated control bits — IOMUX general
purpose registers, boot mode straps, misc resets, PHY tweaks — poked by several
unrelated drivers. No single driver can own the block, and if two drivers each
`ioremap()` it independently you get two unsynchronised views of the same registers,
racing read-modify-write cycles, and a `request_mem_region()` conflict (or worse, no
conflict because nobody requested it). **Syscon exists to prevent exactly that bug**:
one regmap for the block, shared, with regmap's locking serialising everyone.

Declare it in DT by adding `"syscon"` to the compatible list. At first lookup the core
ioremaps `reg` and builds an MMIO regmap using a default config of 32-bit registers,
32-bit values, stride 4; `reg-io-width` overrides the access width and `hwlocks`
attaches a hardware spinlock for blocks also touched by another CPU or firmware.

```dts
gpr: iomuxc-gpr@20e0000 {
    compatible = "fsl,imx6q-iomuxc-gpr", "syscon";
    reg = <0x020e0000 0x38>;
};

my_device@2000000 {
    compatible = "vendor,thing";
    reg = <0x02000000 0x100>;
    vendor,gpr = <&gpr 0x34 0x3>;   /* phandle + offset + mask */
};
```

Consumer-side lookups (`<linux/mfd/syscon.h>` plus `<linux/regmap.h>`):

| Call | Use |
|---|---|
| `syscon_regmap_lookup_by_phandle(np, "vendor,gpr")` | The normal case: a phandle property in your own node. `NULL` as the property name treats `np` itself as the syscon |
| `syscon_regmap_lookup_by_phandle_args(np, prop, n, args)` | Same, and also decodes the `n` extra cells (offset, mask, …) — avoids a separate `of_property_read_u32_index()` |
| `syscon_regmap_lookup_by_phandle_optional(np, prop)` | Returns `NULL` (not an error) when the property is absent; verify availability in your tree |
| `syscon_regmap_lookup_by_compatible("fsl,imx6q-iomuxc-gpr")` | No phandle available; matches the one node with that compatible |
| `syscon_node_to_regmap(np)` | You already have the `device_node` (e.g. `of_get_parent()`) |
| `syscon_regmap_lookup_by_pdevname(name)` | Legacy, essentially unused; avoid |

All of them create the regmap on first use and return the same one afterwards, so
order between drivers does not matter. They return `ERR_PTR()`; `-EPROBE_DEFER` is a
normal result when the syscon node has not been probed yet, so propagate it rather
than treating it as fatal. Prefer the phandle form — it keeps the coupling visible in
the device tree instead of hiding a compatible string in C.

## simple-mfd

`"simple-mfd"` in a node's compatible list tells the OF core to spawn platform devices
for every child node, with no MFD core driver at all (it is an alias of `simple-bus`,
implemented in `drivers/of/platform.c`, documented in the MFD DT bindings).

Use it when the children need **zero** configuration before being created — typical for
MMIO blocks where the children only need to share the parent's registers. Combine it
with `"syscon"` and the children fetch the shared regmap themselves:

```dts
snvs: snvs@20cc000 {
    compatible = "fsl,sec-v4.0-mon", "syscon", "simple-mfd";
    reg = <0x020cc000 0x4000>;

    snvs_rtc: snvs-rtc-lp {
        compatible = "fsl,sec-v4.0-mon-rtc-lp";
        regmap = <&snvs>;
        offset = <0x34>;
        interrupts = <GIC_SPI 19 IRQ_TYPE_LEVEL_HIGH>;
    };
};
```

Decision rule: **no setup, no shared IRQ controller, children find their own regmap →
`simple-mfd` + `syscon`. Anything requiring probe-time initialisation, platform data,
an interrupt domain, extra I2C clients, or clock/regulator sequencing → a real MFD core
driver with `devm_mfd_add_devices()`.**

## Pitfalls

- Calling a regmap accessor on an I2C/SPI device from a hard IRQ handler. Use
  `request_threaded_irq()` + `IRQF_ONESHOT`, or regmap-irq.
- Enabling a cache without a `volatile_reg`/`volatile_table` covering status and data
  registers — reads go stale and the device appears frozen.
- Forgetting `precious_reg` on read-to-clear status registers: a debugfs dump or a
  cache warm-up silently eats interrupts.
- `fast_io = true` on an I2C/SPI regmap — spinlock around a sleeping transfer.
- `regcache_mark_dirty()` before `regcache_cache_only(true)`, or `regcache_sync()`
  before `regcache_cache_only(false)`.
- Checking init results with `if (!map)` instead of `IS_ERR(map)`.
- Confusing `regmap_bulk_*` (count in registers, endianness converted) with
  `regmap_raw_*` (count in bytes, raw wire format, cache bypassed).
- Copying `use_single_rw`, `REGCACHE_COMPRESSED`, `mask_invert` or the flat
  `type_rising_mask`/`type_falling_mask` layout out of an older driver or book —
  all have been renamed, removed or restructured. Check your tree's `regmap.h`.
- Open-coding `ioremap()` on a block another driver also uses, instead of making it a
  syscon.
- Using `simple-mfd` for a chip that needs probe-time setup; the children will probe
  against unconfigured hardware in an undefined order.
- In an MFD child, hardcoding an interrupt number instead of using
  `platform_get_irq_byname()` on the resource the MFD core translated through the
  regmap-irq domain.

Sources: Linux Device Driver Development, ch 12 (Regmap API); Mastering Linux Device Driver Development, ch 2 (Regmap and regmap-irq) and ch 3 (MFD subsystem and syscon).
