# Skill Index

Every skill, with the condition that should make an agent load it. Skills are loaded
**before** acting, not after a mistake.

The catalog is bundled with the SDK in `src/antness/skill_catalog/`; its routing source
is `src/antness/skill_catalog/index.json`. `antness init` installs the shared skills plus
the selected track's skills into the project's `.ai/skills/` and writes the matching
routing table to `.ai/skills/README.md`. Skills marked as imported come from the
[embedded-skills](#imported-skills) library.

Where two skills cover one ecosystem, the shorter one is the repository-driven entry point
(`zephyr-development`, `freertos-mcuxpresso`, `mcu-debug-trace`, `kernel-driver-development`,
`yocto-openembedded`/`buildroot-development`, `board-bringup`) and the imported one is the
in-depth reference. Load the entry point first; load the reference only when the task needs it.

## Shared (`.ai/skills/shared/`)

| Skill | Load when |
|-------|-----------|
| `cpu-architecture-riscv-dsp` | CPU pipeline/cache architecture, RISC-V ISA/extensions, DSP datapaths, or memory ordering |
| `cross-compilation` | Toolchain, sysroot, CMake toolchain file, ABI mismatch, host contamination |
| `fpga-soc-design` | FPGA-based SoC partitioning, RTL implementation tradeoffs, AXI/DMA/coherency, or hardware acceleration architecture |
| `hardware-board-bringup` | Designing or bringing up a board: architecture choices, sensors and ADC paths, KiCad schematic/PCB review, first power-on, rework, Linux add-on board prototyping |
| `hardware-lab-safety` | **Before instructing any physical procedure** — power, probing, irreversible ops |
| `requirements-traceability` | The product is in a regulated scope (safety, medical, automotive, CRA, 62443) |
| `serial-console-debug` | No console output, garbage output, setting up a new board's console |

## MCU (`.ai/skills/mcu/`)

| Skill | Load when |
|-------|-----------|
| `arm-debugging` | Cortex-M debugging in depth: JTAG/SWD probes, GDB, breakpoints/watchpoints, SWO/RTT/ITM/ETM trace, semihosting, fault decoding, watchdog or memory-defect hunts |
| `autosar` | AUTOSAR Classic/Adaptive architecture, ARXML, SWC/RTE, BSW, COM, NvM, or OS configuration |
| `bare-metal-cortex-m` | Cortex-M firmware has no RTOS and directly owns startup, linker layout, CMSIS/register peripherals, or fault handlers |
| `embedded-cpp` | Embedded C++ design choices: templates, type safety, constexpr, C interop, or bare-metal patterns |
| `esp-idf-development` | `sdkconfig`, `idf_component.yml` present |
| `freertos` | FreeRTOS kernel design on any vendor SDK: tasks and scheduling, queues, semaphores/mutexes, heap schemes, ISR-deferred drivers, SMP, stack overflow or priority inversion |
| `freertos-mcuxpresso` | `FreeRTOSConfig.h`, MCUXpresso SDK tree present |
| `mcu-debug-trace` | Hard fault, hang, corruption, intermittent failure, latency measurement |
| `mcu-edge-ai` | TFLite Micro, CMSIS-NN, eIQ, ESP-DL, Ethos-U, any on-MCU model |
| `mcu-testing` | Writing or fixing firmware tests; setting up CI or a board farm |
| `nuttx-development` | `nuttx/` + `apps/`, NuttX `defconfig` present |
| `stm32-hal-development` | `*.ioc`, `stm32*_hal_conf.h` present |
| `zephyr-development` | `west.yml`, `prj.conf`, `*.overlay` present |
| `zephyr-rtos` | Zephyr in depth beyond `zephyr-development`: DT macros and bindings, driver model, SYS_INIT, kernel services, subsystems, user mode, sysbuild/MCUboot, board porting |

## MCU executable tools (`.ai/skills/mcu-tools/`)

These are source-checkout tools and are not installed by `antness init`.
They are not reference skills — they are CLIs with a `SKILL.md` describing how to drive
them. Prefer them over raw shell for anything that touches a board.

| Tool | Load when |
|------|-----------|
| `build` | Compiling firmware, checking size, locating artifacts |
| `probe` | Talking to a debug probe: enumerate, inspect, halt, reset, flash, erase |
| `serial` | Reading the console, waiting for a boot pattern, sending a command |
| `flow` | You want the whole loop — diagnose the setup, build, flash, verify, observe |

Start with `flow diagnose`; it reports exactly which piece of the loop is missing.

## Embedded Linux (`.ai/skills/linux-embedded/`)

| Skill | Load when |
|-------|-----------|
| `android-aosp` | `Android.bp`, `device/<vendor>/` present |
| `armv8-reverse-engineering` | Inspecting AArch64 ELF binaries, disassembly, calling conventions, exception levels or dynamic analysis |
| `board-bringup` | New board or new SoM, first boot, no console, DDR issues |
| `buildroot-development` | `configs/*_defconfig`, `package/*/Config.in` present |
| `device-tree` | Any `*.dts`, `*.dtsi`, `*.dtso` change; a peripheral that will not enumerate |
| `embedded-linux-applications` | Building/deploying Linux user-space Python, Qt or Rust apps, process/IPC design, container delivery or networked services |
| `embedded-linux-bsp` | Building a BSP from source: toolchain, U-Boot, kernel and DT boot, rootfs/initramfs, flash filesystems, init systems, image customization, OTA, power management |
| `embedded-linux-perf-debug` | Performance, latency, crash or hang on a Linux target: GDB/gdbserver, perf, ftrace, LTTng, eBPF, PREEMPT_RT latency, Valgrind/sanitizers, core dumps |
| `embedded-linux-security` | Product security design or review: threat model, secure boot chain, dm-verity, LUKS/dm-crypt, TPM2, update integrity, debug/USB/CAN exposure, build hardening |
| `kernel-driver-development` | Kernel source, out-of-tree module, `obj-m` |
| `linux-device-drivers` | Kernel driver work in depth: device model, platform/I2C/SPI clients, regmap/MFD, IRQ, DMA, GPIO/pinctrl, IIO, input, CCF, ASoC, V4L2, PCI, nvmem/watchdog, runtime PM |
| `linux-edge-ai` | ONNX Runtime, TFLite delegate, NPU/GPU/VPU inference on the target |
| `linux-testing` | `testimage`, ptest, kselftest, Labgrid, boot-time or soak testing |
| `torizon-os` | Toradex module with containers, `tcbuild.yaml`, TorizonCore Builder |
| `yocto-openembedded` | `bblayers.conf`, `*.bb`, `*.bbappend`, `kas*.yml` present |

## Managing skills from the CLI

The installed SDK reads the bundled catalog; no source checkout is needed.

```bash
antness skill list                      # catalog, content digest, install state in this project
antness skill search camera             # match name, description and routing text
antness skill inspect device-tree       # description, files, references, install path
antness skill install device-tree --dry-run
antness skill install device-tree       # write with ownership; edited files are preserved
antness skill update [--dry-run]        # refresh managed skills; edited managed files block
antness skill validate                  # validate .ai/skills (needs the skills extra)
```

Install states: `installed` (matches the bundle), `outdated` (managed and unedited, bundle
changed), `modified` (differs from the bundle and not a managed copy), `not_installed`.
Each skill is versioned by a content digest of all its files plus the SDK version; the
catalog does not record upstream licenses, so `license` reports `unknown`. Installing a
single skill does not rewrite `.ai/skills/README.md`; run `antness adopt` to refresh it.

## Imported skills

15 skills are imported verbatim from the embedded-skills library: `arm-debugging`, `armv8-reverse-engineering`, `autosar`, `bare-metal-cortex-m`, `cpu-architecture-riscv-dsp`, `embedded-cpp`, `embedded-linux-applications`, `embedded-linux-bsp`, `embedded-linux-perf-debug`, `embedded-linux-security`, `fpga-soc-design`, `freertos`, `hardware-board-bringup`, `linux-device-drivers`, `zephyr-rtos`.
`scripts/embedded-skills.json` maps each one to its scope and records the source commit.
Refresh or audit them with:

```bash
python3 scripts/import_embedded_skills.py --check                 # drift report, writes nothing
python3 scripts/import_embedded_skills.py --source <checkout>/skills
```

Then add any new skill to `index.json` and to the tables above.

## Selection order

1. Determine the track from the repository (root `AGENTS.md` section 2)
2. Load `.ai/rules/shared/*` — always
3. Load `.ai/tracks/<track>/AGENTS.md`
4. Load the one skill that matches the task
5. Load a second skill only if the task genuinely spans two (e.g. a device tree change
   for an NPU used by `linux-edge-ai`)

Loading every skill is not thoroughness — it is context waste that degrades the work.
