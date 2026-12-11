# Application and Kernel Debugging Workflows

## Contents
- [Prepare the artifacts](#prepare-the-artifacts)
- [Remote application debugging](#remote-application-debugging)
- [Core files and postmortem analysis](#core-files-and-postmortem-analysis)
- [Kernel faults and live debugging](#kernel-faults-and-live-debugging)
- [Preserve evidence](#preserve-evidence)

## Prepare the artifacts

Debugging succeeds only when the debugger can map target instructions to the exact source and build. Retain the unstripped executable, shared libraries, kernel image, modules, source revision, compiler/toolchain versions, and build configuration. Record hashes or build IDs before deployment. A stripped target binary is often appropriate; symbols can remain on the host if GDB is pointed at the matching files and libraries.

For GCC builds, `-g` supplies debug information; `-Og` is often a useful compromise for source-level debugging. Optimized builds can reorder, inline, or eliminate source constructs. If a backtrace is incomplete, verify unwind information and frame-pointer policy for the architecture and compiler before assuming the stack is corrupt. Rebuild at the production optimization level when investigating optimization-dependent failures.

## Remote application debugging

Run `gdbserver` on the target and a matching cross GDB on the host. The host needs local source and symbol files; the target needs the executable and runtime libraries. Connect over a controlled network or serial transport, set source and shared-library search paths, then use the normal GDB inspection workflow. `gdbserver` has feature differences from native GDB, and host/target GDB version or configuration mismatches can cause confusing behavior.

Do not assume `run` behaves like native GDB in a remote session: the target-side process is commonly launched by `gdbserver`. For forked processes, threads, dynamic libraries, and signals, check support in the specific GDB/gdbserver pair. Keep debug services out of production images unless required by the product threat model.

## Core files and postmortem analysis

Enable core dumps using the target's service manager and resource limits, and make sure storage is large enough. Core files may contain credentials, keys, user data, and network buffers; restrict access and retention. Load the core with the exact executable and libraries. Start with `bt full`, thread listings, registers, and the faulting frame; then inspect arguments and relevant memory. A core from a different binary may produce plausible but false symbols.

For intermittent failures, also preserve the triggering input, process limits, environment, and kernel log. A backtrace identifies where execution stopped, not necessarily the earlier corruption that caused it.

## Kernel faults and live debugging

An oops is evidence of a kernel fault and may leave the system running in a compromised state; a panic halts or restarts it according to policy. Capture the complete console output, including faulting instruction, register state, call trace, taint and module information. Resolve addresses with the matching `vmlinux` and modules. Configure a persistent log path such as pstore or a crash dump mechanism when reboot would otherwise erase the evidence.

Use KGDB when source-level, stop-the-world inspection is needed and the board has a usable transport. KDB can provide a kernel-side command interface. Both require compatible kernel configuration and careful handling because halting CPUs can disrupt watchdogs, peripherals, and timing. Verify kernel options and setup for the exact release; examples in older sources may not match current interfaces.

Use lockdep to find lock ordering and locking misuse when enabled. Reproduce under the same workload and configuration: lockdep instrumentation changes memory and execution costs. For hangs, collect task state and blocked stacks before rebooting if the system remains accessible.

## Preserve evidence

Save raw logs and traces before filtering them. Record wall-clock and monotonic time references, boot ID, target identity, kernel release, config, and test steps. Keep a concise interpretation separate from raw evidence so later analysis can challenge the original hypothesis.

## Sources

- *Mastering Embedded Linux Development*, 4th ed., chapter 19.
- *Embedded Linux Essentials Handbook*, chapter 12.
- *Mastering Linux Device Driver Development*, chapter 14.
