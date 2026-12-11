# Contributing

This repository is a **template**: people click "Use this template" and get a working
agentic environment for an embedded project. Every change should be judged by whether
it makes that starting point better.

## What belongs here

| Contribution | Where |
|--------------|-------|
| New ecosystem support (a new RTOS, a new build system) | a new skill in `src/antness/skill_catalog/mcu/` or `src/antness/skill_catalog/linux-embedded/` |
| Hard-won knowledge about an existing ecosystem | the existing `SKILL.md` — especially the "common failure modes" table |
| A review discipline that catches real bugs | an agent in `.ai/agents/<track>/` |
| A universal constraint | `.ai/rules/shared/` |
| Support for another agent harness | `scripts/sync-agent-configs.sh` + `docs/multi-harness.md` |

## What does not belong here

- Project-specific content. This is the template; your board's quirks go in your
  project's `AGENTS.md`.
- Generated pointer files. GEMINI.md and .github/copilot-instructions.md come from
  scripts/sync-agent-configs.sh. Do not create .claude, .codex, .cursor, or .continue
  directories, or duplicate .ai skills, agents, and rules into vendor-specific locations.
  Do not add a root CLAUDE.md that conflicts with AGENTS.md discovery.
- Generic coding advice an agent already knows. Content earns its place by being
  specific: a command that works, a failure mode with its cause, a value with its
  datasheet citation.

## Standard for skill content

A skill is read by an agent that is about to act. Write for that reader.

- **Commands must be real.** If you have not run it, do not put it in.
- **Failure modes with causes** beat explanations of how something works. The
  "common failure modes" table is the highest-value part of every skill.
- **Cite the source** for any value that looks arbitrary (errata number, datasheet
  section, binding document).
- Say what **not** to do, and why. "Never edit under `tmp/`" prevents more damage than
  a paragraph about the build directory layout.
- No filler. A skill that is 30% preamble wastes context on every load.

## Workflow

```bash
# 1. Make the change to the canonical source (never to a generated adapter)
$EDITOR .ai/skills/mcu/zephyr-development/SKILL.md

# 2. Regenerate adapters and validate
./scripts/sync-agent-configs.sh
./scripts/validate.sh

# 3. Test that the template still produces a working project
./scripts/init-project.sh --non-interactive --name test --track mcu --stack zephyr \
  --out /tmp/template-test && ./scripts/validate.sh /tmp/template-test
```

CI runs all three. A PR that hand-edits a generated file fails on the `git diff` check.

## Installation acceptance

Changes to packaging, resources, entry points or dependencies must keep the installed SDK
working without the checkout:

```bash
python3 scripts/installation_acceptance.py            # needs uv; resolves declared dependencies
python3 scripts/installation_acceptance.py --offline  # uv cache only
ANTNESS_INSTALL_ACCEPTANCE=1 uv run pytest tests/test_installation_acceptance.py
```

The suite builds the wheel, checks it carries modules, schemas, skills, profiles, branding,
legacy MCU tools and simulator profiles and no bytecode or maintainer records, then installs
it into fresh environments outside the checkout with `PYTHONPATH` removed. It runs version,
capabilities, profiles, `init`, `adopt`/`--uninstall`, `doctor`, `setup`, an MCP handshake
(with the `mcp` extra) or the missing-extra explanation (without it), and package uninstall.
An editable install is checked separately. It touches no hardware and no global agent
configuration.

## Commit format

```
<type>(<scope>): <description>
```
Types: `feat fix refactor docs test chore ci skill agent rule`
Scope: the skill, agent, rule, or track touched (`zephyr`, `yocto`, `mcu-rules`, `sync`).

## Adding a skill

```bash
mkdir -p src/antness/skill_catalog/mcu/my-rtos
cat > src/antness/skill_catalog/mcu/my-rtos/SKILL.md <<'SKILL'
---
name: my-rtos              # MUST match the directory name — the validator enforces this
description: <one line saying when an agent should load this>
track: mcu
---
SKILL
```
Then add the routing entry (`scope`, `load_when`) to `src/antness/skill_catalog/index.json`
and the row to `docs/skill-index.md`. `antness init` installs it into projects on the
selected track; `tests/test_skill_catalog_contract.py` fails if the three disagree.

Skills from the embedded-skills library are not edited here: change them upstream, then run
`python3 scripts/import_embedded_skills.py --source <checkout>/skills` and commit the result
with the updated source commit in `scripts/embedded-skills.json`.

## Adding an agent

A Markdown file in `.ai/agents/<track>/` with `name` (matching the filename), `description`,
`tools` and `model` frontmatter. Write it as instructions to a reviewer, not as
documentation about reviewing.

## Review

Changes to `.ai/rules/shared/10-hardware-safety.md` or `.ai/hooks/guard-destructive-hardware.sh`
need a second reviewer. Weakening a safety rule is never a drive-by change.
