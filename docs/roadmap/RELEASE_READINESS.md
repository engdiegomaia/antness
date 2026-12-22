# Release readiness: Antness SDK 0.2.0 Engineering Alpha candidate

**Verdict: not ready to release as 0.2.0.** The maintainer assigned the pre-release
version **`0.2.0a1`** on 2026-12-11. No tag, GitHub release or publication was created. The
final `0.2.0` and any publication remain maintainer decisions, made after the open gates
below are closed or explicitly waived.

Historical assessment recorded on 2026-12-11 against the
`feat/daily-engineering-experience` branch at commit `0c02f90`. It is not a fresh release
gate assessment for the current repository snapshot, `main` at `29a08bc` (2026-12-12).
Everything in the historical assessment below was run on Linux / CPython 3.12; the only
exception is QEMU, which ran as a simulator. The implementation status is summarized in
the current [roadmap status](STATUS.md); release blockers below remain open until replaced
by newer evidence.

## Follow-up verification on the current local snapshot

On a worktree based on `main@29a08bc`, Linux / CPython 3.12.12 verification reported
1,298 pytest passes, 1 failure, 18 skips, and 72 subtests. The failure is the sealed
artifact approval test, because this runtime does not expose `os.memfd_create`. Ruff,
mypy (143 source files), and the documentation gate passed. This evidence is host-only and
does not clear the historical release blockers or qualify any feature.

## Candidate artifacts (built locally, not published)

`uv build` produces `antness_sdk-0.2.0a1-py3-none-any.whl` and `antness-sdk-0.2.0a1.tar.gz`.
Both were built on the host on 2026-12-11 and their metadata reads `Version: 0.2.0a1`.
Nothing was uploaded.

No digests are recorded here, because they would not hold:

- **Plain builds are not byte-reproducible.** Two builds of the same commit had identical
  file contents but different archive timestamps, so their SHA-256 values differed.
- **The wheel is reproducible with a fixed timestamp.** With
  `SOURCE_DATE_EPOCH=$(git log -1 --format=%ct) uv build`, two wheel builds matched
  byte for byte.
- **The source distribution is not**, even with `SOURCE_DATE_EPOCH`: its digest still
  changed between builds.

A release must therefore hash the exact files it publishes, built from the tagged commit.
The digests listed for the 0.1.0 assessment described that build only.

## Evidence

| Deliverable | Result | Where |
|---|---|---|
| Source distribution and wheel | Built. Wheel 343 files, sdist 575 files. Metadata: `Requires-Python >=3.12`, `POSIX :: Linux`, MIT, extras `mcp`, `skills`, `torizon` | this report |
| Distribution contents | Inspected. All new application modules present; no `.antness-development`, `local.json`, keys, `.env`, SQLite state or bytecode | this report |
| Installation from the built wheel | Clean venv, offline, `[mcp,skills]`. `--version`, `capabilities`, `skill list`, `simulate list`/`run` and the MCP import all passed. `scripts/installation_acceptance.py --offline` passed | host |
| Test suite | 1281 passed, 1 skipped. ruff and mypy clean | host |
| Generated references | CLI, MCP, configuration and feature matrix are current; drift is checked in CI | [reference](../reference/) |
| Documentation gate | `scripts/check_docs.py --execute-safe`: 0 findings. The Jekyll build runs only in the Pages workflow; there is no local Ruby toolchain | host |
| Changelog and release notes | [CHANGELOG.md](../../CHANGELOG.md), section `0.2.0a1` | — |
| Feature matrix | [FEATURE_MATRIX.md](../reference/FEATURE_MATRIX.md): 0 qualified features | — |
| Compatibility matrix | [PLATFORM_SUPPORT.md](../reference/PLATFORM_SUPPORT.md): Linux / CPython 3.12 only | — |
| SBOM | Process in [SUPPLY_CHAIN.md](../security/SUPPLY_CHAIN.md). The committed SPDX still describes 0.1.0 and must be regenerated for a release; the locked dependency set is unchanged (`uv lock --check`) | — |
| Dependency audit | Trivy 0.76.1 on the repository: 0 vulnerabilities, 0 secrets. Vulnerability database updated `2026-12-11T19:05:46Z`, next update `2026-12-12T19:05:46Z` | host |
| Source scan | Included in the repository scan above | host |
| Artifact scan | Trivy on the extracted wheel and sdist: 0 vulnerabilities, 0 secrets | host |
| License verification | All 30 installed runtime and optional distributions declare permissive licenses ([inventory](../security/DEPENDENCY_LICENSES.md)). This is from package metadata, not legal review | host |
| Migration guide | [MIGRATION.md §6](../MIGRATION.md#6-upgrading-from-010-to-the-020-candidate). No configuration migration is required | — |

Raw Trivy reports were not committed, because secret results can contain matched text.

## Blockers carried from 0.1.0

| Blocker | Status |
|---|---|
| Native Windows and WSL installer validation | Open: no Windows or WSL host available |
| macOS validation | Open: no macOS host available |
| Legacy Python runtime validation | Not a gate for the SDK, which requires Python 3.12 or newer. Legacy standalone entry points keep their separate grammar check |
| Dependency license verification / NOASSERTION | Partly resolved: the metadata inventory is complete and permissive. The SPDX file still says `NOASSERTION` until a license policy is approved and the SPDX is regenerated |
| Protected publication workflow | Unchanged and not exercised: `release.yml` requires a tag, environment protections and trusted publishing. No release was attempted |
| Expanded security scanning | Repository and built artifacts are now scanned. Git history, OS packages, containers and target images are not |

## Open gates for an Engineering Alpha release

1. **Physical validation (DEXB-01, DEXB-02):** no hardware run has been recorded. The
   Verdin SSH pilot needs an operator, and SoftPLC needs bench hardware.
2. **Live agent qualification (DEXB-04):** no recorded Claude Code or Codex session using
   the MCP tools.
3. **Independent review (DEXB-06):** the DEX work was self-reviewed only.
4. **Clean-host install (DEXB-03):** the acceptance suite ran on the development host, not
   on a clean OS image.
5. **Remote CI:** the new CI steps have not run on GitHub, because the branch is not
   pushed.
6. **Incomplete scope:** DEX-39's mixed-system workflow is host-validated, but the SoftPLC
   pilot on real hardware is pending; DEX-40's benchmark framework exists but no comparative
   run has been performed; and DEX-42 (navigation and search)
   depends on the site migration proposed in ADR 0029 (DEX-41), which has not started.
   DEX-46: 6 of the 15 tutorials were executed on the host; 7 are awaiting hardware,
   toolchains or live agents. Renode is partial (DEX-38). Doctor's use of profiles
   (DEX-09) was completed after this assessment.

An *Engineering Alpha* label is appropriate once gates 3–5 pass. Gates 1–2 can then be
listed as known limitations, and `0.2.0a1` (or `0.2.0`) assigned by the maintainer.
