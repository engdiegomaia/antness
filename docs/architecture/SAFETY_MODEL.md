# Safety model

All operations must enter through a registered capability and deterministic policy
decision. The policy binds risk to operation parameters and validated target identity.
Approvals, where required, are separate from approval requests and must be scoped to one
operation, target, parameter set, artifact, policy revision, expiry, and nonce.

Existing repository hardware confirmation rules remain mandatory. This document does not
authorize any device operation. Unknown operations fail closed. Build execution is
potentially untrusted project code and must not be described as harmless solely by name.
Logs and structured evidence must redact credentials. R4 actions remain denied by default.
