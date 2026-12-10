# Safety and Evidence

Antness prompts are not an authorization boundary. Follow the target project's
`AGENTS.md` and the shared [hardware safety rule](https://github.com/engdiegomaia/antness/blob/main/.ai/rules/shared/10-hardware-safety.md).
Irreversible writes require explicit, per-command approval naming the target and recovery
path.

Always label evidence:

- `host`: workstation behavior; name synthetic fixtures and mocks.
- `simulator`: simulator/model, profile, artifact digest, and scenario.
- `HIL`: bench identity, controller/instrument versions, test setup, and observations.
- `hardware`: exact physical target/revision, toolchain, image/artifact digest, procedure,
  recovery path, and observed behavior.

A passing host test does not prove target behavior. Simulator initialization does not prove
peripheral operation. Provider output does not prove a hardware operation occurred.
Evidence supports only the exact claim and environment it records.

