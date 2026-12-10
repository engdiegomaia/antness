# Embedded reference projects

These examples provide one minimal application across four embedded build and runtime
environments:

- [`mcu-zephyr/`](mcu-zephyr/): Zephyr on the `qemu_cortex_m3` simulator target.
- [`embedded-linux/`](embedded-linux/): dependency-free host-runnable Linux application.
- [`yocto/`](yocto/): pinned Yocto 6.0.4 QEMU image containing the Linux application.
- [`torizon/`](torizon/): arm64 Torizon container with no device access or deployment step.

Each project has an `AGENTS.md` with its pinned inputs, clean build or run commands,
and validation limits. The Linux shell payload is copied into the Yocto and Torizon
projects; host contract tests ensure those copies stay byte-identical.
