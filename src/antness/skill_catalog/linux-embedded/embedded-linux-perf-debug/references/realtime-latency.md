# Real-Time Latency on Embedded Linux

## Contents
- [Define the deadline](#define-the-deadline)
- [Find sources of jitter](#find-sources-of-jitter)
- [PREEMPT_RT and threaded interrupts](#preempt_rt-and-threaded-interrupts)
- [Measure scheduling latency](#measure-scheduling-latency)
- [Reduce avoidable delays](#reduce-avoidable-delays)

## Define the deadline

Real-time correctness is about completing a specified operation before a deadline under stated load and fault conditions. Record period, deadline, acceptable jitter, CPU affinity, interrupt sources, power state, and test duration. Report distributions and worst observed latency with the test conditions; a mean or percentile alone does not prove a hard bound.

## Find sources of jitter

Potential contributors include long non-preemptible kernel sections, interrupts and interrupt masking, scheduler contention, lock contention, page faults, CPU frequency/idle transitions, firmware/SMI-like platform activity, and noisy shared devices. Separate the wakeup-to-run delay from the task's own execution time. Measure under representative I/O, network, storage, thermal, and power-management conditions.

## PREEMPT_RT and threaded interrupts

PREEMPT_RT changes kernel preemption and locking behavior to reduce latency; it does not automatically make an application hard real-time. Many interrupt handlers can run in schedulable threads, which makes priorities and affinity important. Some handlers or critical sections remain special due to hardware or kernel constraints. Validate the target's kernel version, configuration, vendor patches, and device-driver behavior. PREEMPT_RT integration and patch instructions change over time; use current kernel documentation for the exact release.

Do not assign the highest priority to every task. Establish a priority plan, bound blocking time, avoid priority inversion, and ensure important kernel work and IRQ threads can run. Verify the actual scheduling policy and priority on the device.

## Measure scheduling latency

`cyclictest` is a common baseline for timer wakeup latency. Run it long enough, with representative system load and the intended CPU affinity and scheduling policy. Record maximum and distribution, plus kernel version, command line, CPU power policy, and competing load. The tool measures its own wakeup loop, so it is a diagnostic indicator rather than an application-level guarantee.

When a spike appears, use ftrace latency tracers or trace events to capture the path around the outlier. Depending on kernel configuration, tracers can measure time with interrupts disabled, preemption disabled, or wakeup-to-schedule delay. Combine a latency test with a narrow trace window, then correlate the delayed task, CPU, IRQs, and kernel path. Tracer names and availability vary by build.

## Reduce avoidable delays

- Lock or prefault the required memory where supported and justified; validate the memory budget and privileges.
- Keep allocation, filesystem, and unbounded blocking work out of deadline-critical paths.
- Consider CPU affinity and IRQ affinity as measured controls, not universal defaults.
- Review CPU frequency and idle policy against the power and latency goals.
- Use high-resolution timers only when their precision is needed and supported.
- Isolate CPUs only after accounting for housekeeping, IRQs, kernel threads, and device work that still need service.
- Re-run application-level timing after every change; a benchmark improvement can move latency elsewhere.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapter 21.
- *Embedded Linux Essentials Handbook*, chapter 1.
