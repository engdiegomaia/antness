# GPIO Controller Drivers

Implementing a GPIO provider, integrating its interrupt support, and describing the controller.

## GPIO provider: struct gpio_chip

`#include <linux/gpio/driver.h>` (not `<linux/gpio.h>`).

| Field | Notes |
|---|---|
| `label` | Functional name; shows up in debugfs and `gpiodetect` |
| `parent` | The `struct device *` backing the chip |
| `owner` | `THIS_MODULE` |
| `request` / `free` | Optional per-line activation hooks, run on `gpiod_get`/`put` |
| `get_direction` | Returns 0 = output, 1 = input (or an errno). Implement it — core and debugfs rely on it to report real hardware state |
| `direction_input` / `direction_output` | Configure direction |
| `get` / `set` | Single-line value. Historically `set` returned `void`; recent kernels introduced value-returning set callbacks so bus errors can propagate — check which form your tree expects |
| `get_multiple` / `set_multiple` | Batch by mask+bits. Without `set_multiple` the core loops calling `set()` per bit, so implement it for any chip with a real word-wide register |
| `set_config` | Generic pinconf passthrough (debounce, bias, open-drain) using `PIN_CONF_PACKED` values |
| `to_irq` | GPIO offset → Linux IRQ. Must not sleep. Usually unnecessary if you use `gpio_irq_chip` |
| `base` | **Set to `-1`** so the core allocates the global number range dynamically. Hardcoding a base is legacy and collides across boards |
| `ngpio` | Number of lines, offsets `0..ngpio-1` |
| `names` / `gpio-line-names` in DT | Optional per-line names |
| `can_sleep` | `true` for I2C/SPI expanders, `false` for memory-mapped SoC banks. Drives the `cansleep` checks on the consumer side |
| `valid_mask` / `init_valid_mask` | Mask off offsets that are not usable on this instance |
| `of_xlate`, `of_gpio_n_cells` | Custom DT specifier parsing. Default is `of_gpio_simple_xlate` with 2 cells (offset, flags) — only override for 1-cell or 3+-cell bindings |
| `add_pin_ranges` | Hook for registering pin ranges when not using `gpio-ranges` |

Register with `devm_gpiochip_add_data(dev, gc, priv)` (non-devm: `gpiochip_add_data()` +
`gpiochip_remove()`). The `data` pointer is retrieved inside callbacks with
`gpiochip_get_data(gc)` — use that rather than `container_of`, since the core may wrap the
chip.

```c
struct foo { struct gpio_chip gc; struct regmap *rm; struct mutex lock; };

static int foo_get(struct gpio_chip *gc, unsigned int off)
{
        struct foo *f = gpiochip_get_data(gc);
        unsigned int val;
        int ret = regmap_read(f->rm, FOO_IN, &val);

        return ret ? ret : !!(val & BIT(off));
}
```

**GPIO_GENERIC / bgpio**: for the very common "one data register, optionally separate
set and clear registers, optionally a direction register" memory-mapped chip, do not write
the accessors at all. Select `CONFIG_GPIO_GENERIC` and call `bgpio_init(gc, dev, bytes,
dat, set, clr, dirout, dirin, flags)`; it fills in `get`/`set`/`set_multiple`/
`direction_*`/`ngpio` and the `reg_*`, `bgpio_*` fields. Flags cover big-endian bit order
(`BGPIOF_BIG_ENDIAN`, `BGPIOF_BIG_ENDIAN_BYTE_ORDER`) and unreadable direction registers
(`BGPIOF_UNREADABLE_REG_DIR`). You can override individual callbacks afterwards.

## IRQ support in a GPIO chip

Select `CONFIG_GPIOLIB_IRQCHIP` and fill `gc->irq` (`struct gpio_irq_chip`) **before**
calling `devm_gpiochip_add_data()`.

```c
girq = &f->gc.irq;
gpio_irq_chip_set_chip(girq, &foo_irq_chip);  /* or girq->chip = ... on older trees */
girq->default_type = IRQ_TYPE_NONE;
girq->handler = handle_level_irq;
```

