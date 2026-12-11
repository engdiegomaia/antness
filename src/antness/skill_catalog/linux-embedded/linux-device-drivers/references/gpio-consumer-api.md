# GPIO Consumer API

Descriptor-based access to GPIO lines from kernel consumers and userspace.

## GPIO consumer: the descriptor API

`#include <linux/gpio/consumer.h>`. A line is an opaque `struct gpio_desc *`. There is no
number to pass around and no global namespace to collide in.

```c
struct gpio_desc *reset, *en;

/* binds to the DT property "reset-gpios" (or "reset-gpio") */
reset = devm_gpiod_get(dev, "reset", GPIOD_OUT_HIGH);
if (IS_ERR(reset))
        return dev_err_probe(dev, PTR_ERR(reset), "no reset gpio\n");

/* absent property -> NULL, not an error */
en = devm_gpiod_get_optional(dev, "enable", GPIOD_OUT_LOW);
if (IS_ERR(en))
        return PTR_ERR(en);
```

| Call | Use |
|---|---|
| `devm_gpiod_get(dev, con_id, flags)` | Single mandatory line; `-ENOENT` if missing |
| `devm_gpiod_get_optional(...)` | Returns `NULL` when the property is absent |
| `devm_gpiod_get_index(dev, con_id, idx, flags)` | One line out of a list property |
| `devm_gpiod_get_index_optional(...)` | Both of the above |
| `devm_gpiod_get_array(dev, con_id, flags)` | All lines of a property as `struct gpio_descs` |
| `devm_gpiod_get_array_optional(...)` | Same, `NULL` if absent |
| `gpiod_count(dev, con_id)` | How many lines the property declares |

**Naming convention is load-bearing.** gpiolib builds the property name as
`"<con_id>-gpios"`, falling back to `"<con_id>-gpio"` (the suffix list is `gpio_suffixes[]`
in gpiolib). So `devm_gpiod_get(dev, "reset", ...)` finds `reset-gpios = <&gpio2 5 ...>`.
A `con_id` of `NULL` matches a bare `gpios` property. Never name a DT property
`gpio-reset` and expect it to bind.

The init flags matter for glitch avoidance:

| Flag | Meaning |
|---|---|
| `GPIOD_ASIS` | Do not touch direction (default when `flags` is 0) |
| `GPIOD_IN` | Configure as input |
| `GPIOD_OUT_LOW` / `GPIOD_OUT_HIGH` | Output, driven to that **logical** level atomically with the direction change |

Requesting `GPIOD_OUT_LOW` and then calling `gpiod_set_value(d, 0)` is not the same as
requesting `GPIOD_ASIS` and setting afterwards: in the latter the line can briefly drive
the wrong level between the direction switch and the value write. For a reset or regulator
enable line that glitch is a real pulse on the board. Pick the initial state at request time.

Direction can still be changed later with `gpiod_direction_input(desc)` /
`gpiod_direction_output(desc, value)`.

Non-devm requests must be released with `gpiod_put()` / `gpiod_put_array()`.

## Polarity: logical vs raw

The third cell of a DT GPIO specifier carries `GPIO_ACTIVE_LOW` / `GPIO_ACTIVE_HIGH`
(`<dt-bindings/gpio/gpio.h>`).

- `gpiod_get_value()` / `gpiod_set_value()` operate on **logical** values: 1 means
  *asserted*. gpiolib inverts the electrical level for an active-low line.
- `gpiod_get_raw_value()` / `gpiod_set_raw_value()` bypass that and talk about the
  electrical level directly.

Write drivers entirely in logical terms — `gpiod_set_value(reset, 1)` means "assert
reset" regardless of board wiring — and let the DT describe the polarity. Raw accessors
exist for the rare case where the driver genuinely means a voltage (e.g. a bootloader
handover quirk). Mixing the two in one driver is how `GPIO_ACTIVE_LOW` ends up being
applied twice or not at all. `gpiod_is_active_low(desc)` reports the flag if you need it.

`GPIOD_OUT_LOW`/`GPIOD_OUT_HIGH` are also logical; `GPIOD_OUT_LOW_OPEN_DRAIN` and
`GPIOD_OUT_HIGH_OPEN_DRAIN` force open-drain behaviour regardless of the DT flag.

## cansleep and atomic context

A GPIO expander behind I2C or SPI needs a bus transaction to read or write a line, and
that transaction can sleep.

| Accessor | Safe in | Behaviour on a sleeping chip |
|---|---|---|
| `gpiod_get_value()` / `gpiod_set_value()` | Atomic or process context, memory-mapped chips | `might_sleep_if()` fires a `WARN` / scheduling-while-atomic splat |
| `gpiod_get_value_cansleep()` / `gpiod_set_value_cansleep()` | Process/threaded context only | Correct |
| `gpiod_cansleep(desc)` | Anywhere | Tells you which family to use |

