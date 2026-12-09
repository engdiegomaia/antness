# Blockers and deferred validation

## Deferred environment validation

- Native Windows and WSL are unavailable in this execution environment. FND-06 remains
  reviewed with platform-validation pending; Linux test evidence is not substituted for
  those environments.
- A Python 3.9 interpreter is not installed. The compatibility entry point and SDK CLI
  parse under Python 3.9 grammar, but runtime compatibility remains unverified.
- Zephyr `west`, ESP-IDF `idf.py`, and Yocto `bitbake` are not on this host's `PATH`.
- HIL-04's Twister report parser passed host fixtures, but Zephyr Twister is not installed
  here; no Zephyr build or device test was run.
- QEMU 8.2.2 is available and q35/microvm machine initialization passed, but no
  project-specific guest kernel or firmware scenario is configured. These runs validate
  machine construction only; they do not validate guest boot, firmware, or peripherals.
- The official stable Antmicro Renode Docker image is version 1.16.1; HIL-03 was validated
  with the official `nightly-dotnet` image pinned by digest, which reports Renode 1.17.1.
- No physical target was identified or authorized for hardware validation.
- No live Claude/Codex credentials or provider integration are required for local work;
  live integration checks remain unattempted.
- The GitHub-hosted workflow has not run. Its package, lint, type, test, coverage, and
  wheel steps were run locally; no push or remote publication occurred.
- REL-02 focused compatibility checks passed on Linux / CPython 3.12 for core/config,
  CLI, toolchain selection, USB/serial/probe contracts, and provider mocks (170 tests and
  41 subtests). USB, external toolchains, and providers used fakes or contracts only;
  native Windows, WSL, macOS, live devices, and live providers remain unvalidated. See
  `docs/reference/PLATFORM_SUPPORT.md` for the per-area matrix.

These conditions do not block local policy/runtime work, offline tests, or independent
tasks. Update this file only when evidence or dependencies change.
