# SDK Development Management

`scripts/development_manager.py` manages Antness SDK roadmap tasks recorded in
`.antness-development/`. This is development history for the SDK repository. It is
separate from a project runtime's `.antness/implementation.json` workflow gate.

The manager validates the versioned roadmap, task, and dependency manifests; checks for
unknown tasks, dependency mismatches, cycles, invalid statuses, and incomplete evidence;
and reports tasks whose prerequisites are complete. Task updates reload the manifest
under an exclusive lock and replace `tasks.json` atomically, so concurrent independent
task updates do not overwrite each other's evidence.

## Commands

```bash
python3 scripts/development_manager.py validate
python3 scripts/development_manager.py list --ready
python3 scripts/development_manager.py advance CORE-10 --to READY --evidence "CORE-09 is complete"
python3 scripts/development_manager.py advance CORE-10 --to IN_PROGRESS --evidence "Work started"
python3 scripts/development_manager.py advance CORE-10 --to IMPLEMENTED --evidence "Changes are implemented"
python3 scripts/development_manager.py advance CORE-10 --to VALIDATED \
  --command "uv run --offline --locked pytest -q tests" --evidence "Tests passed"
python3 scripts/development_manager.py advance CORE-10 --to REVIEWED \
  --reviewer "python-reviewer-agent" --evidence "Independent review passed"
python3 scripts/development_manager.py advance CORE-10 --to COMPLETED \
  --commit 0123456789abcdef --evidence "Milestone commit recorded"
```

Each lifecycle transition is sequential. `READY` requires all declared dependencies to
be completed. `VALIDATED` records a command and result; `REVIEWED` requires a printable
reviewer identity (1 to 128 characters) and stores it on a distinct review evidence record.
Implementation evidence remains separate and does not carry reviewer identity. Legacy
review records without an identity remain readable, while new review transitions require
one; new tasks carry `reviewer_identity_required` so manifest validation enforces it.
Reviewer identity is caller-reported and is not authenticated by the manager. `COMPLETED`
requires a local commit reference and a separate implementation gate
whose steps have all reached `reviewed`. The manager records evidence and does not
execute the named validation command or verify that a supplied commit exists; the
operator must run checks and inspect Git before recording those claims.

Use `hold` to record `BLOCKED`, `FAILED`, `AWAITING_APPROVAL`, or `DEFERRED`; `resume`
returns to the recorded lifecycle state (or `BACKLOG` if dependencies have changed).
These transitions preserve their own status history and evidence.

The SDK development gate is stored in
`.antness-development/<task>-implementation-gate.json`; existing naming variants are
accepted for compatibility. Runtime gates remain under project `.antness/` and are
never read or modified by this manager. The `.tasks.lock` file is a local coordination
artifact and should not be committed.

## Recovery and limitations

`tasks.json` is the source of task lifecycle truth, while actual Git, filesystem
contents, and validation results remain authoritative evidence. After interruption,
run `validate`, inspect the worktree and relevant task gate, then record only transitions
supported by that evidence. The lock coordinates cooperating manager processes on
Windows and POSIX; it is not a security boundary against arbitrary editors or processes.
