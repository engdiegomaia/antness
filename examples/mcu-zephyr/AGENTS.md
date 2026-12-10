# Zephyr MCU reference

Role: `firmware-engineer`. This target-neutral sample uses Zephyr's
`qemu_cortex_m3` virtual board. It does not select a physical board, configure pins,
or access peripherals. The west manifest pins Zephyr v3.7.2 to commit
`bbbf8b30094dacd0d6830946ba206bcec8af6b0c`. The sample uses only Zephyr kernel APIs,
so the manifest intentionally does not import unused external modules. Use west 1.2.0
and Zephyr SDK 0.16.8 for the build.

## Clean build

From this directory, with west 1.2.0 and Zephyr SDK 0.16.8 installed at the standard
SDK path, initialize the pinned manifest workspace and fetch its pinned modules:

```sh
west init -l manifest
west update
```

Then run the clean build:

```sh
west build -p always -b qemu_cortex_m3 app
```

Run the simulator with:

```sh
west build -t run -b qemu_cortex_m3 app
```

The expected console line is `antness-reference: ready`. The manifest was validated on
the host with temporary West 1.2.0. The Zephyr build and simulator execution were not
performed because the Zephyr SDK and QEMU were not installed. This example was not
validated on physical hardware.
