# printf, Logging Channels, Semihosting and Symbols

What `printf` debugging costs on an embedded target, how to choose its transport, and how toolchain settings quietly destroy your ability to debug at all.

## Why the transport matters more than the call

`printf` itself is just `int printf(const char *format, ...)` — formatted output, returns the character count or a negative value on error. On a host it lands in the caller's console. On an MCU there is no caller and no console, so the toolchain *routes* it somewhere. That routing decision is where the cost lives.

Two costs, independent of each other:

1. **Formatting on the target.** A full `printf` implementation is large and burns cycles converting values to text. Avoidable: emit compact binary records and format on the host (see `trace-and-profiling.md`).
2. **The output transport.** This is usually the bigger problem on a real-time system.

## Transport comparison

| Transport | Pins | Target RAM | Runtime impact | Notes |
|---|---|---|---|---|
| UART | TX (+RX) | small | **high** — usually blocking; the application waits for the transfer | Easy to bring up, reliable, decades of tooling. Unaffordable on tight real-time paths |
| SWO (serial wire viewer) | 1 extra (SWO) | none | moderate — lower overhead and faster than UART, simpler bring-up (it is a core debug feature, not a peripheral) | Also carries ITM event and periodic PC sampling. Not multi-core capable |
| Semihosting | **none** (uses the debug interface) | small | **high** — comparable to UART | Needs a probe and host attached at all times |
| RAM-buffer transfer (RTT-style) | none | a few kB for the buffers | **minimal** | Needs probe support for background memory access; >3 MB/s is achievable |

Decision rule: **if the system has real timing constraints, do not log over UART or semihosting.** Use SWO if you have the pin, or a RAM-buffer transport if your probe supports it. If you must use UART, make the logging non-blocking (buffer + DMA/interrupt) and accept that you still perturb timing.

### Semihosting, specifically

Defined by Arm in the 1990s as a standard target↔host debug channel. Available on today's Cortex devices. It offers:

- File operations on the **host** filesystem
- Terminal I/O (logging)
- Time functions, giving the target a host time reference

Mechanism: the target application triggers it, and the debugger decides what the target wants by reading its CPU registers at the halt. That is also why it is slow — every operation is a round trip through a halt.

The host filesystem and host clock sound attractive but are unusable in production, because they require a probe and host PC permanently connected. The honest use cases are:

- **Unit testing on hardware**, where test inputs and results can be read from and written to the host filesystem directly
- Early bring-up, before any peripheral works, because it needs no pins and no peripheral init

Its real durable advantage is "no extra pins, always available on Arm devices".

### RAM-buffer transports (RTT and equivalents)

Mechanism: allocate up- and down-buffers in target RAM; the probe reads and writes them via **background memory access** while the target runs (see `trace-and-profiling.md`). No pins beyond the normal SWD/JTAG lines, no peripheral init, bidirectional.

Integration pattern: add the vendor's sources, call their API, or let the toolchain re-route `printf` to that API so existing call sites do not change.

Caveats worth stating in a design review:
- It is **vendor-specific** (the original, RTT, is a SEGGER/J-Link feature). Do not assume a third-party probe supports it; check before you build a log architecture on it.
- It permanently costs target RAM.
- It only moves data while a probe is attached, so it is a development channel, not a field-logging channel.

## Per-transport setup cost

| Transport | What you must initialize |
|---|---|
| UART | GPIO pin mux + the UART peripheral (baud, framing, clocks) |
| SWO | Trace pin mux + trace clock; ITM configuration (usually handled by the probe) |
| Semihosting | Nothing on the hardware — triggered entirely from the application, interpreted by the debugger |
| RAM buffer | Nothing on the hardware — add sources, include the header, call the API (or re-route `printf`) |

## What to log

Two patterns carry most of the value:

```c
/* variable tracking */
printf("sensor: temp=%.1fC rh=%d%%\n", temperature, humidity);

/* diagnostic context: what, where */
printf("DIAG: error 0x%02X at 0x%08X\n", error_code, address);
```

Always log a **timestamp and a level**. A log that shows order and timing lets you check "is the sequence what I expect, are the intervals what I expect" without touching the target at all — which is often enough to localize a bug before you ever attach a debugger. See `failure-diagnosis.md` for how a timestamped log exposes a watchdog reset, a memory leak and a buffer overflow.

