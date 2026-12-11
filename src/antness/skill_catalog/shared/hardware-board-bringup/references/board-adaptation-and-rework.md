# Board Adaptation and Rework

## Contents
- [Diagnose before modifying](#diagnose-before-modifying)
- [Choose a controlled rework](#choose-a-controlled-rework)
- [Revalidate the modified board](#revalidate-the-modified-board)

## Diagnose before modifying

When a subsystem fails, reproduce the issue and compare measurements against the schematic and expected signal path. Check power, grounding, component values, reference clock, input range, and firmware configuration before changing the circuit. Use an oscilloscope or meter at defined points and keep a known-good comparison if available.

## Choose a controlled rework

Possible board-level changes include cutting a trace, adding a jumper or solder bridge, removing or replacing a component, and adding a small clock or calibration circuit. Select the least invasive change that addresses the measured cause. Confirm the altered net path and component rating before rework; avoid improvised wiring on fast or sensitive signals without evaluating signal integrity and safety.

Use ESD protection and suitable tools. Record exactly what was changed, including component identifiers, values, wire routing, and board revision. Mark a reworked board so it cannot be confused with the released design.

## Revalidate the modified board

Repeat electrical safety checks and the affected subsystem tests. Re-run system regression and inspect any new clock, analog, or high-speed behavior introduced by the modification. Update schematic and BOM documentation if the change is to become part of the production design.

## Sources

- *Architecting High-Performance Embedded Systems*, chapter 8.
