# Tutorials

The tutorials are end to end, and each records whether it was actually executed. A
tutorial marked **executed** has a replay test that runs its commands; the test is named
in the table. **Awaiting qualification** means the procedure is documented, but the
hardware, toolchain or agent it needs was not available, so nobody has run it end to
end. It does not mean the tutorial is wrong.

| # | Tutorial | Page | Status |
|---|---|---|---|
| 1 | Install Antness in five minutes | [Getting started §1–2](../getting-started.md#1-install-antness) | Executed: `scripts/installation_acceptance.py --offline` on Linux / CPython 3.12 |
| 2 | Adopt Antness in an existing project | [Getting started §3](../getting-started.md#3-initialize-a-new-project-or-adopt-an-existing-one) | Guide: commands unit-tested, not replayed as a tutorial |
| 3 | Configure Claude Code | [Getting started §6](../getting-started.md#6-configure-an-agent) | Awaiting qualification: no recorded live Claude Code session |
| 4 | Configure Codex | [Getting started §6](../getting-started.md#6-configure-an-agent) | Awaiting qualification: no recorded live Codex session |
| 5 | Build and test an Embedded Linux host application | [Host engineering loop §1–2](host-engineering-loop.md) | Executed: `tests/test_host_tutorial.py` |
| 6 | Inspect a Yocto workspace | [Yocto with kas](../guides/yocto-kas.md) | Awaiting qualification: inspection tested on fixtures only; no real Yocto workspace |
| 7 | Execute a configured Yocto build | [Yocto with kas](../guides/yocto-kas.md) | Awaiting qualification: kas and BitBake unavailable on the assessment host |
| 8 | Diagnose a Linux device over SSH | [Linux diagnostics](../guides/linux-diagnostics.md) | Awaiting qualification: needs a target ([physical pilot](../qualification/VERDIN_PHYSICAL_PILOT.md)) |
| 9 | Troubleshoot Device Tree | [Device Tree](../guides/device-tree.md) | Guide: offline commands tested with dtc, not replayed as a tutorial |
| 10 | Diagnose a V4L2 camera pipeline | [Linux diagnostics](../guides/linux-diagnostics.md) | Awaiting qualification: needs a target with a camera |
| 11 | Build a supported ESP32 project | [MCU operations](../guides/mcu-operations.md) | Awaiting qualification: ESP-IDF unavailable on the assessment host |
| 12 | Index and search technical documentation | [Datasheets and hardware docs](../guides/datasheets-and-hardware-docs.md) | Executed: `tests/test_knowledge_tutorial.py` |
| 13 | Create an engineering case | [Host engineering loop §5](host-engineering-loop.md#5-investigate-in-a-case) | Executed: `tests/test_host_tutorial.py` |
| 14 | Execute an engineering workflow | [Host engineering loop §3](host-engineering-loop.md#3-run-the-engineering-workflow) | Executed: `tests/test_host_tutorial.py` |
| 15 | Export engineering evidence | [Host engineering loop §4](host-engineering-loop.md#4-query-and-export-evidence) | Executed: `tests/test_host_tutorial.py` |
