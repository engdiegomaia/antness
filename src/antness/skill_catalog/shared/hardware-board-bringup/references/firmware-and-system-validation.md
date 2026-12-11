# Firmware and System Validation

## Contents
- [Translate requirements into tests](#translate-requirements-into-tests)
- [Build observability into the system](#build-observability-into-the-system)
- [Test and debug systematically](#test-and-debug-systematically)
- [Preserve traceability](#preserve-traceability)

## Translate requirements into tests

Create a test plan with requirement, setup, steps, stimulus, expected result, pass/fail rule, and recorded data. Include nominal and off-nominal voltage, timing, temperature, input range, and communication conditions relevant to the product. Test negative cases and recovery behavior, not only the nominal demonstration.

Use unit tests for small logic and state transitions, functional tests for subsystems, and system tests for interactions among hardware, firmware, and user-visible behavior. Use simulation when it provides a repeatable model, then verify critical paths on hardware.

## Build observability into the system

Provide test points, status signals, counters, error codes, and diagnostic access that help isolate failures. Define safe ways to observe the system without disrupting critical timing. Keep production diagnostics rate-limited and avoid exposing secrets.

## Test and debug systematically

Repeat tests when results vary and preserve the configuration. For an unclear failure, verify the input, simplify the reproducer, remove unrelated functionality temporarily, and use binary search over suspected components or code paths. Change one factor at a time. Track test coverage, but do not treat coverage as proof of correctness.

Use code review, static analysis, formatters, and regression tests throughout development. Resolve severe analyzer findings first and document justified exceptions. Avoid premature optimization and implementation-defined behavior until measurements require a specific change.

## Preserve traceability

Version-control firmware, FPGA/logic sources, constraints, test plans, board design, and scripts. Maintain requirement-to-test traceability and record hardware revision, BOM substitutions, firmware version, toolchain, test instrument, and result. Begin system tests as soon as enough functionality exists to observe the interface.

## Sources

- *Architecting High-Performance Embedded Systems*, chapters 9–10.
