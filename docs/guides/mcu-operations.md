# MCU operations from the CLI

`antness monitor` and `antness debug` call the guarded MCU tools (`mcu/tools/serial` and
`mcu/tools/probe`) through the SDK's MCU backend. The backend binds each operation to one
tool action and checks the target identity: the serial port must be the
`/dev/serial/by-id/...` path mapped for the target, the probe serial must match, and the
device model must match the declared target. Operations above R1 are refused unless an
authorizer approves the exact request.

```bash
antness monitor --list                                        # R0: lists ports, opens none
antness debug probes                                          # R0: lists probes
antness --target nrf-1 monitor --duration 5                   # R2: returns a token
antness --target nrf-1 monitor --duration 5 --confirm TOKEN
antness --target nrf-1 monitor --pattern "Booting Zephyr" --timeout 20
antness --target nrf-1 debug info --backend jlink             # R2: returns a token
```

Configuration: declare the target in `.antness/project.json` (`target_id`, `kind`,
`model`), and map it in `.antness/local.json`:

```json
{"schema_version": 1, "device_mappings": {"nrf-1": {"port": "/dev/serial/by-id/usb-…"}}}
```

For debug inspection, map `probe_serial` instead.

## Approvals

The CLI approval token is:

- **operation-, target- and parameter-specific**: it is bound to the operation, the
  target ID, the stable port or probe serial, and a digest of the canonical parameters,
  including the resolved baud rate;
- **short-lived**: it expires after 5 minutes;
- **single-use**: it is claimed with an atomic rename before the tool runs, so a replay is
  refused.

The channel stops at **R2** (reads that can still disturb the device: opening a port can
toggle DTR/RTS; a probe can halt the core). R3/R4 operations — flash, erase, reset,
serial send — cannot be approved here, and `antness flash` remains unavailable. A flash
command will be offered only when artifact identity is sealed and checked, parameters
are fixed, the recovery path is known, and a trusted human approval channel with replay
and substitution protection exists.

Results go to `.antness/results/mcu/` and show up in `antness evidence list` as
`kind: mcu`. They count as a hardware observation only when the tool reported data from
the device and the operation succeeded.
