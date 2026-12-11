# Embedded system architecture decisions

What to decide, and in what order, before any schematic or HDL exists.

## The element checklist

Every embedded system is assembled from the same short list. Walk it explicitly; the
omissions are what bite later.

| Element | Decisions it forces |
|---|---|
| Power source | Mains, battery, host-supplied, harvested; backup for safety/security functions; current budget per rail |
| Time base | Crystal or MEMS oscillator for the primary clock; a long-term wall-clock source |
| Digital processing | Microcontroller vs microprocessor vs SoC vs FPGA |
| Memory | RAM for working set, ROM/flash for code — sized for the *planned lifetime*, not today's image |
| Software/firmware | Bare metal, RTOS, or full OS; where code lives and how it is updated |
| Specialized circuitry | ASIC (high volume) vs FPGA (prototype/low volume) vs off-the-shelf part |
| Input from environment | Sensor list, required precision, required sample rates |
| Output to environment | Actuators, displays, update rates that satisfy human perception |
| Network communication | Whether it exists at all — it is the single biggest change to the threat model |

### Decision rules

- **Microcontroller** when RAM/ROM/peripherals fit on one die and you want minimum parts.
  **Microprocessor** when you need more CPU than a MCU and can afford external RAM/ROM.
  **SoC** when you also need fixed-function hardware blocks. **FPGA** when you need
  custom parallel hardware *and* reprogrammability.
- **ASIC vs FPGA** is a volume question. ASICs carry a very expensive production setup,
  so they only pay back in the thousands-to-millions range. Prototypes and low-volume
  runs belong on FPGAs.
- **Processor family selection** is not purely technical: compiler/debugger availability,
  team experience, tool cost, and the learning curve legitimately drive the choice.
- Size, weight, power budget, production volume, safety-criticality and environmental
  ruggedness are *constraints on the architecture*, not afterthoughts. An embedded device
  usually has no active cooling and may see rain, dust, vibration and heat that a
  desktop never sees.

### Memory sizing

Size RAM and flash for the anticipated range of capability enhancements over the product
lifetime, not for the first release. If the device supports firmware upgrade, the hardware
must carry the headroom that future images will need — you cannot add it later.

## Clock accuracy and drift

A crystal or MEMS oscillator typically holds a few megahertz with 1–100 ppm frequency
error. That error accumulates: seconds over days, minutes over weeks. If the device must
agree with wall-clock time, plan a resynchronization path (network time server, GNSS
receiver, or operator entry). A GNSS receiver gives microsecond-accurate time as a side
effect of position fixing, which is often the cheapest way to get both.

## Periodic vs event-driven operation

Two timing shapes, and most real systems need both.

| | Periodic | Event-driven |
|---|---|---|
| Trigger | Timer interrupt at a fixed interval | Input transition / peripheral interrupt |
| Typical loop | init → wait timer → read inputs → compute → write outputs → repeat | init → idle → event → read → compute → write → idle |
| Typical rates | 10–1000 updates/s for most systems | Whenever the world moves |
| Idle behaviour | Poll a timer register, or sleep in low power until the interrupt wakes it | Deep sleep most of the time |

A system that mixes both (vehicle drivetrain control at a fixed rate *plus* gear-shift and
collision events) needs the time-related code separated from the algorithm code. For a
small system that separation can be a single `main()` loop; past a few hundred lines it
should be an RTOS.

## When an RTOS earns its place

Introduce an RTOS when the separation of time-related functionality from computational
algorithms becomes beneficial — concretely, when you have multiple functions updating at
*different* rates on one processor and they exchange data.

The alternative architectures, with their failure modes:

| Approach | Cost |
|---|---|
| One processor per function | Simple to develop and test; ends up with many processors doing little work |
| Several functions, same rate, one processor | Straightforward if they do not interact |
| Several functions, different rates, cooperative loop | Works until one routine grows past its slot; then you hand-split it into pieces, which is brittle and hard to maintain |
| Preemptive RTOS | Removes the "fit the code in a narrow time slot" problem entirely; costs you the inter-task hazards below |

### Rate-monotonic schedulability

A periodic task's processor utilization is its worst-case execution time divided by its
period. The RMS theorem guarantees all deadlines are met if:

- priorities decrease monotonically with decreasing execution frequency (fastest task =
  highest priority);
- no task blocks waiting on another task;
- scheduling and context-switch time is negligible;
- total utilization across *n* tasks is at most `n*(2^(1/n) - 1)`.

That bound is ~82.8% for two tasks and converges to ~69.3% as *n* grows. The bound is
conservative — a given system may run above it — but if you are above it you no longer
have a guarantee, only a test result.