Rule: in a hard IRQ handler, spinlock, or any atomic section, only the non-`cansleep`
variants are legal, and only on a chip for which `gpiod_cansleep()` is false. Everywhere
else, prefer the `_cansleep()` variants — they work for both chip types. A driver whose
lines may come from either an SoC bank or an expander (which is to say: any driver whose
DT is board-supplied) should use `_cansleep()` and do its GPIO work in a threaded handler
or workqueue. The same applies to `gpiod_direction_*`, which can always sleep.

## GPIO to IRQ

```c
int irq = gpiod_to_irq(desc);           /* < 0 if the line cannot be an IRQ */
devm_request_threaded_irq(dev, irq, NULL, foo_thread,
                          IRQF_TRIGGER_FALLING | IRQF_ONESHOT, "foo", foo);
```

If the DT already describes the line under `interrupts`/`interrupt-parent` for an I2C or
SPI device, the core has already resolved it into `client->irq` / `spi->irq` — just request
that, do **not** also `gpiod_get()` the same line and call `gpiod_to_irq()`. For other
device types use `platform_get_irq()` or `fwnode_irq_get()`.

`request_any_context_irq()` picks a hard or threaded handler based on whether the
underlying irqchip can sleep — useful for drivers that may sit behind either kind of
parent.

## Arrays, counts, and non-DT lookup tables

For bit-banged buses and parallel data:

```c
struct gpio_descs *data = devm_gpiod_get_array(dev, "data", GPIOD_OUT_LOW);
DECLARE_BITMAP(values, MAX_BITS);

bitmap_zero(values, data->ndescs);
/* fill values ... */
gpiod_set_array_value_cansleep(data->ndescs, data->desc, data->info, values);
```

`gpiod_set_array_value()` / `gpiod_get_array_value()` (and their `_cansleep` and `_raw`
variants) batch the operation; when all lines belong to one chip that implements
`set_multiple`, the whole word lands in one register write instead of N — which is both
faster and avoids visible skew between bits. Pass `desc_array->info` so polarity/open-drain
flags are honoured.

Board files and non-DT platforms describe lines with a lookup table:

```c
static struct gpiod_lookup_table foo_gpios = {
        .dev_id = "i2c-0.foo",
        .table = {
                GPIO_LOOKUP("gpiochip0", 5, "reset", GPIO_ACTIVE_LOW),
                { },
        },
};
gpiod_add_lookup_table(&foo_gpios);   /* before the device is registered */
```

`gpiod_remove_lookup_table()` undoes it. The consumer code is unchanged —
`devm_gpiod_get(dev, "reset", ...)` matches the `con_id` in the table. This is the
mechanism to use in board/quirk code and in unit-test harnesses.

## Deprecated: the legacy integer GPIO API

`<linux/gpio.h>` with `gpio_request()`, `gpio_free()`, `gpio_direction_input/output()`,
`gpio_get_value()`, `gpio_set_value()`, `gpio_to_irq()`, `gpio_is_valid()`, plus the DT
helpers `of_get_gpio()` / `of_get_named_gpio()`, is **deprecated**. New code must use
gpiod. The integer API has been progressively removed; in current kernels several of these
helpers and headers are gone or being removed — verify against your kernel version rather
than assuming a build will fail or succeed.

Translation table:

| Legacy | Descriptor |
|---|---|
| `of_get_named_gpio(np, "reset-gpios", 0)` + `gpio_request()` | `devm_gpiod_get(dev, "reset", GPIOD_ASIS)` |
| `gpio_request_one(n, GPIOF_OUT_INIT_HIGH, "x")` | `devm_gpiod_get(dev, "x", GPIOD_OUT_HIGH)` |
| `gpio_direction_output(n, v)` | `gpiod_direction_output(desc, v)` |
| `gpio_set_value(n, v)` | `gpiod_set_value(desc, v)` *(now polarity-aware)* |
| `gpio_get_value_cansleep(n)` | `gpiod_get_value_cansleep(desc)` |
| `gpio_to_irq(n)` | `gpiod_to_irq(desc)` |
| `gpio_is_valid(n)` | `IS_ERR()` on the descriptor |
| `gpio_free(n)` | `gpiod_put(desc)` or devm |

Two semantic traps when converting:

1. **The legacy API has no polarity.** `gpio_set_value(n, 1)` drives the pad high.
   `gpiod_set_value(desc, 1)` asserts the line, which on an `GPIO_ACTIVE_LOW` DT entry
   drives it *low*. A mechanical rename inverts active-low signals.
2. **Do not mix the two on the same line.** `gpio_to_desc()` / `desc_to_gpio()` exist for
   staged conversions, but holding a line through both interfaces means two views of
   direction, polarity and ownership, and the state diverges silently. Convert a driver
   wholesale.

Sources: *Linux Device Driver Development*, ch 16 (pin controller and GPIO subsystems).
