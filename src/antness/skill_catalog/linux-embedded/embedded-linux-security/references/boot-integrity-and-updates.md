# Boot Integrity and Secure Updates

## Contents
- [Map the boot chain](#map-the-boot-chain)
- [Establish boot verification](#establish-boot-verification)
- [Choose an update model](#choose-an-update-model)
- [Test rollback and recovery](#test-rollback-and-recovery)

## Map the boot chain

Document every stage from reset through firmware, bootloader, kernel, device tree, initramfs or root filesystem, and application. Identify which stage is immutable or protected, which key verifies the next stage, and how update authority is restricted. Secure boot is a chain of verification decisions, not a single BIOS switch.

Review firmware configuration and boot media access. Consider recovery modes, removable media, debug interfaces, unsigned fallback images, and how firmware updates are authorized. Protect manufacturing and field-service steps that enroll or replace trust anchors.

## Establish boot verification

Use platform-supported verification to authenticate each boot artifact before execution. Confirm where trust anchors reside, who can change them, how keys are revoked, and what happens when a signature or measurement check fails. Secure Boot implementations differ by firmware, bootloader, SoC, and distribution; verify the complete chain on the actual board.

Integrity measurement and authorization are related but distinct. A measured boot record can report what ran; it does not necessarily block untrusted code. A TPM can store or evaluate state but only within a correctly provisioned policy.

## Choose an update model

Choose a package-based or image-based update design based on product needs. Image-based systems can make deployments more atomic and support rollback, but require storage, bootloader integration, update infrastructure, and policy for persistent data. Package updates offer flexibility but need dependency and partial-failure handling.

Authenticate updates before installation. Protect signing keys, separate build and signing roles, and make the device reject unauthorized artifacts. Define version policy so rollback cannot restore a vulnerable image unless an authorized recovery procedure permits it. Keep persistent data migrations compatible with rollback or provide a recovery plan.

## Test rollback and recovery

Test power loss at each update phase, invalid signatures, corrupted storage, exhausted space, failed boot, interrupted key rotation, and recovery media. Ensure a failed update cannot leave a device in an unauthenticated fallback state. Exercise both online and offline update routes, and verify the device reports the installed version and integrity state.

## Sources

- *The Embedded Linux Security Handbook*, chapters 8–9.
