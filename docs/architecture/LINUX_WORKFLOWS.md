# Embedded Linux BSP workflow plans

The catalog exposes `linux_bsp_build_workflow()` and `linux_bsp_test_workflow()` as
immutable `EmbeddedLinuxBSPWorkflowDefinition` plans. Each orders toolchain preflight,
project inspection, and configuration validation before one policy-controlled host
build or host test operation. Inputs require `track="linux"`, a nonblank caller-supplied
command, and a timeout between 1 and 86,400 seconds. Build/test actions claim the
workspace exclusively and declare a bounded evidence-reference output.

The plans use the SDK's exact registered capabilities and existing workflow schema. The
`WorkflowScheduler` only creates a deterministic plan; it does not run kas, BitBake,
tests, simulators, remote commands, or target actions. The Yocto backend's project
inspection remains bounded and read-only: static `MACHINE`, `DISTRO`, and `BBLAYERS`
values are hints, BitBake is never invoked, and effective metadata remains unknown.

Use the build command recorded in the selected BSP project's `AGENTS.md`; do not infer
layer revisions, kernel versions, boot order, machine configuration, or image outputs.
The host test plan is for tests that remain on the build host. `testimage`, QEMU, HIL,
remote diagnostics, deployment, flashing, and boot/update workflows require their own
validation layer and target-bound operation policy; they are not represented by these
host plans.

These factories describe work but do not create operation or validation evidence. An
evidence reference becomes meaningful only when a future workflow executor obtains it
from a validated Antness operation result. No Yocto build, image test, simulator, remote
target, or hardware operation was performed for these plans.

When persisting or restoring a plan, serialize the existing workflow fields and validate it
as `EmbeddedLinuxBSPWorkflowDefinition`. Loading the same payload as the generic
`WorkflowDefinition` does not apply the BSP-specific track, command, timeout, and declaration
invariants.
