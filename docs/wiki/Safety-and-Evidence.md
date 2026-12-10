# Safety and Evidence

## Safety boundary

Software prompts are not an authorization boundary. Follow the target project's
`AGENTS.md` and Antness hardware safety rules. Flash, erase, fuse, bootloader environment,
secure-boot, deployment, and other irreversible target operations require explicit
per-command approval that names the target and recovery path.

Do not paste credentials or private material into qualification reports. Keep raw secret
scanner output private and report sanitized summaries.

## Evidence labels

Always state where the result was obtained:

- `host`: workstation behavior, including synthetic fixtures and mocks when named.
- `simulator`: named simulator/model, profile, guest artifact digest, and scenario.
- `HIL`: named bench, controller/instrument versions, test setup, and observations.
- `hardware`: exact physical target identity/revision, toolchain, image/artifact digest,
  procedure, recovery path, and observed behavior.

Evidence proves only what the observation supports. A model initialization does not prove
peripheral behavior; a passing host test does not prove target operation; provider output
does not prove that a hardware action occurred.

See the [safety model](../architecture/SAFETY_MODEL.md),
[risk policy](../architecture/RISK_POLICY.md),
[threat model](../architecture/THREAT_MODEL.md), and
[reporting guide](../qualification/REPORTING_GUIDE.md).
