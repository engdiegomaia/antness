# Getting Started

This guide takes you from installing the Antness SDK to running a first engineering task in
your own project and reading the evidence it left. You never need to navigate the SDK's
source tree. The older repository-template and `install.sh` workflow is in the
[template-based workflow guide](guides/template-workflow.md).

<ol class="antness-onboarding-flow" aria-label="Antness getting-started workflow">
  <li>Install</li>
  <li>Verify</li>
  <li>Initialize or adopt</li>
  <li>Select a profile</li>
  <li>Run Doctor</li>
  <li>Configure an agent</li>
  <li>Complete a first engineering task</li>
  <li>Inspect the evidence</li>
</ol>

Every command below exists in the current CLI. Commands that print a preview write nothing
until you add `--apply`.

---

## Prerequisites and supported hosts

- Linux with CPython 3.12 or newer. This is the only validated host; Windows, WSL and
  macOS are not validated ([platform support](reference/PLATFORM_SUPPORT.md)).
- [`uv`](https://docs.astral.sh/uv/) to install the package.
- `git`. Toolchains for your target (west, idf.py, bitbake, arm-none-eabi-gcc, and so on)
  are only needed for the operations that use them. `antness setup` tells you which ones
  your profile expects.

Antness itself contacts no device in this guide. `build` and `test` run only the commands
you configure.

## 1. Install Antness

The SDK is installed from a source checkout; it is not published to a package index.

```bash
git clone https://github.com/engdiegomaia/antness ~/tools/antness
cd ~/tools/antness
uv tool install .                       # core command
uv tool install --force '.[mcp,skills]' # with optional extras
```

| Extra | Adds | Needed for |
|---|---|---|
| `mcp` | `mcp==2.3.0` | `antness mcp serve`, `harness configure`/`validate` handshake |
| `skills` | `PyYAML` | strict skill frontmatter validation |
| `torizon` | `PyYAML` | Torizon YAML parsing |

**Editable install for SDK development.** Work inside the checkout with its own
environment:

```bash
cd ~/tools/antness
uv sync --extra mcp --extra skills
uv run antness --version
```

The `uv run` environment and a `uv tool` install are separate. Installing an extra in one
does not make it available in the other.

To fetch remote branches and tags for the SDK checkout, run:

```bash
antness update
```

This fetches from `origin` without changing the checkout or reinstalling the CLI. Use
`--remote` or `--checkout` when needed, then review and select the fetched revision in the
SDK checkout and reinstall it with `uv tool install --force '.[mcp,skills]'`.

## 2. Verify the installation

```bash
antness --version
antness capabilities --available-only
antness setup
```

Expected output, abridged:

```text
Antness 0.2.0a1

CAPABILITY             STATUS     INTERFACES      RISK
doctor                 available  cli,python,mcp  R0
project.adopt          available  cli,python      R0
...
```

`capabilities` reads the real capability registry, the CLI availability model and the MCP
tool registry. Status values are `available`, `library_only`, `plan_only`,
`dependency_missing` and `not_implemented`. A status describes implementation, not
qualification.

`setup` reports the host, Python, SDK version and install mode (`source-checkout`,
`editable` or `installed`), which extras are importable, the tools found on `PATH` with
their locations, and the agent executables it can see. Missing tools and extras come with
the next step to take. It never installs anything, runs no processes and uses no
privilege. `antness setup --apply` only creates a missing `.antness/project.json`.

## 3. Initialize a new project or adopt an existing one

**New or empty project directory:**

```bash
antness --project ~/work/my-firmware init --profile zephyr           # preview
antness --project ~/work/my-firmware init --profile zephyr --apply
```

`init` creates `.antness/project.json`, a project `AGENTS.md`, hardware-safety and track
guidance under `.ai/`, the bundled skills for the profile under `.ai/skills/` with a
routing table in `.ai/skills/README.md`, and `GEMINI.md` and Copilot pointers. Existing
files are never replaced; a conflict stops the command. Without `--profile`, use
`--track mcu` or `--track linux` to install the shared skills plus that track.

**Existing project that already has its own files:**

```bash
antness --project ~/work/existing adopt --profile torizon            # preview, writes nothing
antness --project ~/work/existing adopt --profile torizon --diff     # preview with diffs
antness --project ~/work/existing adopt --profile torizon --apply    # write, record ownership
```

`adopt` never rewrites a user-owned `AGENTS.md`, harness pointer, `.antness/project.json`
or a skill you edited. If `AGENTS.md` exists, the generated guidance goes to
`.ai/ANTNESS.md` and the command prints the one line to add to your `AGENTS.md`.
Ownership is recorded in `.antness/install-manifest.json`. Running `adopt` again reports
every file as `unchanged`.

Either way, then open `AGENTS.md` and fill in the hardware context that only you know:
board or module, silicon revision, memory, console device and recovery path. Antness
leaves these as explicit placeholders; it does not guess them.

## 4. Select a profile

Profiles choose which skills, optional tools and workflow names apply to your work.

```bash
antness profile list
antness profile inspect torizon
```

```text
torizon: Torizon OS application and image work
Resolved profiles: embedded-linux -> torizon
Tracks: linux
Skills: cross-compilation, serial-console-debug, hardware-lab-safety, device-tree, ...
```

Pass one or more `--profile` options to `init`, `adopt` or `setup`. Profiles never
contain hardware facts. See [engineering profiles](reference/PROFILES.md) for the full list.

To add or refresh individual skills later:

```bash
antness skill search yocto
antness --project ~/work/existing skill install linux-testing --dry-run
antness --project ~/work/existing skill update
```

## 5. Run doctor

```bash
antness --project ~/work/my-firmware doctor
```

```text
Summary: 3 NOT_APPLICABLE, 5 NOT_CONFIGURED, 14 OK, 3 WARNING. Validated on: host.
```

`doctor` groups findings into host environment, SDK installation, project configuration,
framework detection, toolchain availability, agent integration, optional dependencies,
knowledge engine, evidence storage and hardware configuration. Each warning says what was
checked, what was observed, why it matters and what to do next. Toolchains your tracks do
not need are `NOT_APPLICABLE`. Doctor exits with status 5 while the project configuration
is incomplete. It is read-only and contacts no target. Add `--format json` for machine
output.

## 6. Configure an agent

Connect Claude Code or Codex to the Antness MCP server for this project only (requires the
`mcp` extra):

```bash
antness --project ~/work/my-firmware harness configure claude            # preview
antness --project ~/work/my-firmware harness configure claude --apply    # writes .mcp.json
antness --project ~/work/my-firmware harness configure codex --apply     # writes .codex/config.toml
antness --project ~/work/my-firmware harness validate claude
```

```text
claude: configured
  pass           executable_found               /home/me/.local/bin/claude
  pass           instructions_present           AGENTS.md
  pass           skills_available               6 skills in .ai/skills
  pass           mcp_config_present             .mcp.json antness entry matches
  pass           mcp_handshake                  5 tools listed
  not_verified   agent_integration_verified     requires an operator-run live session (QAL-03-02)
  not_verified   provider_execution_verified    requires an operator-run live session (QAL-03-02)
```

`configure` adds one `antness` server entry that runs the interpreter of your Antness
installation. It keeps every other setting, backs up the file before rewriting it, and
refuses to replace a different `antness` entry. Global user configuration is never read
or changed. Codex reads a project `.codex/config.toml` only after you trust the project.

`validate` performs a real local MCP handshake, but only when the entry is exactly the one
Antness generates, so an edited entry cannot make validation run another command. Whether
the agent actually uses the tools in a live session, and whether the model provider runs,
are always `not_verified`: only you can establish those by running the agent.

Other agents read `AGENTS.md` directly; `GEMINI.md` and the Copilot pointer are managed by
`antness harness install --action preview|diff|update|uninstall`. See
[multi-harness support](multi-harness.md).

## 7. First engineering task

Tell Antness how your project is built or tested by adding the command you already use to
`.antness/project.json`:

```json
{
  "schema_version": 1,
  "project": {"name": "my-firmware"},
  "tracks": {
    "mcu": {
      "build": {"command": "west build -b <your-board> app", "validated_on": "host"},
      "test": {"command": "west twister -T tests -p native_sim", "validated_on": "simulator"}
    }
  },
  "evidence": {"directory": ".antness/results"}
}
```

Replace the commands with your own; Antness does not invent board names. Then:

```bash
antness --project ~/work/my-firmware test --track mcu
```

Example output; your duration and timestamps differ:

```text
ok: mcu test (simulator) in 4210 ms
Evidence: .antness/results/20261211T151718896493Z-mcu-test.json
Log: .antness/results/20261211T151718896493Z-mcu-test.log
```

`build` and `test` run only the command you configured, with its timeout and output
limits, and record where the result was produced (`host`, `simulator`, `target_build` or
`hardware`) exactly as you declared it. They never flash a device. Your agent can now
work through the same configured operations and the skills under `.ai/skills/`.

## 8. Inspect evidence

```bash
antness --project ~/work/my-firmware report
```

```text
ok: mcu test (simulator) — .antness/results/20261211T151718896493Z-mcu-test.json
```

Each run leaves a JSON evidence record and the full log under `.antness/results/`. The
record holds the command, working directory, start time, duration, exit code, status,
validation layer, risk classification, output truncation flags and the log path.
`antness --project ~/work/my-firmware project inspect` shows the configuration the run used.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `antness: command not found` after `uv tool install` | `~/.local/bin` is not on `PATH`; run `uv tool update-shell` and open a new shell. |
| `setup` reports `mcp=no` although you ran `uv sync --extra mcp` | You are using the `uv tool` install; reinstall it with `uv tool install --force '.[mcp,skills]'`. |
| `init` stops with a conflict | A file it would create already exists. Use `adopt` for existing projects. |
| `adopt --apply` refuses a modified file | You edited a managed file. Review it with `adopt --diff`; your edit is kept. |
| `harness configure` reports `conflict` | `.mcp.json` or `.codex/config.toml` already has a different `antness` entry. Remove or rename it yourself, then rerun. |
| `harness validate` shows `mcp_handshake not_run` | The entry is missing or edited; rerun `harness configure <client> --apply`. |
| Codex does not list Antness tools | Trust the project in Codex so it loads `.codex/config.toml`. |
| `doctor` exits with status 5 | Configuration is incomplete; follow the `NOT_CONFIGURED` items it prints. |
| `test` says "Antness will not guess a command" (exit 4) | No `test` command is configured for that track in `.antness/project.json`; add the one you already use. |

## Uninstall and rollback

Remove the files Antness manages from a project. Files you changed are kept:

```bash
antness --project ~/work/existing adopt --uninstall
```

Replaced or removed files are backed up under `.antness/backups/`. `.antness/project.json`
is never managed or removed; delete it yourself if you no longer want it. Remove the MCP
entry by deleting the `antness` key from `.mcp.json` or the `[mcp_servers.antness]`
table from `.codex/config.toml`; backups of earlier versions are under
`.antness/backups/harness-config/`.

Remove the SDK command itself:

```bash
uv tool uninstall antness-sdk
```

Project files and evidence remain in place after uninstalling the package.

## Next steps

- [AI-assisted implementation workflow](ai-assisted-workflow.md) for gated, evidence-backed
  agent changes.
- [Working with datasheets and hardware documentation](guides/datasheets-and-hardware-docs.md):
  index your manuals, SVD and device-tree files and search them from the CLI or an agent.
- [Skill index](skill-index.md), including how to add project-only skills.
- [Migration guide](MIGRATION.md) for projects set up with older Antness releases.

## What this does not do

It does not make an agent safe to point at production hardware. It removes a class of
failures: missing context, plausible-but-wrong embedded advice, unguarded destructive
commands. A human still decides what gets flashed.