For field crashes, logging is usually the *only* post-mortem tool you have. Instrument the crucial system points, and pick an extraction path up front:

| Extraction path | Works when |
|---|---|
| Debug interface (attach **without reset**, dump the RAM region) | Debug port is still enabled — usually not true on shipped units |
| External interface (UART, Ethernet, Wi-Fi) streaming continuously | You have the link and the bandwidth budget |
| On-board non-volatile storage (external flash, SD card, USB stick) | Physical access to the unit is possible |

A crashed system usually survives in some recovery mode with the failing task dead, so the log is often still retrievable — if you planned for it.

## Debug symbols and the optimization trap

Debug symbols (DWARF, carried in ELF — the dominant combination for embedded) map machine code back to source lines, variable names, types and array sizes. Without them you have only a disassembly.

Compiler optimization levels and their effect on debuggability:

| Flag | Effect | Debuggable? |
|---|---|---|
| `-O0` | No optimization, fastest compile | yes — machine code tracks source 1:1 |
| `-Og` | Optimize for debugging | **yes — the right default for development** |
| `-O1` | Basic optimization | degraded |
| `-O2` | Inlining, loop unrolling, strength reduction | poor source mapping |
| `-O3` | `-O2` plus aggressive transforms (vectorization) | poor |
| `-Os` / `-Oz` | Optimize for size (`-Oz` more aggressively) | poor |
| `-Ofast` | `-O3` plus standards-violating transforms | poor, and semantics may change |

(GNU Arm naming; other toolchains differ, and the linker optimizes independently.)

What goes wrong at high optimization:

- **The debug cursor jumps backwards and forwards while stepping.** The generated instructions no longer correspond to source order, so the debugger cannot produce a sane line sequence. This is not a debugger bug.
- **Functions vanish.** A function whose result is never used, or is computable at compile time, is simply removed; only some source lines still have machine code behind them. Watch the per-file code-size numbers to notice it.
- **Over-optimization changes behaviour**, most often timing.
- **Globally defined but unused data disappears** — the classic victim is a constant signature string a bootloader checks to validate the image. The build succeeds, the device does not boot. Catching this needs a link-map or binary inspection, not a compile check.

Decision rules:
- Develop and debug at `-O0` or `-Og`.
- **Always emit debug symbols, even for optimized release builds.** They cost nothing on the target (they live in the ELF, not the flashed binary) and they are the only thing that makes a field crash dump readable.
- When a bug only reproduces in the optimized build, debug it in the optimized build at instruction level — do not "fix" it by switching to `-O0`, which usually just hides a timing or `volatile` defect.
- Keep the exact ELF for every shipped build. Without the matching symbols, a returned unit's crash address is a number.

## Toolchain choice

Open-source toolchains (GCC, Clang) dominate and are competitive on size and speed; the ecosystem around them is the main argument. Proprietary toolchains can squeeze more code into the same part or produce more energy-efficient code, and come with a support contract — relevant when the constraint is flash size or battery life. The risk to check before adopting one: **some proprietary toolchains emit proprietary debug symbols**, which locks you to that vendor's debugger. Not all do; ask explicitly.

## Pitfalls

- **"`printf` is free" is the most expensive assumption in embedded debugging.** A blocking UART write inside an ISR or a control loop changes the timing you are trying to measure — you end up debugging your instrumentation.
- **Adding logging can make a watchdog bug appear or disappear**, because it changes the timing margin. Note what you changed.
- **A float format specifier can drag in a large formatting library** and blow your flash budget. Check the size delta after your first `%f`.
- **Re-routing `printf` hides which transport is in use.** When log output stops, check the routing, not just the call sites.
- **Semihosting without a debugger attached hangs or faults**, depending on implementation. Never leave it in a release image.
- **Debug symbols must match the exact binary on the device.** A rebuild between flashing and debugging produces a plausible-looking but wrong source mapping — one of the slowest bugs to notice.

Sources: Practical Debugging for Embedded ARM Systems, ch 3 (printf interfaces, UART/SWO/semihosting/RTT, debug symbols, optimization levels, toolchains), ch 4 (software tracing cost), ch 5 (post-mortem log extraction, logging in memory-bug analysis).
