# The input subsystem

How keys, touchscreens, rotary encoders and similar human-facing devices report events, and
which existing generic driver you should reuse instead of writing a new one.

## Architecture

```
your driver  ->  input core  ->  handler (evdev)  ->  /dev/input/eventN  ->  libinput / X / Wayland
```

The core demultiplexes to handlers. `evdev` is the one that matters today; `mousedev` and
`joydev` are legacy compatibility handlers.

## Before writing anything: reuse

Most GPIO- or ADC-attached input hardware needs **no new driver**, only a device tree node:

| Hardware | Existing driver | DT compatible |
|---|---|---|
| Buttons on GPIOs, interrupt-capable | gpio-keys | `gpio-keys` |
| Buttons on GPIOs that cannot interrupt | gpio-keys-polled | `gpio-keys-polled` |
| Key matrix on GPIOs | matrix-keypad | `gpio-matrix-keypad` |
| Resistor ladder of buttons on one ADC input | adc-keys | `adc-keys` |
| Quadrature rotary encoder | rotary-encoder | `rotary-encoder` |
| Most I2C/SPI touch controllers | an existing driver in `drivers/input/touchscreen/` | chip-specific |

Writing a bespoke driver for a few GPIO buttons is a review red flag. Reach for `gpio-keys`
with `linux,code = <KEY_…>` and `wakeup-source` first.

## Allocating and registering

```c
idev = devm_input_allocate_device(dev);
if (!idev)
        return -ENOMEM;

idev->name = "my touch controller";
idev->phys = "i2c/my-touch";          /* stable physical path, used by udev rules */
idev->id.bustype = BUS_I2C;
idev->id.vendor  = 0x1234;
idev->id.product = 0x0001;
idev->id.version = 0x0100;

input_set_capability(idev, EV_KEY, BTN_TOUCH);
input_set_abs_params(idev, ABS_MT_POSITION_X, 0, max_x, 0, 0);
input_set_abs_params(idev, ABS_MT_POSITION_Y, 0, max_y, 0, 0);
input_mt_init_slots(idev, MAX_FINGERS, INPUT_MT_DIRECT | INPUT_MT_DROP_UNUSED);

input_set_drvdata(idev, st);
return input_register_device(idev);   /* last — the node goes live immediately */
```

Capabilities must be declared **before** registration. The core builds the evdev bitmaps at
registration time; setting a bit afterwards does not reach userspace, and the symptom is a
device that exists but whose events are silently dropped.

`input_set_capability(dev, type, code)` is the clean form; the older pattern of
`__set_bit(EV_KEY, dev->evbit); __set_bit(KEY_X, dev->keybit);` is equivalent but easier to
get half-right (setting the code bit but not the type bit).

`name`, `phys` and `id` are not cosmetic — udev rules, libinput quirks and userspace device
matching all key off them.

## The event model

Events are `(type, code, value)` triples:

| Type | Codes | Typical value |
|---|---|---|
| `EV_KEY` | `KEY_*`, `BTN_*` | 0 release, 1 press, 2 autorepeat |
| `EV_REL` | `REL_X`, `REL_WHEEL` | signed delta |
| `EV_ABS` | `ABS_X`, `ABS_MT_*` | absolute position |
| `EV_SW` | `SW_LID`, `SW_TABLET_MODE` | 0/1 state |
| `EV_MSC` | `MSC_SCAN`, `MSC_RAW` | misc |
| `EV_SYN` | `SYN_REPORT` | frame boundary |

```c
input_report_key(idev, BTN_TOUCH, 1);
input_report_abs(idev, ABS_X, x);
input_report_abs(idev, ABS_Y, y);
input_sync(idev);                 /* <- without this, userspace sees nothing */
```

`input_sync()` emits `EV_SYN/SYN_REPORT` and marks the end of one coherent packet. Userspace
buffers everything up to the sync and applies it atomically, so a missing sync means either
no visible events at all, or X and Y from different samples being combined. Send one sync per
complete state update — not one per axis.

The core also filters duplicate values: reporting the same key state twice generates nothing.
Do not rely on that for debouncing, but do not be surprised by it either.

`input_set_abs_params(dev, axis, min, max, fuzz, flat)`:
- `fuzz` — noise amplitude the core should filter out. Important for resistive touch and
  analog sticks; set it from measured jitter, not from a guess of 0.
- `flat` — dead zone around the centre, for joysticks.

## Polled devices

For hardware with no interrupt:

```c
input_setup_polling(idev, my_poll_fn);
input_set_poll_interval(idev, 50);     /* ms */
/* optionally input_set_min_poll_interval / input_set_max_poll_interval */
```

