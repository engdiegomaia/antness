# ADR-0025: Controlled SSH transport for Embedded Linux diagnostics

- Status: Accepted
- Date: 2026-12-05
- Task: EMB-08

## Context

Embedded Linux projects need remote inspection, but an unrestricted remote shell would
bypass Antness operation policy and make an agent-provided command difficult to bound.
OpenSSH must also reject unknown and changed server host keys without prompting or
silently trusting a first connection.

## Decision

- Use the host's OpenSSH client through the shared `ProcessExecutor`; do not add a
  mandatory Python SSH dependency.
- Require an explicit immutable `SSHHostProfile` with a `TargetIdentity`, DNS/IP
  endpoint, username, port, existing `known_hosts` file, and owner-only identity key.
  No discovery, target scanning, password prompt, or implicit user SSH configuration is
  performed.
- Use `StrictHostKeyChecking=yes`, an operation-local snapshot of the configured
  `known_hosts` file, and disable global known-hosts, host-key updates, DNS SSHFP,
  passwords, keyboard-interactive authentication, proxy commands, forwarding, agent
  forwarding, local commands, multiplexing, and TTY allocation. Unknown or changed keys
  therefore fail closed; Antness never bootstraps trust with `ssh-keyscan` or
  `accept-new`.
- Expose only a fixed registry of read-only diagnostics: kernel identity, OS release,
  uptime, memory and storage summaries; USB, IIO, I2C, and SPI sysfs device listings;
  network interface addresses; and video/sound sysfs device listings. Arbitrary command
  strings, deploy, file transfer, port forwarding, and interactive shell operations are
  not part of this adapter.
- Require an injected trusted authorizer to approve the canonical request before
  launching OpenSSH. The authorized request binds target, endpoint, user, known-hosts
  content digest, identity-key digest, diagnostic, and effective timeout/output limits.
- Pass OpenSSH private, operation-local snapshots of both the authorized `known_hosts`
  bytes and identity-key bytes. This prevents file replacement between authorization
  and OpenSSH opening its inputs; the identity snapshot is mode `0600` inside a private
  temporary directory and is removed when the local SSH process exits.
- Reject operation-local snapshot paths containing OpenSSH option separators or token
  syntax (percent, comma, or whitespace) before process launch so OpenSSH reads the exact
  snapshots authorized by the backend.
- Bound connect time to 30 seconds, operation time to 300 seconds, and each captured
  stdout/stderr stream to 500,000 bytes. Preserve exit status, cancellation, and
  uncertain process termination in structured operation results. Never automatically
  retry a remote operation.
- Report a successful diagnostic as `validated_on=hardware` only when the configured
  `TargetIdentity.kind` is `board`; remote hosts and unconfirmed/failed connections remain
  `host` validation. Unit tests use fake executors and must not connect to a remote
  system.

The OpenSSH client documents that `StrictHostKeyChecking=yes` never automatically adds
unknown keys and rejects changed keys. See the [OpenBSD OpenSSH client configuration
manual](https://man.openbsd.org/ssh_config.5).

## Consequences

- Operators must provision the expected host key through a trusted out-of-band process
  and configure a local private key before using this transport.
- This adapter supports key-file authentication only. Encrypted keys that require an
  interactive passphrase and SSH-agent forwarding are not supported in this milestone.
- The identity key is temporarily duplicated in the local temp directory and is removed
  on normal process completion; filesystem-level secure erasure is not guaranteed.
- Host platforms without `O_NOFOLLOW` fail closed. Native Windows support is deferred until
  a safe reparse-point-aware file opener is implemented and validated; POSIX and WSL are
  supported by this adapter.
- Host-key verification protects server identity, not the integrity of the remote OS or
  the truth of its diagnostic output.
- The supported remote commands are Linux-oriented and report evidence from the target;
  peripheral and media sysfs listings do not establish that physical peripherals or
  wiring match a board profile, and interface addresses do not establish network reachability.
- No live SSH server, embedded target, or physical hardware was used during host
  validation. The installed host OpenSSH client version and option compatibility are
  recorded in the milestone validation evidence.
