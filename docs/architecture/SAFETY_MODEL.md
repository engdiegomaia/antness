# Safety model

Implemented SDK operations pass through application services and a deterministic
capability registry before process execution or project initialization writes. The
registry is compiled into trusted SDK code; project configuration and agent input cannot
register operations or lower their risk. Unknown operations and malformed parameters fail
closed. See [Risk policy](RISK_POLICY.md) for the classifier's current scope and limits.

Risk classification is not authorization. This release records risk and policy revision
in local build/test and initialization results. The approval lifecycle and policy checks
for protected hardware operations remain future work. The legacy MCU adapter retains its
existing, separate confirmation boundary; it does not yet use the SDK policy registry.

R2, R3, and R4 classifications require a validated `TargetIdentity`. The current default
registry contains no R2+ hardware operation. R4 operations remain denied by default until
a separately reviewed and authorized execution path exists. Existing repository hardware
confirmation rules remain mandatory; this document does not authorize any device
operation.

Build and test commands execute project-controlled programs and are classified R1
authorized host execution. The process executor bounds time and output but does not
provide a security sandbox. Do not treat a build as harmless solely because of its name.
Logs and structured evidence must redact credentials.
