# Threat model

Assets include source trees, credentials, target identity, physical hardware, build
artifacts, approval state, and engineering evidence. Threats include prompt injection,
untrusted documents, malicious plugins/build scripts, command and path injection,
unauthorized writes, approval replay, target/artifact substitution, concurrent device
access, credential leakage, unrestricted remote shell, resource exhaustion, database
corruption, interrupted operations, and supply-chain compromise.

Controls are layered: validated contracts, allowlisted operation registry, deterministic
policy, scoped approval, reservations, controlled process execution, bounded I/O, secret
redaction, source provenance, and reviewable evidence. Current controls and gaps must be
tracked against implemented behavior; prompt text or tool descriptions alone are not a
security boundary. The threat model is not a certification claim.
