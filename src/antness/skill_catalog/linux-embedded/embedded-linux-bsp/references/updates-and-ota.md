Designing robust, fail-safe, secure software updates for embedded Linux devices, local or over the air.

## Contents

- [Update styles](#update-styles)
- [What gets updated](#what-gets-updated)
- [Requirements](#requirements)
- [Atomicity strategies](#atomicity-strategies)
- [Detecting a bad update and rolling back](#detecting-a-bad-update-and-rolling-back)
- [Securing updates](#securing-updates)
- [Tools](#tools)
- [OTA architecture](#ota-architecture)
- [Mender example flow](#mender-example-flow)
- [Design checklist](#design-checklist)
- [Pitfalls](#pitfalls)

## Update styles

| Style | Who acts |
|---|---|
| Local | A technician applies the update from a portable medium |
| Remote | Started locally, downloaded from a server |
| OTA | Pushed and managed entirely remotely, no one at the device |

Plan updates from the start of a project. Retrofitting them late is a common and expensive mistake.

## What gets updated

| Component | Notes |
|---|---|
| Bootloader | Usually left alone; there is typically only one copy, so a power cut mid-update can brick the device |
| Kernel, device tree, modules | Kernel and DTB may live in a boot partition or in the rootfs if the bootloader reads that filesystem. Keep two copies if you update them |
| Root filesystem | RAM disk, read-only compressed (SquashFS), or a writable flash filesystem |
| Applications | Often in a separate filesystem so system and (often proprietary) application updates stay independent |
| Device data | Config, logs, user data: must survive updates, so keep it on its own partition |

## Requirements

An update mechanism must be:

- **Robust**: an update never leaves the device unusable.
- **Fail-safe**: a fallback exists when all else fails.
- **Secure**: only authorized updates are installed.

Devices differ from servers: power and network are unreliable and a site visit may be very costly.

## Atomicity strategies

The key property: there is no point at which the system is partly updated. Extracting an archive over a
live filesystem, including what package managers (apt, dnf, pacman) do, is not atomic. Install the update
beside the running system, then flip a switch.

| Strategy | How it works | Pros | Cons |
|---|---|---|---|
| Symmetric (A/B) image | Two complete copies (kernel, rootfs, apps); write the inactive one, switch the boot flag, reboot | Always a working copy; device stays operational during the write | Needs roughly double the storage; large downloads unless delta updates are used |
| Asymmetric (recovery) image | A small recovery OS updates the main OS | Less storage; used by older Android | Device is offline during update; the recovery OS itself cannot be updated safely |
| Atomic file update (OSTree) | Several root trees in one filesystem, files hardlinked from a content store; an initramfs picks one at boot | Smaller downloads, shared unchanged files | Different model and tooling; needs initramfs and bootloader integration |
| Container-based | Deploy containerized apps (for example balena) | Fast app rollout | Covers apps, not the base OS |

OSTree flow: bootloader starts the kernel with an initramfs, an early init selects the deployment named
on the command line and makes it the root, new files are fetched into the repository, a new deployment
directory with links is created, the boot flag changes, and the bootloader's boot-count check falls back
to the previous deployment on failure. It is available in Yocto through a dedicated layer. Verify
current layer names.

## Detecting a bad update and rolling back

Failure modes and defences:

1. **Kernel panic**: reboot after a timeout with `CONFIG_PANIC_TIMEOUT` or `panic=<seconds>` on the
   command line. Optionally treat an oops as fatal: `CONFIG_PANIC_ON_OOPS=y` or `oops=panic`.
2. **Application never starts or hangs**: use a hardware or software watchdog (systemd has a built-in
   watchdog function).
3. **Boot loop**: use a boot counter in the bootloader.

U-Boot boot-count mechanism:

| Variable | Role |
|---|---|
| `bootcount` | Incremented on each boot |
| `bootlimit` | When `bootcount` exceeds it, run `altbootcmd` |
| `altbootcmd` | Alternative boot commands, for example boot the previous slot |
| `upgrade_available` | Only count boots while an unproven update is pending, to avoid needless environment writes that wear flash |

User space resets the counter once the system is healthy, using `fw_printenv` and `fw_setenv`; they find
the environment through `/etc/fw_env.config` (offset and size of the environment and its redundant copy).
Set `upgrade_available` to 1 after installing an update and clear it after the update is committed.

Also roll out in stages (for example blue-green or small cohorts first) so a bad release does not hit
the whole fleet. The book cites a large 2024 software-update outage as the cost of skipping this.

## Securing updates

- Authenticate the update server and use a secure channel (HTTPS) to stop tampering in transit.
- Publish checksums; apply the update only if the download matches.
- Sign images and verify the signature on the device. Combine with secure boot so the bootloader refuses
  unsigned kernels (U-Boot supports signed images). Keep private keys at the manufacturer.
- For OTA, mutual authentication with certificates and signed packages.

## Tools

| Tool | Notes from the book |
|---|---|
| Mender | A/B image updates with fallback; standalone (local) or managed (server) mode; Yocto integration layer; delta updates only in the commercial edition |
| SWUpdate | A/B image updates; CPIO-based package carrying several images; Lua plugins for custom processing; handles MTD, UBI and SD/eMMC; client only, bring your own server; delta updates supported |
| RAUC | A/B updates; supports raw flash, UBI and SD/eMMC; delta support |
| fwup | Image update tool with delta support |
| OSTree | Atomic file updates; Yocto support through a separate layer |
| balena | Container-based updates |

Choose by: storage layout (raw flash vs managed), need for a hosted server, delta support, licensing,
and bootloader integration effort.

## OTA architecture

- The device client polls a central server; the interval is a trade-off (tens of minutes to a few hours
  is typical) between poll traffic and update latency.
- Polls carry a unique ID (serial or MAC), current version, and optionally status such as uptime.
- A management system assigns versions to device groups, sends in batches for large fleets and shows
  deployment status and failures.
- Client and server authenticate each other; packages are verified against a trusted signing key.

## Mender example flow

Build with the Mender layer and its `mender-full` class (produces an A/B disk image and a `.mender`
artifact), machine `vexpress-qemu`, systemd as init. The disk has a boot partition and two rootfs
partitions plus a data area.

1. **Standalone:** serve the `.mender` artifact from a host web server, run the client install command on
   the target, reboot into the other partition, then commit. If the system reboots without clearing the
   boot count, U-Boot falls back to the old slot.
2. **Managed:** run the Mender demo server (needs Docker, Compose, `jq`), point the device at it
   (host mappings for the demo server names), authorize the device in the web UI, upload the artifact as
   a release, create a deployment. The device writes the spare partition and reboots.

Treat the specific commands and versions as examples; verify against the current Mender documentation.

## Design checklist

- [ ] Storage budget includes both slots (or recovery plus data) and a persistent data partition
- [ ] Bootloader and boot-count fallback tested by deliberately breaking an update
- [ ] Panic and watchdog reboot paths configured
- [ ] Update images signed, verified on device, and keys protected
- [ ] Device data and configuration migrate or persist across updates
- [ ] Staged rollout and a way to halt a bad rollout
- [ ] Power-cut tests at every stage of the update

## Pitfalls

- Updating files in place with a package manager on a field device.
- Leaving updates to the end of the project.
- Forgetting to reset the boot counter, causing healthy devices to roll back.
- Counting boots on every start and wearing out the environment block (use `upgrade_available`).
- Mixing user data into the rootfs slot and losing it on switch.
- Updating the bootloader with no backup copy.
- Shipping updates without signature checks.

Sources: Mastering Embedded Linux Development (4th ed.), ch 10 (software updates: strategies, robustness, security, Mender, SWUpdate, OSTree, OTA). Boot-count and fallback behaviour is summarised from the chapter; confirm variable names against your U-Boot version.
