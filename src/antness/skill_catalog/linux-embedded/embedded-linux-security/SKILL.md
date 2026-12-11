---
name: embedded-linux-security
description: Use when designing or reviewing security for an embedded Linux product, including threat models, boot chains, secure boot, LUKS/dm-crypt, TPM2, image-based updates, USB/serial/CAN exposure, certificates, system hardening, supply-chain scanning, TrustZone, PAC, BTI, or MTE.
track: linux-embedded
---

# Embedded Linux Security

Treat security as a product lifecycle requirement. Define what must be protected, who can attack it, how long the product is supported, and how vulnerabilities and signing keys will be handled after shipment.

## Security workflow

1. **Define the product boundary.** List assets, users, physical access, network paths, external buses, debug interfaces, update routes, and data sensitivity.
2. **Set constraints and support policy.** Select hardware and an OS with required driver support, update lifetime, security fixes, and realistic recovery options. Record any regulatory or customer requirements.
3. **Reduce attack surface.** Remove unused packages, services, interfaces, privileges, and debug features. Separate service and user roles; do not rely on a hidden console as an access control.
4. **Build reproducibly and track inputs.** Version source, configuration, toolchain, packages, and image manifests. Scan components, triage findings against shipped versions and configuration, and retain evidence of remediation or accepted risk.
5. **Protect confidentiality and integrity.** Use encrypted storage for sensitive data, bind key release to a considered trust policy, and establish a verified boot and signed update chain appropriate to the board.
6. **Validate the deployed image.** Test physical interfaces, network services, privilege boundaries, recovery, rollback, key rotation, and failure cases on production-like hardware.
7. **Operate and improve.** Monitor advisories, identify affected components by manifest, publish controlled updates, and feed field findings into product and build changes.

## Core decisions

| Decision | Questions to resolve |
|---|---|
| Threat model | What data, credentials, service availability, and safety functions matter? Can an attacker access the device physically or only remotely? |
| Boot trust | Which immutable or protected component verifies each next stage? Where are verification keys stored and how are they rotated or revoked? |
| Storage encryption | What data needs confidentiality at rest? How is the key provisioned, released, recovered, rotated, and destroyed? |
| Update model | Are updates signed, atomic, recoverable, and protected against downgrade? What happens when power fails during update? |
| Interfaces | Which USB, UART, CAN, Ethernet, web, and local UI functions are required in production? What authentication and authorization apply? |
| Lifecycle | Who monitors vulnerabilities, builds fixes, signs releases, supports devices offline, and handles end-of-life? |

## References

- [Threat model and product lifecycle](references/threat-model-and-lifecycle.md) — asset inventory, hardware/OS selection, attack surface, and ongoing vulnerability response.
- [Build-chain security and hardening](references/build-chain-and-hardening.md) — manifests, scanning, package trust, privilege reduction, and security validation.
- [Encrypted storage and TPM](references/storage-encryption-and-tpm.md) — LUKS/dm-crypt, key handling, TPM-backed release, recovery, and performance tradeoffs.
- [Boot integrity and updates](references/boot-integrity-and-updates.md) — firmware trust, secure boot, image deployment, signing, rollback, and recovery.
- [Interfaces and communications](references/interfaces-and-communications.md) — physical buses, network services, certificates, firewall policy, and validation.
- [Armv8-A security mechanisms](references/armv8-security-mechanisms.md) — TrustZone, secure monitor transitions, PAN, PAC, BTI, and MTE.

## Review checklist

- [ ] Assets, trust boundaries, attacker access, and support lifetime are documented.
- [ ] Production image contains only required services, packages, accounts, and interfaces.
- [ ] The boot and update chain verifies authenticity and defines recovery and downgrade behavior.
- [ ] Encryption keys are not stored beside the ciphertext without a deliberate threat analysis.
- [ ] Vulnerability scans are tied to an image manifest and have an owner and response process.
- [ ] Debug access, credentials, certificates, and core/log data are controlled in production.
- [ ] Security checks cover physical access, network exposure, power loss, and field recovery.

## Sources

- *The Embedded Linux Security Handbook*, chapters 1–14.
- *Reverse Engineering Armv8-A Systems*, chapters 14–15.

The book examples span multiple Linux distributions, boot environments, and kernel generations. Verify commands, configuration names, cryptographic policy, and platform support against the product versions and current standards.
