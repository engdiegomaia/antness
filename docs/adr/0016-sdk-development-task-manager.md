# ADR 0016: SDK development task manager

- Status: Accepted
- Date: 2026-12-04

## Context

The repository has a per-step implementation gate and machine-readable roadmap
manifests. It did not have an executable way to validate dependencies, identify ready
SDK tasks, or advance task lifecycle while preserving evidence. Runtime project gates
and SDK development status also need different owners and storage.

## Decision

Add a standard-library command-line manager for `.antness-development/`. It validates
versioned manifests and dependency DAGs, serializes concurrent updates, writes task
state atomically, and records lifecycle evidence. Validation and review stages require
explicit evidence; completion additionally requires a local commit reference and a
reviewed per-task implementation gate. The existing `scripts/implementation_gate.py`
remains the step-level evidence mechanism.

Runtime project gates under `.antness/` remain independent and are never accessed by
the SDK task manager. No new runtime package dependency is introduced.

## Consequences

- SDK task state is reviewable and survives agent or process restarts.
- Concurrent manager updates preserve independent task histories.
- The manager does not execute validation commands or prove that a Git commit exists;
  those remain explicit operator responsibilities.
- Locking coordinates manager clients only and cannot prevent out-of-band edits.
- Existing manifests are validated against their recorded status history, avoiding
  retroactive rewriting of completed task evidence.
