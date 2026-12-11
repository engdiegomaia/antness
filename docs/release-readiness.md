# Antness SDK release readiness

> This is the 0.1.0 assessment. For the 0.2.0 Engineering Alpha candidate see
> [roadmap/RELEASE_READINESS.md](roadmap/RELEASE_READINESS.md).

Status recorded on 2026-12-10 from local host evidence. This is a limited
release-candidate assessment; it is not approval to publish or a claim of full
platform, security, or hardware validation.

## Verified locally

- Linux / CPython 3.12.3: `uv run --locked pytest -q` passed with 1,031 tests
  and 61 subtests.
- `./scripts/validate.sh` passed, including runtime unit tests and offline
  evaluation checks. It reported that `GEMINI.md` and
  `.github/copilot-instructions.md` are older than `AGENTS.md`; neither pointer
  was regenerated because this task did not change `AGENTS.md`.
- `uv run --offline --locked mypy src/antness` passed for 91 source files.
- `uv run --offline --locked ruff check src tests` passed.
- `uv lock --offline --check`, `python3 scripts/development_manager.py
  validate`, and `git diff --check` passed.
- REL-07 built and inspected the source distribution and wheel offline,
  including rebuilding the wheel from the source distribution and comparing
  package metadata and required package contents. The artifacts were not
  published.
- REL-06 was rescanned with Trivy 0.76.1 on 2026-12-10 using vulnerability
  database `UpdatedAt=2026-12-10T13:11:34Z` and
  `NextUpdate=2026-12-11T13:11:34Z`. The locked runtime and optional dependency
  scan reported zero vulnerabilities, secrets, and license entries. The raw
  report was kept outside the repository.
- No target, simulator, physical hardware, remote host, or GitHub Actions
  workflow was used.

## Findings and limits

- The SPDX dependency inventory still uses `NOASSERTION` for declared and
  concluded package licenses. Trivy's zero license entries do not establish
  license compliance. Upstream license verification and policy approval remain
  required.
- The Trivy scan covers locked runtime and optional Python dependencies only.
  It does not cover development tools, operating-system packages, built
  artifacts, containers, Git history, or deployed firmware.
- Native Windows, WSL, macOS, Python 3.9 runtime, and GitHub-hosted workflow
  execution remain unvalidated. REL-02 records the current host-specific
  limitations in [platform support](reference/PLATFORM_SUPPORT.md).
- `ruff check src tests scripts` reports existing findings in unmodified
  `scripts/implementation_gate.py` and `scripts/lib/gen_project_config.py`.
  The repository-wide format check also reports 98 files needing formatting;
  formatting the touched files would rewrite unrelated legacy sections. The
  focused `src tests` Ruff lint check passes.
- The PyPI workflow is manual and guarded by a protected `pypi` environment,
  but it has not run. GitHub environment and trusted-publisher configuration
  have not been verified from a live workflow.

## REL-10 candidate status

**Limited candidate status — current package 0.1.0; not an SDK 1.0 release
candidate.** The source distribution and wheel were verified on Linux /
CPython 3.12.3, and the regression checks listed above passed. The evidence
supports only that host and package version.

Release blockers:

- Verify upstream package license metadata and approve the license policy;
  SPDX license fields remain `NOASSERTION`.
- Complete and record supported-platform validation for native Windows, WSL,
  macOS, and Python 3.9.
- Configure and exercise the protected GitHub Actions / PyPI trusted-publisher
  workflow, then retain its successful run evidence.
- Extend supply-chain coverage to the release artifacts and other excluded
  inputs before claiming complete security clearance.

No package was uploaded and no remote workflow was dispatched. The status is
documented locally; it does not authorize publication.
