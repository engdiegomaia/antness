# Breakpoints, Watchpoints, Stepping and State Control

Controlling target execution: breakpoint types and their limits, data breakpoints, stepping hazards, and the debug state machine you are actually navigating.

## Breakpoint types

| Type | Mechanism | Where it works | Count |
|---|---|---|---|
| Software breakpoint | Debugger overwrites the instruction in memory with a breakpoint instruction; restores it on continue/step | RAM (writable memory) only | Effectively unlimited |
| Hardware breakpoint | Core debug comparator registers hold an address + trigger condition; code is never modified | Any memory, **including flash** | Very limited — typically 4–6 on modern Cortex-M |
| "Unlimited flash breakpoints" | Probe-specific trick that emulates software breakpoints in non-volatile memory | Flash | Unlimited, probe-dependent |
| Data breakpoint / watchpoint | Hardware comparator on a *data address*, with read/write/value conditions | Any address | Shares the limited hardware resource pool |

Why host debugging feels unlimited: on a PC the code is loaded into RAM, so the debugger can patch any instruction. On an MCU running from flash you fall back to the handful of hardware comparators. Budget them. Running out of hardware breakpoints is the most common reason a breakpoint silently "doesn't work" on an embedded target.

Exact trigger conditions available on data breakpoints are implementation-defined, but typically: break on read, break on write, and break when a location reaches a specific value.

## When to use which

| Situation | Use | Why |
|---|---|---|
| Investigate a known code region | Hardware breakpoint at the function entry, then step | Direct and cheap |
| "Which of these paths does it actually take?" | Breakpoints on *all* candidate branches, let it run once | **Delta debugging** — much faster than reading unfamiliar code. Also the fastest way to resolve a C function pointer whose target you cannot determine statically |
| "Who is corrupting this variable?" | Data breakpoint on write to that address | Points directly at the culprit instruction; also catches stray pointers that happen to land on the address, not just the expected writer |
| Bug only fires on a rare value combination | Data breakpoint with a value condition | Avoids adding `if (x==...) __BKPT()` instrumentation that itself changes timing and code layout |
| Suspect buffer overflow | Data breakpoint on the canary or on the symbol *adjacent* to the suspect buffer | The overflow writes the neighbour, not the buffer |
| Imprecise bus fault | Hardware breakpoint a few instructions *before* the reported address, then single-step | Stepping is slow enough that even an imprecise fault reports immediately (see `fault-decoding.md`) |

## Debug states and transitions

A target under debug moves through a small state machine. Knowing which state you are in explains most "the debugger is lying to me" moments.

| State | Meaning |
|---|---|
| Idle | Free-running, not being debugged |
| Debugging | Running under debugger control |
| Halted | Stopped; registers and memory are stable and inspectable |
| Stepping | Executing one instruction/line, then auto-halting |
| Reset | Undergoing one of several kinds of reset |
| Sleep | Low-power mode |
| Faulted | In a fault handler |
| Exited | Returned from `main` into the exit handler |

Typical transitions: idle↔debugging, debugging→halted (pause/breakpoint), halted→stepping→halted, debugging/stepping→faulted, faulted→reset, reset→idle. Sleep can be entered from idle or from debugging.

## Resets are not one thing

"Just reset it" is ambiguous. At minimum distinguish:

| Reset type | Trigger | Resets CPU regs? | Resets peripherals? |
|---|---|---|---|
| Power-on reset (POR) | Power applied | yes | yes |
| External reset | Reset pin | yes | yes |
| System reset | Internal chip-specific signal | yes | yes |
| Core reset | Internal chip-specific signal | yes | **no** |
| Software reset | Written by firmware | implementation-defined | implementation-defined |
| Debug reset | Issued by the probe | no | no |

Software reset is the dangerous one: where the "stable" post-reset state begins is implementation-defined. Is it the first instruction after a pin reset? The last instruction of a ROM bootloader? If the bootloader has multiple exit points, is the state identical at each? Answer that explicitly before you build reset-dependent recovery logic, and before you compare a debug-reset session against a field power-cycle.

## What happens before `main`

Debug state control is most useful across the startup path, which is where toolchain-specific breakage hides.

1. Reset: the core loads the initial stack pointer and the reset vector from the vector table.
2. (Optional) ROM/first-stage bootloader runs. Implementation-defined; you may only regain full control after it exits.
3. Secondary reset handler / startup routine from your image.
4. **System init**: system clock, peripheral clocks, vector table relocation, external memory init.
5. **Runtime init**: heap setup, `.data` initialized from flash, `.bss` zeroed, C++ global constructors run.
6. `main`.

All of this is debuggable exactly like application code — step it. A large part is hand-written assembly and is toolchain- and hardware-dependent, so **expect to fix startup code when you change toolchains.**

Returning from `main` on bare metal is not normally intended. Most toolchains route it into a dummy infinite-loop function; you can repurpose that as a clean shutdown hook (useful when shutting down an RTOS, and useful as an automation end-of-test breakpoint — see `bring-up-checklist.md`).

## Stepping hazards

Stepping is *not* a faithful slow-motion replay of free-running behaviour:

- **Timers may keep running while the core is halted.** Resuming after a long halt can then deliver a storm of events or an interrupt the free-running system would never have seen.
- **Interrupts may not fire as expected**, because peripherals that would normally be free-running are halted (or vice versa). A watchdog interrupt that never fires while stepping is the classic case.
- **Watchdogs bite during halts.** Configure "halt stops the watchdog" if the device supports it, or disable the watchdog for the debug session — otherwise you spend hours chasing resets you created yourself (see `failure-diagnosis.md`).
- **Sleep mode kills the connection.** Stepping over a `WFI`/`WFE` typically powers down the debug unit. Pick a low-power configuration that keeps the debug port alive, if the device offers one.

Testing sleep entry deliberately: configure interrupts and low-power registers, pick a debug-port-preserving config if available, step over `WFI`/`WFE`, then confirm entry externally — a current measurement or an LED that only blinks when idle. **Always configure at least one wake-up source** or the device sleeps forever.

## Stepping granularity

Step over / step into / step out operate on either source lines or machine instructions. For single non-call instructions, step-over and step-into are identical. Drop to instruction stepping whenever the source-level view stops matching reality — which, with optimization on, it will (see `logging-and-semihosting.md` for the optimization/debuggability trade-off).

## Pitfalls

- **Hardware breakpoints are a shared, exhausted resource.** Data breakpoints consume the same comparators. Delete stale ones before concluding a breakpoint is broken.
- **Vector catch must be enabled** for the debugger to halt *at* a fault rather than letting the fault handler run. Most debuggers enable it by default — verify, because without it you see a running system instead of a crash.
- **A software breakpoint in a region the application itself rewrites** (flash update, self-modifying loader, code copied into RAM) silently disappears or corrupts the copy.
- **Setting a breakpoint by source line stops matching machine code at high optimization.** Prefer address or symbol breakpoints in optimized builds.
- **Writing registers and variables from the debugger is a first-class tool.** You can edit CPU registers, memory-mapped peripheral registers and variable values in the halted state, then continue — testing a different configuration or forcing a code path without a rebuild cycle. Use it to validate a theory in seconds, then fix it properly in source.

Sources: Practical Debugging for Embedded ARM Systems, ch 3 (debug states, resets, startup, stepping, breakpoints, memory and register manipulation), ch 5 (data breakpoints for memory bugs, vector catch).
