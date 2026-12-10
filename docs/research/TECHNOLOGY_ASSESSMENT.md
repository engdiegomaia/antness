# Technology assessment

Research snapshot: 2026-12-05. This is an implementation-selection note, not a claim
that Antness integrates or validates the listed projects. Pin exact dependencies and
protocol revisions only when an adapter task begins.

## Relevant findings

| Technology | Verified capability | Antness implication |
|---|---|---|
| `uv` | Official project docs describe editable local installs by default, lock/sync behavior, optional dependency groups, tool installation, and wheel builds. | Suitable for the requested project workflow. `uv sync` may remove undeclared environment packages under exact sync, so document this clearly. No mandatory runtime dependency is needed for standalone legacy scripts. |
| Pydantic | PyPI currently lists Pydantic 2.14.4 as MIT licensed and requiring Python >=3.10. Its documented model API validates typed data and emits JSON Schema. The locked runtime also resolves the MIT-licensed `pydantic-core` 2.50.5 wheel. | The SDK contract package uses Pydantic as a required local dependency for strict typed validation and draft 2020-12 schema generation. This aligns with the SDK's Python 3.12 floor; the legacy Python 3.9 wrapper does not import contract models. |
| Zephyr West / Twister | Zephyr documentation identifies West as a meta-tool and Twister as a West extension/test runner. | Keep manifest/toolchain revisions project-owned. Integrate via explicit backend detection and native result parsing. |
| ESP-IDF | Official stable docs describe `idf.py` as a CMake/Ninja frontend and note ESP-IDF Python support. Flash/monitor remain separate stateful capabilities. | Detect `idf_component.yml`/`sdkconfig`; do not treat all `idf.py` commands alike by risk. |
| QEMU | QEMU documents machine-specific system emulation, multiple architectures, device models, and explicit unsupported/model differences. | Require explicit machine configuration and report simulator limitations; never claim board equivalence generically. |
| Renode | Official documentation describes Robot Framework based automated tests and `renode-test`. | Candidate MCU simulation adapter; bind evidence to simulator version and platform model. |
| probe-rs | Official docs describe probe enumeration, flashing, debug, memory read/write, halt/reset, and a remote mode whose remote feature is optional. | Useful backend candidate, but operations need distinct policy capabilities; memory write/flash are not inspection. |
| OpenOCD | The official user guide documents `-f` Tcl config files, `-s` search paths, and `-c` commands; `adapter serial` is honored only by listed drivers. Config scripts can run commands and startup may expose GDB/Telnet/Tcl servers. Official source is GPL-2.0-or-later. | Keep it an optional external executable. The SDK currently advertises no OpenOCD target actions because project Tcl can access a target before Antness can establish identity; serial selection before/after config processing is insufficient. Re-enable only with trusted constrained configs or an effective sandbox. The standalone legacy CLI remains separately risk-gated. Do not vendor or link OpenOCD. |
| SEGGER J-Link | The official Commander guide documents command files and target-selection flags (`-Device`, `-If`, `-Speed`, USB serial selection). Command files contain executable tool commands; the software pack is distributed by SEGGER. | Keep installation and licensing external. Bind configured probe serial and target identity; generate command files only from validated inputs. |
| pyOCD | Official docs describe `pyocd list`, unique probe IDs, and target selection. Target-interacting commands need an explicit probe when selection would otherwise be interactive. The project is Apache-2.0 licensed. | Optional external executable/library; use a complete unique ID and explicit target. Do not add it to core dependencies. |
| probe-rs | Official docs describe a standalone CLI, ARM/RISC-V/Xtensa and multiple probe support, memory write, halt/run, reset, and flash. Project metadata indicates Apache-2.0/MIT. | Optional external executable. Declare operation support per adapter; flash, erase, reset, and writes remain behind existing policy. |
| labgrid | Docs describe coordinator, exporters, clients, resource places, mutual exclusion, and direct client-to-exporter access. | Potential optional remote lab adapter. Its coordinator/resource model does not replace Antness approval and policy. See [the reservation and control assessment](LABGRID_ASSESSMENT.md). |
| MCP | Current SDK documentation shows protocol revisions and transport/API evolution; available SDK lines are revision-specific. | Do not hand-roll protocol. Pin a supported Python SDK and negotiated spec version when AGT-01 starts; keep stdio clean. |
| Agent Skills | Anthropic announced donation of the open Agent Skills specification to the Agentic AI Foundation in October 2026. The filesystem format is a good match for the canonical `.ai/` tree. | Validate metadata and compatibility; continue treating bundled scripts as untrusted executable code. |
| ACP | The upstream protocol repository publishes versioned protocol documentation and client/agent message flow. | Keep ACP separate from MCP and core types; validate protocol version and actual peer support before claiming interoperability. |
| Codex integration | OpenAI currently documents a stable Python `openai-codex` SDK (Python 3.10+) with a pinned CLI runtime and local thread lifecycle, a lower-level app-server JSON-RPC protocol with streamed events and command/file approval requests, and `codex exec` with bounded noninteractive execution and JSONL output. | AGT-07 assessment recommends the official Python SDK for eventual Antness integration, but no runtime adapter should ship until Antness can mediate Codex operation approvals. Keep it optional and exactly pinned; do not infer that Codex filesystem sandbox presets enforce Antness hardware policy. See `CODEX_ADAPTER_ASSESSMENT.md`. |
| Claude Agent SDK | Anthropic documents the `claude-agent-sdk` Python package (Python 3.10+), typed streaming, local session resume, `ClaudeSDKClient.interrupt()`, `can_use_tool`, and `PreToolUse` hooks. Current first-party source metadata reports Alpha development status. | AGT-08 recommends the official Python SDK as a future optional provider after AGT-10 defines a provider contract. Explicitly isolate settings and mediate every tool invocation through Antness; `can_use_tool` alone misses calls resolved earlier in the permission flow. Recheck release status, pin, platform wheel, and CLI bundling before dependency selection. See `CLAUDE_ADAPTER_ASSESSMENT.md`. |
| LangGraph | First-party documentation describes a stateful graph runtime with checkpoint persistence, human interrupts, streaming, per-node retries, timeouts, and error handling. | WF-09 assesses optional adapter value against Antness DAG, checkpoint, recovery, approval, and budget contracts. It recommends no dependency or distributed orchestration until a concrete consumer demonstrates need; see `LANGGRAPH_ASSESSMENT.md`. |
| BitBake / OpenEmbedded inspection | The BitBake manual documents `bitbake -e` as the parsed environment view, while layer inspection commands such as `bitbake-layers show-layers` require a configured build environment. | EMB-09 intentionally performs static, bounded workspace inspection only. It labels `MACHINE`, `DISTRO`, and `BBLAYERS` as hints, never claims expanded values, never sources environment scripts, and only checks executable availability through `PATH`. Build operations remain unavailable in this backend until controlled execution and policy integration are implemented. |
| TorizonCore Builder | Toradex documents `tcbuild.yaml` as YAML configuration for image customization, including base image input, Device Tree/overlay paths, Compose bundle, and output; current command documentation marks direct `dto deploy` as deprecated in favor of building an image. | EMB-10 parses selected local declarations only. It does not validate compatibility against a kernel/device tree, build images, deploy to a device, or push updates. Deployment requires future target-bound approval and a validated executor. |
| PyYAML | Current PyPI metadata reports PyYAML 6.0.4 under MIT and Python >=3.10. Its `safe_load` uses `SafeLoader`, which recognizes standard YAML tags rather than constructing arbitrary Python objects. | Keep PyYAML optional in the `torizon` extra and development group. Bound input size, aliases, nodes, and nesting; reject duplicate keys and alias/cycle expansion; do not make YAML parsing a core runtime requirement. |

