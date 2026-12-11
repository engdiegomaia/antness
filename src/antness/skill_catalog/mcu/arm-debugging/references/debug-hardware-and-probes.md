# Debug Hardware, Interfaces and Probes

What sits between your host PC and a Cortex-M/Cortex-A target, what each wire does, and how to choose a probe.

## The four pieces of any embedded debug setup

Unlike a desktop/GPOS debug session — where you build, launch, and attach to a *process* that the OS has already loaded, with all symbol and memory services provided by the OS — a bare-metal session has no runtime on the target to talk to. The debugger has to drive silicon directly. The minimum viable setup is:

| Piece | Role | Failure symptom if missing/wrong |
|---|---|---|
| Host PC: debug software + the built image | Holds symbols, source, disassembler, probe driver | Source stepping impossible; only raw disassembly |
| Debug probe (external box or on-board) | Speaks the wire protocol, bridges USB ↔ target | Nothing connects at all |
| Connector on the target PCB | Physical access to the debug pins | "Works on the eval board, not on our board" |
| Debug port on the chip (Arm DAP) | Gives the probe access to core, memory, peripherals | Old/8-bit parts only; all modern Cortex-M have one |

Note the asymmetry with GPOS debugging: on bare metal the application is not even loaded when the session starts. The probe programs flash, *then* takes execution control. The same port does both jobs — which is why "we already use the debug port to flash the board" is the main argument for also using it to debug.

## JTAG vs SWD

Both reach the same Arm **Debug Access Port (DAP)**; via the DAP you get the core, flash, RAM and the memory-mapped peripheral registers. Most Cortex-M parts implement both and the legacy 20-pin 0.1-inch Arm connector carries both, so the PCB design can stay the same either way.

| | JTAG | SWD |
|---|---|---|
| Origin | IEEE 1149.1 (1990), originally PCB boundary scan | Arm-specified, pin-count reduction |
| Signals | TDI, TDO, TCK, TMS, (+TRST) | SWDIO, SWCLK (+optional SWO) |
| Min pins | 4 (TRST tied high) | 2 |
| Multiple targets | Daisy chain: TCK/TMS common, TDO→TDI chained, first TDI and last TDO to the probe | Multi-drop (parallel on the same two pins) — **optional and implementation-defined**; check both the device reference manual and the probe |
| Still useful for | Boundary scan, mixed-vendor chains, Cortex-A SoCs | Low-pin-count packages (16–32 pin), where every pin counts |

TRST handling in a daisy chain is per-design: interconnect them all to the probe, or pull them high to keep devices out of reset. On some devices TRST is optional entirely.

cJTAG (IEEE 1149.7) is the low-pin-count JTAG variant. It is not widespread in the Arm ecosystem because Arm has SWD; you will meet it more often on RISC-V parts.

## Connectors

| Connector | Pitch | Pins | Carries |
|---|---|---|---|
| Arm standard JTAG connector (legacy) | 0.1" | 20 | JTAG and SWD, interchangeable |
| Cortex Debug | 0.05" | 10 | SWD/JTAG + SWO |
| Cortex Debug+ETM (a.k.a. Arm CoreSight 20-pin) | 0.05" | 20 | Above **plus the parallel trace port** |

The move to 0.05" pitch was for size and cost. If there is any chance you will ever need instruction trace, fit the 20-pin Cortex Debug+ETM footprint during schematic review — retrofitting TRACECLK/TRACEDATA to a board that only has SWD is a respin.

## The pins that are not the protocol

| Pin | What it is for | Design gotcha |
|---|---|---|
| GND | Reference | Needs a short return path next to the clock, same as any fast signal |
| VTref | Tied to the target's supply rail | Many probes derive their **output drive voltage** from this. Leave it unconnected and the probe either refuses to connect or drives the wrong level |
| TgtPwr | Probe supplies power to target device or whole board | Convenient for small boards; also the hook for probe-based power profiling |
| SWO | Serial Wire Output — single-pin trace/printf output | Optional; shares the ITM/TPIU data path |
| TRACECLK | Clock of the parallel trace port | Usually CPU clock ÷ 2 — treat as a high-speed signal |
| TRACEDATA[0..3] | Parallel trace data | Use all four if you want ETM without overflow |
| NC | Not connected | Leave it that way |

## Probe tiers — what you actually get for the money

Roughly four bands exist in the market; prices move but the shape of the tiers is stable.

| Tier | Typical band | Who it fits | What you give up / gain |
|---|---|---|---|
| 1 | hobby/educational: open-source probes, on-board probes on eval boards, silicon-vendor probes | students, very cost-sensitive work | Works; limited support, feature set and speed |
| 2 | commercial baseline | every professional embedded developer | Speed, reliability, automation hooks, vendor support, no lock-in |
| 3 | advanced commercial | a team-shared asset | Unlocks instruction tracing, data sampling, power profiling |
| 4 | specialist | niche custom cores, emulation | You build your own tooling |

Decision rule: **budget is never a valid reason to skip a debug setup.** An eval board with an on-board probe gives you tier-1 capability at no extra line item, and a QEMU-style simulator gives you a software-only setup for free. The real question is only whether you need tier 3 trace features, and those are worth owning one of per team rather than one per engineer.

On-board vs external probes: on-board is tightly integrated (one USB cable for power and debug, nothing to lose) but fixed to that board; external probes are portable across targets and are where the trace and power-measurement features live.

## Choosing: decision rules

- **Low pin count package, or pins are precious** → SWD. Fit SWO too if you can spare one pin; it is the cheapest route to tracing.
- **Need gapless instruction trace** → you need the parallel trace port *and* a trace-capable probe. Verify the GPIO/board can carry TRACECLK at ~CPU/2 without signal-integrity problems before committing.
- **Need to debug something that must not stop** (Bluetooth keep-alives, motor control) → check probe + device support for **monitor mode** (see `trace-and-profiling.md`).
- **Shipping product, remote lab, or CI** → check that the probe has a command-line interface, a scripting hook interface, an SDK, or a GDB server. All four are common; at least one is essential for automation. Many modern probes can also be driven remotely over the network, so the target can live in another building or another country.
- **Multi-core target** → ask explicitly about multi-core trace. SWO is not multi-core capable; multi-core parts use a TPIU and often an STM instead of an ITM.

## Pitfalls

- **Halting before the ROM bootloader has finished puts you in unspecified territory.** On parts with a mask-ROM first-stage bootloader, the reference manual typically documents device state only *after* the ROM code has run. If you need to debug from the first instruction of *your* image, check that the probe offers a way to stop after the ROM bootloader; not all do.
- **A debug connection that dies mid-session is often sleep mode, not a broken cable.** Entering a low-power mode usually powers down the core debug unit. Suspect third-party HAL/init code you did not write.
- **Connecting resets the target by default.** When recovering a crashed field unit whose evidence is still in RAM, you must *attach* without reset, then dump memory. A reset-on-connect destroys the thing you came for.
- **Shipped products usually have the debug port disabled**, so plan a second log extraction path (external interface or on-board non-volatile storage) before you ship.

Sources: Practical Debugging for Embedded ARM Systems, ch 1 (history), ch 2 (debug environments, interfaces, cost brackets), ch 3 (general setup), ch 4 (trace ports), ch 5 (post-mortem log extraction).
