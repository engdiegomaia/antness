# Report Test Results

When a qualification check finishes, report its exact task ID and include:

1. Result: passed, partial, failed, or blocked.
2. SDK/package version, commit, host OS/version/architecture, and target/agent/simulator
   identity and version as applicable.
3. Test project/configuration and exact commands or reproducible steps.
4. Observed output and expected-vs-actual behavior.
5. Evidence paths/URLs, artifact digests, screenshots, logs, or traces.
6. Mocks/fakes used and any limitations.
7. For hardware, the per-command approval and recovery path.
8. Whether the next dependent task can begin.

Copy the [full report template](../qualification/USER_TEST_REPORT_TEMPLATE.md). Do not
send credentials, private keys, tokens, customer data, or raw secret-scan reports.

The maintainer reviews the report and updates the manifest/checkpoint. Missing fields stay
unknown; no result is inferred from the code, test count, or previous environment.
