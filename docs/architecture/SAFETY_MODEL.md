# Safety model

Implemented SDK operations pass through application services and a deterministic
capability registry before process execution or project initialization writes. The
registry is compiled into trusted SDK code; project configuration and agent input cannot
register operations or lower their risk. Unknown operations and malformed parameters fail
closed. See [Risk policy](RISK_POLICY.md) for the classifier's current scope and limits.

Risk classification is not authorization. Local build/test and initialization results
record risk and policy revision. The SDK now has an approval lifecycle for R2/R3 requests,
but it fails closed by default and is not yet wired into protected hardware execution.
See [Approval lifecycle](APPROVALS.md). The legacy MCU adapter retains its existing,
separate confirmation boundary; it does not yet use the SDK policy registry.

R2, R3, and R4 classifications require a validated `TargetIdentity`. The approval engine
supports short-lived, single-use requests for R2/R3 only and requires a separately
injected trusted human authority; the default authority denies every decision. The
current default registry contains no R2+ hardware operation. R4 operations remain denied
by default. Existing repository hardware confirmation rules remain mandatory; this
document does not authorize any device operation.

Artifact hashes in approvals must resolve through a configured artifact registry and are
rechecked when approval is created and consumed. Registry validation is point-in-time;
future hardware backends must prevent a file change between verification and backend use.

Build and test commands execute project-controlled programs and are classified R1
authorized host execution. The process executor bounds time and output but does not
provide a security sandbox. Do not treat a build as harmless solely because of its name.
Logs and structured evidence must redact credentials.
