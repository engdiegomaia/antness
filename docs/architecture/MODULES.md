# Module map

| Module | Current location | Target responsibility | Status |
|---|---|---|---|
| SDK CLI | `src/antness/cli/` | Parse commands, render output/branding, map exit codes, dispatch services | Modular parser/rendering/exit mapping; platform handlers pending |
| Legacy CLI | `antness.py` | Compatibility entry point delegating to the SDK CLI | Implemented; Python 3.9 import validation pending |
| Application services | `src/antness/application/` | Project, configuration, diagnostics, operation, and report services | Initial host-only services implemented |
| Project guidance generator | `src/antness/application/guidance.py` | Generate canonical project instructions from the installed SDK | Bundled, checkout-independent `AGENTS.md`, `.ai/` rules/track guides, and Gemini/Copilot pointers |
| Hardware discovery | `src/antness/hardware/` | Configured target identities, bounded local transport discovery, reservations, and optional adapter capability metadata | Read-only serial discovery, `device list`, and expiring exclusive `device reserve/release` implemented; J-Link, probe-rs, and pyOCD capability declarations are enforced before SDK dispatch; OpenOCD target actions fail closed pending safe trusted configuration |
| Hardware transports | `src/antness/hardware/transports/` | Explicit, policy-bound local and remote transport adapters | EMB-08/11 OpenSSH transport supports authorized, bounded kernel, OS, uptime, memory, filesystem, peripheral interrupt, network interface, and block-media diagnostics with strict `known_hosts` verification; no arbitrary shell or writes |
| Platform backends | `src/antness/platforms/` | Vendor-neutral backend protocol, build-system and MCU-family evidence detection, track identity, and per-operation capability declarations | Interface v1, guarded legacy MCU adapter, bounded read-only Yocto inspection, and bounded Compose/tcbuild inspection implemented; image build and all deployment operations remain unavailable |
| Shared runtime | `shared/runtime/antness_runtime/` | Config resolution, risk, process and result helpers | Implemented; serial transmission approvals are operation-bound, expiring, one-time local records |
| MCU tools | `mcu/tools/` | Build, probe, serial, and flow operations | Build/probe/flow tools implemented; serial contracts enforce stable identity, bounded settings, linear matching, and R3 transmission policy; physical-port behavior remains unverified |
| Harness knowledge | `.ai/` | Repository development rules, skills, agents, and hooks | Source-checkout environment; installed SDK initialization uses its bundled guidance generator instead |
| Installer/scripts | `install.sh`, `scripts/` | Project setup, validation, config sync, task gate | Implemented; safe ownership tracking pending |
| Linux platform adapter | `src/antness/hardware/transports/ssh.py` | Bounded target diagnostics over explicit SSH profiles | Fixed read-only diagnostics implemented; deployment and general remote commands unavailable |
| Yocto platform backend | `src/antness/platforms/yocto.py` | Read-only evidence discovery for build directories, layers, static hints, and explicit artifacts | Host-only inspection; BitBake is discovered on PATH but never invoked; expanded/effective metadata remains unresolved |
| Agent protocols | `.ai/mcp/` | Existing integration definitions; SDK server pending | Partial |
| Development management | `.antness-development/` | Roadmap, tasks, dependencies, checkpoints | Repository-only planning and qualification state; not an installed SDK runtime dependency |
| Plugins | `src/antness/plugins/` | Versioned manifest contracts, metadata-only discovery, explicit allowlist-gated loading | API v1 implemented; OS sandboxing is out of scope |
