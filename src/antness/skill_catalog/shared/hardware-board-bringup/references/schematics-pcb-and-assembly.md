# Schematics, PCB, and Assembly Review

## Contents
- [Build a reviewable schematic](#build-a-reviewable-schematic)
- [Check layout constraints](#check-layout-constraints)
- [Plan assembly and inspection](#plan-assembly-and-inspection)

## Build a reviewable schematic

Organize the schematic into functional sheets or blocks with clear power, ground, reset, clock, interface, and off-board connections. Use unique net names and component references. Review every connector pin against the board-level interface contract and verify symbol pin types, footprints, and datasheet pinouts.

Run electrical-rule checks and resolve or document exceptions. Check power input protection, regulators, sequencing, decoupling, reference circuits, pull-ups, termination, and test points. ERC output is a tool for finding likely issues, not a substitute for reviewing critical paths.

## Check layout constraints

Review component placement, return paths, power distribution, analog/digital separation where needed, thermal paths, connector access, and assembly clearance. Identify differential pairs and controlled-impedance nets that require stack-up and routing constraints. Keep clocks and sensitive analog paths in line with the component and interface specifications.

Inspect fabrication outputs and verify that the PCB matches the released schematic, netlist, BOM, stack-up, and revision. KiCad menus, project formats, and output settings vary by release; use the version employed by the project.

## Plan assembly and inspection

Before assembly, verify part orientation, polarity, footprint compatibility, substitutions, and solder process. Use ESD controls and suitable magnification. After assembly, inspect for shorts, bridges, opens, tombstoning, poor joints, and contamination. Clean only with a process suitable for the components and board materials.

## Sources

- *Architecting High-Performance Embedded Systems*, chapters 6–7.