Key fields: `chip`, `handler` (the flow handler — `handle_level_irq`, `handle_edge_irq`,
or `handle_simple_irq`; it is what `desc->handle_irq` becomes), `default_type`,
`parent_handler`, `num_parents`/`parents`, `threaded`, `init_hw` (clear stale IRQ status
before the chip is live — otherwise you can take a spurious interrupt at registration),
`init_valid_mask`/`valid_mask` (lines that cannot generate interrupts), `first` (static
IRQ base; leave unset for dynamic).

**`gpiochip_irqchip_add()` and friends are the old API and have been removed.** Use
`gc->irq`. If you are porting a pre-5.x driver that calls `gpiochip_irqchip_add()`,
`gpiochip_set_chained_irqchip()` or `gpiochip_set_nested_irqchip()`, the fields map onto
`gpio_irq_chip` members one-for-one.

Choosing the parent handler style:

| Chip | Choice | Mechanics |
|---|---|---|
| On-SoC bank, memory-mapped | **Chained** | Set `parent_handler` to your flow handler and `parents[]`/`num_parents`. The parent irqchip calls it directly with IRQs disabled; inside, do `chained_irq_enter()` / `generic_handle_irq()` per pending line / `chained_irq_exit()`. `can_sleep` must be false — no bus traffic is possible here |
| Expander on I2C/SPI | **Nested threaded** | Set `girq->threaded = true`, leave `parent_handler = NULL`/`num_parents = 0`, and `devm_request_threaded_irq()` the parent line yourself with `IRQF_ONESHOT`. In the thread, read the status register, then `handle_nested_irq(irq_find_mapping(gc->irq.domain, off))` per changed line. `can_sleep` must be true |
| SoC bank where you want a normal handler | **Generic chained** | Same as nested in structure but non-threaded: request the parent with `request_irq()` and call `generic_handle_irq()` in a loop |

`parent_handler` and `can_sleep = true` are mutually exclusive — you cannot chain off a
chip whose registers need a sleeping bus. The core enforces this; getting it wrong is a
boot-time warning or a scheduling-while-atomic oops on the first interrupt.

The default domain ops give you a 1:1 mapping between GPIO offset and hardware IRQ
number. Use `valid_mask` when only some lines wire to the interrupt logic.

## Provider device tree binding

```dts
gpio3: gpio@20a4000 {
        compatible = "fsl,imx6q-gpio";
        reg = <0x020a4000 0x4000>;
        interrupts = <0 70 IRQ_TYPE_LEVEL_HIGH>, <0 71 IRQ_TYPE_LEVEL_HIGH>;
        gpio-controller;
        #gpio-cells = <2>;
        interrupt-controller;
        #interrupt-cells = <2>;
        gpio-line-names = "", "card-detect", "", /* ... */;
};

&gpio3 {
        gpio-ranges = <&iomuxc 0 69 16>, <&iomuxc 16 36 8>, <&iomuxc 24 45 8>;
};
```

| Property | Meaning |
|---|---|
| `gpio-controller` | Marks the node as a provider |
| `#gpio-cells` | Must match `of_gpio_n_cells` / what `of_xlate` accepts. `<2>` = offset + flags |
| `interrupt-controller` + `#interrupt-cells` | Present only if lines map to IRQs; `<2>` = offset + trigger, parsed by `irq_domain_xlate_twocell` |
| `gpio-ranges` | `<&pinctrl gpio_offset pin_offset count>` tuples tying GPIO offsets to pin controller pin numbers. Required for `gpiod_get` on a line to also request the pad from pinctrl |
| `gpio-line-names` | Per-line names; what `gpioinfo` prints and what libgpiod can look lines up by |

Interpretation: `<&iomuxc 0 69 16>` = pins 69..84 of `iomuxc` back GPIO offsets 0..15 of
this bank. The three ranges above sum to a 32-line bank because the pads are not
contiguous in the pin controller's numbering.

If `gpio-ranges` is present, `gpiochip_add_data()` registers the ranges automatically.
Calling `gpiochip_add_pin_range()` from a DT-based driver is deprecated and should only
remain as a fallback for old DTs or ACPI.

## GPIO hogs

A hog makes the GPIO core request and configure a line at controller-probe time, with no
consumer driver at all. Use it for board straps: mode selects, power enables, mux controls
that nothing owns.

