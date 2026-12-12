---
title: Antness SDK Documentation
---

<div class="antness-hero">
  <div class="antness-hero__copy">
    <p class="antness-hero__eyebrow">Embedded engineering SDK</p>
    <p class="antness-hero__tagline">Hardware-aware. Agent-native.</p>
    <p>Bring project context, guarded tools, agent workflows, simulation, and validation
    evidence into one local-first SDK for embedded development.</p>
    <span class="antness-status">0.2.0a1 · Engineering Alpha · Host-validated pre-release</span>
    <div class="antness-actions">
      <a class="antness-button" href="{{ '/getting-started.html' | relative_url }}">Get started</a>
      <a class="antness-button antness-button--quiet" href="{{ '/wiki/User-Guide.html' | relative_url }}">Read the user guide</a>
    </div>
  </div>
  <div class="antness-hero__logo-frame">
    <img class="antness-hero__logo"
         src="{{ '/assets/branding/logo.png' | relative_url }}"
         alt="Antness — Hardware-aware. Agent-native." width="1536" height="1024">
  </div>
</div>

## What Antness gives you

<div class="antness-pillars">
  <section>
    <h3>Context your agent can rely on</h3>
    <p><code>init</code> and <code>adopt</code> add an <code>AGENTS.md</code>, hardware-safety rules and the
    skills for your stack (Zephyr, Yocto, Torizon, ESP-IDF and more) without touching files you
    own. Board, silicon revision and recovery path stay explicit placeholders until
    <em>you</em> fill them in: Antness never guesses hardware facts.</p>
  </section>
  <section>
    <h3>Operations behind a policy</h3>
    <p>Every operation has a fixed risk level, from <strong>R0</strong> read-only to
    <strong>R4</strong> irreversible. Agents cannot raise or lower it. R2 and above need a
    human approval bound to the exact target and parameters. Flashing, erasing and other
    state-changing hardware operations are not available yet.</p>
  </section>
  <section>
    <h3>Evidence, not claims</h3>
    <p>Builds, tests, diagnostics and workflow runs leave records of what ran, where and with
    what result. Each record says whether it came from the <strong>host</strong>, a
    <strong>simulator</strong>, a <strong>HIL</strong> bench or real <strong>hardware</strong>,
    and a host test is never reported as a hardware result.</p>
  </section>
</div>

## Five minutes to a checked project

