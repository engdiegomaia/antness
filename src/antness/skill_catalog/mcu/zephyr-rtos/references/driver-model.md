# Zephyr device driver model

## Contents
- [The core idea](#the-core-idea)
- [`struct device` and the API table](#struct-device-and-the-api-table)
- [How a node becomes a device](#how-a-node-becomes-a-device)
- [Writing a driver](#writing-a-driver)
- [Initialization levels and priorities](#initialization-levels-and-priorities)
- [`SYS_INIT` for application startup code](#sys_init-for-application-startup-code)
- [Getting and checking a device in application code](#getting-and-checking-a-device-in-application-code)
- [Common subsystem usage patterns](#common-subsystem-usage-patterns)
- [Interrupts in drivers](#interrupts-in-drivers)
- [Device power management and deferred init](#device-power-management-and-deferred-init)
- [Pitfalls](#pitfalls)

## The core idea

Applications talk to **generic subsystem APIs** (`gpio_pin_toggle_dt`, `adc_read`,
`i2c_write_read`, `sensor_sample_fetch`). Those APIs take a `const struct device *` and dispatch
through a function-pointer table to the vendor-specific implementation. The binding between a
devicetree node and a driver is made at **build time** from `compatible`, and the dispatch costs
one indirect call at runtime.

Consequence: swapping an ST board for an NXP board changes which `.c` file the call lands in and
changes nothing in the application. The application never names a vendor.

## `struct device` and the API table

```c
struct device {
        const char *name;
        const void *config;   /* const, Devicetree-derived: base address, IRQ, clocks, pins */
        const void *api;      /* pointer to the subsystem's driver API struct */
        void *data;           /* mutable runtime state: buffers, flags, handles */
        /* plus state/handles fields depending on version and CONFIG_PM_DEVICE */
};
```

`api` is `void *` because the device model is shared across every subsystem. The subsystem's
public API casts it:

```c
/* conceptually, inside zephyr/drivers/adc.h */
static inline int adc_read(const struct device *dev, const struct adc_sequence *seq)
{
        return ((const struct adc_driver_api *)dev->api)->read(dev, seq);
}
```

`config` and `data` are the driver's private business. Application code must never touch them —
but in a debugger they are gold: inspecting `config` tells you which base address and IRQ the
driver was actually built with, and `data` shows whether initialization really completed.

## How a node becomes a device

1. A devicetree node has `compatible = "st,stm32-adc"` and `status = "okay"`.
2. A driver source file declares `#define DT_DRV_COMPAT st_stm32_adc` (commas and dashes →
   underscores).
3. That driver's Kconfig symbol is enabled. Many driver symbols default to `y` when
   `DT_HAS_ST_STM32_ADC_ENABLED` is true, so enabling the node often auto-selects the driver —
   but the subsystem class (`CONFIG_ADC=y`) usually still has to be set by you.
4. `DT_INST_FOREACH_STATUS_OKAY(MY_DEFINE)` instantiates one `DEVICE_DT_INST_DEFINE` per enabled
   node.
5. The linker gathers all device objects into a table; `DEVICE_DT_GET(node)` resolves to the
   address of the object for that node.

Break any link in that chain and `DEVICE_DT_GET` fails **at link time** with
`undefined reference to __device_dts_ord_<N>`. That error always means "no driver claimed this
node" — check, in order: node `status`, `compatible` spelling, the driver's Kconfig, and the
subsystem class Kconfig.

## Writing a driver

Skeleton for an I2C-attached sensor-ish device:

```c
#define DT_DRV_COMPAT acme_widget

#include <zephyr/device.h>
#include <zephyr/drivers/i2c.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/logging/log.h>
LOG_MODULE_REGISTER(acme_widget, CONFIG_ACME_WIDGET_LOG_LEVEL);

/* 1. Public API type (in include/drivers/widget.h for an out-of-tree subsystem) */
__subsystem struct widget_driver_api {
        int (*read)(const struct device *dev, uint32_t *out);
};

/* 2. Per-instance constant config, built from devicetree */
struct widget_config {
        struct i2c_dt_spec bus;
        struct gpio_dt_spec irq_gpio;
        uint16_t sample_period_ms;
};

/* 3. Per-instance mutable state */
struct widget_data {
        struct k_sem lock;
        uint32_t last;
};

/* 4. Implementation */
static int widget_read_impl(const struct device *dev, uint32_t *out)
{
        const struct widget_config *cfg = dev->config;
        struct widget_data *data = dev->data;
        uint8_t buf[4];
        int ret;

        ret = i2c_burst_read_dt(&cfg->bus, 0x10, buf, sizeof(buf));
        if (ret < 0) {
                LOG_ERR("i2c read failed: %d", ret);
                return ret;
        }
        data->last = sys_get_be32(buf);
        *out = data->last;
        return 0;
}

static DEVICE_API(widget, widget_api) = {   /* older trees: a plain static const struct */
        .read = widget_read_impl,
};

/* 5. Per-instance init */
static int widget_init(const struct device *dev)
{
        const struct widget_config *cfg = dev->config;
        struct widget_data *data = dev->data;

        if (!i2c_is_ready_dt(&cfg->bus)) {
                LOG_ERR("bus %s not ready", cfg->bus.bus->name);
                return -ENODEV;
        }
        k_sem_init(&data->lock, 1, 1);
        return 0;
}

/* 6. Instantiate once per enabled devicetree node */
#define WIDGET_DEFINE(inst)                                                  \
        static struct widget_data widget_data_##inst;                        \
        static const struct widget_config widget_config_##inst = {           \
                .bus = I2C_DT_SPEC_INST_GET(inst),                           \
                .irq_gpio = GPIO_DT_SPEC_INST_GET_OR(inst, irq_gpios, {0}),  \
                .sample_period_ms = DT_INST_PROP_OR(inst, sample_period_ms, 1000), \
        };                                                                   \
        DEVICE_DT_INST_DEFINE(inst, widget_init, NULL,                       \
                              &widget_data_##inst, &widget_config_##inst,    \
                              POST_KERNEL, CONFIG_ACME_WIDGET_INIT_PRIORITY, \
                              &widget_api);

DT_INST_FOREACH_STATUS_OKAY(WIDGET_DEFINE)
```

`DEVICE_DT_INST_DEFINE(inst, init_fn, pm, data, config, level, prio, api)` — `pm` is `NULL`
unless the driver implements power management. `DEVICE_DT_DEFINE` is the same without the
`DT_DRV_COMPAT`-relative instance numbering.

Notes:

- `DT_INST_*` macros are `DT_*` macros relative to `DT_DRV_COMPAT`; they only exist in a file
  that defines it, and only one `DT_DRV_COMPAT` per file.
- Return a negative errno from `init`. A failing init marks the device not-ready, which is
  exactly what `device_is_ready()` later reports — do not paper over failures by returning 0.
- Use `*_dt_spec` for buses and GPIOs; they carry the device pointer and the devicetree flags
  together, and have matching `*_dt` helpers (`i2c_write_dt`, `gpio_pin_configure_dt`, …).
- `DEVICE_API(subsys, name)` is a newer macro that places the API table in a per-subsystem
  linker section (useful for userspace validation). Older trees write a plain
  `static const struct widget_driver_api widget_api = { … };`. Verify against your version.

## Initialization levels and priorities

Boot runs `SYS_INIT` and device init functions in a fixed, linker-sorted order:

| Level | When | Typical occupants |
|---|---|---|
| `EARLY` | before almost everything | very low-level arch/SoC hooks |
| `PRE_KERNEL_1` | kernel services **not** available | clock controllers, system timer, serial for early logging, pinctrl |
| `PRE_KERNEL_2` | still no kernel services | drivers depending on PRE_KERNEL_1 |
| `POST_KERNEL` | kernel running, on the main thread | most drivers — anything needing semaphores, timeouts, workqueues |
| `APPLICATION` | after drivers, just before `main()` | application components |
| `SMP` | secondary CPUs | SMP targets |

Within a level, **lower priority number runs first** (0–99). Rules of thumb:

- If your init function sleeps, takes a semaphore, or uses a timeout, it must be `POST_KERNEL`
  or later — kernel services do not exist earlier.
- A bus client must initialize *after* its bus controller: same level, larger priority number,
  or a later level. Do not rely on file ordering.
- Zephyr provides per-subsystem default priority symbols
  (`CONFIG_KERNEL_INIT_PRIORITY_DEVICE`, `CONFIG_I2C_INIT_PRIORITY`, …). Give your driver its own
  `CONFIG_<DRIVER>_INIT_PRIORITY` so integrators can reorder without patching.
- Verify, don't assume:

```bash
west build -t initlevels    # prints every init entry in the exact order it will run
```

`POST_KERNEL` and `APPLICATION` callbacks execute **on the main thread's stack**. Enabling a
heavy subsystem (Bluetooth, networking, a filesystem) can overflow `CONFIG_MAIN_STACK_SIZE`
before `main()` ever starts — a boot-time hard fault with no obvious cause.

## `SYS_INIT` for application startup code

```c
#include <zephyr/init.h>

static int app_early_setup(void)
{
        /* no arguments since Zephyr 3.5; older trees pass (const struct device *dev) */
        return 0;
}

SYS_INIT(app_early_setup, APPLICATION, 10);
```

Use `APPLICATION` level for application components. `main()` is a weak symbol, so an application
can legitimately consist only of `SYS_INIT` callbacks plus statically defined threads.

The **signature change in Zephyr 3.5** (`int fn(const struct device *dev)` → `int fn(void)`) is
the most common porting break when copying older sample code. There is also
`SYS_INIT_NAMED(name, fn, level, prio)` for registering the same function more than once.

## Getting and checking a device in application code

```c
#include <zephyr/device.h>
#include <zephyr/drivers/adc.h>

#define ADC_NODE DT_ALIAS(myadc)

static const struct device *const adc = DEVICE_DT_GET(ADC_NODE);

int main(void)
{
        if (!device_is_ready(adc)) {
                LOG_ERR("ADC not ready");
                return -ENODEV;
        }
        ...
}
```

- `DEVICE_DT_GET(node)` — build-time; fails to **link** if no driver claims the node.
- `DEVICE_DT_GET_OR_NULL(node)` — yields `NULL` instead, for optional hardware.
- `DEVICE_DT_GET_ANY(compat)` / `DEVICE_DT_GET_ONE(compat)` — "whatever/exactly-one device of
  this compatible", handy in samples.
- `device_is_ready(dev)` — did the driver's init succeed? **Always check before first use.** A
  device whose init returned an error still has a valid pointer.
- `device_get_binding("UART_0")` — **legacy**. It does a runtime string lookup and depends on
  `label` properties that were removed from devicetree in the 3.x series. Treat its appearance in
  code as something to modernize.

Guard optional hardware at compile time:

```c
#if DT_NODE_HAS_STATUS(DT_ALIAS(sw0), okay)
static const struct gpio_dt_spec button = GPIO_DT_SPEC_GET(DT_ALIAS(sw0), gpios);
#endif
```

## Common subsystem usage patterns

**GPIO output**

```c
static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);

if (!gpio_is_ready_dt(&led)) { return -ENODEV; }          /* or device_is_ready(led.port) */
gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE);
gpio_pin_toggle_dt(&led);
```

`GPIO_ACTIVE_LOW` from devicetree is applied by the `*_dt` helpers, so `gpio_pin_set_dt(&led, 1)`
means "logically on" regardless of the electrical polarity. The non-`_dt` forms
(`gpio_pin_configure(port, pin, flags)`) require you to re-apply the flags yourself every call,
which is precisely the bug `gpio_dt_spec` exists to prevent.

**GPIO interrupt**

```c
static struct gpio_callback button_cb;

static void button_pressed(const struct device *dev, struct gpio_callback *cb, uint32_t pins)
{
        /* INTERRUPT CONTEXT: no sleeping, no mutexes, no long work */
        k_sem_give(&button_sem);
}

gpio_pin_configure_dt(&button, GPIO_INPUT);
gpio_pin_interrupt_configure_dt(&button, GPIO_INT_EDGE_TO_ACTIVE);
gpio_init_callback(&button_cb, button_pressed, BIT(button.pin));
gpio_add_callback_dt(&button, &button_cb);
```

Order matters: configure as input, configure the interrupt, init the callback (with the pin
bitmask!), then add it. `GPIO_INT_EDGE_TO_ACTIVE` is polarity-aware, unlike `GPIO_INT_EDGE_RISING`.

Buttons are conventionally described with the standard `gpio-keys` binding and exposed as the
`sw0` alias; that binding also supports `polling-mode` and `debounce-interval-ms` if you prefer
polling over interrupts.

**ADC**

```c
static const struct device *const adc = DEVICE_DT_GET(DT_ALIAS(myadc));
static const struct adc_channel_cfg ch_cfg =
        ADC_CHANNEL_CFG_DT(DT_CHILD(DT_ALIAS(myadc), channel_3));

uint16_t buf;
struct adc_sequence seq = {
        .channels    = BIT(ch_cfg.channel_id),
        .buffer      = &buf,
        .buffer_size = sizeof(buf),
        .resolution  = DT_PROP_OR(CH_NODE, zephyr_resolution, 12),
};

adc_channel_setup(adc, &ch_cfg);
adc_read(adc, &seq);

int32_t mv = buf;
adc_raw_to_millivolts(ADC_VREF_MV, ch_cfg.gain, seq.resolution, &mv);
```

`ADC_CHANNEL_CFG_DT()` fills gain, reference, acquisition time, channel id and driver-specific
fields from the channel subnode — don't hand-build `adc_channel_cfg`. Newer trees also offer
`ADC_DT_SPEC_GET` + `adc_sequence_init_dt`, which is tidier; verify availability.

**I2C / SPI**

```c
static const struct i2c_dt_spec dev = I2C_DT_SPEC_GET(DT_NODELABEL(my_sensor));

i2c_is_ready_dt(&dev);
i2c_reg_read_byte_dt(&dev, REG_ID, &id);
i2c_burst_read_dt(&dev, REG_DATA, buf, sizeof(buf));
i2c_write_read_dt(&dev, &reg, 1, buf, sizeof(buf));   /* repeated-start, the usual sensor idiom */
```

The child node's `reg` is the bus address and comes from devicetree — never hardcode it.

## Interrupts in drivers

```c
#define WIDGET_IRQ_CONFIG(inst)                                        \
        IRQ_CONNECT(DT_INST_IRQN(inst), DT_INST_IRQ(inst, priority),   \
                    widget_isr, DEVICE_DT_INST_GET(inst), 0);          \
        irq_enable(DT_INST_IRQN(inst));
```

- `IRQ_CONNECT` is a build-time registration into the vector table; it is not a function call and
  cannot be done conditionally at runtime.
- `irq_enable` / `irq_disable` take the devicetree IRQ number.
- For multi-IRQ peripherals use `DT_INST_IRQ_BY_NAME(inst, rx, irq)` with `interrupt-names` in
  devicetree.
- `irq_lock()` / `irq_unlock(key)` give a short global critical section; keep it to a handful of
  instructions, and never call anything blocking inside.
- ISRs must be short. Give a semaphore, submit a work item, or push to a message queue with
  `K_NO_WAIT`, and do the real work in thread context.

## Device power management and deferred init

If the driver supports runtime PM, implement a `pm_device` action callback and pass it to
`DEVICE_DT_INST_DEFINE` via `PM_DEVICE_DT_INST_DEFINE`/`PM_DEVICE_DT_INST_GET`. Consumers then
call `pm_device_action_run()` or rely on `CONFIG_PM_DEVICE_RUNTIME`.

Devices can also be marked for **deferred initialization** (`zephyr,deferred-init` in
devicetree), in which case they are not initialized at boot and the application calls
`device_init(dev)` when it wants them. Useful for expensive peripherals on power-sensitive
designs. Both areas have evolved across releases — check your version's documentation.

## Pitfalls

- **`undefined reference to __device_dts_ord_<N>`** — nothing claimed the node. Node disabled,
  `compatible` typo, driver Kconfig off, or subsystem class Kconfig off.
- **Skipping `device_is_ready()`.** A failed init leaves a valid pointer; the first API call then
  behaves unpredictably or returns `-ENODEV` far from the real cause.
- **Assuming init order.** Express dependencies via level/priority and confirm with
  `west build -t initlevels`.
- **Sleeping or using kernel objects in a `PRE_KERNEL_*` init.** The kernel is not running.
- **Overflowing `CONFIG_MAIN_STACK_SIZE`** because `POST_KERNEL`/`APPLICATION` init runs on the
  main thread.
- **Using the non-`_dt` GPIO API with devicetree-derived values** and forgetting to re-apply
  `dt_flags`, which silently inverts active-low signals.
- **More than one `DT_DRV_COMPAT` per file**, or using `DT_INST_*` in a file that lacks it.
- **Touching `dev->config` / `dev->data` from application code.** Debugger only.
- **`device_get_binding()` in new code.** Legacy string lookup; use `DEVICE_DT_GET`.
- **Long work in a GPIO callback.** It runs in interrupt context.
- **Returning 0 from a driver init that actually failed** — it hides the failure from
  `device_is_ready()` and moves the crash somewhere unrelated.
