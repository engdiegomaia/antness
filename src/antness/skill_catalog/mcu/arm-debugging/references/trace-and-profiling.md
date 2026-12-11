# Trace, Live Sampling, Profiling and Monitor Mode

Advanced, mostly non-intrusive debug features on Arm Cortex-M: ITM/ETM hardware trace, trace sinks, code coverage and profiling, live symbol tracking, power profiling, RTOS awareness, monitor mode.

## Contents
- Software tracing vs hardware tracing
- ITM / STM
- ETM
- Trace sinks: TPIU vs on-chip buffers
- Enabling trace in practice
- What trace buys you: backtrace, coverage, profiling
- Live symbol tracking
- Power profiling
- RTOS awareness
- Monitor mode
- Pitfalls

## Software tracing vs hardware tracing

Tracing = recording events during execution for later analysis. Two families:

| | Software tracing | Hardware tracing |
|---|---|---|
| Mechanism | Target code emits records (logging, instrumentation) | Dedicated CoreSight trace unit next to the core emits packets |
| Intrusive? | Always — costs CPU cycles and often RAM | Normally **non-intrusive**: no runtime impact, system behaviour unchanged |
| Availability | Everywhere, portable across projects and chips | Only if the silicon and the probe implement it |
| Completeness | Exactly what you instrumented | Up to gapless, every instruction |

Choose software tracing when you need portability and semantic events ("task X took semaphore Y"). Choose hardware tracing when the act of observing must not change the thing observed, or when you need a complete execution history you did not plan for in advance.

### Making software tracing cheap

Plain `printf` is the expensive form: the whole string formatting happens on the target, and full `printf` implementations are large. Two independent improvements:

1. **Change the transport** (UART → SWO → RTT-style buffer in RAM). See `logging-and-semihosting.md`.
2. **Stop formatting on the target.** Emit a compact binary event (an ID plus raw arguments) and decode it on the host. You transfer far less over the same bandwidth and you spend no target cycles on formatting.

**Code instrumentation** is the structured version: place event records at defined points so the host can reconstruct program flow, with timestamps. Instrumented RTOS kernels give you task switches, interrupt entry/exit, per-task CPU load, heap allocate/free events and custom data channels all on one timeline — enough to answer most scheduling and timing questions with nothing but the standard debug interface.

## ITM / STM

The **Instrumentation Trace Macrocell** is a CoreSight unit available on most Armv7-M devices. Features:

- Stimulus ports (a cheap logging channel)
- Periodic program-counter sampling
- Event tracing with timestamps
- Data tracing

ITM output goes out of the **SWO** pin, or through the TPIU parallel port. It is *sampled or event-driven*, not gapless — fine for statistical work, not for proving which instruction executed.

On multi-core parts you will usually find a **System Trace Macrocell (STM)** instead: comparable features, designed to merge multiple trace sources.

## ETM

The **Embedded Trace Macrocell** also sits next to the core but records **every executed instruction** — a gapless program history. Characteristics:

- Primary sink is the TPIU parallel port. Use **all four** TRACEDATA pins to avoid interface overflow; ETM can exceed 100 MB/s.
- TRACECLK typically runs at CPU clock ÷ 2. Verify the board's GPIO and routing can carry that cleanly, or you will debug signal integrity instead of software.
- On Cortex-M, the TPIU bandwidth is not enough for several cores at once. ETM has stall and trigger features to narrow what is traced, but configuring them for real benefit is painful. **Trace one core at a time.**
- ETM *specifies* data tracing, but on Cortex-M it is implementation-defined and rarely implemented, because data trace saturates the port quickly.

## Trace sinks: TPIU vs on-chip buffers

| Sink | Pins needed | Capacity | Use for |
|---|---|---|---|
| TPIU parallel port | TRACECLK + up to 4 TRACEDATA | Effectively unlimited — limited by host disk | Long recordings, coverage, profiling, streaming |
| ETB / ETF (Embedded Trace Buffer / FIFO) | none beyond the debug interface | Small dedicated RAM, often tens of kB | Boards without trace pins; "last N instructions before the crash" |

