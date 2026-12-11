# DEX implementation plan

Ordering and dependencies for the 50 Daily Engineering Experience tasks described in
[DEX_ROADMAP.md](DEX_ROADMAP.md). Independent tasks are not forced into sequence.

## Waves

| Wave | Tasks | Rationale |
|---|---|---|
| 1 — Integration foundations | DEX-01, DEX-02, DEX-03, DEX-04, DEX-06, initial DEX-12 corrections | Remove duplicated execution paths and make availability honest before anything is built on top |
| 2 — Developer onboarding | DEX-07, DEX-08, DEX-09, DEX-05, DEX-10, DEX-11, remaining DEX-12 | Adopt existing projects, select a profile, connect an agent |
| 3 — Operational knowledge | DEX-13 … DEX-20 | Index and retrieve project documentation with provenance |
| 4 — Embedded Linux engineering | DEX-21 … DEX-29; DEX-30 only with authorized hardware | Target diagnostics on top of a single authorization boundary |
| 5 — Automation | DEX-31 … DEX-38; DEX-39 and DEX-40 when prerequisites exist | Workflows and unified evidence |
| 6 — Documentation and release | DEX-41 … DEX-50 | Generated references and release preparation |

## Dependency graph

Edges read "depends on".

```text
DEX-01 ──┬─> DEX-02 ──┬─> DEX-21 ─> DEX-23 ─┬─> DEX-24
         │            │                     ├─> DEX-25
         │            ├─> DEX-31 ─> DEX-32  ├─> DEX-26
         │            ├─> DEX-33 ─> DEX-34  ├─> DEX-28
         │            └─> DEX-36            ├─> DEX-29 ─> DEX-30
         ├─> DEX-10                         └─> DEX-35 ─┬─> DEX-39
         ├─> DEX-18                                     └─> DEX-40
         └─> DEX-44

DEX-03 ──┬─> DEX-04 ──┬─> DEX-06 ─> DEX-05
         │            ├─> DEX-12
         │            ├─> DEX-19
         │            ├─> DEX-43
         │            ├─> DEX-45
         │            └─> DEX-48
         ├─> DEX-07 ──┬─> DEX-08 ─> DEX-10 ─> DEX-11
         │            └─> DEX-09 ─┬─> DEX-19
         │                        └─> DEX-22 ─┬─> DEX-23
         │                                    └─> DEX-27
         └─> DEX-13 ──┬─> DEX-14 ─┬─> DEX-17 ─> DEX-20
                      │           ├─> DEX-18
                      │           └─> DEX-20
                      ├─> DEX-15 ─> DEX-19
                      └─> DEX-16

DEX-33 ─> DEX-37
DEX-31 ─> DEX-38
DEX-41 ─> DEX-42
DEX-43, DEX-44, DEX-45 ─> DEX-47 ─┬─> DEX-48
                                  └─> DEX-49
DEX-11, DEX-48, DEX-49 ─> DEX-50
```

`DEX-05` additionally depends on `DEX-06`, because setup reuses the doctor checks rather
than re-deriving environment state. `DEX-29` additionally depends on `DEX-02`, because a
diagnostic report is an evidence artifact.

## Decisions recorded for this workstream

- **Canonical skills catalog.** The packaged `src/antness/skill_catalog/` (with its
  `index.json`, installed by `antness init`) is the canonical catalog. Earlier wording
  that treated a repository-local `.ai/` directory as canonical is superseded: `.ai/` is
  not distributed with the SDK package.
- **Task tracking.** DEX tasks are registered in the existing maintainer development
  manager alongside the `FND/CORE/EMB/AGT/CTX/WF/HIL/REL/QAL` tasks. No second tracker
  was introduced. Those manifests are maintainer-local and are not published here; this
  `docs/roadmap/DEX_*.md` set is the public view.
- **Implementation versus qualification.** Every task carries an
  `implementation_status` and a `qualification_status` that move independently.

## Per-task execution loop

1. Reconcile the recorded task state against the actual repository.
2. Write the failing test first.
3. Implement the smallest coherent slice.
4. Run `uv run pytest -q`, `uv run ruff check src tests`, `uv run mypy src/antness`.
5. Review the diff and the security boundary it touches.
6. Update the user documentation that the slice makes true or false.
7. Record evidence, stating the layer it came from (host, simulator, or hardware).
8. Commit.
