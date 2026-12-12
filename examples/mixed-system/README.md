# Mixed-system example

A small workspace for `antness workflow run system` (see the
[mixed-system guide](../../docs/guides/mixed-system-workflow.md)).

| Component | Kind | What it is |
|---|---|---|
| `components/plc-runtime` | linux | Scan-cycle logic and the frame protocol; the build packages a zip application |
| `components/io-coprocessor` | mcu | A Python stand-in for the coprocessor's command handler; the build writes a stand-in image |
| `components/plant-sim` | simulator | A tank simulator that checks the level stays in range |

- **Links:** `runtime-io` (UART) has a check, `tools/uart_loopback.py`. It exchanges frames
  between both components through an OS pipe, so it tests the protocol handling, not the
  physical UART. `runtime-plant` (Modbus TCP) has no check and stays pending.
- **Targets:** the two declared boards are never contacted. No HIL bench is declared.
- **Not real firmware:** the components are stand-ins written in Python so the example
  runs on any host. They are not product code.