The on-chip buffer is the pragmatic fallback: no extra pins, read out over SWD/JTAG, but only a short history fits. That short history is still frequently decisive — a null-pointer crash usually only needs the last few hundred instructions.

## Enabling trace in practice

Two initialization stages, and confusing them is the usual reason trace "doesn't work":

1. **CoreSight initialization** — ETM/ITM/TPIU/trace funnel configuration. Arm specifies a **ROM table** describing the core's debug logic and available trace components, so a good probe auto-detects and configures this for you.
2. **Device-specific initialization** — trace pin muxing (GPIO) and the trace clock. Nearly always required on modern Cortex-M. On some older parts the trace pins were fixed and this stage was unnecessary.

A **trace funnel** is an extra component needing configuration on parts with multiple trace sources (multi-core).

**Do the device-specific init from the probe's script interface, not from your application.** Doing it in application code means (a) you cannot trace from the first instruction, because trace is not up yet, and (b) you risk shipping debug init code in the release image. Probe vendors usually ship example scripts for common parts.

Prerequisite checklist before promising someone trace:
- Does the chip have ITM/ETM at all?
- Are the pins routed and the connector fitted (Cortex Debug+ETM 20-pin)? See `debug-hardware-and-probes.md`.
- Does the probe support that trace mode?
- Is there a known-good init script for this device?

## What trace buys you

### Backtrace recording
Reconstruct the exact execution path that led to the current state, referenced to source lines via debug symbols — effectively a time machine. Both ITM and ETM can feed it, but ETM's gapless data is far better: ITM gives you only periodic or event-driven samples. The decisive use: **a crash where the call stack is destroyed.** Stack corruption wipes the return addresses the debugger walks, so the call-stack window comes back empty or nonsensical; trace does not depend on the stack at all and still shows how you got there. Many tools also render it as a flame graph on a timeline.

### Code coverage
Measures which code was actually executed. Use gapless ETM data so even short code ranges are measurable.

Interpretation of the typical three-colour line marking:
- **not executed** — no instruction for this line was ever fetched
- **partially executed** — some, but not all, of the line's instructions are fully covered
- **fully executed** — for a non-conditional instruction, executed at least once; for a **conditional** instruction, both executed once *and* skipped once (condition not met). A conditional instruction must therefore be fetched at least twice to reach full coverage.

That last rule explains the common confusion "my `if` ran, why is the line orange?" — the branch has only ever gone one way.

Coverage grades, roughly ascending in strength: statement → branch/decision → condition → condition/decision → MC/DC → path. The weaker ones are obtainable directly from hardware trace; MC/DC and path coverage generally need deliberately constructed test cases (and sometimes code mutation), so they are not available out of the box.

### Code profiling
Same source data as coverage, but counting *how often* each line/instruction executed, and — if a timestamp source exists — how long calls take. Gives you per-function CPU load and hot-spot analysis, non-intrusively, on the real hardware while it runs. ITM is viable here: over a long run, statistical PC sampling still identifies hot spots. ETM is better when you need exact counts.

Read the result skeptically: an idle-hook function at 96% CPU is correct for a blinky; the same number for a function you expected to be brief is the finding.

## Live symbol tracking

Watching variable values **while the target runs**, four ways:

| Method | Intrusive? | Sync? | Costs |
|---|---|---|---|
| Log the value through an RTT-style RAM buffer | yes | **synchronous** — you choose the sample instant | target cycles + RAM |
| Background memory access | **no** | asynchronous — sampled whenever the probe can | none beyond debug bandwidth |
| ITM data trace via stimulus ports | yes | — | target cycles + at least one extra pin (SWO); no system RAM |
| ETM data trace | no | — | rarely implemented on Cortex-M |

**Background memory access** is the Cortex-M feature that makes this practical: the probe uses the data bus concurrently with the CPU, so memory can be read (and written) while the target is running, not just while halted. Sampling rate depends on probe capability and debug interface speed, typically kHz. Because sampling is asynchronous, intervals are not guaranteed equal — do not treat the resulting series as a uniformly sampled signal for anything timing-critical.

