# Industrial I/O (IIO)

The subsystem for ADCs, DACs and sensors: how to write an IIO driver, how triggered buffers
work, and how kernel and userspace consumers read the data.

## Contents
- [When IIO is the right subsystem](#when-iio-is-the-right-subsystem)
- [Device allocation and registration](#device-allocation-and-registration)
- [struct iio_info](#struct-iio_info)
- [Channel specification](#channel-specification)
- [The sysfs ABI contract: raw, scale, offset](#the-sysfs-abi-contract-raw-scale-offset)
- [read_raw return codes](#read_raw-return-codes)
- [Triggered buffers](#triggered-buffers)
- [Providing your own trigger](#providing-your-own-trigger)
- [Events and thresholds](#events-and-thresholds)
- [Userspace](#userspace)
- [In-kernel consumer API](#in-kernel-consumer-api)
- [Pitfalls](#pitfalls)

## When IIO is the right subsystem

| Device | Subsystem | Why |
|---|---|---|
| ADC, DAC, accelerometer, gyro, magnetometer, light/proximity, pressure, humidity, gas | IIO | High-rate sampling, buffered capture, triggers, standard scale/offset ABI |
| Board temperature, fan, voltage rail monitoring for system health | hwmon | Slow polling, `sensors` tooling, millidegree/millivolt fixed units |
| Anything a human operates (buttons, touchscreen, joystick) | input | Event codes, evdev, libinput |
| Nothing above fits | still prefer an existing subsystem | A bespoke char device + ioctl ABI is a permanent maintenance burden |

An accelerometer used as a tilt sensor is IIO. The same chip used as a "shake to wake" button
may legitimately report through input as well — some drivers do both.

## Device allocation and registration

```c
struct my_state { struct regmap *map; struct mutex lock; };

indio_dev = devm_iio_device_alloc(dev, sizeof(struct my_state));
if (!indio_dev)
        return -ENOMEM;
st = iio_priv(indio_dev);            /* private data lives inside the iio_dev */

indio_dev->name = "my_sensor";
indio_dev->info = &my_iio_info;
indio_dev->modes = INDIO_DIRECT_MODE;
indio_dev->channels = my_channels;
indio_dev->num_channels = ARRAY_SIZE(my_channels);

return devm_iio_device_register(dev, indio_dev);   /* LAST thing in probe */
```

- `iio_priv()` returns a pointer inside the `iio_dev` allocation. Never `kfree()` it separately.
- Registration is the moment the device becomes visible in sysfs and `/dev`. Everything the
  callbacks touch — regmap, clocks, regulators, mutex, trigger — must already be initialised,
  because userspace can open the device on the next instruction.
- Older drivers set `indio_dev->dev.parent` and `->driver_module` by hand; `devm_iio_device_alloc()`
  handles the parent and the module owner for you.

## struct iio_info

| Callback | Purpose |
|---|---|
| `read_raw` | Return a channel value or an attribute (scale, offset, sampling frequency) |
| `write_raw` | Set a writable attribute |
| `write_raw_get_fmt` | Tell the core what format `write_raw` expects for a given attribute |
| `read_avail` | Back `*_available` sysfs files (list or range of valid values) |
| `attrs` | Extra device-level sysfs attributes that do not fit the channel model |
| `debugfs_reg_access` | Back `/sys/kernel/debug/iio/iio:deviceN/direct_reg_access` — invaluable during bring-up |

## Channel specification

```c
static const struct iio_chan_spec my_channels[] = {
        {
                .type = IIO_ACCEL,
                .modified = 1,
                .channel2 = IIO_MOD_X,
                .info_mask_separate = BIT(IIO_CHAN_INFO_RAW),
                .info_mask_shared_by_type = BIT(IIO_CHAN_INFO_SCALE) |
                                            BIT(IIO_CHAN_INFO_SAMP_FREQ),
                .scan_index = 0,
                .scan_type = {
                        .sign = 's', .realbits = 12, .storagebits = 16,
                        .shift = 4, .endianness = IIO_BE,
                },
        },
        /* ... Y, Z ... */
        IIO_CHAN_SOFT_TIMESTAMP(3),
};
```

| Field | Meaning / trap |
|---|---|
| `type` | `IIO_VOLTAGE`, `IIO_ACCEL`, `IIO_TEMP`, `IIO_PRESSURE`, … — picks the sysfs prefix (`in_voltage`, `in_accel`) |
| `indexed` + `channel` | Produces `in_voltage0_raw`, `in_voltage1_raw` |
| `modified` + `channel2` | Produces `in_accel_x_raw` (`IIO_MOD_X/Y/Z`, `IIO_MOD_LIGHT_IR`, …) |
| `differential` | `in_voltage0-voltage1_raw` |
| `info_mask_separate` | Attribute gets a **per-channel** file |
| `info_mask_shared_by_type` | One file for all channels of that type (`in_accel_scale`) |
| `info_mask_shared_by_dir` / `_by_all` | Shared across a direction, or the whole device |
| `scan_index` | Position in the buffered scan. `-1` means "not available in buffers" |
| `scan_type.realbits` | Significant bits |
| `scan_type.storagebits` | Width of the container on the wire/in the buffer |
| `scan_type.shift` | Right shift applied to reach the significant bits |
| `scan_type.endianness` | `IIO_CPU`, `IIO_LE`, `IIO_BE` |

`IIO_CHAN_SOFT_TIMESTAMP(n)` adds the 64-bit timestamp channel; `n` must be the next free
`scan_index`.

Getting `realbits`/`storagebits`/`shift` wrong is the single most common IIO bug: sysfs reads
look fine while buffered captures return nonsense, because userspace decodes the buffer
strictly from `scan_elements/*_type`.

## The sysfs ABI contract: raw, scale, offset

The whole point of IIO is that userspace computes a physical value without knowing the chip:

```
processed_value = (raw + offset) * scale
```

in the unit mandated by the ABI for that channel type (`IIO_VOLTAGE` → millivolts,
`IIO_TEMP` → millidegrees Celsius, `IIO_ACCEL` → m/s², `IIO_PRESSURE` → kPa; check
`Documentation/ABI/testing/sysfs-bus-iio` for the exact unit, it is not negotiable).

If your driver can do the conversion more accurately itself, expose `IIO_CHAN_INFO_PROCESSED`
and a `*_input` file instead — but then do not also publish a misleading scale.

## read_raw return codes

`read_raw()` fills `*val` (and `*val2`) and returns a format code:

| Return | Meaning |
|---|---|
| `IIO_VAL_INT` | integer in `*val` |
| `IIO_VAL_INT_PLUS_MICRO` | `*val` + `*val2`/10⁶ |
| `IIO_VAL_INT_PLUS_NANO` | `*val` + `*val2`/10⁹ |
| `IIO_VAL_FRACTIONAL` | `*val` / `*val2` — let the core do the division, it avoids precision loss |
| `IIO_VAL_FRACTIONAL_LOG2` | `*val` / 2^`*val2` |
| `IIO_VAL_INT_MULTIPLE` | array of integers (used with `read_avail`) |

Returning the wrong code silently prints a wrong number. Prefer `IIO_VAL_FRACTIONAL` for
scales derived from a reference voltage and a bit count — it keeps full precision.

## Triggered buffers

A *trigger* decides **when** to sample; the *buffer* carries the samples to userspace.

```c
ret = devm_iio_triggered_buffer_setup(dev, indio_dev,
                                      iio_pollfunc_store_time,  /* top half */
                                      my_trigger_handler,       /* bottom half */
                                      NULL /* or &my_setup_ops */);
```

- `iio_pollfunc_store_time` is the standard top half: it timestamps as close to the event as
  possible. Your bottom half runs in a kernel thread, so it may sleep — this is where you do
  the I2C/SPI burst read.
- The bottom half must end with `iio_trigger_notify_done(indio_dev->trig)` on every path,
  including errors, or the trigger never fires again.

```c
static irqreturn_t my_trigger_handler(int irq, void *p)
{
        struct iio_poll_func *pf = p;
        struct iio_dev *indio_dev = pf->indio_dev;
        struct my_state *st = iio_priv(indio_dev);
        /* room for every scan element + 64-bit timestamp, 8-byte aligned */
        struct { __be16 chan[3]; aligned_s64 ts; } scan;

        regmap_bulk_read(st->map, REG_DATA, scan.chan, sizeof(scan.chan));
        iio_push_to_buffers_with_timestamp(indio_dev, &scan, pf->timestamp);
        iio_trigger_notify_done(indio_dev->trig);
        return IRQ_HANDLED;
}
```

The scan buffer must be large enough for **all** channels (not just the enabled ones) and the
timestamp must be 8-byte aligned — `iio_push_to_buffers_with_timestamp()` writes the timestamp
at an aligned offset computed from the scan size. Older code used `s64 ts __aligned(8)`;
`aligned_s64` is the newer spelling — verify which exists in your tree. A too-small or
misaligned struct corrupts the stack.

Other pieces:

- `available_scan_masks` — if the hardware can only produce certain channel combinations,
  declare them and the core will pick the cheapest superset of what userspace asked for.
- `active_scan_mask` — which channels userspace enabled; iterate it when you demux by hand.
- `struct iio_buffer_setup_ops` — `preenable`/`postenable`/`predisable`/`postdisable`. Start
  the hardware in `postenable` and stop it in `predisable`; doing it the other way round
  either drops the first samples or writes into a torn-down buffer.

## Providing your own trigger

For a data-ready (DRDY) pin:

```c
trig = devm_iio_trigger_alloc(dev, "%s-dev%d", indio_dev->name, iio_device_id(indio_dev));
trig->ops = &my_trigger_ops;        /* .set_trigger_state enables/disables the DRDY IRQ */
iio_trigger_set_drvdata(trig, indio_dev);
devm_iio_trigger_register(dev, trig);
```

From the DRDY interrupt handler call `iio_trigger_poll()` (hard IRQ context) or
`iio_trigger_poll_nested()` (threaded/nested context). Using the wrong one is a context bug.

If the chip has no DRDY pin, userspace can bind the hrtimer trigger
(`/sys/kernel/config/iio/triggers/hrtimer/…` via configfs) or the sysfs trigger instead — you
do not need to implement polling yourself.

## Events and thresholds

Declare `event_spec`/`num_event_specs` on the channel, implement `read_event_config` /
`write_event_config` / `read_event_value` / `write_event_value` in `iio_info`, and push events
with `iio_push_event(indio_dev, IIO_UNMOD_EVENT_CODE(...), timestamp)`. Userspace gets them
from the event file descriptor obtained with `IIO_GET_EVENT_FD_IOCTL` on `/dev/iio:deviceN`.

## Userspace

```
/sys/bus/iio/devices/iio:device0/
    name, in_accel_x_raw, in_accel_scale, sampling_frequency
    scan_elements/in_accel_x_en, in_accel_x_type, in_accel_x_index
    buffer/enable, buffer/length          (newer kernels: buffer0/…)
    trigger/current_trigger
/dev/iio:device0                          (the buffer character device)
```

Typical capture: set `current_trigger`, enable the `scan_elements`, set `buffer/length`,
write 1 to `buffer/enable`, then `read()` `/dev/iio:deviceN` and decode each sample using the
`*_type` string (`be:s12/16>>4`).

Tools: `iio_info`, `iio_attr`, `iio_readdev`, `iio_genxml` (libiio), plus the in-tree
`tools/iio/iio_generic_buffer`. Note libiio v1.x reworked the API significantly versus v0.x —
examples found online may not compile; verify against the installed version.

## In-kernel consumer API

A driver can read an ADC owned by another driver:

```dts
thermistor {
        io-channels = <&adc 3>;
        io-channel-names = "temperature";
};
```

```c
chan = devm_iio_channel_get(dev, "temperature");
if (IS_ERR(chan))
        return dev_err_probe(dev, PTR_ERR(chan), "no ADC channel\n");
iio_read_channel_processed(chan, &millivolts);
```

`iio_read_channel_raw()` gives the raw code; `_processed()` applies scale and offset.
`devm_iio_channel_get_all()` grabs every channel named on the node. Expect `-EPROBE_DEFER`
if the ADC has not probed yet — propagate it.

## Pitfalls

- `scan_index` left at its default 0 for every channel, or not set to `-1` for channels that
  cannot be buffered — the buffer layout then makes no sense.
- Doing an I2C/SPI transfer from the trigger's *top* half. Put it in the threaded bottom half.
- Taking a raw sysfs read while buffered capture is running. Guard direct-mode reads
  (historically `iio_device_claim_direct_mode()` / `iio_device_release_direct_mode()`; newer
  kernels provide scoped `iio_device_claim_direct()` helpers — verify against your tree).
- Returning `IIO_VAL_INT` for a fractional scale, which truncates it to 0 or 1.
- Registering the IIO device before the trigger/regmap/regulators are ready.
- Forgetting `iio_trigger_notify_done()` on an error path — capture stalls after one sample.
- Hardcoding a scale that assumes a particular reference voltage instead of reading the
  regulator with `regulator_get_voltage()`.

Sources: *Linux Device Driver Development*, chapter 15. This reference is an original domain-knowledge synthesis rather than a direct summary of that chapter; verify APIs and subsystem behavior against the target kernel.
