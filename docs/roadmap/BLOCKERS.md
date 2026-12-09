# Blockers and deferred validation

## Deferred environment validation

- Native Windows and WSL are unavailable in this execution environment. FND-06 remains
  reviewed with platform-validation pending; Linux test evidence is not substituted for
  those environments.
- A Python 3.9 interpreter is not installed. The compatibility entry point and SDK CLI
  parse under Python 3.9 grammar, but runtime compatibility remains unverified.
- Zephyr `west`, ESP-IDF `idf.py`, and Yocto `bitbake` are not on this host's `PATH`.
- QEMU 8.2.2 is available and q35/microvm machine initialization passed, but no
  project-specific guest kernel or firmware scenario is configured. These runs validate
  machine construction only; they do not validate guest boot, firmware, or peripherals.
- HIL-03 uses a pinned Renode 1.17.1 profile, but the simulator is not installed locally.
  Downloading its official portable archive stalled under the restricted network path,
  and no Renode image is cached in Docker. Host adapter tests do not replace the required
  real simulator run.
- No physical target was identified or authorized for hardware validation.
- No live Claude/Codex credentials or provider integration are required for local work;
  live integration checks remain unattempted.
- The GitHub-hosted workflow has not run. Its package, lint, type, test, coverage, and
  wheel steps were run locally; no push or remote publication occurred.

These conditions do not block local policy/runtime work, offline tests, or independent
tasks. Update this file only when evidence or dependencies change.
