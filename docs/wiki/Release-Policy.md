# Release Policy

The package version is `0.2.0a1`, an **Engineering Alpha pre-release** validated on the
Linux host only.
Implementation completion and passing host tests do not establish general support or
release readiness.

| Version | Label | Gate |
|---|---|---|
| 0.1.0 | Implementation Preview | Previous limited host evidence |
| 0.2.0a1 | Engineering Alpha pre-release | Current: host evidence; release gate open |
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

See the [0.2.0 candidate readiness report](../roadmap/RELEASE_READINESS.md) and the
[feature matrix](../reference/FEATURE_MATRIX.md).