```dts
&gpio3 {
        pinctrl-names = "default";
        pinctrl-0 = <&pinctrl_gpio3_hog>;

        usb-pwr-hog {
                gpio-hog;
                gpios = <22 GPIO_ACTIVE_LOW>;
                output-high;            /* logical: asserts the active-low line */
                line-name = "usb-pwr-ctrl-en-n";
        };
};
```

The child node needs `gpio-hog`, `gpios` (cells matching the parent), and exactly one of
`input`, `output-low`, `output-high` — evaluated in that order if several are present.
`line-name` defaults to the node name. The pads still need a pinctrl group muxing them to
GPIO mode, referenced from the controller node as shown.

A hogged line is owned by the kernel: userspace sees it as busy in `gpioinfo` and a driver
requesting it later gets `-EBUSY`. Do not hog a line a driver is supposed to manage.

## Userspace: character device and libgpiod

**`/sys/class/gpio` is deprecated and slated for removal** (`CONFIG_GPIO_SYSFS`, off in
many distro and BSP configs; verify against your kernel version). Its defects are the
reason the chardev exists: no ownership tied to the opening process (a crashed program
leaves lines exported and configured), no bulk operations, three open/write pairs to set
one value, lossy polling on `value` requiring `lseek`+reread, and no way to set electrical
properties.

The replacement is one character device per chip: `/dev/gpiochip0`, `/dev/gpiochip1`, …
Lines are requested through ioctls, held as a file descriptor, and released automatically
on close. Edge events arrive as readable records with kernel timestamps and are queued, so
nothing is lost between reads. Each request carries a **consumer label** that shows up in
`gpioinfo`, which makes "who is holding this line" answerable from the shell.

The uapi (`<linux/gpio.h>`, uapi copy) has two generations:

| Generation | ioctls | Status |
|---|---|---|
| v1 | `GPIO_GET_LINEHANDLE_IOCTL`, `GPIO_GET_LINEEVENT_IOCTL`, `GPIOHANDLE_*` | Kernel 4.8, kept for compatibility, deprecated |
| v2 | `GPIO_V2_GET_LINE_IOCTL`, `GPIO_V2_LINE_GET_VALUES_IOCTL`, `GPIO_V2_LINE_SET_VALUES_IOCTL`, `GPIO_V2_LINE_SET_CONFIG_IOCTL`, `GPIO_V2_GET_LINEINFO_WATCH_IOCTL` | Kernel 5.10+, the one to target |

v2 unified value and event requests into one `gpio_v2_line_request`, added per-line
attributes (bias, debounce, drive, event clock), and raised the lines-per-request limit.

Command-line tools (libgpiod):

| Tool | Use |
|---|---|
| `gpiodetect` | List chips: name, label, line count |
| `gpioinfo` | Per-line name, consumer label, direction, active-low, bias, used/unused — **the first thing to run when a line misbehaves** |
| `gpioget` | Read line values |
| `gpioset` | Drive lines; holds them until it exits (a one-shot `gpioset` that returns immediately releases the line and the level reverts) |
| `gpiomon` | Wait for and report edge events |
| `gpionotify` | Watch line *info* changes — request/release/reconfigure. v2 only |

**libgpiod v1 and v2 are source-incompatible.** v1 code (`gpiod_chip_open_by_name`,
`gpiod_chip_get_line`, `gpiod_line_request_input`, `gpiod_line_get_value`,
`gpiod_line_event_wait`, `struct gpiod_line_bulk`) does not compile against v2, which is
built from `gpiod_chip`, `gpiod_line_settings`, `gpiod_line_config`,
`gpiod_request_config`, `gpiod_line_request` and `gpiod_edge_event_buffer` objects, with
chips opened by path (`gpiod_chip_open("/dev/gpiochip0")`) and lines addressed by offset
array. Almost every blog post and Stack Overflow answer you will find is v1. Check
`pkg-config --modversion libgpiod` before copying anything; the two can be installed side
by side (`libgpiod.so.2` vs `.so.3`). The v1 `gpiofind` tool was dropped in v2 — look
lines up by name through `gpioinfo` or the library's name-resolution instead.

Sketch of the v2 shape (verify against your libgpiod version):

