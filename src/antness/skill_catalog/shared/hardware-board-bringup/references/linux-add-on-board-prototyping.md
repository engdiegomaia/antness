# Linux Add-On Board Prototyping

## Contents
- [Check the connector contract](#check-the-connector-contract)
- [Map schematic nets to software](#map-schematic-nets-to-software)
- [Establish the development image](#establish-the-development-image)
- [Test one peripheral at a time](#test-one-peripheral-at-a-time)

## Check the connector contract

Before selecting an add-on module, confirm connector voltage, ground, current budget, pin multiplexing, bus availability, and supported functions. A connector that exposes UART, I2C, SPI, ADC, PWM, and GPIO does not guarantee that every signal is routed or enabled on every board revision. Use the current board schematic, pinout, and expansion-header documentation.

Prefer a development board with accessible buses and replaceable peripheral modules when it reduces prototype cost and time. Record which parts of the development board are absent from the intended product and which product-specific circuits still require validation.

## Map schematic nets to software

Trace each add-on pin through the connector, SoC pad, pin mux, controller instance, and Linux device description. Confirm signal direction, active level, interrupt capability, bus chip-select/address, and pinctrl state. Treat the schematic and board revision as authoritative; old examples may describe an earlier pin map or kernel.

For hot-plug or auto-identifying module ecosystems, determine how identification data is read, what interface is selected, and whether kernel support exists in the target image. Do not assume an EEPROM identifier or overlay mechanism is present simply because the connector is compatible.

## Establish the development image

Use a prebuilt distribution image when it gets the board to a reproducible shell quickly. Record image release, kernel, bootloader, DTB/overlay set, and package sources. Validate whether the image's kernel supports the required controller and peripheral before writing application code. A development image is a prototype tool, not automatically a production baseline.

Maintain reliable console and network access during bring-up. Verify serial voltage levels and pin direction before connecting a USB-to-UART adapter; an adapter's power wire can conflict with the board supply.

## Test one peripheral at a time

Start with controller visibility and bus discovery, then verify the peripheral's identity or a known-good transaction. Read sensor values against a known stimulus, receive protocol data using a bounded capture, and test display or actuator output with a minimal program. Separate electrical, pinmux, kernel-driver, and application faults by checking each boundary in order.

Avoid broad bus scans on live systems; probes can issue real transactions to devices such as EEPROMs and power controllers. Use documented addresses and a specific transaction whenever possible. Record kernel messages, bus settings, and application output with the board revision.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapter 12.
