# Board porting

> Not covered by the *Zephyr RTOS Cookbook*; written from general Zephyr practice. Board porting
> is the area Zephyr has changed most aggressively (hardware model v2 landed in 3.7). **Verify
> every filename and macro against your Zephyr version's "Board Porting Guide" before
> committing.**

## Contents
- [Decide what you are actually porting](#decide-what-you-are-actually-porting)
- [Where boards live (hardware model v2)](#where-boards-live-hardware-model-v2)
- [Out-of-tree boards](#out-of-tree-boards)
- [`board.yml`](#boardyml)
- [Kconfig files](#kconfig-files)
- [Devicetree for the board](#devicetree-for-the-board)
- [`board.cmake` and runners](#boardcmake-and-runners)
- [Documentation and twister metadata](#documentation-and-twister-metadata)
- [Bring-up order](#bring-up-order)
- [Validation](#validation)
- [Pitfalls](#pitfalls)

## Decide what you are actually porting

| Situation | Work required |
|---|---|
| New board, **existing SoC**, already supported in Zephyr | Board port only: a `.dts`, a `_defconfig`, `board.yml`, `board.cmake`. Usually a day or two. |
| New board, SoC variant of a supported family | Board port + possibly an SoC `.dtsi` and Kconfig entry. |
| **New SoC** in a supported architecture | SoC port: `soc.yml`, SoC Kconfig/dtsi, clock/pinctrl/timer/UART drivers, vector table, linker script. Weeks. |
| New architecture | `arch/` work. Rare; treat as an upstream project. |

Before starting, find the **closest existing board** with the same SoC and copy it. Zephyr's
board files are heavily convention-driven; diffing against a working neighbour is far faster
than writing from scratch and is how you discover the conventions your version expects.

```bash
west boards | grep -i <soc family>
ls zephyr/boards/<vendor>/
```

## Where boards live (hardware model v2)

Since Zephyr 3.7 the layout and naming are:

```
boards/<vendor>/<board>/
├── board.yml                 # declares the board, its SoC(s) and variants
├── Kconfig.<board>            # defines the board target symbol
├── Kconfig                    # optional: board-specific options
├── Kconfig.defconfig          # optional: conditional defaults
├── <board>_defconfig          # the board's baseline Kconfig
├── <board>.dts                # the hardware description
├── <board>.yaml               # twister metadata
├── board.cmake                # flash/debug runners
├── pre_dt_board.cmake         # optional: suppress specific DT warnings
└── doc/index.rst              # board documentation
```

Board targets are named `board[@revision]/soc[/cpucluster][/variant]`, e.g.
`nrf5340dk/nrf5340/cpuapp/ns` or `frdm_mcxn236/mcxn236`. With qualifiers, the corresponding files
are named with underscores — `<board>_<qualifiers>_defconfig`, `<board>_<qualifiers>.dts`. For a
single-core board with no variants the plain `<board>_defconfig` / `<board>.dts` form applies.

Pre-3.7 trees used `boards/<arch>/<board>/` and flat names like `nrf5340dk_nrf5340_cpuapp`. If
you are reading an older guide or an older board, that is why the paths differ.

The practical consequence for *users* of your board: the application's board-specific files must
match the target name exactly — `boards/<board_target_with_underscores>.overlay` and `.conf`.

## Out-of-tree boards

You rarely want a custom board inside the Zephyr repo. Put it in your own repo and point the
build at it:

```cmake
# application CMakeLists.txt, before find_package(Zephyr ...)
list(APPEND BOARD_ROOT ${CMAKE_CURRENT_SOURCE_DIR}/..)
```

or set `BOARD_ROOT` on the command line / in `west config build.cmake-args`. The directory named
by `BOARD_ROOT` must itself contain a `boards/` subdirectory with the layout above. The same
pattern applies to `SOC_ROOT`, `DTS_ROOT` and `ARCH_ROOT`.

The cleanest arrangement for a product: a `hal`/`boards` module in `west.yml` that carries
`boards/<vendor>/<board>/` plus `dts/bindings/`, with `module.yml` declaring
`settings: board_root: .` and `dts_root: .` so no CMake variable is needed at all.

## `board.yml`

```yaml
board:
  name: my_board
  full_name: ACME Widget Controller Rev B
  vendor: acme
  socs:
    - name: stm32h563xx
  # variants:
  #   - name: ns
  #     cpucluster: cpuapp
  # revision:
  #   format: letter
  #   default: "B"
  #   revisions:
  #     - name: "A"
  #     - name: "B"
```

The `socs:` entries must match names declared in a `soc.yml` (Zephyr's, or your own under
`SOC_ROOT`). A mismatch is the most common "board not found" cause after a typo in the directory
name.

## Kconfig files

`Kconfig.<board>` — defines the board target symbol. Modern form:

```kconfig
config BOARD_MY_BOARD
	select SOC_STM32H563XX
	help
	  ACME Widget Controller Rev B
```

`<board>_defconfig` — the **minimum** configuration needed for the board to boot and print:

```
CONFIG_ARM_MPU=y
CONFIG_HW_STACK_PROTECTION=y
CONFIG_SERIAL=y
CONFIG_CONSOLE=y
CONFIG_UART_CONSOLE=y
CONFIG_GPIO=y
CONFIG_CLOCK_CONTROL=y
CONFIG_PINCTRL=y
```

Discipline here matters: `_defconfig` is **board policy**, not application policy. Enabling
networking, logging verbosity, filesystems or sensors in a board defconfig forces that choice on
every application and is a frequent upstream review rejection. Anything an application might
reasonably want off does not belong here.

`Kconfig.defconfig` is for *conditional* defaults that depend on the board being selected:

```kconfig
if BOARD_MY_BOARD

config HEAP_MEM_POOL_SIZE
	default 4096 if BT

endif
```

## Devicetree for the board

`<board>.dts` describes the PCB: which SoC peripherals are routed, to what, with what pins.

```dts
/dts-v1/;
#include <st/h5/stm32h563Xi.dtsi>
#include <st/h5/stm32h563zitx-pinctrl.dtsi>
#include <zephyr/dt-bindings/input/input-event-codes.h>

/ {
        model = "ACME Widget Controller Rev B";
        compatible = "acme,my-board";

        chosen {
                zephyr,console = &usart3;
                zephyr,shell-uart = &usart3;
                zephyr,sram = &sram0;
                zephyr,flash = &flash0;
                zephyr,code-partition = &slot0_partition;
                zephyr,entropy = &rng;
        };

        leds {
                compatible = "gpio-leds";
                green_led: led_0 {
                        gpios = <&gpiob 0 GPIO_ACTIVE_HIGH>;
                        label = "User LD1";
                };
        };

        keys {
                compatible = "gpio-keys";
                user_button: button {
                        gpios = <&gpioc 13 GPIO_ACTIVE_LOW>;
                        zephyr,code = <INPUT_KEY_0>;
                };
        };

        aliases {
                led0 = &green_led;
                sw0 = &user_button;
        };
};

&clk_hse { clock-frequency = <DT_FREQ_M(8)>; status = "okay"; };

&usart3 {
        pinctrl-0 = <&usart3_tx_pd8 &usart3_rx_pd9>;
        pinctrl-names = "default";
        current-speed = <115200>;
        status = "okay";
};

&flash0 {
        partitions {
                compatible = "fixed-partitions";
                #address-cells = <1>;
                #size-cells = <1>;

                boot_partition:    partition@0      { label = "mcuboot";   reg = <0x00000000 DT_SIZE_K(64)>; };
                slot0_partition:   partition@10000  { label = "image-0";   reg = <0x00010000 DT_SIZE_K(416)>; };
                slot1_partition:   partition@78000  { label = "image-1";   reg = <0x00078000 DT_SIZE_K(416)>; };
                storage_partition: partition@e0000  { label = "storage";   reg = <0x000e0000 DT_SIZE_K(64)>; };
        };
};
```

Checklist for the board `.dts`:

- Include the SoC `.dtsi` and the pinctrl `.dtsi` for the exact package.
- `model` and `compatible` identify the board.
- `/chosen` must at minimum set `zephyr,console`, `zephyr,sram`, `zephyr,flash`. Add
  `zephyr,shell-uart`, `zephyr,entropy`, `zephyr,code-partition`, `zephyr,canbus`,
  `zephyr,display` as applicable.
- Provide the conventional aliases — `led0`, `sw0`, and `i2c0`/`spi0`/`pwm-0` where sensible.
  Samples and tests depend on them; a board without `led0` cannot run `blinky`, and reviewers
  will notice.
- Enable **only** peripherals actually routed on the PCB. Leave the rest `disabled` so users opt
  in via overlays.
- Configure the clock tree (external crystal frequency, PLL) — this is the most common cause of a
  board that "boots" but has wrong UART baud and garbled output.
- Define `fixed-partitions` if the product uses MCUboot or persistent settings.
- Use an `arduino_header` / connector node with `gpio-map` if the board exposes a standard
  connector; that is what makes shields work.

`pre_dt_board.cmake` can suppress specific devicetree warnings that are legitimate for your
hardware (e.g. `list(APPEND EXTRA_DTC_FLAGS "-Wno-simple_bus_reg")`).

## `board.cmake` and runners

```cmake
board_runner_args(pyocd "--target=stm32h563zitx")
board_runner_args(jlink "--device=STM32H563ZI" "--speed=4000")
board_runner_args(openocd "--target-handle=_CHIPNAME.cpu")

include(${ZEPHYR_BASE}/boards/common/pyocd.board.cmake)
include(${ZEPHYR_BASE}/boards/common/jlink.board.cmake)
include(${ZEPHYR_BASE}/boards/common/openocd.board.cmake)
```

The **first** runner included becomes the default for `west flash` / `west debug`; users select
others with `west flash -r jlink`. Common runners: `pyocd`, `jlink`, `openocd`, `nrfjprog` /
`nrfutil`, `stm32cubeprogrammer`, `linkserver` (NXP), `esptool`, `dfu-util`, `blackmagicprobe`,
and `bossac`. Plain mass-storage boards can use `misc-flasher` or leave users to copy a `.uf2`.

Check what a runner supports and what arguments it accepts:

```bash
west flash --context          # runners available for this board
west flash -r jlink --help
```

## Documentation and twister metadata

`<board>.yaml` tells twister what the board can do:

```yaml
identifier: my_board
name: ACME Widget Controller Rev B
type: mcu
arch: arm
toolchain:
  - zephyr
  - gnuarmemb
ram: 640
flash: 2048
supported:
  - gpio
  - uart
  - i2c
  - spi
  - adc
  - counter
  - watchdog
testing:
  default: true
```

`supported:` drives which tests and samples twister selects — overstating it produces a wall of
red in CI, understating it means your board is never exercised.

`doc/index.rst` documents the hardware, supported features, default console settings, jumper
configuration and flashing instructions. For in-tree contributions this is mandatory; for
in-house boards it is the first thing the next engineer reads.

## Bring-up order

Bring the board up in this order — each step depends on the previous one and fails loudly when
skipped:

1. **It builds.** `west build -b my_board samples/hello_world`. Fixes devicetree/Kconfig
   plumbing before any hardware is involved.
2. **It flashes and halts.** `west debug` — confirm you reach `z_cstart` or `main`.
3. **The clock tree is right.** Wrong PLL/HSE settings are the classic cause of a board that runs
   but produces garbage on the UART. Verify with a scope or by toggling a GPIO in a known-period
   loop, not by trusting the config.
4. **Console output.** `*** Booting Zephyr OS build … ***` plus `Hello World! my_board`. If
   characters are garbled, go back to step 3.
5. **GPIO.** `samples/basic/blinky` (needs `led0`), then `samples/basic/button` (needs `sw0`).
6. **Kernel sanity.** `tests/kernel/` under twister: timers, scheduling, semaphores. This catches
   wrong tick configuration and broken interrupt priorities.
7. **One peripheral at a time**: I2C (`i2c scan` from the shell is an excellent smoke test), SPI,
   ADC, PWM, flash, watchdog, USB, networking.
8. **Flash partitions / MCUboot**, if the product uses them.
9. **Power management and low-power modes**, last — they hide everything else's failures.

If the board does not even reach the boot banner, the usual suspects are: wrong `zephyr,sram` or
linker RAM/flash sizes, missing or mis-specified clock source, wrong pinctrl for the console
UART, and an SoC Kconfig mismatch.

## Validation

```bash
west build -b my_board samples/hello_world -p always
west build -b my_board samples/basic/blinky -p always
west twister -p my_board -T tests/kernel --device-testing --device-serial /dev/ttyACM0
west twister -p my_board -T samples                 # build-only coverage
west build -b my_board samples/hello_world -t ram_report
```

For a board intended to go upstream, also run `west twister -p my_board` over the full tree in
build-only mode and fix every failure caused by your board files; check the contribution
guidelines for the documentation, licence-header and commit-message requirements.

## Pitfalls

- **Writing board files from scratch** instead of copying the nearest supported board.
- **Mixing up hardware model v1 and v2 conventions** — directory under `<arch>` vs `<vendor>`,
  flat vs slash-qualified board names, missing `board.yml`. Match your Zephyr version.
- **An over-stuffed `_defconfig`.** It is board policy only; application features belong in the
  application.
- **Missing `/chosen` entries.** No `zephyr,console` means silence; no `zephyr,sram`/`zephyr,flash`
  means a link that is wrong or does not happen.
- **No `led0`/`sw0` aliases.** Standard samples and many tests simply will not build.
- **Enabling every SoC peripheral** in the board `.dts`. Users should opt in; enabled nodes cost
  RAM and can conflict on shared pins.
- **Wrong clock configuration.** Everything appears to work until timing matters, then UART,
  timers and bus speeds are all off by a constant factor.
- **Forgetting pinctrl** for a peripheral you enabled — the node exists, the driver initializes,
  and nothing reaches the pins.
- **`board.cmake` runner arguments copied from a different SoC part number.** Flashing silently
  targets the wrong device or fails cryptically.
- **Overstated `supported:` list in `<board>.yaml`**, producing a flood of twister failures.
- **Board files inside the Zephyr repo** for a private product — put them in your own module and
  use `BOARD_ROOT` or a module `board_root`, so Zephyr upgrades stay trivial.
