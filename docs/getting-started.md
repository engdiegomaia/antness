# Getting Started

Two ways in: start a new project **from** the template, or add the environment **to** an
existing project.

---

## A. New project from the template

### 1. Create the repository

On GitHub: **Use this template → Create a new repository**.

Or from the CLI:
```bash
gh repo create my-project --template engdiegomaia/antness --private --clone
cd my-project
```

### 2. Scaffold

```bash
./scripts/init-project.sh
```

Interactive; it asks for the project name, stack and board. Non-interactive:

```bash
./scripts/init-project.sh --non-interactive \
  --name thermal-gateway --stack torizon --board "Verdin iMX8MP Quad 4GB WB IT"
```

| Flag | Meaning |
|------|---------|
| `--stack` | `zephyr esp-idf freertos stm32 nuttx yocto torizon buildroot kernel android` |
| `--track` | inferred from the stack; override with `mcu`, `linux` or `both` |
| `--board` | target board/module, written into `AGENTS.md` |
| `--keep-all` | keep both tracks and every skill instead of trimming |
| `--out <dir>` | scaffold into another directory instead of in place |
| `--force` | proceed on a dirty or non-git tree |

What it does:

- writes `AGENTS.md` — the canonical rules plus a **Project context** section prefilled
  with your stack's build, flash and test commands
- writes a project `README.md`
- removes the unused track so agents do not load irrelevant context
- scaffolds `docs/decisions/` for architecture decision records
- installs the git `pre-commit` hook
- replaces the template CI with project CI (`.github/workflows/checks.yml`)
- removes template-only files and regenerates every harness adapter

It refuses to run twice (`.template-initialized`) and refuses on a dirty tree without
`--force`.

### 3. Fill in the hardware context — the step that matters

Open `AGENTS.md` and complete the **Project context** section:

```
Target board / module:  Verdin iMX8MP Quad 4GB WB IT
Silicon revision:       ...
Memory:                 ...
Console:                /dev/serial/by-id/usb-FTDI_...
Recovery path:          USB recovery mode via the X1 connector, boot switch SW1
```

Most agent failures in embedded work are missing-context failures, not reasoning
failures. An agent that does not know the part number, the memory map and the recovery
path will produce confident, wrong answers — and may propose something irreversible.

### 4. Commit

```bash
git add -A
git commit -m "chore: initialize from antness"
git push
```

---

## B. Add to an existing project

With the installed SDK, `antness adopt` is the supported path. It never rewrites a
user-owned `AGENTS.md`, harness pointer, `.antness/project.json`, or a skill you edited:

```bash
antness --project ~/work/existing adopt --track linux          # preview (default), writes nothing
antness --project ~/work/existing adopt --track linux --diff   # preview with diffs
antness --project ~/work/existing adopt --track linux --apply  # write and record ownership
antness --project ~/work/existing adopt --uninstall            # remove unmodified managed files
```

If `AGENTS.md` already exists, the generated guidance goes to `.ai/ANTNESS.md` and the
command prints the one line to add to your `AGENTS.md`. Ownership is recorded in
`.antness/install-manifest.json`; a managed file you edited blocks `--apply` until you
resolve it, and `--uninstall` keeps it. The template-based steps below are the legacy path.

```bash
git clone https://github.com/engdiegomaia/antness ~/tools/antness
~/tools/antness/install.sh ~/work/my-bsp --track linux --dry-run
~/tools/antness/install.sh ~/work/my-bsp --track linux
```

| Mode | Behaviour |
|------|-----------|
| `--mode link` (default) | symlinks into the template clone — improvements propagate to every project |
| `--mode copy` | self-contained copy — for handing a project to someone without the template |

The installer plans all file operations before writing. Unmanaged conflicts stop the
install without partial changes. `.antness/install-manifest.json` records installed file
ownership; if a managed file was edited locally, updates stop and preserve that edit.
Replacements of unchanged managed files receive a backup under `.antness/backups/`.
`--mode link` requires symlink support and permissions on the host. Native Windows
symlink behavior has not yet been validated, so use `--mode copy` there.
Installation assumes a single writer to the target directory for the duration of the
operation; the installer rechecks path containment before writes, but does not claim to
defend against a hostile process racing filesystem changes concurrently.
The environment installer is a standard-library script, separate from the SDK package
which requires Python 3.12 or newer. Its ownership manifests use schema version 1;
unsupported or malformed manifests fail closed and are not automatically migrated.

