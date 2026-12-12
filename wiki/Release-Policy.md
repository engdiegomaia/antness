# Release Policy

Current package `0.2.0a1` is an **Engineering Alpha pre-release** validated on the Linux
host only, not a qualified 1.0 release. The proposed progression is:

| Version | Label | Expected gate |
|---|---|---|
| 0.1.0 | Implementation Preview | Previous limited host evidence |
| 0.2.0a1 | Engineering Alpha pre-release | Current: host evidence; release gate open |
| 0.2.0 | Qualified Alpha | Technical review and platform compatibility |
| 0.3.0 | Hardware-Validated Alpha | Real agent plus hardware/simulator/HIL qualification |
| 0.5.0 | Public Beta | External and Micron project use with feedback |
| 0.9.0 | Release Candidate | Stable public contracts and release checks |
| 1.0.0 | Stable Release | All QAL gates pass and publication is explicitly authorized |

Targets do not change `pyproject.toml` automatically. Before general release, resolve
license `NOASSERTION` entries, validate supported platforms and Python versions, complete
live-agent and target evidence, scan distribution artifacts, verify remote CI and
protected publisher/signing/provenance settings, and test installation from a clean
environment.

Never publish solely because a workflow is green. The release owner must explicitly
authorize the exact version and artifact digests.
