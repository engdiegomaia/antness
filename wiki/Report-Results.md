# Report Test Results

Report each finished check by its task ID. Copy this template:

```text
Task ID:
Result: passed | partial | failed | blocked
Product/SDK version and commit:
Host OS/version/architecture:
Target, simulator, agent, or bench identity/version:
Test project/configuration:
Exact commands or reproducible steps:
Observed result and expected-vs-actual behavior:
Evidence path/URL (logs, trace, screenshot, report, digest):
Mocks/fakes used:
Hardware approvals and recovery path, if applicable:
Known limitations/follow-up issue:
Can the next dependent check start? Why?
```

Do not include credentials, private keys, tokens, customer data, or raw secret-scan output.
Provide sanitized summaries and a private evidence location for sensitive artifacts.

Send the report in the Antness development thread. Maintainers will validate required
fields, retain failed/partial/blocked outcomes, update the task manifest, and advance only
after evidence review. No result is inferred from code, mocks, or historical test counts.

For hardware, include exact target identity and revision, toolchain, artifact digest,
procedure, validation level, and recovery path. Flash, erase, fuse, bootloader, secure-boot,
and deployment commands require explicit per-command approval for that target.

