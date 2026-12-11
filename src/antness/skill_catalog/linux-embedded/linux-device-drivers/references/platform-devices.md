# Platform Devices and Drivers

How non-enumerable on-SoC devices enter the Linux device model and bind to platform drivers.

## Why platform devices exist

PCI, USB, SATA and similar buses enumerate themselves: the kernel asks the bus what is
attached and what resources each device needs. On-SoC blocks (UARTs, timers, watchdogs,
memory-mapped IP) have no such mechanism, and neither do simple external buses. The
kernel still wants every device to hang off a bus, so it invents a **pseudo platform bus**
and calls these non-enumerable devices **platform devices**.

Important distinction people get wrong: an I2C or SPI chip is *not* a platform device. It
sits on a real (if dumb) bus with its own match logic and its own client-driver type. Only
the I2C/SPI **controller** is a platform device. Writing `platform_driver` for a chip that
hangs off I2C is a sign you have the wrong abstraction.

## struct platform_driver and the matching order

```c
static struct platform_driver my_driver = {
    .probe  = my_probe,
    .remove = my_remove,          /* signature: see next section */
    .driver = {
        .name           = "my-block",
        .of_match_table = my_of_ids,
        .pm             = &my_pm_ops,
    },
    .id_table = my_plat_ids,      /* optional */
};
module_platform_driver(my_driver);
```

`platform_match()` tries, in order:

| Order | Mechanism | Driver field |
|---|---|---|
| 1 | Device tree `compatible` | `driver.of_match_table` (`struct of_device_id[]`) |
| 2 | ACPI `_HID`/`_CID` | `driver.acpi_match_table` |
| 3 | ID table | `id_table` (`struct platform_device_id[]`) |
| 4 | Name fallback | `platform_device.name` vs `driver.name` |

Consequences:

- Name matching is the last resort, so an accidental name collision silently binds the
  wrong driver. Pick a specific `driver.name`.
- Feed each table to `MODULE_DEVICE_TABLE(of, ...)` / `MODULE_DEVICE_TABLE(platform, ...)`
  or the module will never autoload.
- Per-variant data belongs in `of_device_id.data` (DT) or `platform_device_id.driver_data`
  (ID table). Retrieve with `device_get_match_data(dev)` — the firmware-agnostic helper —
  rather than `of_match_device()`, which only works for DT. For ID-table matches,
  `pdev->id_entry->driver_data` holds the value.
- If no driver matches, the device stays registered and is re-probed whenever a new driver
  registers. That is also why a driver returning `-EPROBE_DEFER` gets retried later.

Use `platform_set_drvdata(pdev, priv)` / `platform_get_drvdata(pdev)` for your private
state (thin wrappers over `dev_set_drvdata`). Allocate `priv` with `devm_kzalloc` so it
dies with the device.

`platform_driver_probe()` is a variant that runs the match loop once immediately and never
registers the driver, which **disables deferred probing** and lets `probe` live in
`__init`. Only correct when you are certain the device and all its suppliers exist already.
On a modern DT system with regulators, clocks and pinctrl, that is rarely true — prefer
`module_platform_driver()`.

## API change: platform_driver.remove

This one burns people porting drivers between trees.

| Era | Signature | Notes |
|---|---|---|
| Historic (books, ≤ ~6.4) | `int (*remove)(struct platform_device *)` | Return value was ignored by the driver core; returning an error still removed the device |
| Transition (~6.5 → ~6.10) | `void (*remove_new)(struct platform_device *)` | Added so drivers could be converted one at a time; both fields coexisted |
| Current (6.11+) | `void (*remove)(struct platform_device *)` | `remove_new` was made an alias and then deleted |

So: in a current kernel write `static void my_remove(struct platform_device *pdev)` and
assign it to `.remove`. In a 6.5–6.10 vendor BSP you may need `.remove_new`. In a 5.x BSP
you need the `int` form returning 0. **Match your tree** — the compiler error is an
incompatible-pointer warning that is easy to ignore and then it blows up at unbind.

The void return is the honest one: there was never anything the core could do with a
failure. Do not "handle" removal errors by returning early and leaking.

## Getting resources in probe

```c
static int my_probe(struct platform_device *pdev)
{
    struct device *dev = &pdev->dev;
    void __iomem *base;
    int irq, ret;

    base = devm_platform_ioremap_resource(pdev, 0);
    if (IS_ERR(base))
        return PTR_ERR(base);

    irq = platform_get_irq(pdev, 0);
    if (irq < 0)
        return irq;                       /* already dev_err()'d by the core */

    ret = devm_request_irq(dev, irq, my_isr, 0, dev_name(dev), priv);
    ...
}
```

