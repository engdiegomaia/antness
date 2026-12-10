# Release Policy

The package version is `0.1.0` and has a **limited Implementation Preview** status.
Implementation completion and passing host tests do not establish general support or
release readiness.

| Version | Label | Gate |
|---|---|---|
| 0.1.0 | Implementation Preview | Current limited host evidence |
| 0.2.0 | Qualified Alpha | Technical audit and platform qualification |
| 0.3.0 | Hardware-Validated Alpha | Real agent plus hardware/simulator/HIL checks |
| 0.5.0 | Public Beta | External/Micron project use and feedback |
| 0.9.0 | Release Candidate | Stable public contracts and release checks |
| 1.0.0 | Stable Release | All QAL gates and explicit publication approval |

These are proposed version targets. They do not change package metadata automatically.

Before a general release, resolve the license `NOASSERTION` entries, validate the
platform/Python matrix, complete live-agent and target evidence, scan source and
distribution artifacts, verify remote CI and protected publisher/signature settings,
and verify installation from a clean environment. Publish only after explicit release
owner authorization.

See [Phase 09 qualification](../qualification/QUALIFICATION_PLAN.md) and
[current release-readiness findings](../release-readiness.md).
