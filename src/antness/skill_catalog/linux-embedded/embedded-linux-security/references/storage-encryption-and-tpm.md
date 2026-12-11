# Storage Encryption and TPM

## Contents
- [Decide what to encrypt](#decide-what-to-encrypt)
- [LUKS and dm-crypt design](#luks-and-dm-crypt-design)
- [TPM-backed key release](#tpm-backed-key-release)
- [Recovery and operations](#recovery-and-operations)

## Decide what to encrypt

Identify data that needs protection when storage is removed, copied, or accessed after device loss. Encryption at rest does not protect data while the system is running or defend against a compromised privileged process. Decide which partitions or volumes require encryption and how boot, logs, updates, and recovery behave when storage cannot be unlocked.

Hardware-assisted and software encryption have different performance, integration, and assurance tradeoffs. Measure on the actual SoC and storage device. Keep cryptographic policy aligned with current organizational and product requirements.

## LUKS and dm-crypt design

LUKS provides a managed volume format and keyslot mechanism over Linux's dm-crypt device mapper. Design key provisioning before deployment: interactive passphrase, protected key service, TPM-bound secret, or another suitable approach. A key file stored in plaintext on the same removable medium as the encrypted volume provides little protection against physical theft.

Plan multiple authorized recovery paths without creating an untracked universal key. Test unlock, key rotation, backup, restore, and loss scenarios. Protect LUKS metadata and key backups; an encrypted volume that cannot be recovered after a routine failure can become a product availability defect.

## TPM-backed key release

A TPM can protect key material and bind use to platform state or authorization policy. It does not by itself ensure that the boot chain is trustworthy. Decide what measurements or state should authorize release, how firmware updates affect that policy, and how service and recovery work after motherboard replacement or TPM reset.

Distinguish discrete, firmware, and integrated TPM implementations and verify what the board actually exposes. Check the running kernel and userspace support and test provisioning on the final hardware. Never copy a lab passphrase into production scripts or bake a fleet-wide secret into an image.

## Recovery and operations

Document enrollment, key rotation, lost-device response, secure erase, TPM reset, and authorized service procedures. A recovery key is a high-value secret: restrict access, audit retrieval, and test that it works before a field incident. Consider what encrypted data remains exposed while unlocked and how crash dumps, swap, and logs are handled.

## Sources

- *The Embedded Linux Security Handbook*, chapters 6–7.
