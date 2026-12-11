# Template-based workflow (legacy)

This guide covers the original way of using Antness: as a GitHub repository template or
through the `install.sh` environment installer from a source checkout. It still works and
is kept for existing projects. New projects should use the installed SDK described in
[Getting Started](../getting-started.md) (`antness init` or `antness adopt`).

## New project from the template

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

## Installing into an existing project with `install.sh`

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

## Wiring the hooks

```bash
ln -sf ../../.ai/hooks/pre-commit .git/hooks/pre-commit
```

Optional Claude Code hook settings are in `.ai/adapters/claude-hooks.json`; copy them into
your local harness configuration if you want tool-call interception. Other harnesses get the same protection at the commit boundary
and in CI — see [`multi-harness.md`](../multi-harness.md). Claude Code 2.1.277+ reads the
canonical `AGENTS.md` directly when no `CLAUDE.md` is present in the repository path.

## Validating

```bash
./scripts/validate.sh
```

Checks skill and agent frontmatter, that names match filenames, that adapters are not
stale, that there are no dangling symlinks, and that hooks are executable and parse.
JSON validation skips files ignored by Git (such as vendored SDK JSONC files). Existing
local harness directories such as `.codex/` are left untouched and do not fail validation.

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
