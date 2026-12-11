---
title: Antness SDK Documentation
---

<div class="antness-hero">
  <div class="antness-hero__copy">
    <p class="antness-hero__eyebrow">Embedded engineering SDK</p>
    <p class="antness-hero__tagline">Hardware-aware. Agent-native.</p>
    <p>Bring project context, guarded tools, agent workflows, simulation, and validation
    evidence into one local-first SDK for embedded development.</p>
    <span class="antness-status">0.1.0 · Implementation Preview · Qualification in progress</span>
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

## Start with Antness

<div class="antness-link-grid">
  <a class="antness-link-card" href="{{ '/getting-started.html' | relative_url }}">
    Installation and project setup<span>Install the SDK and initialize project guidance from the command line.</span>
  </a>
  <a class="antness-link-card" href="{{ '/architecture/PROJECT_INITIALIZATION.html' | relative_url }}">
    Self-contained initialization<span>See how the installed SDK creates project-specific agent instructions.</span>
  </a>
  <a class="antness-link-card" href="https://github.com/engdiegomaia/antness/blob/main/README.md#five-minute-start">
    Five-minute SDK start<span>Go from installation to a first project inspection.</span>
  </a>
  <a class="antness-link-card" href="{{ '/reference/PLATFORM_SUPPORT.html' | relative_url }}">
    Platform support<span>Review supported platforms and the evidence still required.</span>
  </a>
</div>

## Daily engineering

<div class="antness-link-grid">
  <a class="antness-link-card" href="{{ '/tutorials/' | relative_url }}">
    Tutorials<span>End-to-end walkthroughs, each marked executed or awaiting qualification.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/workflow-runs.html' | relative_url }}">
    Workflow runs<span>Run, cancel, resume, and reconcile engineering workflows.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/evidence.html' | relative_url }}">
    Evidence<span>Query results by origin and export JSON, Markdown, JUnit, or bundles.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/engineering-cases.html' | relative_url }}">
    Engineering cases<span>Track observations, hypotheses, and reviewed findings for one investigation.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/linux-diagnostics.html' | relative_url }}">
    Linux diagnostics<span>Read-only SSH, camera, container, and diagnostic workflows.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/device-tree.html' | relative_url }}">
    Device Tree<span>Inspect, validate, and compare sources and blobs offline.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/yocto-kas.html' | relative_url }}">
    Yocto with kas<span>Inspect workspaces, preflight the host, and run gated builds.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/mcu-operations.html' | relative_url }}">
    MCU monitor and debug<span>Serial capture and probe reads behind target-bound approvals.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/artifacts.html' | relative_url }}">
    Artifacts<span>Inspect ELF, HEX, MAP, and DTB files without executing them.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/simulation.html' | relative_url }}">
    Simulation scenarios<span>Managed QEMU and native_sim runs recorded as simulator evidence.</span>
  </a>
  <a class="antness-link-card" href="{{ '/guides/datasheets-and-hardware-docs.html' | relative_url }}">
    Knowledge base<span>Index datasheets and search them per target with provenance.</span>
  </a>
</div>

## Reference

<div class="antness-link-grid">
  <a class="antness-link-card" href="{{ '/reference/CLI.html' | relative_url }}">
    CLI reference<span>Every command, generated from the parser and capability registry.</span>
  </a>
  <a class="antness-link-card" href="{{ '/reference/MCP_TOOLS.html' | relative_url }}">
    MCP tools<span>Tools the canonical server registers, with schemas and risk.</span>
  </a>
  <a class="antness-link-card" href="{{ '/reference/CONFIGURATION_REFERENCE.html' | relative_url }}">
    Configuration<span>Fields, defaults, and ownership of project, local, and state files.</span>
  </a>
  <a class="antness-link-card" href="{{ '/reference/FEATURE_MATRIX.html' | relative_url }}">
    Feature matrix<span>What is operational, restricted, experimental, or not implemented.</span>
  </a>
</div>

## Explore the SDK

<div class="antness-link-grid">
  <a class="antness-link-card" href="{{ '/architecture/MCU_WORKFLOWS.html' | relative_url }}">
    MCU workflows<span>Build, test, debug, serial, and guarded device operations.</span>
  </a>
  <a class="antness-link-card" href="{{ '/architecture/LINUX_WORKFLOWS.html' | relative_url }}">
    Embedded Linux workflows<span>Inspect projects and run bounded, configured operations.</span>
  </a>
  <a class="antness-link-card" href="{{ '/architecture/AGENT_INTEGRATION.html' | relative_url }}">
    Agent integrations<span>Understand CLI, MCP, provider, and harness boundaries.</span>
  </a>
  <a class="antness-link-card" href="{{ '/architecture/SIMULATION.html' | relative_url }}">
    Simulation and HIL<span>Explore simulator and hardware-in-the-loop contracts.</span>
  </a>
</div>

## Qualification and release

<div class="antness-link-grid">
  <a class="antness-link-card" href="{{ '/roadmap/STATUS.html' | relative_url }}">
    Current status<span>See what is implemented, validated, and still pending.</span>
  </a>
  <a class="antness-link-card" href="{{ '/qualification/QUALIFICATION_PLAN.html' | relative_url }}">
    Phase 09 checklist<span>Review the 27 operator-run product qualification checks.</span>
  </a>
  <a class="antness-link-card" href="{{ '/qualification/REPORTING_GUIDE.html' | relative_url }}">
    Report test results<span>Submit reproducible evidence for the next qualification step.</span>
  </a>
  <a class="antness-link-card" href="{{ '/roadmap/DEX_STATUS.html' | relative_url }}">
    DEX status<span>Daily Engineering Experience tasks, validation layer, and blockers.</span>
  </a>
  <a class="antness-link-card" href="{{ '/roadmap/RELEASE_READINESS.html' | relative_url }}">
    Release readiness<span>The 0.2.0 candidate assessment, open gates, and known limitations.</span>
  </a>
  <a class="antness-link-card" href="https://github.com/engdiegomaia/antness/blob/main/CHANGELOG.md">
    Changelog<span>User-visible changes since 0.1.0 and upgrade notes.</span>
  </a>
</div>

Browse the complete [documentation index](https://github.com/engdiegomaia/antness/blob/main/docs/README.md),
[architecture overview]({{ '/architecture/ARCHITECTURE.html' | relative_url }}),
and [Wiki-style user manual]({{ '/wiki/Home.html' | relative_url }}).
