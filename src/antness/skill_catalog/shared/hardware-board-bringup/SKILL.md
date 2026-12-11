---
name: hardware-board-bringup
description: Use when architecting, designing, assembling, or bringing up an embedded hardware board; especially sensor and ADC selection, GPIO/I2C/SPI/CAN links, KiCad schematic/PCB review, power-rail checks, first power-on, rework, firmware validation, calibration, and test planning.
track: shared
---

# Embedded Hardware Board Bring-Up

Bring up a new board in controlled stages. Establish what should happen electrically before applying power, then verify each rail and interface before running complex firmware. Capture measurements and board revisions so hardware and software failures can be separated.

## Bring-up workflow

1. **Review the architecture.** Confirm the processor/SoC, memory, sensors, power source, clocking, interfaces, environmental limits, update path, and expected lifecycle fit the requirements.
2. **Review the design artifacts.** Check schematic connectivity, pin assignments, power sequencing, component ratings, footprints, board stack-up, impedance-controlled paths, and test points. Run electrical-rule checks and review critical nets manually.
3. **Prepare safe power-up.** Inspect assembly and polarity, set current limits, identify expected rail values and startup sequence, and disconnect nonessential loads where possible.
4. **Measure before loading firmware.** Check input current, rail voltage/ripple, reset, reference clocks, and basic shorts. Stop on unexpected current or heating.
5. **Test subsystems incrementally.** Validate analog front ends, ADC references/clocks, buses, sensors, and high-speed links one at a time with known stimuli.
6. **Load minimal firmware.** Establish reset, clock, memory, debug connection, and one observable GPIO or serial path before enabling the full application.
7. **Characterize under conditions.** Test nominal and off-nominal voltage, temperature, load, and timing as applicable. Record scope captures, logs, board serial/revision, firmware, and instrument setup.
8. **Correct and retest.** Make a minimal hardware or firmware change, update the schematic/BOM/layout, and repeat affected checks plus regression tests.

## Stop conditions

- Current exceeds the expected limit or rises unexpectedly.
- Any rail is outside its tolerance, sequence, or ripple limits.
- A component heats rapidly, an oscillator does not start as expected, or reset is unstable.
- I/O levels or bus behavior conflict with the receiving device specification.
- An unknown board revision or component substitution invalidates the expected test setup.

## Reference map

- [Architecture decisions](references/architecture-decisions.md) — system elements, processing choices, timing, and capacity planning.
- [Sensors and signal paths](references/sensors-and-signal-paths.md) — sensor types, ADC interfaces, analog front ends, and digital buses.
- [Schematics, PCB, and assembly](references/schematics-pcb-and-assembly.md) — KiCad workflow, connectivity checks, layout, fabrication, and inspection.
- [First power-on](references/first-power-on.md) — staged power checks, measurement setup, and safe fault isolation.
- [Board adaptation and rework](references/board-adaptation-and-rework.md) — diagnosing circuit issues and controlled rework options.
- [Linux add-on-board prototyping](references/linux-add-on-board-prototyping.md) — map connector pins, validate Linux support, and test peripheral modules incrementally.
- [Firmware and system validation](references/firmware-and-system-validation.md) — test plans, calibration, regression, debug visibility, and traceability.

## Review checklist

- [ ] Board revision, BOM substitutions, firmware, and test instruments are recorded.
- [ ] Power limits and expected rail readings are known before energizing the board.
- [ ] Test points and debug/programming access are available and correctly wired.
- [ ] Analog, clock, reset, and bus functions are verified before full firmware testing.
- [ ] Tests include off-nominal conditions and repeatable pass/fail criteria.
- [ ] Rework and firmware changes are documented and regression-tested.

## Sources

- *Architecting High-Performance Embedded Systems*, chapters 1–2 and 4–10.
- *Mastering Embedded Linux Development*, 4th ed., chapter 12.

Board-specific voltage, timing, layout, and safety limits must come from the selected components' datasheets and the actual design requirements.