```c
struct gpiod_chip *chip = gpiod_chip_open("/dev/gpiochip0");
struct gpiod_line_settings *s = gpiod_line_settings_new();
struct gpiod_line_config *lc = gpiod_line_config_new();
unsigned int off = 25;

gpiod_line_settings_set_direction(s, GPIOD_LINE_DIRECTION_INPUT);
gpiod_line_settings_set_edge_detection(s, GPIOD_LINE_EDGE_RISING);
gpiod_line_config_add_line_settings(lc, &off, 1, s);
struct gpiod_line_request *req = gpiod_chip_request_lines(chip, NULL, lc);
/* then gpiod_line_request_wait_edge_events() / _read_edge_events() */
```

Access control is per chip device node, so `chown`/`chmod` on `/dev/gpiochipN` (or a udev
rule) grants a user *all* lines of that chip.

## GPIO aggregator

`CONFIG_GPIO_AGGREGATOR` (since 5.8) creates a virtual GPIO chip from a chosen subset of
lines of other chips. This solves the granularity problem above: hand a user or a VM one
`/dev/gpiochipN` that contains exactly the lines they may touch, instead of a whole bank.

Via sysfs, `/sys/bus/platform/drivers/gpio-aggregator/`:

```sh
echo 'e6052000.gpio 19 e6050000.gpio 20-21' > new_device   # label + offsets/ranges, or line names
gpioinfo gpio-aggregator.0
chown operator /dev/gpiochip12
echo gpio-aggregator.0 > delete_device
```

Via DT, which additionally lets you name the lines:

```dts
gpio-aggregator {
        compatible = "gpio-aggregator";
        pinctrl-names = "default";
        pinctrl-0 = <&pinctrl_aggregator_pins>;
        gpios = <&gpio3 30 GPIO_ACTIVE_HIGH>, <&gpio1 29 GPIO_ACTIVE_HIGH>;
        gpio-line-names = "line_a", "line_c";
};
```

Then `gpioget $(gpiofind line_a)` on v1, or the v2 equivalent by name. Note the aggregator
*requests* the underlying lines, so they become busy for everyone else — which is the
point, but means a line cannot be both aggregated and driven by its original consumer.

The aggregator also doubles as a generic driver for simple GPIO-operated devices with no
kernel driver: bind it to a platform device by writing `gpio-aggregator` to that device's
`/sys/bus/platform/devices/.../driver_override`. Writing to `driver_override` only
constrains future binding — it neither unbinds the current driver nor loads the named one.

## Pitfalls

- A peripheral is dead but probe succeeded: check `pinmux-pins` in debugfs before
  suspecting the driver. The pad is probably still muxed to another function or UNCLAIMED.
- Two DT nodes listing the same pad → `pin already requested`, second probe gets `-EBUSY`.
  Overlapping SoC `.dtsi` groups, hogs and board groups are the usual culprits.
- `pinctrl-names` order is positional. Swapping `"default"` and `"sleep"` silently boots
  the hardware into the sleep configuration.
- The "default" state is applied by the core before probe. Consumer drivers that also call
  `devm_pinctrl_get_select_default()` are duplicating work; it is harmless but a sign of
  misunderstanding.
- `gpiod_set_value()` on an I2C/SPI expander from atomic context warns or oopses. Use
  `_cansleep()` unless you have proven the chip is memory-mapped.
- Mechanically renaming `gpio_set_value` → `gpiod_set_value` inverts every active-low line,
  because the descriptor API applies polarity and the integer API does not.
- `gpio_chip.base` left at 0 instead of `-1` produces "GPIO integer space collision"
  registration failures on boards with several controllers.
- Forgetting `can_sleep = true` on an expander makes the core think the chip is atomic-safe
  and defeats every `cansleep` check downstream.
- `gpio_irq_chip` must be fully populated *before* `devm_gpiochip_add_data()`; filling it
  afterwards registers a chip with no irqchip.
- Chained parent handler + `can_sleep = true` is illegal; expanders need the nested
  threaded form.
- `gpioset` that exits immediately releases the line and the level falls back to whatever
  the hardware defaults to. Keep the process alive (or use `--mode=wait`/the v2 equivalent)
  if you want the level to persist.
- libgpiod v1 examples do not compile against v2. Check the installed version first.

Sources: *Linux Device Driver Development*, ch 16 (pin controller and GPIO subsystems).
