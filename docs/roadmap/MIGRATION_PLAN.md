# Migration plan

1. Keep `python3 antness.py` and current MCU tool entry points working while moving
   implementation into `src/antness`.
2. Introduce typed, versioned contracts and explicit adapters around existing results;
   do not silently change exit codes or operation semantics.
3. Route new CLI, Python, MCP, and workflow surfaces through one application service and
   policy path before advertising them as protected.
4. Keep `.ai/` canonical and preserve user-owned `AGENTS.md`, harness files, skills,
   project configuration, and toolchain pins during installation and upgrades.
5. Deprecate legacy entry points only after parity, migration documentation, and
   regression evidence exist.

No legacy implementation is removed by this plan alone.