## Compatibility and dependency policy

The repository's existing standalone tools use Python 3.9-compatible syntax. The SDK
core target is Python 3.12+, so legacy tools will retain their current compatibility
until migration and parity tests are complete. The active environment is Python 3.12.3.
The inspected checkout has `uv`, `cmake`, and `pytest`; it lacks `west`, `idf.py`,
`bitbake`, OpenOCD, J-Link Commander, probe-rs, and pyOCD. No physical hardware,
simulator, MCP SDK, provider SDK, or document parser was installed or exercised during
this assessment.

Optional integrations should be extras, not core requirements. Verify package license,
supported Python/OS versions, APIs, security model, maintenance status, and exact version
again when implementing each adapter. Do not infer that a tool is available merely
because its documentation exists.

## Sources

- [Pydantic 2.14.4 package metadata](https://pypi.org/project/pydantic/2.14.4/), [model documentation](https://docs.pydantic.dev/latest/concepts/models/), and [JSON Schema documentation](https://docs.pydantic.dev/latest/concepts/json_schema/)
- [pydantic-core 2.50.5 package metadata](https://pypi.org/project/pydantic_core/2.50.5/)
- [uv project configuration](https://docs.astral.sh/uv/concepts/projects/config/) and [uv lock/sync](https://docs.astral.sh/uv/concepts/projects/sync/)
- [Zephyr documentation](https://docs.zephyrproject.org/latest/)
- [ESP-IDF build system](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/build-system.html)
- [QEMU system emulation](https://www.qemu.org/docs/master/system/index.html) and [machine targets](https://www.qemu.org/docs/master/system/targets.html)
- [Renode automated testing](https://renode.readthedocs.io/en/latest/introduction/testing.html)
- [probe-rs CLI](https://probe.rs/docs/tools/probe-rs/) and [project overview](https://probe.rs/docs/)
- [OpenOCD user guide: running and configuration](https://openocd.org/doc/html/Running.html), [project license](https://github.com/openocd-org/openocd/blob/master/COPYING)
- [SEGGER J-Link Commander](https://kb.segger.com/J-Link_Commander)
- [pyOCD debug probe identity and selection](https://pyocd.io/docs/debug_probes.html), [pyOCD project/license metadata](https://github.com/pyocd/pyOCD)
- [probe-rs project and licensing metadata](https://github.com/probe-rs)
- [labgrid overview](https://labgrid.readthedocs.io/en/stable/overview.html)
- [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/) and [MCP specification](https://modelcontextprotocol.io/specification/)
- [Agent Skills donation announcement](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)
- [ACP upstream protocol repository](https://github.com/agentclientprotocol/agent-client-protocol)
- [Codex integration choices](https://developers.openai.com/blog/codex-as-a-platform), [Codex SDK](https://developers.openai.com/codex/codex-sdk), [Codex app-server](https://developers.openai.com/codex/app-server), and [non-interactive mode](https://developers.openai.com/codex/non-interactive-mode)
- [Claude Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview), [Python reference](https://code.claude.com/docs/en/agent-sdk/python), [permissions](https://code.claude.com/docs/en/agent-sdk/permissions), [approval callbacks](https://code.claude.com/docs/en/agent-sdk/user-input), and [sessions](https://code.claude.com/docs/en/agent-sdk/sessions)
- [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview), [persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts), [fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance), and [LangSmith data plane](https://docs.langchain.com/langsmith/data-plane). WF-09 assessment: `LANGGRAPH_ASSESSMENT.md`.
- [BitBake user manual: environment variables](https://docs.yoctoproject.org/bitbake/dev/bitbake-user-manual/bitbake-user-manual-intro.html) and [metadata syntax](https://docs.yoctoproject.org/bitbake/dev/bitbake-user-manual/bitbake-user-manual-metadata.html)
- [Yocto Project development manual: layers](https://docs.yoctoproject.org/dev-manual/layers.html)
- [Toradex TorizonCore Builder overview](https://developer.toradex.com/torizon/os-customization/torizoncore-builder-overview/), [configuration and commands manual](https://developer.toradex.com/torizon/os-customization/torizoncore-builder-tool-commands-manual/), and [Device Tree overlays on Torizon](https://developer.toradex.com/torizon/os-customization/use-cases/device-tree-overlays-on-torizon/)
- [Docker Compose deploy specification](https://docs.docker.com/reference/compose-file/deploy/)
- [PyYAML package metadata](https://pypi.org/project/PyYAML/) and [PyYAML safe loader documentation](https://pyyaml.org/wiki/PyYAMLDocumentation)

## Not yet assessed in depth

PlatformIO, Twister, TorizonCore Builder, PyMuPDF,
Docling, pyelftools, SQLite FTS5 deployment behavior, CMSIS-SVD parsers, OpenTelemetry,
MkDocs Material, and the named agent-assisted embedded products (Embedder, CMSIS
Developer Assistant, CodeFusion Studio, Agentic HIL, McuBuddy, EdgeEmbed HIL SDK,
Firment). These remain research candidates and are not SDK dependencies or promised
integrations.