Note the second condition: as soon as a task blocks on a mutex held by another task you
have left the RMS guarantee, and you owe the design additional analysis and testing.

## Inter-task hazards to design against

These belong in the architecture, not in debugging.

- **Mutex blocking.** A high-priority task that takes a mutex held by a lower-priority
  task blocks, and its deadline shrinks. Rule of thumb: hold a mutex for the shortest
  possible time.
- **Deadlock.** Two tasks each holding one of two mutexes and each waiting on the other
  halt permanently. Two rules remove the possibility: avoid holding more than one mutex
  at a time; if you must, take them in the same order in every task. Some RTOSes can
  detect deadlock at take-time, but the algorithm is expensive in code size and execution
  time — design it out instead.
- **Priority inversion.** A mid-priority task runs while a high-priority task waits on a
  mutex held by a preempted low-priority task. The standard fix is priority inheritance:
  the holder is temporarily raised to the waiter's priority until it releases. Check that
  your RTOS's mutexes implement it (many do; semaphores generally do not).
- **Interrupt time is stolen time.** Code paused to service an interrupt has less time
  left before its deadline. Keep ISRs minimal — read the peripheral, buffer the data,
  signal a task (semaphore), return.
- **Slow I/O.** Flash writes and ADC conversions take real time. Spinning on a
  "conversion complete" bit inside a deadline-bearing path is a design error; use
  completion interrupts or DMA.
- **Dynamic allocation.** Heap exhaustion from leaks, and heap fragmentation that makes a
  large allocation slow or impossible even with free memory available, are both
  *timing* failures as well as functional ones. In embedded C, `malloc()` returning NULL
  often means address 0 is writable and holds important registers, so the classic
  "assume malloc succeeded" bug corrupts the machine instead of faulting. Check every
  allocation, or avoid the heap in deadline paths.

> Software detail on RTOS primitives, scheduling and stack analysis lives in the
> `freertos`, `zephyr-rtos` and `bare-metal-cortex-m` skills. This file is the
> architecture-level view only.

## Hard vs soft real time

A system is *functionally* correct when it produces the right output and *temporally*
correct when it produces it in time; a real-time system must be both. Soft real time means
missing a deadline degrades perceived quality (a key fob that unlocks a second late). Hard
real time means missing a deadline is a failure, including under rare and stressing
combinations of conditions (an airbag controller).

The practical consequence: every change to the implementation must be evaluated against
timing, not just behaviour. Adding a digital filter to clean up a noisy sensor adds loops
whose iteration count can push a path past its deadline.

## Architecture habits that pay off later

From the end-of-project retrospective, applied at the start:

- **Design for test.** Add test points on the PCB; pick processors and FPGAs with good
  debug features; make internal state observable. The counterweight is security — a
  shipped debug port is an attack surface, so gate it (for example behind a password or
  a fuse) rather than removing the capability.
- **Leave room for growth.** More processing than the first design needs, larger volatile
  and nonvolatile memory, a better-resourced FPGA than the minimum fit. Costs: unit price,
  board area, power. Weigh deliberately rather than defaulting either way.
- **Design hardware for capabilities you have not implemented yet.** Populating a
  circuit you will only enable in a later firmware release is often much cheaper than a
  board respin. (Example: adding an analog comparator + DAC trigger path alongside a
  purely digital trigger, so a later firmware update can catch pulses shorter than the
  sample interval.)
- **Write only the code you need now.** Hooks added in anticipation of future features
  complicate current testing and frequently become vestigial when plans change. "Do the
  simplest thing that could possibly work."
- **Network connectivity is a security decision.** Adding always-on communication is a
  significant functional win and introduces an exploitable attack surface. If the device
  touches sensitive data (cameras, alarms, health), the system must actively help the
  user: guide strong credential selection, resist brute-force guessing.

## Pitfalls

- Choosing the specific FPGA or MCU part number first. Validate the *class* of solution,
  then the vendor/family; the exact model can and should be settled late, once resource
  needs are known.
- Treating cost as outside the requirements set. If a technically compliant design is
  rejected as too expensive, the requirements were incomplete — cost containment was never
  stated.
- Sizing memory for the shipping image rather than the lifetime.
- Assuming an RTOS makes timing safe. It removes the hand-slicing problem; it does not
  remove utilization limits, blocking, inversion or deadlock.

Sources: *Architecting High-Performance Embedded Systems*, ch 1 (elements of embedded
systems, real-time operation, FPGAs), ch 3 (real-time attributes, RMS, RTOS features and
challenges), ch 10 (best practices for high-performance embedded development).
