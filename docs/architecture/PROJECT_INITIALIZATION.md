# Self-contained project initialization

An Antness SDK installed with `uv tool install .` can initialize any existing project
directory. It does not need the source checkout's `.ai/`, root `AGENTS.md`, root
`GEMINI.md`, or `.antness-development/` when the installed command is used.

Preview and apply with:

```bash
antness --project /path/to/project init --track mcu
antness --project /path/to/project init --track mcu --apply
```

Omit `--track` to use detected project markers. When no track markers exist, the generated
guidance includes both MCU and Embedded Linux instructions and labels the track as unknown.
Initialization never invents board, silicon, clock, memory, power, boot-chain, or recovery
facts.

The installed package generates these files from its own code:

- `.antness/project.json` — versioned project configuration.
- `AGENTS.md` — canonical project-specific agent guide, safety boundaries, context fields,
  engineering requirements, and validation reporting rules.
- `.ai/README.md`, `.ai/rules/shared/10-hardware-safety.md`, and selected `.ai/tracks/*`
  guidance — generated files for agents that support scoped instructions.
- `.ai/skills/README.md` — project-local instructions for adding optional skills.
- `GEMINI.md` and `.github/copilot-instructions.md` — short pointers to `AGENTS.md`.

All destination paths are created relative to the selected project directory using
descriptor-relative no-follow operations. Writes are exclusive. If any output already
exists, is a symlink, or cannot be safely created on the host, initialization reports a
conflict and rolls back files and directories created by that attempt. User files are not
overwritten. `init` without `--apply` reports the planned file list and performs no writes.

The SDK source repository retains its own development environment and qualification
records. They are not runtime inputs to the installed SDK's initialization or project
guidance generation.
