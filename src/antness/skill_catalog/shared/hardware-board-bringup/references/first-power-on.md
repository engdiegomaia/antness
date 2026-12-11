# First Power-On and Electrical Checks

## Contents
- [Prepare the board](#prepare-the-board)
- [Energize in stages](#energize-in-stages)
- [Verify basic functions](#verify-basic-functions)
- [Record results](#record-results)

## Prepare the board

Review the schematic and BOM for expected input range, regulator current limits, rail voltages, sequencing, reset conditions, and critical test points. Inspect the physical board, component orientation, connectors, solder joints, and likely short paths. Use a current-limited supply set to a conservative value consistent with expected startup and board requirements.

Disconnect optional loads or modules if they prevent safe isolation. Confirm the board revision and any assembly changes before applying power.

## Energize in stages

Apply power while observing current, regulator outputs, and temperature. Check rails in the intended sequence and compare voltage and ripple with their specified limits. Stop if current rises unexpectedly or a component heats rapidly. Do not repeatedly cycle a board with an unresolved short or overvoltage.

After stable rails, verify reset release and primary clocks using suitable probes and grounding. Avoid probe loading or ground leads that distort fast signals. Check basic continuity and signal levels before connecting external equipment that could be damaged by a fault.

## Verify basic functions

Test one subsystem at a time: analog amplifiers with known input, ADC reference and conversion, communication links, and sensor response. Use a minimal firmware image to toggle an observable pin or report a small status message. Confirm debugger/programmer access and reset behavior before enabling complex initialization.

## Record results

Save supply settings, current, rail readings, ripple, scope captures, ambient conditions, instrument models, board serial/revision, and firmware hash. These records make later comparisons and fault isolation possible.

## Sources

- *Architecting High-Performance Embedded Systems*, chapter 8.