**API change to watch for:** the old `struct input_polled_dev` /
`input_allocate_polled_device()` / `input_register_polled_device()` API was removed. Code and
blog posts using `input_polled_dev` will not build on a modern kernel — translate to
`input_setup_polling()` on a plain `input_dev`.

## Autorepeat

Set `EV_REP` in the capabilities and the core generates repeats:

```c
input_set_capability(idev, EV_REP, 0);
input_enable_softrepeat(idev, delay_ms, period_ms);
```

Only enable it for devices where key repeat makes sense (keyboards), not for a touch button.

## Multi-touch

Protocol A (sequential `SYN_MT_REPORT`-separated contacts) is legacy. Implement **protocol B**
for anything new: the kernel tracks contacts in slots and only reports changes.

```c
input_mt_slot(idev, slot);
input_mt_report_slot_state(idev, MT_TOOL_FINGER, is_down);
if (is_down) {
        input_report_abs(idev, ABS_MT_POSITION_X, x);
        input_report_abs(idev, ABS_MT_POSITION_Y, y);
}
/* after the loop over all slots */
input_mt_sync_frame(idev);
input_sync(idev);
```

`input_mt_init_slots()` with `INPUT_MT_DIRECT` (touchscreen) or `INPUT_MT_POINTER` (touchpad)
sets up the slot machinery and the derived single-touch emulation that older userspace needs;
`INPUT_MT_DROP_UNUSED` releases slots you did not report in a frame.

Touchscreen helpers remove per-board orientation hacks from the driver:

```c
touchscreen_parse_properties(idev, true /* multitouch */, &st->prop);
touchscreen_report_pos(idev, &st->prop, x, y, true);
```

They honour the standard DT properties `touchscreen-size-x/-y`, `touchscreen-min-x/-y`,
`touchscreen-inverted-x/-y`, `touchscreen-swapped-x-y`, `touchscreen-fuzz-x/-y`. Put the
orientation in the device tree, not in `#ifdef BOARD_x` code.

## Power and wakeup

For a wake-capable key or touch controller: `device_init_wakeup(dev, true)` in probe, then in
suspend `if (device_may_wakeup(dev)) enable_irq_wake(irq); else disable_irq(irq);` and the
mirror in resume. In DT, mark the node `wakeup-source`. See `power-management.md` for the
`enable_irq_wake()` vs `IRQF_NO_SUSPEND` distinction.

Also handle `->open`/`->close` on the `input_dev` if powering the sensor down when nobody has
the device open is worthwhile — the core calls them on first open and last close.

## Userspace side

- `/dev/input/eventN`, plus the stable symlinks under `/dev/input/by-path/` and `by-id/`.
- Read `struct input_event` records: timestamp, `type`, `code`, `value`. The timestamp layout
  changed for y2038 (32-bit userspace now gets a 64-bit-safe layout, and `EVIOCSCLOCKID` lets
  you select `CLOCK_MONOTONIC`); verify the exact struct against your kernel headers rather
  than assuming `struct timeval`.
- `EVIOCGRAB` takes exclusive access so the event does not also reach the desktop.
- Tools: `evtest`, `libinput list-devices`, `libinput debug-events`, `libevdev` for writing
  clients, `udevadm info` to see what the matching rules see.
- `uinput` (`/dev/uinput`) creates virtual input devices from userspace — often the right
  answer when someone asks for a kernel driver to synthesise events.

## Pitfalls

- Missing `input_sync()`, or one sync per axis instead of one per frame.
- Declaring capabilities after `input_register_device()`.
- Registering the device before the IRQ handler's state is initialised — the first interrupt
  can arrive between `request_irq()` and the end of probe.
- `fuzz = 0` on a noisy analog input, producing an event storm.
- Implementing protocol A for a new multi-touch device.
- Using the removed `input_polled_dev` API from an old example.
- Writing a custom driver for GPIO buttons instead of using `gpio-keys`.
- Reporting raw panel coordinates and expecting userspace to rotate them, instead of using
  `touchscreen_parse_properties()` and the DT orientation properties.

## Choosing a subsystem for a sensor

| Question | Answer |
|---|---|
| Does a human actuate it, and does the value mean "an input gesture"? | input |
| Is it a measurement a program consumes, possibly at high rate? | IIO |
| Is it system health telemetry read by `sensors`? | hwmon |
| Is it none of these? | look harder before inventing a char device ABI |

Sources: *Linux Device Driver Development*, chapter 17. This reference is an original domain-knowledge synthesis rather than a direct summary of that chapter; verify APIs and subsystem behavior against the target kernel.