Typical uses: plotting sensor values or motor-control inputs live, exporting a series to a file for offline analysis, confirming a variable is being reset behind your back (see `failure-diagnosis.md`).

## Power profiling

Measuring supply **current** over time (voltage is usually fixed, so current carries the information). Requirements for embedded work: resolution at least in the µA range and sampling at least in the high kHz range, because embedded loads switch fast.

Two acquisition methods:

| Method | How | Drawbacks |
|---|---|---|
| Shunt resistor | Known low-ohm resistor in series with the supply; measure the voltage across it, I = U/R | Intrusive (alters consumption); resistor tolerance makes boards non-comparable; needs a circuit modification; range limited by the shunt rating |
| Instrumented power delivery (often through the debug connector's TgtPwr pins) | The tool supplies power and measures current internally | Still needs a design provision, but it is factory-calibrated and does not perturb the measurement — and you need a power path anyway |

Split the board into power domains (MCU only, sensors only, memory only) when a high-draw component would otherwise drown out what you want to see.

**Power traces alone are ambiguous.** The value multiplies when correlated with code on the same timeline: a dip aligns with the LED task, a bump aligns with the SysTick handler. When evaluating power tools, the question is not "can it measure current" but "can it put current and code on the same time axis".

## RTOS awareness

A bare-metal halt shows one global state that is valid everywhere. Under an RTOS, **each task has its own context and its own stack**, so stack information read at a halt is valid only for the task you are halted in. Without extra knowledge the debugger assumes the bare-metal model and shows you wrong data for every other task.

RTOS awareness supplies that knowledge, normally via a script in the debug software that names the memory locations where the kernel keeps task control blocks and related state. The debugger then reconstructs, at each halt: task list and per-task registers/stack, plus semaphores, mailboxes, queues, timers, watchdogs, memory pools and interrupt state.

It is **mandatory when tracing an RTOS**. Without it, a backtrace timeline shows nonsense — absurd call nesting and repeated stacked delay calls — because the debugger does not know the scheduler swapped the whole stack on every task switch. Most debug vendors ship scripts for mainstream RTOSes; script interfaces are usually documented, so a niche or in-house kernel can be supported by writing your own.

## Monitor mode

Normally halting means stopping the core. **Monitor mode** instead routes a halt request into a dedicated debug-monitor exception: the handler services debug commands and reads/writes CPU registers while the rest of the system keeps running.

Use it when stopping the system destroys the thing you are debugging:
- Radio links that need keep-alive packets (Bluetooth) — a halt drops the connection
- Motor control or other external hardware that must keep being driven
- Anything where a halt trips a supervisor or a safety interlock

Limits to design around:
- The debug monitor handler itself cannot be debugged
- The handler may not alter the stack pointer
- Debugging exceptions of higher priority than the monitor handler is limited
- Resets need handling on both sides: the application (e.g. a custom HardFault handler) and the probe (which must restore monitor mode after a reset)

## Pitfalls

- **"Non-intrusive" applies to hardware trace, not to the pin setup.** Trace pins are GPIOs you have taken away from the application, and trace clock routing is a high-speed design problem.
- **ETM at full rate on a board not designed for it** produces corrupted trace that looks like a software bug. Check the port first.
- **Initializing trace from application code** means no trace over startup — exactly where many bring-up bugs live.
- **A trace buffer (ETB/ETF) holds very little.** Plan what you want in it (use triggers) instead of hoping.
- **Asynchronous live sampling is not a logic analyzer.** For anything where exact sample timing matters, instrument the target and timestamp on the target.
- **Trace without RTOS awareness on an RTOS target** wastes the recording. Enable awareness before you capture, not after.
- **Some certification regimes require evidence from advanced analysis features** (coverage in particular). If you work in such an industry, the trace capability is a schedule item, not a nice-to-have.

Sources: Practical Debugging for Embedded ARM Systems, ch 4 (software/hardware tracing, ITM, ETM, trace sinks, coverage, profiling, live symbol tracking, power profiling, RTOS awareness, monitor mode), ch 5 (trace for crash analysis and golden-sample testing).
