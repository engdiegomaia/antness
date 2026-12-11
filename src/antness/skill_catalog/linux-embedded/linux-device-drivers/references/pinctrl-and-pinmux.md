# Pin Control and Pin Muxing

How the pinctrl subsystem assigns SoC pads to internal functions and configures their electrical properties.

## Mental model

A pad is a physical ball/pin on the package. A pad is routed to several internal functional
blocks and one mux setting selects which block owns it — UART TX, SPI MOSI, I2C SCL,
PWM, or GPIO. The **pin controller** owns that mux and the pad's electrical properties.
The **GPIO controller** only drives pads that the pin controller has already put into GPIO
mode. Two subsystems, one piece of silicon, usually two drivers (or one combined driver
under `drivers/pinctrl/`).

Decision rule for where your driver belongs:

| Hardware can do | Put driver in | Implement |
|---|---|---|
| Plain in/out only | `drivers/gpio/gpio-foo.c` | `struct gpio_chip` |
| In/out + interrupts | `drivers/gpio/gpio-foo.c` | `gpio_chip` + `gpio_irq_chip` |
| Muxing, bias, drive strength | `drivers/pinctrl/pinctrl-foo.c` | `pinctrl_desc` (+ `gpio_chip` if it also gpios) |

## Pinctrl: the four nouns

| Term | Meaning |
|---|---|
| **pin** | One pad, identified by a number unique in that controller's number space (`struct pinctrl_pin_desc`: number + name) |
| **pin group** | A named set of pins that are muxed together because they only make sense together (e.g. the 6 pins of an SD interface) |
| **function** | What a group is muxed to — "uart3", "usdhc4". A function applies to one or more groups |
| **state** | A named configuration of a *consumer device*: "default", "sleep", … Each state is one or more pin configuration nodes |

Pin numbering is local to the pin controller. GPIO numbering is a separate (global) space.
`gpio-ranges` is what cross-references the two; see the provider binding below.

## Pin controller driver side

`struct pinctrl_desc` carries `name`, the `pins[]` array plus `npins`, and three optional
operation tables:

| Table | Header | Provides |
|---|---|---|
| `pctlops` (`struct pinctrl_ops`) | `<linux/pinctrl/pinctrl.h>` | Group enumeration: `get_groups_count`, `get_group_name`, `get_group_pins`, DT node → map translation (`dt_node_to_map`) |
| `pmxops` (`struct pinmux_ops`) | `<linux/pinctrl/pinmux.h>` | Function enumeration and the actual mux write: `set_mux`, plus `gpio_request_enable` / `gpio_set_direction` for GPIO-mode handover |
| `confops` (`struct pinconf_ops`) | `<linux/pinctrl/pinconf.h>`, generic helpers in `pinconf-generic.h` | `pin_config_get/set`, `pin_config_group_get/set` — bias, drive strength, slew |

Register with `devm_pinctrl_register(dev, &desc, driver_data)`; it returns a
`struct pinctrl_dev *` (error pointer on failure) that is handed back to every callback.
Consumers include `<linux/pinctrl/consumer.h>` instead — never the provider headers.

`pinctrl_select_state()` eventually calls `pin_request()` on every pin of the group, which
is where the exclusive-ownership check lives. That is the source of the "pin already
requested" failure discussed below.

## Device tree pinmux representation

**The pinmux node format is vendor-specific.** There is no generic `fsl,pins` equivalent.
Always read `Documentation/devicetree/bindings/pinctrl/<vendor>-*.yaml` for the SoC in
front of you before copying anything.

| Family | Property | Shape |
|---|---|---|
| NXP i.MX (IOMUXC) | `fsl,pins` | A flat list of `<MUX_MACRO PAD_SETTING>` pairs. The macro itself already expands to five cells (mux reg, conf reg, input reg, mux mode, input value), so what you write looks like pairs. Macros live in `arch/arm*/boot/dts/.../imx*-pinfunc.h` |
| TI (OMAP, AM3/AM4/AM6 single-register pinctrl) | `pinctrl-single,pins` | `<offset value>` pairs against the controller's `pinctrl-single,register-width` / `function-mask`. Newer K3 DTs use `AM62X_IOPAD(off, mux, "name")` style macros |
| Rockchip | `rockchip,pins` | `<bank pin func phandle-to-pcfg>` quads, where the config is a separate referenced node |
| Allwinner (sunxi) | `pins`, `function`, plus generic `bias-*` / `drive-strength` | String pin names, generic pinconf properties |
| Many newer SoCs | `pins`/`groups` + `function` + generic pinconf | The "generic pinctrl" binding; preferred for new bindings |

The nodes referenced by `pinctrl-N` must be *children of the pin controller node*, not
free-floating. A single `pinctrl-0` may list several phandles, including groups from
different pin controllers.

## States, pinctrl-names, and the automatic default

```dts
&uart3 {
    pinctrl-names = "default", "sleep";
    pinctrl-0 = <&pinctrl_uart3_default>;
    pinctrl-1 = <&pinctrl_uart3_sleep>;
};
```

State IDs are contiguous from 0; `pinctrl-names` maps a string onto each ID positionally.
Entry 0 is conventionally `"default"`. Standard names are in
`include/linux/pinctrl/pinctrl-state.h`:

| Name | Applied by |
|---|---|
| `default` | Driver core, automatically, before `probe()` |
| `init` | Driver core, *instead of* default, before probe; default then applied after probe returns |
| `sleep` | Runtime/system PM paths, by the driver |
| `idle` | Runtime PM, by the driver |

**The single most useful fact here: consumer drivers almost never need pinctrl code.**
`really_probe()` calls `pinctrl_bind_pins()`, which grabs the device's pinctrl handle,
looks up `init` and `default`, applies `init` if present otherwise `default`, and caches
`sleep`/`idle` for PM. If all you need is "mux my pins before probe", write the DT
properties and nothing else. The `init` state exists for hardware that must be in a benign
mux configuration (e.g. pulled-down, not driving) until the driver has initialized the
block, and then moves to the operational `default`.

## Consumer-side pinctrl (state switching)

Needed only when the driver actively changes state at runtime:

```c
#include <linux/pinctrl/consumer.h>

struct foo { struct pinctrl *p; struct pinctrl_state *sleep; };

/* probe */
f->p = devm_pinctrl_get(dev);
if (IS_ERR(f->p))
        return PTR_ERR(f->p);
f->sleep = pinctrl_lookup_state(f->p, PINCTRL_STATE_SLEEP);
/* lookup failure is often non-fatal: treat as "no sleep state" */

/* suspend */
if (!IS_ERR(f->sleep))
        pinctrl_select_state(f->p, f->sleep);
```

Shortcuts: `devm_pinctrl_get_select(dev, name)` and
`devm_pinctrl_get_select_default(dev)` do get+lookup+select in one call. Non-devm
`pinctrl_get()` must be paired with `pinctrl_put()`.

For PM callbacks prefer the helpers that do the whole dance and are no-ops when the
state is absent:

```c
pinctrl_pm_select_default_state(dev);
pinctrl_pm_select_sleep_state(dev);
pinctrl_pm_select_idle_state(dev);
```

These are only built when `CONFIG_PM` is enabled; stubs exist otherwise, so you do not
need `#ifdef` around them.

## Electrical configuration

Generic pinconf properties (usable only if the binding opts into generic pinconf):

| Property | Effect |
|---|---|
| `bias-disable`, `bias-pull-up`, `bias-pull-down`, `bias-bus-hold` | Keeper / pull network. Biasing (tie to Vdd/GND) is conceptually distinct from pull-up/down strength |
| `drive-strength` (mA) / `drive-strength-microamp` | Output driver current |
| `slew-rate` | Rise/fall time. Low slew is the default preference — it generates fewer spikes and less EMI; raise it only for fast parallel/serial interfaces (EIM, SPI, SDRAM) that actually need the edge rate |
| `input-schmitt-enable` / `input-schmitt-disable` | Hysteresis on the input buffer |
| `input-debounce` (µs) | Hardware debounce, if the controller has it |
| `output-low` / `output-high` | Initial drive level |
| `drive-open-drain`, `drive-push-pull` | Output stage |

On most SoCs **the mux selection and the pad configuration live in the same register or
in registers written by the same DT entry** — on i.MX the single `fsl,pins` entry carries
both the mux macro and a hex pad-control word whose bit meanings come from the IOMUXC
chapter of the reference manual (only the low ~17 bits are used on i.MX6). That coupling
is why you cannot "just change the pull-up" from a consumer driver: you change the whole
pad entry, in DT, in the pinctrl group.

## Pinctrl debugging

With `CONFIG_DEBUG_FS`, `/sys/kernel/debug/pinctrl/<controller>/` contains:

| File | Shows |
|---|---|
| `pins` | Every pin the controller knows, with the driver's per-pin dump |
| `pingroups` | Declared groups and their member pins |
| `pinmux-pins` | **Who owns each pin right now** — "pin 42 (x): device-name function-name group-name" or "UNCLAIMED" |
| `pinmux-functions` | Functions and the groups they can apply to |
| `pinconf-pins`, `pinconf-groups` | Current electrical config as the driver reports it |
| `/sys/kernel/debug/pinctrl/pinctrl-handles` | Per-device pinctrl handles and their states |
| `/sys/kernel/debug/pinctrl/pinctrl-maps` | The full map table built from DT |

**First move when a peripheral is silent and the driver probed cleanly:** read
`pinmux-pins` and confirm the pad is claimed by the device you expect. A pad still
UNCLAIMED or claimed by a different device explains the symptom immediately.

If two DT nodes list the same pad, the second `pinctrl_select_state()` fails with
`pin already requested` / "could not request pin ... on device ..." and the second device's
probe fails with `-EBUSY`. Common causes: a board DTS adding a group that overlaps one
inherited from the SoC `.dtsi`, a GPIO hog overlapping a peripheral group, or a pad listed
in both a peripheral group and a GPIO group. Fix by deleting the duplicate entry, not by
disabling the check. `/sys/kernel/debug/gpio` (gpiolib) shows the GPIO-side claims.

Sources: *Linux Device Driver Development*, ch 16 (pin controller and GPIO subsystems).
