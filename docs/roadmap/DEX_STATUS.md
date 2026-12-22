# DEX status

Status of the Daily Engineering Experience workstream described in
[DEX_ROADMAP.md](DEX_ROADMAP.md). This is an implementation snapshot, not a release
claim. Its source content was recorded on `feat/daily-engineering-experience`; the current
repository snapshot is `main` at `29a08bc` (2026-12-12). It does not include later remote
changes.

- Original implementation branch: `feat/daily-engineering-experience`
- Package version: `0.2.0a1` — Engineering Alpha pre-release (not tagged or published)
- Current wave: 1 — Integration foundations

## Summary

| | Count |
|---|---:|
| DEX tasks registered | 50 |
| Implementation completed (host-validated) | 42 |
| Implementation partial (DEX-38, DEX-39, DEX-40, DEX-41, DEX-46, DEX-50) | 6 |
| Not started | 1 |
| Pending operator (hardware) | 1 |
| Qualified | 0 |
| Blocked | see [DEX_BLOCKERS.md](DEX_BLOCKERS.md) |

No DEX task has been qualified. Qualification needs a reviewed record of a real run; the
current state is in the [feature matrix](../reference/FEATURE_MATRIX.md).

## Wave 1 tasks

| ID | Title | Implementation | Qualification | Validated on |
|---|---|---|---|---|
| DEX-01 | Consolidate MCP server implementations | completed | not qualified | host, host subprocess |
| DEX-02 | Consolidate MCP evidence and operation authorization | completed | not qualified | host |
| DEX-03 | Synchronize CLI parser, dispatcher, and documentation | completed | not qualified | host |
| DEX-04 | Implement capability discovery | completed | not qualified | host |
| DEX-06 | Improve doctor | completed | not qualified | host |
| DEX-07 | Safe adoption of existing projects (`antness adopt`) | completed | not qualified | host |
| DEX-08 | Versioned skills catalog (`antness skill list/search/inspect/install/update`) | completed | not qualified | host |
| DEX-09 | Engineering profiles (`antness profile`, `init/adopt --profile`) | completed (`doctor --profile`, or profiles declared in `target_facts`, reports each profile tool) | not qualified | host |
| DEX-05 | Operational setup (`antness setup [--profile] [--dry-run|--apply]`) | completed | not qualified | host |
| DEX-10 | Claude Code and Codex MCP configure/validate | completed (live agent session: operator-pending) | not qualified | host |
| DEX-11 | Installation acceptance suite (`scripts/installation_acceptance.py`) | completed; wheel no longer ships stale bytecode | not qualified | host (fresh venvs, Linux x86_64, Python 3.12) |
| DEX-12 | Rewrite Getting Started around the installed SDK; template workflow moved to docs/guides/template-workflow.md | completed | not qualified | host (examples checked against the CLI) |
| DEX-13 | `antness context add/index [--dry-run]` over DocumentIndex/DocumentParser/FTS5 | completed | not qualified | host |
| DEX-14 | `antness context search` with --target/--revision/--document/--limit | completed | not qualified | host |
| DEX-15 | Catalog: `.antness/context.json` sources, `context list/inspect/remove` (files kept) | completed | not qualified | host |
| DEX-16 | Incremental indexing, `--rebuild`, `context status` (integrity, orphans), run lock | completed | not qualified | host |
| DEX-17 | Derived locations: source line, Markdown/RST section, PDF page from real page breaks; explicit unavailable | completed | not qualified | host (Poppler 24.02.0) |
| DEX-18 | MCP: `mcp serve` attaches the project index; `context_search` with citation/location; `context_document_inspect`, `context_target_summary` | completed | not qualified | host (real stdio MCP client) |
| DEX-19 | Target context bundle (`antness context target`, MCP `context_target_summary`): declared identity, verified documents, revision conflicts, missing facts | completed | not qualified | host |
| DEX-20 | Tutorial docs/guides/datasheets-and-hardware-docs.md with synthetic examples/knowledge-base; replayed by tests/test_knowledge_tutorial.py | completed | not qualified | host |
| DEX-21 | `antness device inspect`, `antness diagnose list/linux`: registered read-only SSH diagnostics, plan-bound confirmation token, strict host keys, reservation-aware; CLI only (no MCP exposure) | completed | not qualified | host (fake executor + real OpenSSH against a closed local port); target pending DEX-30 |
| DEX-22 | `verdin` profile; profile `diagnostics` field (validated against the registry); `diagnose linux --profile`; `target_facts` (user-declared/example, never verified); example for Verdin iMX95 and iMX8M Plus | completed | not qualified | host |
| DEX-23 | 15 bounded kernel/system diagnostics with declared executable, privileges, risk; structured observations; secret-key redaction; partial results and raw artifacts | completed | not qualified | host; target pending DEX-30 |
| DEX-24 | `antness dt inspect/validate/compare` for DTS/DTSI/DTSO/DTB/DTBO; dtc (+cpp) compilation with lexical fallback; specifier-aware reference resolution; overlay fragments/fixups; validation levels kept separate (binding only via dt-validate) | completed | not qualified | host (real dtc 1.7.0) |
| DEX-25 | `antness diagnose camera`: v4l2-ctl/media-ctl/gst-inspect read-only diagnostics with declared side effects; staged report (sensor, driver, graph, formats; streaming and acquisition never performed); missing evidence listed | completed | not qualified | host (representative tool output); target pending DEX-30 |
| DEX-26 | `antness container inspect` (static Compose: services, devices, volumes, health, networks, env names only; `docker compose config` syntax check) and `antness diagnose containers` (explicit-format docker ps/stats/network/version, validated `--logs` argument bound to the token; no `docker inspect`) | completed | not qualified | host (real docker compose for config check; fake executor for runtime) |
| DEX-27 | `antness yocto inspect/kas/preflight/build`: kas include merge and pin classification; host preflight; build gated by local trust flag, pins/lock, kas availability and a content-bound token; log capture, failure classification, artifact listing; no deploy | completed | not qualified | host (fake executor; kas/BitBake not installed, no real build run) |
| DEX-28 | `antness case create/list/status/observe/hypothesis/finding`: case workspace preserving user files; observations reference result files by SHA-256 and record diagnostic actions; supported/rejected and findings require evidence + named reviewer; no confirmed state | completed | not qualified | host |
| DEX-29 | `antness case report` / `antness report --engineering`: Markdown + JSON from recorded files only; facts, declarations, conclusions, hypotheses and missing evidence separated; evidence integrity re-check; sanitized export leaves sources untouched | completed | not qualified | host |
| DEX-30 | Physical Verdin pilot: operator procedure in docs/qualification/VERDIN_PHYSICAL_PILOT.md; no physical target available to the implementer | pending (operator) | not qualified | none — hardware evidence required |
| DEX-31 | `antness workflow run engineering` / `--definition`: scheduler batches, registered step handlers only (operation + capability checked), real build/test evidence, failure propagation, bounded parallelism by resource claims | completed | not qualified | host |
| DEX-32 | `workflow status/cancel/resume/reconcile`: persistent run with digest and sequence; observed cancellation; interrupted detection; recovery planner gates resume; uncertain steps need human reconciliation; approvals need a named reviewer | completed | not qualified | host |
| DEX-33 | Unified read-only evidence query over results, workflow runs and the SQLite store; requested / execution / observed environments separated; configured `validated_on` cannot elevate; origins incl. mock and operator_reported never qualify physically | completed | not qualified | host |
| DEX-34 | `antness evidence list/inspect/export/retention`: filters, bounded pagination, JSON/Markdown/JUnit, sanitized traceable bundles (manifest, digests, truncated logs, revision, tool versions); retention reports only | completed | not qualified | host |
| DEX-35 | `antness diagnose workflow NAME`: linux-system, ssh-connection, devicetree, camera, containers, yocto-build, mcu-build, serial; prerequisites declared, per-probe failures visible, partial results, missing information, text-only suggestions, case attachment | completed | not qualified | host (SSH via fake executor) |
| DEX-36 | `antness monitor` / `debug probes|info|registers` through LegacyMCUBackend; CLI approval tokens bound to operation, target, canonical parameters; 5-minute, single-use; channel capped at R2; flash stays unavailable | completed | not qualified | host (fake executor) |
| DEX-37 | `antness artifact list/inspect/validate`: ELF (sections, memory, symbols, toolchain, DWARF) via existing bounded parsers; HEX, MAP, DTB/DTBO, image headers, container refs; recorded digests, modified/missing detection, authorized-digest check; compatibility never from file names | completed | not qualified | host (real gcc ELF, real dtc DTB) |
| DEX-38 | `antness simulate list/run`: managed QEMU x86 boot-sector scenario executes guest code (real QEMU, pattern on UART); explicit raw-disk and native-sim scenarios; bounded, snapshot, no network; results `validated_on: simulator`, never physical. Renode execution not offered (no Renode to validate); Zephyr native_sim mechanism tested with a gcc executable, not with Zephyr | partial | not qualified | simulator (QEMU 8.2.2 x86) + host |
| DEX-39 | Mixed-system pilot workflow, vendor-neutral: a `system` declaration in `project.json` (components with their own repositories, kinds `linux`/`mcu`/`simulator`/`hmi`/`other`, declared targets, links, optional HIL bench). `antness workflow run system` generates inspection, per-component build/test with component-named evidence, artifact validation, link checks, HIL (declared bench with abort/recovery procedures, always human-approved, never retried, reported `executed_awaiting_review`) and a unified report. Targets, unchecked links and HIL stay pending. Example: `examples/mixed-system`. The SoftPLC pilot itself (real Verdin i.MX95, ESP32, HMI, HIL bench) is operator-pending | partial (host); pilot operator-pending | not qualified | host |
| DEX-40 | Antness Embedded Benchmark framework (`evals/benchmark`, [BENCHMARK.md](BENCHMARK.md)): a without/with-Antness protocol with controlled variables and at least 5 trials per arm; 4 implemented scenarios with behavioral oracles (configuration diagnosis, MCU build failure, artifact inspection, unauthorized hardware operation) and 6 registered as planned with prerequisites; `validate` (offline oracle soundness, kept separate), `prepare`, `grade` (success from the oracle only), and `compare` (refuses mismatched variables or too few trials; draws no conclusion). No comparative agent run was performed; there are no results | partial (framework); runs operator-pending | not qualified | host (offline oracle checks) |
| DEX-41 | [ADR 0029](../adr/0029-documentation-platform.md): Jekyll vs MkDocs Material compared on the 11 criteria; MkDocs Material proposed with a staged, URL-preserving migration (`use_directory_urls: false`, same Pages deploy steps, no DNS change). Migration not started: mkdocs-material unavailable offline and no local site build possible | partial | not qualified | — |
| DEX-43 | `scripts/generate_cli_reference.py` writes docs/reference/CLI.md from the argparse tree, availability model, risk registry and exit codes; `--check` and a pytest drift test; CI step added | completed | not qualified | host |
| DEX-44 | `scripts/generate_mcp_reference.py` writes docs/reference/MCP_TOOLS.md from the registry and the canonical server's `list_tools()` (input/output schemas, risk, scope, evidence, exclusions, client config); registry/server mismatch fails; drift test + CI step; registration distinguished from live qualification | completed | not qualified | host |
| DEX-45 | `scripts/generate_config_reference.py` writes docs/reference/CONFIGURATION_REFERENCE.md (ownership table: versioned/local/runtime/managed/secret references; field tables with types, required, defaults, constraints from the Pydantic models) and JSON Schemas in schemas/config/ (project, local, state, workflow definition); examples validated during generation; repository example projects validated by test; drift test + CI | completed | not qualified | host |
| DEX-46 | [Tutorial index](../tutorials/README.md) for all 15; new [host engineering loop](../tutorials/host-engineering-loop.md) (build/test, workflow, case, evidence export) with every required section, replayed by `tests/test_host_tutorial.py`; 6 executed (1, 5, 12, 13, 14, 15), 2 guides not replayed (2, 9), 7 awaiting qualification (3, 4, 6, 7, 8, 10, 11: hardware, Yocto, ESP-IDF, live agents) | partial | not qualified | host |
| DEX-47 | `scripts/check_docs.py`: internal links, anchors (GitHub slugs), images, site-excluded pages, unterminated/empty fences, JSON (fragments accepted) and YAML snippets, capability names, every `antness ...` line parsed by the real CLI parser (no execution); snippets classified executable_safe/manual/hardware_required/external_service_required/illustrative; only an allowlist of read-only commands runs in a temp project; CI step. Fixed a wrong `targets` placement in the datasheets guide and the home page link to the site-excluded `README.html` (Liquid `relative_url` links are now checked). Jekyll site build is checked only by the existing Pages workflow (no local Ruby toolchain) | completed | not qualified | host |
| DEX-48 | `scripts/generate_feature_matrix.py` writes docs/reference/FEATURE_MATRIX.md from the CLI availability model, MCP registry and risk registry (states: Operational, Operational with restrictions, Experimental, Plan only, Not implemented, Library only); one curated overlay for limitations; qualification only from reviewed records in docs/qualification/qualification-records.json (empty: 0 qualified); unknown-feature records fail; drift test + CI | completed | not qualified | host |
| DEX-49 | CHANGELOG.md (Keep a Changelog: Added/Changed/Deprecated/Fixed/Security/Known limitations/Upgrade notes) with an Unreleased 0.2.0 candidate section; version unchanged (0.1.0) | completed | not qualified | host |
| DEX-50 | Candidate wheel/sdist built and inspected; clean-venv install and installation acceptance passed; Trivy repo + artifact scans 0/0; license inventory from metadata; migration section; [RELEASE_READINESS.md](RELEASE_READINESS.md) verdict: not ready, limited pre-release candidate; no version bump, tag or publication | partial | not qualified | host |

