# DEX blockers

Blockers for the Daily Engineering Experience workstream. A blocker is recorded here when
a task cannot be completed with the evidence available on a development host. Items that
are merely "not started yet" are not blockers; see
[DEX_STATUS.md](DEX_STATUS.md).

## Open

| ID | Blocked task(s) | Nature | What would unblock it |
|---|---|---|---|
| DEXB-01 | DEX-30 | Requires a physical Verdin module and explicit operator authorization. Mocked SSH responses must never satisfy it. The operator procedure is in [VERDIN_PHYSICAL_PILOT.md](../qualification/VERDIN_PHYSICAL_PILOT.md); DEX-21–29 remain host-validated only until it runs. | An authorized bench session with the target identity, exact commands, and observed results recorded. |
| DEXB-02 | DEX-39 (pilot only), DEX-40 (runs only) | The mixed-system workflow and the benchmark framework are implemented and host-validated. The SoftPLC pilot needs its hardware (Verdin i.MX95, ESP32, HMI, HIL bench). Comparative benchmark runs need an operator, the agents under test, and authorized model usage; the hardware scenarios also need their benches. | An authorized pilot window with the bench's abort and recovery procedures declared; authorization for paid model runs and an operator to run at least 5 trials per arm. |
| DEXB-03 | DEX-50 (DEX-11 partially) | `scripts/installation_acceptance.py` now installs into fresh virtual environments outside the checkout, but on the development host with its system Python. A clean operating-system image has not been used. | A clean host or container that installs only from the published instructions and runs the acceptance suite. |
| DEXB-04 | DEX-10 (qualification only) | A live Claude Code and Codex integration cannot be qualified from host unit tests. Implementation can proceed; qualification cannot. | A real agent session, recorded as a reviewed qualification record. |
| DEXB-05 | DEX-41, DEX-42 (qualification only) | Published-documentation behavior depends on GitHub Pages being enabled and the branch merged. | Pages enabled for Actions and a merge to the default branch. |
| DEXB-06 | Lifecycle closure of DEX-01–DEX-12 | Implementation and host validation are complete, but tasks cannot be marked REVIEWED or COMPLETED without an independent reviewer. Self-review is not recorded as independent review. A task whose dependency is not COMPLETED cannot be moved to READY in the maintainer task manager. | An independent review of the Wave 1–2 commits, recorded with the reviewer identity. |
| DEXB-07 | DEX-41 migration, DEX-42 | The proposed MkDocs Material migration ([ADR 0029](../adr/0029-documentation-platform.md)) needs `mkdocs-material` added to the lock and a local `mkdocs build --strict`. The package was not in the offline cache, and DEX-42 navigation and search depend on that platform. | Maintainer acceptance of ADR 0029 and permission to add a locked `docs` dependency group (network access to fetch it). |

## Resolved

None yet.

## Not blockers

- Missing optional toolchains (BitBake, OpenOCD, west, a coding agent) on a development
  host. These are reported as `dependency_missing` by capability discovery and as
  `NOT_CONFIGURED` or `NOT_APPLICABLE` by `antness doctor`, resolved against the active
  project's tracks.
- The absence of network access. No DEX Batch 01 capability requires it.
