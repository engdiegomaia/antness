# Implementation plan

## Current baseline

The repository is a Python CLI and embedded-agent environment with an existing
`antness.py`, shared runtime, MCU build/probe/serial/flow tools, an installer, project
templates, offline evaluations, and a local implementation gate. The migration will
preserve those interfaces and move capabilities behind package-level services in
reviewable vertical slices.

## Execution order

1. Foundation: branding source-of-truth, package boundary, CLI compatibility, and safe
   installation.
2. Runtime: contracts, controlled process execution, configuration provenance, policy,
   approvals, and evidence persistence.
3. Engineering backends: migrate existing MCU tools, then add explicitly supported Linux
   operations.
4. Optional agent protocols and providers, each behind the shared runtime.
5. Local technical context, workflow persistence, simulation, and release readiness.

Within a phase, task dependencies are machine-readable in
`.antness-development/dependencies.json`. Tasks remain pending when tools, credentials,
hardware, or trustworthy validation environments are unavailable.

## Validation policy

Use the narrowest host checks for each change, then relevant repository regression checks.
Keep host, mock, simulator, and hardware evidence distinct. Hardware tests are opt-in and
must identify the target. Do not execute a hardware write as part of SDK development
without per-command authorization under the repository safety rules.
