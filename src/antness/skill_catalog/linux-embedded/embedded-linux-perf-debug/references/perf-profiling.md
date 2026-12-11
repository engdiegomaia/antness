# Profiling Embedded Linux with perf

## Contents
- [Before recording](#before-recording)
- [CPU sampling workflow](#cpu-sampling-workflow)
- [Interpret call graphs and annotations](#interpret-call-graphs-and-annotations)
- [Build and deploy considerations](#build-and-deploy-considerations)
- [Pitfalls](#pitfalls)

## Before recording

First define the workload and metric: CPU time, cycles, instructions, cache behavior, or scheduling. Confirm that the target CPU PMU and kernel expose the requested event. Permissions, kernel configuration, virtualization, security policy, and hardware support can limit `perf`; event names and availability are not portable across SoCs.

Keep an unstripped executable and matching shared-library symbols on the host. Record the kernel image and build ID if kernel frames matter. Use the `perf` binary and kernel interfaces compatible with the target distribution where practical. Embedded build systems may package `perf` separately from the kernel; verify the recipe/configuration for the selected Yocto or Buildroot release.

## CPU sampling workflow

1. Run the workload without profiling and record its result.
2. Use `perf top` for a short live overview or `perf record` for a bounded capture. Choose a sampling period that balances resolution and overhead.
3. Save the data file with the workload description and target build identity.
4. Inspect `perf report`, filtering by process, thread, shared object, or symbol.
5. Add call-chain collection when the hot function's callers matter; frame pointers, unwind tables, and debug symbols affect call-chain quality.
6. Repeat the run and compare the profile with the baseline. Check lost samples and whether collection changed workload timing.

Example shape (options vary by perf version):

```sh
perf record -g -- ./workload --repeat
perf report
```

On a remote embedded target, capture data where the workload runs and analyze with compatible tools on the host. Exact cross-analysis workflows and event support vary; verify the target's perf documentation.

## Interpret call graphs and annotations

`perf report` ranks sampled locations, not exact total execution counts. A frequently sampled function may be expensive itself or may be a common point in a larger call path. Compare inclusive and self cost, then inspect callers and callees. `perf annotate` maps samples to instructions when symbols and matching binaries are available; use it to confirm whether cost comes from a specific loop, memory access, or generated instruction sequence.

Sampling can miss short or rare events and may skew toward long-running code. Use a deterministic workload and repeat captures. Do not optimize a hot path until the relevant performance objective is defined and measured.

## Build and deploy considerations

Kernel support, `perf_event_paranoid`, capabilities, and mounted trace filesystems can affect access. Grant only the access required for diagnosis. Keep profiling tools in development images when production footprint or attack surface matters. If `perf` is unavailable, use simpler process accounting or a supported trace mechanism instead of assuming the kernel can be rebuilt immediately.

## Pitfalls

- Counters may be multiplexed when too many events are requested, reducing precision.
- PMU events differ across CPU implementations; generic event labels may not have identical meaning.
- Missing symbols or mismatched binaries produce unresolved or misleading call stacks.
- System-wide recording can capture unrelated workload and sensitive execution details.
- Profiling results from emulation or a different board may not represent target cache, bus, or interrupt costs.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapter 20.
