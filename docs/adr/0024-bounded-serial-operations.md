# ADR-0024: Bounded serial operation contracts

- Status: Accepted
- Date: 2026-12-05
- Task: EMB-07

## Context

The existing serial CLI resolves stable port identities and bounds captured output,
but the SDK adapter must reject malformed or excessive inputs before authorization and
before a subprocess can open a serial port. Serial transmission is state-changing even
when its payload resembles a harmless status command.

## Decision

- SDK serial requests bind to the exact configured `/dev/serial/by-id/...` identity and
  to `TargetIdentity.serial_number` when present; logical `target_id` is only a fallback.
- Capture and wait operations retain R2 authorization; send requires R3 authorization.
  Configuration and CLI parameters cannot lower these declared levels.
- Baud rates are limited to 50 through 4,000,000. SDK capture duration and wait/send
  timeouts must fit both the backend limit and request timeout; finite fractional
  wait/send timeouts are preserved through authorization and legacy CLI dispatch.
- Serial payloads are limited to 4,096 decoded bytes. `\\r`, `\\n`, `\\t`, and `\\xNN`
  escape handling remains compatible with the existing CLI.
- In operation modes that require confirmation (including the default mode), direct
  CLI send uses an opaque random token with a five-minute lifetime.
  The token hash is stored in a private local SQLite database and is consumed in a
  transaction exactly once. Its fingerprint binds the action, exact stable target,
  effective baud, decoded payload hash, timeout, and expected pattern. A parameter
  change, expiry, replay, or unavailable approval store fails closed before port open.
- Relative `ANTNESS_SERIAL_APPROVAL_DB` overrides are anchored to the resolved project
  workspace in both the SDK and child CLI, so different process working directories do
  not split issuance and consumption across two databases.
- The SDK issues that compatibility token only after the trusted authorizer approves
  a frozen canonical R3 request. Before authorization, it resolves effective baud and
  operation timeout/duration using the same configuration precedence as the legacy CLI;
  the request also includes the exact target and decoded payload SHA-256 for send. It
  passes those same values and the one-time token to the child. The deterministic legacy
  action/target token is no longer accepted for serial send.
- A confirmation response reports the target, baud, decoded payload length and hash,
  timeout, expected pattern, expiry, and one-time-use property for human review.
- Pattern strings are limited to 256 characters and use a linear-time matcher for
  literals, `^`/`$` anchors, and at most one `.*` or `.+` gap. General regular expressions
  are unavailable until Antness can provide a reliably bounded matcher.
- Capture output remains capped by the CLI's one-million-byte limit and by the shared
  process output bound. Serial and process errors return structured results.
- Host tests use fake resolvers, ports, authorizers, and executors. They never enumerate
  or access a physical serial device.

## Consequences

- Invalid serial data, patterns, baud rates, and durations fail before authorization or
  port opening in the SDK path.
- Direct legacy CLI use also validates settings and compiles bounded patterns before
  opening a port.
- Direct CLI and SDK serial sends share the same one-time approval store, so SDK
  authorization remains compatible without restoring reusable action/target tokens.
- Approval records contain only an operation fingerprint and token hash; state is
  local, user-owned, permission-restricted on POSIX, and is not a tamper-proof audit log.
- The pattern language is intentionally limited; character classes, alternation, groups,
  and arbitrary regular-expression quantifiers are unavailable.
- Physical serial hardware and operating-system driver behavior remain unverified.
