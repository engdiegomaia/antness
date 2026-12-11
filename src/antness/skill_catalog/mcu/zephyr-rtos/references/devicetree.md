# Devicetree in Zephyr

## Contents
- [Role and the build-time model](#role-and-the-build-time-model)
- [Source file layering](#source-file-layering)
- [Node and property syntax](#node-and-property-syntax)
- [Overlays](#overlays)
- [Bindings](#bindings)
- [The DT macro API](#the-dt-macro-api)
- [Name mangling rules](#name-mangling-rules)
- [Aliases, chosen and `/zephyr,user`](#aliases-chosen-and-zephyruser)
- [phandle-arrays and `*_dt_spec` helpers](#phandle-arrays-and-_dt_spec-helpers)
- [pinctrl](#pinctrl)
- [Inspecting and debugging](#inspecting-and-debugging)
- [Pitfalls](#pitfalls)

## Role and the build-time model

Devicetree describes **what hardware exists and how it is wired**: peripherals, base addresses,
interrupts, clocks, pins, buses, and the board-level connections between them (this GPIO drives
that LED; this I2C bus hosts that sensor).

Without it, portability dies: every board change becomes `#define UART_BASE 0x…` edits in C.
With it, the hardware description changes per board while application code does not.

The critical property: **devicetree is entirely a build-time artifact.** All `.dts`/`.dtsi`/
`.overlay` files are merged, validated against bindings, and turned into C preprocessor macros.
There is no devicetree blob and no parser in the firmware image. A "devicetree lookup" in your
code is a macro expansion that costs nothing at runtime — and cannot be changed at runtime.

## Source file layering

```
boards/<vendor>/<board>/<board>.dts     # the board: connectors, LEDs, buttons, enabled peripherals
    └── #include <vendor/soc_family/soc.dtsi>   # the SoC: every peripheral, mostly status="disabled"
            └── #include <...pinctrl.dtsi>, <arch/...dtsi>, common fragments
  + <app>/boards/<board>.overlay        # your changes
  + shields (via -DSHIELD=…), snippets
            ↓  merge + bindings validation
  build/zephyr/zephyr.dts               # the final, flattened truth
            ↓
  build/zephyr/include/generated/zephyr/devicetree_generated.h
```

SoC `.dtsi` files declare every peripheral the silicon has, almost all `status = "disabled"`.
The board `.dts` enables the subset routed on that PCB. Your overlay adjusts the rest.

## Node and property syntax

```dts
adc1: adc@42028000 {                    /* label: node-name@unit-address */
        compatible = "st,stm32-adc";    /* selects the driver + the binding */
        reg = <0x42028000 0x400>;       /* base address and size */
        interrupts = <18 0>;            /* IRQ number, priority */
        clocks = <&rcc 0x5c 0x00000020>;
        status = "okay";                /* "okay" | "disabled" */
        #address-cells = <1>;
        #size-cells = <0>;

        channel@3 {
                reg = <3>;              /* must match the @3 unit address */
                zephyr,gain = "ADC_GAIN_1";
                zephyr,reference = "ADC_REF_INTERNAL";
                zephyr,acquisition-time = <ADC_ACQ_TIME_DEFAULT>;
                zephyr,resolution = <12>;
        };
};
```

Rules:

- `label:` is the handle for cross-references (`&adc1`). It is *not* the node name.
- `node-name@unit-address`: the unit address must match `reg`'s first cell.
- Properties end with `;`, use `=` for assignment, `<…>` for cells/numbers/phandles, `"…"` for
  strings, `[…]` for raw bytes.
- `status = "okay"` is what makes a node "exist" for driver instantiation. Disabled nodes still
  generate some macros but produce no `struct device`.
- `compatible` is a *list*, most-specific first; the first entry a driver claims wins.
- Vendor-specific properties carry a vendor prefix (`st,adc-prescaler`); Zephyr-generic ones
  carry `zephyr,`.

Syntax errors and unknown properties fail the build during configuration, not at compile time —
read the devicetree error block carefully, it names the file and node.

## Overlays

Overlays **extend or override**; they do not replace the board file. Since they are applied last,
they can change property values, flip `status`, and add nodes.

Where Zephyr looks, in the application directory:

| File | When used |
|---|---|
| `boards/<board>.overlay` | automatically, when building for that board target |
| `app.overlay` | automatically, when no matching `boards/<board>.overlay` exists |
| anything via `EXTRA_DTC_OVERLAY_FILE` | always, in addition |
| anything via `DTC_OVERLAY_FILE` | replaces the auto-detected list |

The board-overlay filename must match the **board target name exactly**. With hardware model v2
(Zephyr ≥ 3.7) qualifiers participate in the name — `nrf5340dk_nrf5340_cpuapp.overlay`. Check the
build log: it prints every overlay it found. If yours is not listed, the name or location is
wrong.

Extending an existing node — note that no `/ { }` wrapper is needed when using `&label`:

```dts
/* boards/nucleo_h563zi.overlay */
#include <zephyr/dt-bindings/adc/adc.h>

&adc1 {
        status = "okay";
        pinctrl-0 = <&adc1_inp3_pa6>;   /* replaces the board's list entirely */
        st,adc-prescaler = <4>;

        channel@3 {
                reg = <3>;
                zephyr,gain = "ADC_GAIN_1";
                zephyr,reference = "ADC_REF_INTERNAL";
                zephyr,acquisition-time = <ADC_ACQ_TIME_DEFAULT>;
                zephyr,resolution = <12>;
        };
};
```

Adding a new node and an alias — this *does* need the root wrapper:

```dts
/ {
        leds {
                compatible = "gpio-leds";
                myled0: my_led {
                        gpios = <&gpioa 5 GPIO_ACTIVE_HIGH>;
                };
        };

        aliases {
                led0 = &myled0;
        };
};
```

Note that list-valued properties are **replaced wholesale**, not appended to. Re-stating
`pinctrl-0` with one entry drops the others.

Disabling a node you don't want (frees the driver instance and its RAM):

```dts
&spi3 { status = "disabled"; };
```

## Bindings

A binding is a YAML schema that says which properties a `compatible` accepts, which are required,
their types, and their defaults. Bindings are why a typo fails the build instead of silently
producing a wrong image.

Zephyr's bindings live in `zephyr/dts/bindings/`. Application or module bindings go in
`<app>/dts/bindings/` (or a module's `dts_root`), and are discovered automatically.

```yaml
# dts/bindings/toto-led.yaml
description: A single LED GPIO with a configurable blink delay.

compatible: "toto-led"

include: [base.yaml]        # optional: inherit common properties

properties:
  toto-gpios:
    type: phandle-array
    required: true
    description: The LED GPIO (controller, pin, flags).

  my-delay-ms:
    type: int
    required: false
    default: 500
    description: Blink delay in milliseconds.
```

Property types: `int`, `array`, `string`, `string-array`, `uint8-array`, `boolean`, `phandle`,
`phandles`, `phandle-array`, `compound`. A `boolean` is true by its mere presence — never write
`my-flag = <1>`.

Child nodes are described with a `child-binding:` block. Bus devices declare `on-bus: i2c` so
only bindings for that bus match children of an I2C controller.

Behaviour you get for free:

- A required property that is missing → build error naming the node and property.
- A wrong type (`st,adc-prescaler = "four"`) → build error.
- An absent optional property with a `default:` → the default is used, so `DT_PROP()` always
  works.

`compatible` conventionally reads `"vendor,device"`, and the vendor part is checked against
Zephyr's `dts/bindings/vendor-prefixes.txt`. Do **not** invent a prefix: for in-house hardware
with no real vendor, use a bare name (`"toto-led"`), or register a genuine prefix upstream.

## The DT macro API

Getting a node identifier:

| Macro | Use |
|---|---|
| `DT_NODELABEL(adc1)` | by devicetree label — board-specific |
| `DT_ALIAS(myadc)` | by alias — the portable choice for application code |
| `DT_CHOSEN(zephyr_console)` | by `/chosen` entry |
| `DT_PATH(soc, adc_42028000)` | by full path |
| `DT_INST(0, st_stm32_adc)` | nth instance of a compatible (driver code) |
| `DT_PARENT(n)`, `DT_CHILD(n, channel_3)`, `DT_GPARENT(n)` | navigation |
| `DT_NODE_HAS_STATUS(n, okay)` | existence + enabled test (newer trees also offer `DT_NODE_HAS_STATUS_OKAY(n)`) |
| `DT_HAS_ALIAS(myadc)`, `DT_NODE_EXISTS(n)` | guard code for optional hardware |

Reading properties:

| Macro | Use |
|---|---|
| `DT_PROP(n, vref_mv)` | required or defaulted property |
| `DT_PROP_OR(n, zephyr_resolution, 12)` | with a fallback if absent |
| `DT_PROP_LEN(n, gpios)` | element count |
| `DT_PROP_BY_IDX(n, reg, 0)` | one element |
| `DT_REG_ADDR(n)`, `DT_REG_SIZE(n)` | first `reg` entry |
| `DT_IRQN(n)`, `DT_IRQ_BY_IDX(n, 0, priority)` | interrupts |
| `DT_PHANDLE(n, prop)`, `DT_PHANDLE_BY_IDX(n, prop, i)` | referenced node |
| `DT_PHA_BY_IDX(n, gpios, 0, pin)` | a cell inside a phandle-array |
| `DT_STRING_TOKEN(n, prop)` | string property as a C token |

Iteration (mostly driver code):

```c
DT_FOREACH_STATUS_OKAY(st_stm32_adc, SOME_MACRO)
DT_INST_FOREACH_STATUS_OKAY(SOME_MACRO)
DT_FOREACH_CHILD_STATUS_OKAY(parent_node, SOME_MACRO)
```

Everything above is preprocessor-only. `DEVICE_DT_GET(node)` is the bridge to the runtime: it
yields the `struct device *` the driver model created for that node (see `driver-model.md`).

## Name mangling rules

Devicetree paths become C identifiers by a mechanical transformation, which is what you see in
`devicetree_generated.h` and in error messages:

- Path separators become `_S_`: `/soc/adc@42028000` → `DT_N_S_soc_S_adc_42028000`
- Properties are appended with `_P_`: `vref-mv` → `…_P_vref_mv`
- Every non-alphanumeric character becomes `_`: `@` → `_`, `-` → `_`, `,` → `_`

So in C you write:

| Devicetree | C |
|---|---|
| `vref-mv` | `DT_PROP(node, vref_mv)` |
| `zephyr,resolution` | `DT_PROP(node, zephyr_resolution)` |
| `channel@3` | `DT_CHILD(node, channel_3)` |
| `compatible = "st,stm32-adc"` | `DT_DRV_COMPAT st_stm32_adc` |

Forgetting this is the single most common DT compile error. The symptom is an `undefined`
macro or a "node identifier is not valid" message.

## Aliases, chosen and `/zephyr,user`

Three special root nodes, three different jobs:

| Node | Purpose | Example |
|---|---|---|
| `/aliases` | **application-facing portable names** for hardware the app uses | `led0 = &green_led; myadc = &adc1;` |
| `/chosen` | **standard Zephyr subsystem bindings** — reserved names | `zephyr,console = &usart3; zephyr,entropy = &rng; zephyr,sram = &sram0;` |
| `/zephyr,user` | a scratch node for app-specific configuration that doesn't belong on a hardware node | `io-channels = <&adc1 3>; my-gpios = <&gpio0 7 GPIO_ACTIVE_LOW>;` |

Use `DT_ALIAS()` in application code and define the alias per board in the board overlay. That
is the whole portability mechanism: on an ST board `myadc = &adc1`, on an NXP board
`myadc = &lpadc0`, and `main.c` is identical.

Commonly used chosen entries: `zephyr,console`, `zephyr,shell-uart`, `zephyr,uart-mcumgr`,
`zephyr,entropy`, `zephyr,flash`, `zephyr,flash-controller`, `zephyr,code-partition`,
`zephyr,sram`, `zephyr,canbus`, `zephyr,display`, `zephyr,settings-partition`. Do not invent
`zephyr,`-prefixed chosen names — use `/zephyr,user` or an alias instead.

`/zephyr,user` is the clean place for "what this application wants to use" when there is no
existing binding; several Zephyr samples read their configuration from it.

## phandle-arrays and `*_dt_spec` helpers

A `phandle-array` bundles a reference plus its specifier cells. `gpios` is the canonical example:

```dts
gpios = <&gpioa 5 GPIO_ACTIVE_HIGH>;
/*        ^controller ^pin ^flags  */
```

Rather than unpacking those three by hand, use the subsystem's spec helper:

```c
#define LED0_NODE DT_ALIAS(led0)
static const struct gpio_dt_spec led = GPIO_DT_SPEC_GET(LED0_NODE, gpios);
/* struct gpio_dt_spec { const struct device *port; gpio_pin_t pin; gpio_dt_flags_t dt_flags; } */

gpio_pin_configure_dt(&led, GPIO_OUTPUT_INACTIVE);
gpio_pin_toggle_dt(&led);
```

Variants: `GPIO_DT_SPEC_GET_BY_IDX`, `GPIO_DT_SPEC_GET_OR(node, prop, default)`,
`GPIO_DT_SPEC_INST_GET`. Other subsystems provide the same idea: `I2C_DT_SPEC_GET`,
`SPI_DT_SPEC_GET`, `ADC_DT_SPEC_GET` / `ADC_CHANNEL_CFG_DT`, `PWM_DT_SPEC_GET`,
`GPIO_DT_SPEC_GET` for `gpio-keys` buttons. When a `*_dt_spec` exists, use it: fewer arguments,
fewer mismatches, and the flags from devicetree are applied automatically every time.

Standard bindings worth reusing instead of inventing your own: `gpio-leds`, `gpio-keys`
(with `debounce-interval-ms` and `polling-mode` options), `pwm-leds`, `fixed-partitions`,
`gpio-controller` consumers generally.

## pinctrl

Pin muxing is described by `pinctrl` nodes referenced from the peripheral:

```dts
&adc1 {
        pinctrl-0 = <&adc1_inp3_pa6>;   /* state 0 = "default" */
        pinctrl-names = "default";
};
```

Vendor-specific mechanics differ (STM32 uses pre-generated pin macro headers; NXP uses
`pinmux = <ADC0_A3_PIO4_6>` groups inside a pinmux node; Nordic uses `psels`). The pattern is
constant: a peripheral references one or more pin *states*, each state lists pin assignments and
electrical properties (`bias-pull-up`, `drive-open-drain`, `nordic,invert`, …). States beyond
`default` (often `sleep`) are applied by power management.

Remember that `pinctrl-0` is a list that your overlay **replaces**, not extends.

## Inspecting and debugging

1. `build/zephyr/zephyr.dts` — the merged, final tree. Confirm the node is there, `status` is
   `"okay"`, and the property has the value you expect. If it doesn't, the problem is in the
   overlay, not in your code.
2. `build/zephyr/include/generated/zephyr/devicetree_generated.h` — the macros. Grep the mangled
   name when a `DT_*` macro doesn't expand as expected.
3. `build/zephyr/edt.pickle` — the parsed tree, readable with Zephyr's `python-devicetree`
   package when scripting checks.
4. Build log lines: `Found BOARD.dts: …`, `Found devicetree overlay: …`, `Generated zephyr.dts: …`.
   Every overlay actually consumed is listed.
5. An editor with the Devicetree language server (available in VS Code via the Zephyr
   extensions) gives completion against bindings and jump-to-definition across `.dtsi` layers —
   a large time saver in deep SoC trees.

## Pitfalls

- **Overlay silently ignored.** Wrong filename (board target name must match exactly), wrong
  directory, shadowed by a `boards/<board>.overlay`, or no pristine rebuild.
- **Redefining instead of extending.** Write `&adc1 { … }`, not a fresh `/{ soc { adc@… { … } } }`.
- **Replacing a list when you meant to add to it.** `pinctrl-0`, `gpios`, `io-channels` are all
  wholesale replacements.
- **`-`/`@`/`,` not converted to `_` in C.** See the mangling table.
- **Enabling a node but not the driver's Kconfig.** You get macros but no `struct device`, and a
  link error `undefined reference to __device_dts_ord_<N>` at the `DEVICE_DT_GET` site.
- **Expecting runtime behaviour.** There is no DT in the image. You cannot change a pin
  assignment at runtime from devicetree; use a driver API or multiple pinctrl states.
- **Using node labels in application code.** They differ per board. Use `DT_ALIAS`.
- **Inventing `zephyr,`-prefixed chosen names or fake vendor prefixes.** Both produce warnings
  and confuse future readers.
- **`boolean` properties given a value.** Presence is truth; `my-flag;` not `my-flag = <1>;`.
- **Unit address and `reg` disagreeing.** `channel@3` with `reg = <4>` is a build error, and when
  it is not, it is a debugging nightmare.