Uninstall only files whose current contents or symlink target still match the install
manifest. Preview first, then apply:

```bash
~/tools/antness/install.sh ~/work/my-bsp --uninstall --dry-run
~/tools/antness/install.sh ~/work/my-bsp --uninstall
```

Changed managed files cause the uninstall to stop without removing other files. Missing
files are dropped from the ownership manifest; removed files and the previous manifest are
backed up under `.antness/backups/` for recovery. Empty directories and `.antness/` are
left in place. Pass `--user` to include legacy entries installed under `AI_CONFIG_DIR` (or
`~/.ai`) by older Antness releases. The current SDK no longer installs global harness
sources. Generated Gemini/Copilot pointers managed by `antness harness install` use that
command's separate `--action uninstall` flow.

The generated project guidance is built into the SDK and includes the selected track's
hardware safety requirements. Complete hardware and recovery placeholders from project
files and vendor documentation; the installer does not guess board details. The SDK's
bundled Agent Skills for the shared scope and the selected track are installed into
`.ai/skills/`, with a routing table in `.ai/skills/README.md`. Global rules, agent
definitions, and development hooks from the SDK checkout are not copied into the project.

## Install the SDK command and initialize a project directly

Install Antness as a managed command-line tool from a source checkout:

```bash
cd /path/to/antness
uv tool install .
```

Then point the installed command at an existing project directory. Preview first, choose
the track if it cannot be detected from project files, then apply:

```bash
antness --project ~/work/my-firmware init --track mcu
antness --project ~/work/my-firmware init --track mcu --apply
```

The SDK creates `.antness/project.json`, a project-specific `AGENTS.md`, shared hardware
safety and selected-track guidance under `.ai/`, plus `GEMINI.md` and GitHub Copilot
pointers. These templates are bundled with the installed Python package; initialization
does not read the Antness source checkout's `.ai/`, `AGENTS.md`, `GEMINI.md`, or development
task manifests. Existing or symlinked output paths cause a conflict and are not replaced.
Unknown board, silicon, memory, clock, power, and recovery details remain explicit
placeholders for the project owner to verify.

### Verify the installation and see what is available

Two commands answer "what can this do here?" without changing anything:

```bash
antness capabilities                      # what is implemented, and through which interface
antness capabilities --available-only     # only what works on this host right now
antness --project ~/work/my-firmware doctor
```

`capabilities` reads the real capability registry, the CLI availability model, and the
MCP tool registry, then checks which optional dependencies are importable. It runs no
toolchain and contacts no device. Status values are `available`, `library_only`,
`plan_only`, `dependency_missing`, and `not_implemented`. The reported status describes
implementation only; it is not a qualification claim.

`doctor` groups its findings into host environment, SDK installation, project
configuration, framework detection, toolchain availability, agent integration, optional
dependencies, knowledge engine, evidence storage, and hardware configuration. Every
warning or error states what was checked, what was observed, why it matters, and what to
do next. Missing toolchains that the project's tracks do not need are reported as
`NOT_APPLICABLE`, not as failures. Doctor is read-only and contacts no target. Add
`--format json` to either command for machine-readable output.

Manage only the generated Gemini and Copilot instruction pointers through the SDK:

```bash
antness --project ~/work/my-bsp harness install --action preview
antness --project ~/work/my-bsp harness install --action diff
antness --project ~/work/my-bsp harness install --action manifest
antness --project ~/work/my-bsp harness install --action update
antness --project ~/work/my-bsp harness install --action uninstall
```

Preview is the default. Update adopts a pointer only when its content exactly matches
Antness output, backs up changes to previously managed pointers, and refuses any modified
or unmanaged conflict. Uninstall removes only unchanged managed pointers. The manifest
keeps unrelated installer entries. `scripts/sync-agent-configs.sh` creates missing
pointers but refuses to overwrite differing files.

Connect Claude Code or Codex to the Antness MCP server for this project only:

```bash
antness --project ~/work/my-bsp harness configure claude            # preview
antness --project ~/work/my-bsp harness configure claude --apply    # .mcp.json
antness --project ~/work/my-bsp harness configure codex --apply     # .codex/config.toml
antness --project ~/work/my-bsp harness validate claude
```

