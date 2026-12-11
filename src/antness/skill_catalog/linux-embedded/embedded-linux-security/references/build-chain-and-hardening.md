# Build-Chain Security and System Hardening

## Contents
- [Control build inputs](#control-build-inputs)
- [Scan and triage](#scan-and-triage)
- [Reduce runtime privileges](#reduce-runtime-privileges)
- [Validate the image](#validate-the-image)

## Control build inputs

Use source control for application, configuration, and build recipes. Track the versions and provenance of compilers, packages, base images, and external sources. Retain a manifest for every release and make it possible to map a running device to the corresponding build. Protect credentials and signing keys outside ordinary source trees and CI logs.

Control update and package sources. Sign release artifacts or repositories with keys managed under an explicit rotation and revocation policy. Validate imported packages and build outputs before promotion. Separate development and release credentials; do not let a compromised build worker silently sign production releases.

## Scan and triage

Run static checks, dependency and vulnerability scans, configuration review, and network exposure tests as part of CI and release QA. A scanner finding is a lead: determine whether the affected component and code path are present, whether the configuration enables the issue, and whether a vendor fix exists. Record remediation, mitigation, or accepted risk with an owner and review date.

Use the image manifest to search advisories for exact shipped components. Monitor upstream, distribution, vendor, and relevant government or community advisories. Keep the scan database and policy version in the evidence because results change as advisories are updated.

## Reduce runtime privileges

Remove development packages, unused services, sample credentials, unnecessary network listeners, and tools not required in production. Run each daemon with the least privilege needed. Restrict root login and console access, review `sudo` policy, and separate service accounts. Protect local configuration and update controls from ordinary users.

Restrict USB, serial, CAN, and other exposed ports only according to actual product needs. Physical restrictions and software policy should support safe maintenance and recovery. Avoid broad administrator access for convenience; provide constrained service operations with auditing where appropriate.

## Validate the image

Test the built product, not just its source configuration: enumerate listening ports, inspect active services and accounts, exercise privilege boundaries, verify file permissions, attempt unauthorized update and rollback paths, and confirm logging does not expose secrets. Run the checks on the target class and representative production configuration.

Standards-based benchmarks and scanners can help make hardening repeatable, but profiles may not fit an embedded appliance. Document deviations and validate safety, functionality, and supportability. A benchmark pass is not proof that the threat model is covered.

## Sources

- *The Embedded Linux Security Handbook*, chapters 5, 10–11, 13–14.