Install from a source checkout on Linux with Python 3.12 and
[uv](https://docs.astral.sh/uv/), then point Antness at a project:

```bash
git clone https://github.com/engdiegomaia/antness ~/tools/antness
cd ~/tools/antness && uv tool install --force '.[mcp,skills]'

antness --project ~/work/my-firmware init --profile zephyr           # preview, writes nothing
antness --project ~/work/my-firmware init --profile zephyr --apply
antness --project ~/work/my-firmware doctor
```

```text
Summary: 3 NOT_APPLICABLE, 5 NOT_CONFIGURED, 14 OK, 3 WARNING. Validated on: host.
```

`doctor` is read-only and contacts no device. Each warning says what it checked and what
to do next. Then [connect Claude Code or Codex](getting-started.md#6-configure-an-agent)
and run your [first engineering task](getting-started.md#7-first-engineering-task).

## Pick your task

| I want to… | Start with |
|---|---|
| Find out why an Embedded Linux board misbehaves, over SSH | [Linux diagnostics](guides/linux-diagnostics.md) |
| Build an MCU firmware, read its serial console or probe a debugger | [MCU operations](guides/mcu-operations.md) |
| Inspect a Yocto/kas project or run an explicit build | [Yocto and kas](guides/yocto-kas.md) |
| Check a device tree or overlay before it reaches the board | [Device Tree](guides/device-tree.md) |
| Look inside an ELF, HEX, MAP or DTB and compare it with what was approved | [Artifacts](guides/artifacts.md) |
| Run firmware in QEMU or a native simulation | [Simulation](guides/simulation.md) |
| Run build, test and report as one resumable workflow | [Workflow runs](guides/workflow-runs.md) |
| Coordinate Linux, MCU and simulator repositories in one run | [Mixed-system workflow](guides/mixed-system-workflow.md) |
| Search my datasheets and reference manuals with page references | [Hardware documentation](guides/datasheets-and-hardware-docs.md) |
| Track an investigation and hand over a report | [Engineering cases](guides/engineering-cases.md) |
| Find what ran, where, and export it | [Evidence](guides/evidence.md) |

## How it fits together

<ol class="antness-flow" aria-label="How a request flows through Antness">
  <li class="antness-flow__step antness-flow__step--actor">
    <span class="antness-flow__label">Who asks</span>
    <div class="antness-flow__chips">
      <span>Claude Code</span><span>Codex</span><span>You, in a terminal</span>
    </div>
    <span class="antness-flow__edge">MCP tools or CLI commands</span>
  </li>
  <li class="antness-flow__step antness-flow__step--policy">
    <span class="antness-flow__label">Policy</span>
    <p>Every operation has a fixed risk level. The caller cannot change it.</p>
    <div class="antness-risk" aria-label="Risk levels">
      <span class="antness-risk__level" data-level="0"><b>R0</b> read-only</span>
      <span class="antness-risk__level" data-level="1"><b>R1</b> host execution</span>
      <span class="antness-risk__level" data-level="2"><b>R2</b> lab diagnostics</span>
      <span class="antness-risk__level" data-level="3"><b>R3</b> changes hardware</span>
      <span class="antness-risk__level" data-level="4"><b>R4</b> irreversible</span>
    </div>
    <p class="antness-flow__note">R2 and above wait for a human approval bound to the exact target and parameters.</p>
    <span class="antness-flow__edge">allowed operations only</span>
  </li>
  <li class="antness-flow__step antness-flow__step--engines">
    <span class="antness-flow__label">Engines</span>
    <div class="antness-flow__chips">
      <span>MCU</span><span>Embedded Linux over SSH</span><span>Yocto and kas</span><span>Device Tree</span>
      <span>Artifacts</span><span>Simulators</span><span>Workflows</span><span>Hardware docs</span>
    </div>
    <span class="antness-flow__edge">every result is recorded</span>
  </li>
  <li class="antness-flow__step antness-flow__step--evidence">
    <span class="antness-flow__label">Evidence</span>
    <p>What ran, with which inputs, the result and its files, labelled with where it ran:</p>
    <div class="antness-flow__chips antness-flow__chips--env">
      <span>host</span><span>simulator</span><span>HIL</span><span>hardware</span>
    </div>
  </li>
</ol>

The [architecture overview](architecture/ARCHITECTURE.md),
[safety model](architecture/SAFETY_MODEL.md) and
[risk policy](architecture/RISK_POLICY.md) explain each layer.

## What is validated today

| Environment | State |
|---|---|
| Linux host, CPython 3.12 | The supported and tested host. Windows, WSL and macOS are not validated ([platform support](reference/PLATFORM_SUPPORT.md)) |
| Simulator | QEMU x86 scenarios execute guest code; Renode is not offered yet |
| Live agent sessions | MCP registration is checked by handshake; a live Claude Code or Codex session has not been qualified |
| Physical hardware and HIL | Not validated yet; the first run follows the [Verdin pilot procedure](qualification/VERDIN_PHYSICAL_PILOT.md) |

Per-feature status is in the [feature matrix](reference/FEATURE_MATRIX.md), and release
gates are in the [readiness report](roadmap/RELEASE_READINESS.md).

## Learn, do, look up

- **Learn:** follow the [host engineering loop tutorial](tutorials/host-engineering-loop.md)
  end to end, then the [tutorial index](tutorials/README.md).
- **Do:** the [guides](guides/workflow-runs.md) above cover day-to-day tasks.
- **Look up:** the [CLI](reference/CLI.md), [MCP tools](reference/MCP_TOOLS.md) and
  [configuration](reference/CONFIGURATION_REFERENCE.md) references are generated from
  the code, so they match the installed version.
