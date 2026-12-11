# Release readiness: Antness SDK 0.2.0 Engineering Alpha candidate

**Verdict: not ready to release as 0.2.0.** This is a **limited pre-release candidate**.
The package version stays `0.1.0`, and no tag, release or publication was created. Version
assignment and publication are maintainer decisions, made after the open gates below are
closed or explicitly waived.

Assessed on 2026-12-11 against the `feat/daily-engineering-experience` branch at commit
`0c02f90`. Everything below was run on the development host: Linux, CPython 3.12. The
only exception is QEMU, which ran as a simulator.

## Candidate artifacts (built locally, not published)

| Artifact | SHA-256 |
|---|---|
| `antness_sdk-0.1.0-py3-none-any.whl` | `e8d28e33343fbc593073185257878d401de7d8cfeccc344ee528f7d8235e9fc7` |
| `antness-sdk-0.1.0.tar.gz` | `1137303bdc803ab8b6d5da24db9dab24ce8dc747e1c155265a8955636e30d82c` |

Built with `uv build`. The artifacts carry version `0.1.0` because the version is not yet
assigned. Rebuild them after any version change; these digests describe this assessment
only.

## Evidence

| Deliverable | Result | Where |
|---|---|---|
| Source distribution and wheel | Built. Wheel 343 files, sdist 575 files. Metadata: `Requires-Python >=3.12`, `POSIX :: Linux`, MIT, extras `mcp`, `skills`, `torizon` | this report |
| Distribution contents | Inspected. All new application modules present; no `.antness-development`, `local.json`, keys, `.env`, SQLite state or bytecode | this report |
| Installation from the built wheel | Clean venv, offline, `[mcp,skills]`. `--version`, `capabilities`, `skill list`, `simulate list`/`run` and the MCP import all passed. `scripts/installation_acceptance.py --offline` passed | host |
| Test suite | 1281 passed, 1 skipped. ruff and mypy clean | host |
| Generated references | CLI, MCP, configuration and feature matrix are current; drift is checked in CI | [reference](../reference/) |
| Documentation gate | `scripts/check_docs.py --execute-safe`: 0 findings. The Jekyll build runs only in the Pages workflow; there is no local Ruby toolchain | host |
| Changelog and release notes | [CHANGELOG.md](../../CHANGELOG.md), section `Unreleased` | — |
| Feature matrix | [FEATURE_MATRIX.md](../reference/FEATURE_MATRIX.md): 0 qualified features | — |
| Compatibility matrix | [PLATFORM_SUPPORT.md](../reference/PLATFORM_SUPPORT.md): Linux / CPython 3.12 only | — |
| SBOM | Process in [SUPPLY_CHAIN.md](../security/SUPPLY_CHAIN.md). The committed SPDX describes 0.1.0, and the locked dependency set is unchanged (`uv lock --check`) | — |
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
6. **Incomplete scope:** DEX-39/40 are blocked, and DEX-42 (navigation and search)
   depends on the site migration proposed in ADR 0029 (DEX-41), which has not started.
   DEX-46: 6 of the 15 tutorials were executed on the host; 7 are awaiting hardware,
   toolchains or live agents. Renode is partial (DEX-38). Doctor's use of profiles
   (DEX-09) was completed after this assessment.

An *Engineering Alpha* label is appropriate once gates 3–5 pass. Gates 1–2 can then be
listed as known limitations, and `0.2.0a1` (or `0.2.0`) assigned by the maintainer.