| Helper | Use |
|---|---|
| `platform_get_resource(pdev, IORESOURCE_MEM, n)` | nth resource of a type; returns NULL if absent |
| `platform_get_resource_byname(pdev, type, "name")` | matches DT `reg-names` / `mem` resource name |
| `devm_platform_ioremap_resource(pdev, n)` | since ~5.2: get + request_mem_region + ioremap in one call, returns `ERR_PTR` |
| `devm_platform_ioremap_resource_byname(pdev, "name")` | same, by `reg-names` entry |
| `devm_platform_get_and_ioremap_resource(pdev, n, &res)` | since ~5.10: same but also hands back the `struct resource *` when you need `resource_size()` or the physical address |
| `platform_get_irq(pdev, n)` | nth interrupt; **negative errno on failure, never 0** |
| `platform_get_irq_byname(pdev, "rx")` | matches DT `interrupt-names`; far more robust than an index |
| `platform_get_irq_optional(pdev, n)` | for genuinely optional interrupts; does not log an error |

IRQ rules worth internalising:

- `platform_get_irq()` has not returned 0 for "no IRQ" for a long time; it returns a
  negative errno (often `-ENXIO`, or `-EPROBE_DEFER` when the interrupt controller has not
  probed yet). Code written as `if (!irq) return -EINVAL;` both misses real failures and
  swallows the deferral — the device then never probes. Always test `irq < 0` and
  **propagate the value unchanged** so `-EPROBE_DEFER` reaches the core.
- `platform_get_irq()` prints its own error message; adding another `dev_err()` just
  double-logs.
- Use `platform_get_irq_optional()` only when absence is legal. Its exact return for
  "absent" has been churned (historically `-ENXIO`); verify against your kernel version
  before writing the `if`.
- Prefer `..._byname()` once a device has more than one interrupt. Index-based lookup
  silently breaks when someone reorders the DT `interrupts` list.

Resources are converted from DT by the platform core, so the same accessors work whether
the device came from DT or from legacy board code. `dev_get_platdata(&pdev->dev)` returns
non-NULL only for legacy board-file instantiation; from DT it is NULL and the data lives in
`pdev->dev.of_node` / `device_get_match_data()`.

## Instantiating platform devices

**Legacy, do not add new users:** `platform_device_register()` on a statically initialised
`struct platform_device`, `platform_add_devices()` for a batch, or
`platform_device_alloc()` + `platform_device_add_data()` + `platform_device_add()`
(release with `platform_device_put()` on failure, `platform_device_unregister()` after).
This lived in `arch/arm/mach-*` board files. Every board change meant recompiling kernel
code, and `platform_data` carries no type information whatsoever — the driver just casts a
`void *` and hopes.

**Current:** describe the device in the device tree. Any node whose *direct* parent has
`compatible = "simple-bus"` becomes a platform device. Nested grandchildren do not — a
common surprise:

```dts
soc {
    compatible = "simple-bus";
    blk: block@2008000 {            /* -> platform device */
        compatible = "vendor,my-block";
        reg = <0x02008000 0x4000>;
        interrupts = <0 31 IRQ_TYPE_LEVEL_HIGH>;
    };
};
```

The other common use is a `regulators { compatible = "simple-bus"; ... }` container of
`regulator-fixed` nodes. `simple-bus` means "no bus driver needed, children are addressed
by the `reg` values in DT, nothing can be probed dynamically".

Hand-rolling `platform_device_register()` inside another driver is still legitimate in one
place: MFD parents splitting their register map among sub-devices — and even there,
`mfd_add_devices()` is the right tool.

## Platform driver skeleton

```c
static const struct of_device_id my_of_ids[] = {
    { .compatible = "vendor,my-block", .data = &variant_a },
    { .compatible = "vendor,my-block-v2", .data = &variant_b },
    { }
};
MODULE_DEVICE_TABLE(of, my_of_ids);
```

With `devm_*` for every acquisition (ioremap, irq, clk, reset, regulator, gpiod) a remove
callback often has nothing left to do — then omit it entirely rather than writing an empty
one. Anything that is *not* devm-managed (a registered subsystem device, a kthread, a
timer) still has to be torn down, in reverse order of setup.

Sources: *Linux Device Driver Development*, chapter 7.
