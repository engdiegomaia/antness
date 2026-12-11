Reducing power in embedded Linux: DVFS, idle states, runtime PM and system sleep, with ways to measure.

## Contents

- [Principles](#principles)
- [Measuring](#measuring)
- [Frequency scaling (CPUFreq)](#frequency-scaling-cpufreq)
- [Idle states (CPUIdle) and tickless](#idle-states-cpuidle-and-tickless)
- [Runtime power management](#runtime-power-management)
- [System sleep](#system-sleep)
- [Checklist](#checklist)
- [Pitfalls](#pitfalls)

For driver-side PM callbacks see the `linux-device-drivers` skill.

## Principles

Three levers: do not rush if you do not have to, turn off what is unused, sleep when idle. Terms borrowed
from ACPI: P-states (operating points), C-states (idle), S-states (system sleep).

CPU power is static (leakage) plus dynamic (switching). Dynamic power scales with capacitance, frequency
and the **square of voltage**. Lowering frequency alone does not save energy for a fixed amount of work:
the task just takes longer. Often it is better to finish quickly and idle (race to idle). Real savings
need voltage reduction, which is DVFS. Each frequency and voltage pair is an Operating Performance
Point (OPP, ACPI P-state, with P0 the fastest).

## Measuring

- External: ammeter and voltmeter, or an inexpensive USB-C power monitor; data-logging meters show load
  changes over time. Treat cheap meter numbers as rough.
- Internal: sysfs counters and `powertop` (available in Yocto and Buildroot) combine data from many sources.
- Prove that power states work on your board first (`cat /sys/power/state` should list more than `freeze`
  if PMIC and firmware support deeper states).
- Measure the real workload. The book's constant-load test showed only about 4% saving at lower
  frequencies on one board, so measure before assuming.

## Frequency scaling (CPUFreq)

CPUFreq has drivers (part of the SoC BSP) that switch OPPs and governors that decide when.

- Per CPU control: `/sys/devices/system/cpu/cpuN/cpufreq/` with files such as `scaling_governor`,
  `scaling_available_governors`, `scaling_available_frequencies`, `scaling_min_freq`, `scaling_max_freq`,
  `scaling_cur_freq`, `cpuinfo_transition_latency`.
- Governors: `performance` (highest OPP), `powersave` (lowest), `ondemand` and `conservative` (follow
  load), `userspace` (a daemon decides), and in newer kernels schedutil. Not all are built into every
  vendor kernel; `cpupower` or `modprobe` can load others. Verify what your kernel offers.
- `ondemand` and `conservative` account for transition latency, and a thread with a real-time scheduling
  policy immediately raises the OPP.
- Set the default at build time with a `CPU_FREQ_DEFAULT_GOV_*` option or switch at boot from an init
  script.
- OPPs usually come from the device tree (an `operating-points` table); check it for what the board
  allows. Kernel docs: `Documentation/cpu-freq`.

## Idle states (CPUIdle) and tickless

- When there is no work the CPU halts into an idle state; deeper states save more but lose context (for
  example caches) and cost more to leave. The kernel picks a state by predicting idle length from load
  and the next timer.
- Drivers come from the BSP; the governor cannot be changed at runtime. Info is under
  `/sys/devices/system/cpu/cpu0/cpuidle/stateN/` (state0 lightest) and
  `/sys/devices/system/cpu/cpuidle/current_driver` and `current_governor_ro`. Not every board has CPUIdle
  support; check.
- **Tickless:** the periodic timer tick (HZ per second) wakes an otherwise idle CPU. Set
  `CONFIG_NO_HZ_IDLE` so the next wakeup is scheduled at the next timer event. Enable it in any
  power-sensitive design.
- Kernel docs: `Documentation/driver-api/pm/cpuidle.rst`.

## Runtime power management

Runtime PM powers down individual devices that are idle and wakes them on demand, transparently to
user space. The driver decides how (usually clock gating, and cutting core power where possible), so the
driver must implement it.

Per-device files under `/sys/devices/.../power/`:

| File | Meaning |
|---|---|
| `control` | `auto` lets runtime PM manage the device; `on` keeps it powered |
| `runtime_status` | `active`, `suspended`, `unsupported` and so on |
| `runtime_enabled` | Whether runtime PM is active for the device |
| `autosuspend_delay_ms` | Idle time before suspend (`-1` means never autosuspend) |

If status shows unsupported, the driver does not implement runtime PM and nothing will be saved there.

## System sleep

| State | Linux name | ACPI | Behaviour |
|---|---|---|---|
| Freeze | `freeze` | S0 idle | Freezes user space; CPUs and memory stay on, lightest |
| Standby | `standby` | S1 | As freeze plus all CPUs but one offline |
| Suspend to RAM | `mem` | S3 | Powers down, memory in self-refresh; wakes in seconds |
| Hibernate | `disk` | S4 | Saves RAM to storage and powers off; rare in embedded because flash is slow |

- Available states: `cat /sys/power/state`. Enter one: `echo mem > /sys/power/state`.
- Suspend to RAM is the common embedded choice (the book measured about 10 mW on a development board
  with a basic multimeter).
- A suspended device needs a **wake source** (GPIO, RTC alarm, UART, USB, and so on) configured through
  `/sys/.../power/wakeup` and the device tree. Plan this before relying on suspend.
- Kernel docs: `Documentation/power`.

## Checklist

- [ ] Power states confirmed available on the target hardware and firmware
- [ ] Baseline measured at the supply with a logging meter
- [ ] CPUFreq governor chosen and OPP table reviewed
- [ ] `CONFIG_NO_HZ_IDLE` enabled and idle driver present
- [ ] Runtime PM implemented and verified for each significant peripheral
- [ ] Wake sources configured and tested for the sleep state used
- [ ] Peripheral and PMIC firmware included in the image

## Pitfalls

- Slowing the clock without lowering voltage and expecting energy savings.
- Believing the governor works when the vendor kernel lacks it.
- Entering `mem` without a configured wake source.
- Assuming runtime PM is active when drivers report unsupported.
- Judging savings from crude meters at a single operating point.

Sources: Mastering Embedded Linux Development (4th ed.), ch 14 (power management: measurement, CPUFreq, CPUIdle, tickless, runtime PM, system sleep). Governor lists beyond the book's examples and the `wakeup` file are standard kernel interfaces noted as "verify against your kernel".
