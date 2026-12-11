# Zephyr subsystems

## Contents
- [The subsystem pattern](#the-subsystem-pattern)
- [Logging](#logging)
- [Shell](#shell)
- [zbus](#zbus)
- [Random and entropy](#random-and-entropy)
- [Sensors](#sensors)
- [Settings and non-volatile storage](#settings-and-non-volatile-storage)
- [Tracing](#tracing)
- [Other subsystems worth knowing](#other-subsystems-worth-knowing)
- [Pitfalls](#pitfalls)

## The subsystem pattern

Every Zephyr subsystem follows the same three-part shape, and recognizing it makes unfamiliar
subsystems predictable:

1. **A stable API** the application calls (`sys_rand32_get()`, `LOG_INF()`, `sensor_sample_fetch()`).
2. **Kconfig** selects which backend/implementation is compiled in.
3. **Devicetree** (often via `/chosen`) points at the hardware the backend should use.

So "which UART does the shell use?" is a devicetree question (`zephyr,shell-uart`), "is there a
shell at all?" is Kconfig (`CONFIG_SHELL`), and the application code is identical either way.
When a subsystem seems not to work, check all three layers before reading your own code.

## Logging

Replace `printk()` with the logging subsystem as soon as you are past bring-up: `printk` has no
severity, no filtering, no module attribution, and formats synchronously inside whatever context
called it.

```c
#include <zephyr/logging/log.h>
LOG_MODULE_REGISTER(myapp, CONFIG_MYAPP_LOG_LEVEL);   /* once per module */
/* in other files of the same module: LOG_MODULE_DECLARE(myapp); */

LOG_ERR("i2c failed: %d", ret);
LOG_WRN("retrying");
LOG_INF("sample=%u", value);
LOG_DBG("state=%d", state);
LOG_HEXDUMP_INF(buf, len, "rx");
```

Configuration:

```
CONFIG_LOG=y
CONFIG_LOG_DEFAULT_LEVEL=3      # 0 none, 1 ERR, 2 WRN, 3 INF, 4 DBG
CONFIG_MYAPP_LOG_LEVEL=4        # per-module override via your own Kconfig symbol
CONFIG_LOG_BACKEND_UART=y
CONFIG_LOG_BACKEND_SHOW_COLOR=y
CONFIG_LOG_BACKEND_FORMAT_TIMESTAMP=y
```

Output: `[00:00:00.003,000] <inf> myapp: sample=2758`.

**Levels are a compile-time filter**, not just a display filter. Messages below the configured
level are removed from the binary — disabling debug logging genuinely shrinks flash and removes
the argument-evaluation cost. That is why `LOG_DBG` with an expensive argument is cheap in
release and why you should not rely on side effects inside a log call.

Modes:

| Mode | Symbol | Behaviour |
|---|---|---|
| Deferred (default) | `CONFIG_LOG_MODE_DEFERRED` | the call stores arguments in a buffer; a logger thread formats and outputs later. Minimal impact on the calling context, safe-ish from ISRs. |
| Immediate | `CONFIG_LOG_MODE_IMMEDIATE` | format and transmit inline. Much larger stack use and latency, but the message survives a crash that happens right after. |
| Minimal | `CONFIG_LOG_MODE_MINIMAL` | tiny footprint, `printk`-like |

`CONFIG_LOG_MODE_OVERFLOW` drops the oldest messages when the buffer fills instead of dropping
new ones. `CONFIG_LOG_PROCESS_THREAD` and `CONFIG_LOG_BUFFER_SIZE` tune the deferred path.

Backends besides UART: RTT, Bluetooth (via the Nordic UART Service — useful when no debug
connector is available), networking, filesystem, and the shell backend (so `log` commands work
from the CLI). A module's level can also be changed at runtime from the shell when
`CONFIG_LOG_RUNTIME_FILTERING=y`.

Practical rules: one `LOG_MODULE_REGISTER` per logical module, never in a header; do not log at
`INF` inside a hot loop (the deferred buffer overflows and you lose the interesting messages);
keep `LOG_ERR` for things an operator must act on.

## Shell

An interactive CLI over UART (or USB, RTT, Telnet, Bluetooth, MQTT). Invaluable during
development: inspect state, trigger functions, change settings without a rebuild-and-flash cycle.

```
CONFIG_SHELL=y
CONFIG_SHELL_BACKEND_SERIAL=y
```

```dts
/ { chosen { zephyr,shell-uart = &usart3; }; };   /* only if the default isn't what you want */
```

Adding commands — **at file scope, not inside a function**:

```c
#include <zephyr/shell/shell.h>

static int cmd_get(const struct shell *sh, size_t argc, char **argv)
{
        shell_print(sh, "value: %u", read_value());
        return 0;                      /* non-zero is reported as an error */
}

static int cmd_set(const struct shell *sh, size_t argc, char **argv)
{
        if (argc != 2) {
                shell_error(sh, "usage: myapp set <n>");
                return -EINVAL;
        }
        set_value(strtoul(argv[1], NULL, 0));
        return 0;
}

SHELL_STATIC_SUBCMD_SET_CREATE(sub_myapp,
        SHELL_CMD(get, NULL, "Read the current value", cmd_get),
        SHELL_CMD_ARG(set, NULL, "Set the value: set <n>", cmd_set, 2, 0),
        SHELL_SUBCMD_SET_END
);
SHELL_CMD_REGISTER(myapp, &sub_myapp, "My application commands", NULL);
```

`shell_print`, `shell_info`, `shell_warn`, `shell_error`, `shell_fprintf` write back to the
invoking shell instance — use them instead of `printk` so output goes to the right backend.

Built-in commands worth knowing: `help`, `history`, `device list`, `kernel threads`,
`kernel stacks`, `kernel uptime`, `kernel version`, `log backend …`, `devmem`, plus per-subsystem
command sets (`i2c scan`, `gpio`, `sensor`, `flash`, `settings`, `bt`).

Turn the shell **off in production builds**: it costs RAM/flash and exposes an interactive
control interface on a shipped device. If a field-diagnostics CLI is genuinely required, put it
behind authentication (`CONFIG_SHELL_START_OBSCURED` and a login command) and audit the command
set.

## zbus

A publish/subscribe message bus built around *channels*. It decouples producers from consumers:
a module publishes to a channel without knowing who listens, and observers subscribe without
knowing who publishes. Use it when direct function calls between threads/modules start creating
a coupling mess.

```
CONFIG_ZBUS=y
```

```c
#include <zephyr/zbus/zbus.h>

struct reading { int32_t value; uint32_t ts; };

static bool reading_validator(const void *msg, size_t msg_size)
{
        const struct reading *r = msg;
        return r->value < 100;          /* reject bad publications at the bus */
}

static void on_publish(const struct zbus_channel *chan)
{
        const struct reading *r = zbus_chan_const_msg(chan);
        LOG_INF("listener saw %d", r->value);        /* runs in the PUBLISHER's context */
}

ZBUS_LISTENER_DEFINE(my_listener, on_publish);
ZBUS_SUBSCRIBER_DEFINE(sub_a, 4);       /* 4 = notification queue depth */

ZBUS_CHAN_DEFINE(reading_chan,
                 struct reading,                    /* message type */
                 reading_validator,                 /* or NULL */
                 NULL,                              /* user data */
                 ZBUS_OBSERVERS(my_listener, sub_a),
                 ZBUS_MSG_INIT(0));

/* publish */
struct reading r = { .value = 42, .ts = k_uptime_get_32() };
int err = zbus_chan_pub(&reading_chan, &r, K_MSEC(100));   /* != 0 if rejected or timed out */

/* subscriber thread */
const struct zbus_channel *chan;
struct reading got;
while (zbus_sub_wait(&sub_a, &chan, K_FOREVER) == 0) {
        zbus_chan_read(chan, &got, K_MSEC(200));
        process(&got);
}
```

Three observer kinds, with genuinely different semantics:

| Observer | Runs where | Gets the data how | Trade-off |
|---|---|---|---|
| **Listener** | synchronously, in the publisher's context | pointer to the channel message | immediate, zero latency — but it blocks the publisher, so it must be short and non-blocking |
| **Subscriber** | its own thread | a *notification* (the channel address) through a small queue; then reads the channel | decoupled, but it reads the **current** value — publications can be overwritten before it runs, so events can be lost |
| **Message subscriber** | its own thread | a private **copy** of each published message | no loss, at the cost of per-subscriber storage |

That subscriber subtlety is the most misunderstood part of zbus: the queue carries notifications,
not messages. If every publication must be processed, use a message subscriber (or a message
queue instead of zbus).

The validator runs first on every publish; if it rejects, the channel keeps its previous value
and `zbus_chan_pub()` returns an error. That gives you one enforcement point for message
invariants instead of scattering checks across consumers.

Other calls: `zbus_chan_claim`/`zbus_chan_finish` for in-place modification,
`zbus_obs_set_enable()` to mute an observer at runtime, `zbus_chan_add_obs()` for runtime
observer registration.

## Random and entropy

```c
#include <zephyr/random/random.h>

uint32_t v = sys_rand32_get();            /* general-purpose */
sys_rand_get(buf, len);
int err = sys_csrand_get(key, sizeof(key));  /* cryptographically secure — check the return! */
```

Backend selection:

```
CONFIG_ENTROPY_DEVICE_RANDOM_GENERATOR=y   # uses the board's hardware RNG
CONFIG_TEST_RANDOM_GENERATOR=y             # DEVELOPMENT ONLY: predictable
```

The hardware path needs `chosen { zephyr,entropy = &rng; }` in devicetree and the entropy
driver's Kconfig enabled. If the board has no entropy device, the build may fall back silently —
check `.config`.

**`CONFIG_TEST_RANDOM_GENERATOR` in a shipped image is a security defect**, not a performance
nit: keys, nonces, session identifiers and address randomization all become predictable. Grep
for it in release configurations. For anything security-relevant use `sys_csrand_get()`, and
treat a non-zero return as a hard failure rather than proceeding with uninitialized buffer
contents.

## Sensors

The sensor subsystem gives one API across accelerometers, temperature sensors, IMUs, etc.:

```c
#include <zephyr/drivers/sensor.h>

static const struct device *const sensor = DEVICE_DT_GET_ONE(bosch_bme280);
struct sensor_value temp;

if (!device_is_ready(sensor)) { return -ENODEV; }

sensor_sample_fetch(sensor);                                   /* one bus transaction */
sensor_channel_get(sensor, SENSOR_CHAN_AMBIENT_TEMP, &temp);   /* read cached channels */
printk("%d.%06d C\n", temp.val1, temp.val2);
```

`struct sensor_value` is fixed-point: `val1` is the integer part, `val2` the millionths. Use
`sensor_value_to_double()` / `sensor_value_from_double()` only where floating point is
acceptable — on an FPU-less target the conversion is costly and pulls in soft-float code.

`sensor_sample_fetch()` talks to the hardware once; subsequent `sensor_channel_get()` calls read
the cached sample. Fetch once per sampling period, then read all the channels you need —
fetching per channel multiplies bus traffic. `sensor_sample_fetch_chan()` narrows the fetch when
the driver supports it.

Attributes and triggers:

```c
struct sensor_value odr = { .val1 = 100 };
sensor_attr_set(sensor, SENSOR_CHAN_ACCEL_XYZ, SENSOR_ATTR_SAMPLING_FREQUENCY, &odr);

static void trig_handler(const struct device *dev, const struct sensor_trigger *trig)
{
        k_work_submit(&sensor_work);     /* often ISR or workqueue context — defer */
}
struct sensor_trigger trig = { .type = SENSOR_TRIG_DATA_READY, .chan = SENSOR_CHAN_ACCEL_XYZ };
sensor_trigger_set(sensor, &trig, trig_handler);
```

Triggers usually require `CONFIG_<DRIVER>_TRIGGER_OWN_THREAD` or `_GLOBAL_THREAD` plus an
`irq-gpios` property in devicetree. The handler context depends on that choice — assume it is
restricted and defer real work.

Newer Zephyr versions add an RTIO-based read/decode sensor API (`SENSOR_DT_READ_IODEV`,
`sensor_read`, decoder callbacks) for streaming and low-overhead batch reads. Availability and
spelling vary by release — verify against your version before using it.

## Settings and non-volatile storage

The settings subsystem stores key/value pairs across reboots, with pluggable backends (NVS on
internal flash, FCB, filesystem, ZMS on newer trees).

```
CONFIG_SETTINGS=y
CONFIG_SETTINGS_NVS=y
CONFIG_NVS=y
CONFIG_FLASH=y
CONFIG_FLASH_MAP=y
```

Storage lives in a devicetree `fixed-partitions` partition (conventionally labelled
`storage_partition`, referenced by `chosen { zephyr,settings-partition = &storage_partition; }`
on recent versions).

```c
#include <zephyr/settings/settings.h>

static int my_set(const char *name, size_t len, settings_read_cb read_cb, void *cb_arg)
{
        if (settings_name_steq(name, "threshold", NULL)) {
                return read_cb(cb_arg, &threshold, sizeof(threshold)) > 0 ? 0 : -EINVAL;
        }
        return -ENOENT;
}

SETTINGS_STATIC_HANDLER_DEFINE(myapp, "myapp", NULL, my_set, NULL, NULL);

settings_subsys_init();
settings_load();                                             /* calls the handlers */
settings_save_one("myapp/threshold", &threshold, sizeof(threshold));
settings_delete("myapp/threshold");
```

Notes: keys are `/`-separated and the handler's subtree prefix is stripped before `my_set` sees
the name; `settings_load()` must run before anything reads the values; writes are
log-structured, so frequent saves wear flash and eventually force a garbage-collection pass —
batch them and never save from a hot loop. Bluetooth pairing keys and similar stack state also
go through settings, which is why `settings_load()` is required for bonding to persist.

For raw storage without the key/value layer, use NVS (`nvs_mount`, `nvs_write`, `nvs_read`) or
the flash map API (`flash_area_open`, `flash_area_read/write/erase`) directly.

## Tracing

Tracing records kernel events (thread switches, interrupts, object operations) on a timeline.
It answers questions logging cannot: why is this thread not running, where is the CPU actually
going, how long does this ISR take, what is the context-switch rate.

```
CONFIG_TRACING=y
CONFIG_PERCEPIO_TRACERECORDER=y
CONFIG_PERCEPIO_TRC_CFG_STREAM_PORT_RINGBUFFER=y
CONFIG_PERCEPIO_TRC_CFG_STREAM_PORT_RINGBUFFER_SIZE=8192
```

Snapshot workflow: run the application for a while so the RAM ring buffer fills, halt in the
debugger, dump the buffer, open it in the viewer.

```
(gdb) dump binary value build/trace.bin *RecorderDataPtr
```

Percepio View for Zephyr (free) opens the resulting `trace.bin`; it needs the build directory
added as a "definition file path" so it can find the generated `syscall-v*.xml`. Tracealyzer
(commercial) adds CPU-load graphs, communication-flow views and streaming backends such as
SEGGER RTT. SEGGER SystemView is the other common option.

Mechanically, Zephyr's tracing is a set of hook macros sprinkled through the kernel. They expand
to nothing when `CONFIG_TRACING=n`, so there is **zero** cost in a build without tracing — which
means you can leave the configuration fragment in the tree and enable it on demand.

The buffer is a ring: it holds the *most recent* activity. If you are chasing a rare event, size
the buffer generously, trigger a halt as close to the event as possible, or switch to a
streaming backend.

## Other subsystems worth knowing

| Subsystem | Key symbols | Notes |
|---|---|---|
| Console | `CONFIG_CONSOLE`, `chosen zephyr,console` | where `printk` goes |
| USB device | `CONFIG_USB_DEVICE_STACK` / `CONFIG_USB_DEVICE_STACK_NEXT` | the "next" stack is the modern rewrite; APIs differ |
| Networking | `CONFIG_NETWORKING`, `CONFIG_NET_*` | sockets API mirrors POSIX |
| Bluetooth | `CONFIG_BT`, `CONFIG_BT_PERIPHERAL` | heavy `POST_KERNEL` init — watch `CONFIG_MAIN_STACK_SIZE` |
| File systems | `CONFIG_FILE_SYSTEM`, LittleFS/FAT | over a flash-map partition |
| MCUmgr / DFU | `CONFIG_MCUMGR`, `CONFIG_IMG_MANAGER` | firmware update over serial/BLE/UDP, pairs with MCUboot |
| Power management | `CONFIG_PM`, `CONFIG_PM_DEVICE` | system idle states and per-device PM |
| Watchdog | `CONFIG_WATCHDOG`, `wdt_*` API | devicetree node + feed from a supervising thread |
| Debug/monitoring | `CONFIG_THREAD_ANALYZER`, `CONFIG_STATS` | runtime introspection |
| Crypto | `CONFIG_MBEDTLS`, PSA crypto | prefer PSA APIs on newer trees |

## Pitfalls

- **Only half the configuration.** Subsystem Kconfig without the devicetree node (or
  `/chosen` entry), or vice versa, produces a silent no-op.
- **`printk` left in production code** instead of `LOG_*` — no filtering, no module attribution,
  and it formats synchronously in the caller's context.
- **`LOG_MODULE_REGISTER` in a header** or twice in one module → duplicate-symbol errors. Use
  `LOG_MODULE_DECLARE` in the other files.
- **Logging in a hot loop** at `INF`, overflowing the deferred buffer and losing the messages you
  actually wanted.
- **Expecting immediate log output in deferred mode.** If the system crashes right after a log
  call, the message may never be formatted — switch to `CONFIG_LOG_MODE_IMMEDIATE` while chasing
  a crash.
- **Shell commands defined inside a function.** The macros must be at file scope.
- **Shipping the shell or tracing enabled.** Memory cost plus an exposed control surface.
- **`CONFIG_TEST_RANDOM_GENERATOR` in release.** Predictable "random" values.
- **Ignoring `sys_csrand_get()`'s return value** and using an uninitialized buffer as a key.
- **zbus subscriber assumed to receive every message.** It receives notifications; use a message
  subscriber when loss is unacceptable.
- **A zbus listener doing real work.** It runs in the publisher's context and blocks it.
- **`sensor_sample_fetch()` per channel** instead of once per sample period — multiplies bus
  traffic and power.
- **Reading settings before `settings_load()`**, or saving settings from a frequent loop and
  wearing out the flash.
