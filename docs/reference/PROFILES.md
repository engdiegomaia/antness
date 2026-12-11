# Engineering profiles

Profiles select the bundled skills, optional tools and workflow names relevant to a kind of
engineering work. They are bundled with the SDK in `src/antness/profile_catalog/profiles.json`
and compose through `extends`; resolution is deterministic and removes duplicates.

```bash
antness profile list
antness profile inspect torizon
antness --project ~/work/app init --profile torizon            # preview
antness --project ~/work/app init --profile torizon --apply
antness --project ~/work/app adopt --profile camera --profile yocto --apply
```

With `--profile`, only the resolved skills are installed and listed in
`.ai/skills/README.md`; tracks are derived from those skills' scopes. Without a profile,
`init` and `adopt` keep installing the shared skills plus the selected track.

| Profile | Extends | Focus |
|---|---|---|
| `embedded-linux` | — | Linux targets: cross-compilation, console, device tree, apps, testing, perf/debug |
| `yocto` | `embedded-linux` | Yocto/OpenEmbedded BSP and images |
| `torizon` | `embedded-linux` | Torizon OS containers and images |
| `kernel-driver` | `embedded-linux` | Kernel and driver development |
| `camera` | `embedded-linux` | V4L2/media-controller camera pipelines |
| `verdin` | `embedded-linux` | Toradex Verdin SoM on a carrier (BSP or Torizon); bring-up and BSP skills, board-level diagnostics |
| `mixed-system` | `embedded-linux` | Linux processor plus MCU coprocessor |
| `board-bringup` | — | New board or carrier bring-up |
| `zephyr` | — | Zephyr firmware |
| `esp-idf` | — | ESP-IDF firmware |
| `stm32` | — | STM32 HAL/LL or register-level firmware |
| `freertos` | — | FreeRTOS on Cortex-M |
| `troubleshooting` | — | Hangs, crashes and silent consoles across domains |

A profile may declare `conflicts`; combining conflicting profiles is rejected. Profiles
never declare board identity, SoC revision, pins, memory map, boot or recovery procedure,
SSH targets or electrical limits — record those from project evidence. `optional_tools`
are informational, and `workflows` are names only; no profile installs tools or runs
commands. Vendor-specific profiles (for example Verdin) are separate optional data and are
not required by the core.

## Diagnostics

A profile can name registered read-only SSH diagnostics (`antness diagnose list`).
`antness diagnose linux TARGET --profile verdin --profile camera` plans the union of the
diagnostics those profiles name. A profile never adds a command of its own. It only
selects from the registry.

## Declared target facts

Per-target hardware and software facts (SoM, SoC, revision, carrier board, BSP, OS and
kernel version, architecture, interfaces, recovery procedure) go in `project.json` under
`target_facts`, keyed by a declared target ID. They are recorded as
`"source": "user-declared"` (or `"example"`) and reported with `facts_verified: false`.
Addresses, users and keys stay in `.antness/local.json`. See
[`examples/linux/verdin-targets`](../../examples/linux/verdin-targets/).