Configure adds one `antness` server entry that launches the current interpreter, keeps
every other setting, backs up the file before rewriting it, and refuses to replace a
different existing `antness` entry. It never touches global user configuration. Codex
reads a project `.codex/config.toml` only after you trust the project. Validate reports
the agent executable, `AGENTS.md`, installed skills, the MCP entry, and a real local MCP
handshake as separate checks. It starts the server only when the entry is exactly the
one Antness generates. Live agent and model-provider execution are always reported as
`not_verified`; only an operator-run session can establish those.

---

## Wiring the hooks

```bash
```

Optional Claude Code hook settings are in `.ai/adapters/claude-hooks.json`; copy them into
your local harness configuration if you want tool-call interception. Other harnesses get the same protection at the commit boundary
and in CI — see [`multi-harness.md`](multi-harness.md). Claude Code 2.1.277+ reads the
canonical `AGENTS.md` directly when no `CLAUDE.md` is present in the repository path.

## Validating

```bash
./scripts/validate.sh
```

Checks skill and agent frontmatter, that names match filenames, that adapters are not
stale, that there are no dangling symlinks, and that hooks are executable and parse.
JSON validation skips files ignored by Git (such as vendored SDK JSONC files). Existing
local harness directories such as `.codex/` are left untouched and do not fail validation.

## AI-assisted implementation

Use the local step gate to keep agent changes small and evidence-backed:

```bash
python3 scripts/implementation_gate.py start --task "<task>" \
  --step "<one small change>" --acceptance "<observable outcome>"
```

Follow the `ready → implemented → verified → reviewed` sequence and record each gate's
evidence. A failed check blocks the step. See [`ai-assisted-workflow.md`](ai-assisted-workflow.md)
for the full lifecycle, stop conditions, and offline evaluations.

## Using it

Open your agent in the project. It should:

1. Identify the track and load the matching skill before acting
2. Ask for hardware context missing from `AGENTS.md`
3. State which testing layer produced each result — host, simulator, or hardware
4. Refuse irreversible hardware commands without your explicit confirmation

If it does not, check that the harness reads `AGENTS.md` and follows its `.ai/` references and that you are running the agent from the
repository root. Configure harness-specific tool settings locally; do not commit vendor-specific config directories.

## Staying current

```bash
./scripts/update-from-upstream.sh --dry-run
./scripts/update-from-upstream.sh
```

Pulls `.ai/`, executable track tools, runtime libraries, scripts and docs from upstream.
`AGENTS.md` is never overwritten — your hardware context stays. Upstream changes to the
rule sections are reported so you can merge them deliberately. `--dry-run` avoids checkout
and staging, but it still checks the Git tree and fetches the selected remote/ref; it may
add the configured remote first. An applied update is staged for review. If you decide to
discard it before committing, inspect `git status` and `git diff --cached` first, then
restore only the paths changed by that update. Do this only while those paths contain no
other work:

```bash
git restore --source=HEAD --staged --worktree -- <reviewed-paths>
```

## Extending

```bash
# Project-only skill: lives in the project, never overwritten by Antness
mkdir -p .ai/skills/mcu/my-rtos
$EDITOR .ai/skills/mcu/my-rtos/SKILL.md     # frontmatter: name (= directory), description, track
$EDITOR .ai/skills/README.md                 # add the routing row
antness --project . skill validate
```

To ship a skill with the SDK instead, add it under `src/antness/skill_catalog/<scope>/`,
add its routing entry to `src/antness/skill_catalog/index.json`, and add the row to
`docs/skill-index.md`; `tests/test_skill_catalog_contract.py` checks that the three agree.
Skills imported from the embedded-skills library are refreshed with
`scripts/import_embedded_skills.py` (see [Skill index](skill-index.md#imported-skills)).

Agents are Markdown files in `.ai/agents/<track>/` with `name`, `description`, `tools` and
`model` frontmatter. Rules go in `.ai/rules/shared/` or `.ai/rules/<track>/`, referenced from
the relevant `AGENTS.md`.

Contributions back to the template: see [CONTRIBUTING.md](https://github.com/engdiegomaia/antness/blob/main/CONTRIBUTING.md).

## What this does not do

It does not make an agent safe to point at production hardware. It removes a class of
failures — missing context, plausible-but-wrong embedded advice, unguarded destructive
commands. A human still decides what gets flashed.