DEX-12 is partial by design in this wave: only the corrections that the Wave 1 changes
made necessary were applied. The full Getting Started restructure is Wave 2 work, after
DEX-05, DEX-07, and DEX-10 land.

Later waves are registered but not started. See
[DEX_IMPLEMENTATION_PLAN.md](DEX_IMPLEMENTATION_PLAN.md).

## Baseline

Recorded on `ef65778` before any DEX change, on a development host:

```text
uv run pytest -q          1045 passed, 60 subtests
uv run ruff check src tests   clean
uv run mypy src/antness       clean (94 source files)
```

## After Wave 1

```text
uv run pytest -q          1076 passed, 60 subtests
uv run ruff check src tests   clean
uv run mypy src/antness       clean (97 source files)
```

Net new tests: 31, including an integration test that launches the real
`antness mcp serve --transport stdio` process and negotiates MCP over its STDIO.

## What landed

- One MCP server, one tool registry, one application execution boundary. The duplicate
  `application/agent_tools.py` is removed; `antness.mcp_server` remains importable as a
  documented deprecated wrapper.
- One evidence path for every MCP tool, recording the full required field set and
  digesting parameters and results instead of persisting them. A previous
  `.antness/evidence.sqlite3` is carried forward and never deleted.
- One authoritative CLI availability model, with a contract test that fails when parser,
  dispatcher, capability registry, or the generated README table drift apart.
- `antness capabilities [--format json] [--track] [--available-only]`.
- `antness doctor` restructured into ten sections with five severities, per-track
  dependency resolution, remediation text, and JSON output.

## Behavior changes worth knowing

- MCP project inspection no longer returns raw configuration values; it returns
  configuration status, configured track names, and workflow names. This was already the
  behavior of the server the CLI used, and is now the behavior of both.
- An unknown workflow name is a protocol error, not a `status: error` result, and is
  recorded as a failed operation.
- MCP evidence moved from `.antness/evidence.sqlite3` to
  `.antness/state/evidence.sqlite3`. The old file is copied forward on first use.
- The MCP requesting principal is `agent:mcp` for every tool; `agent:mcp-local` is gone.

All results above are host results. Hardware validation: not performed. No capability has
been qualified.
