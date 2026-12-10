# Host Platform Support

This matrix reports validation evidence by subsystem. A feature that accepts a platform
identifier or has a host-test seam is not thereby validated on that platform.

## Current host evidence

| Area | Linux, CPython 3.12 | Native Windows | WSL | macOS | Validation boundary |
|---|---|---|---|---|---|
| Core contracts and configuration | Host tests passed | Not validated | Not validated | Not validated | Contract and configuration tests only |
| CLI | Parser/application tests passed | Not validated | Not validated | Not validated | Host process and output fixtures; no claim for all shell environments |
| Toolchain selection | Host tests passed | Not validated | Not validated | Not validated | Detection and dispatch were exercised with fixtures; no vendor toolchain was run |
| USB, serial, and debug probes | Host tests passed | Not validated | Not validated | Not validated | Discovery and CLI tests use fakes; no USB device or probe was accessed |
| Agent providers | Mock/provider contract tests passed | Not validated | Not validated | Not validated | No live provider credentials or endpoint were used |

Linux with CPython 3.12 is the only host validated for this release snapshot. These host
tests do not establish full end-to-end USB, toolchain, provider, or hardware support.
The package metadata therefore names Linux and does not claim `OS Independent`.

## Runtime and external dependencies

- The SDK package requires Python 3.12 or newer. Python 3.9 is not an SDK runtime target;
  standalone legacy entrypoints have a separate grammar check, but no Python 3.9 runtime
  result is claimed.
- Zephyr `west`, ESP-IDF `idf.py`, and Yocto `bitbake` were unavailable during this
  validation. Toolchain detection tests do not substitute for real builds.
- Serial/probe tests use fakes and do not establish USB permissions, driver availability,
  physical device discovery, or stable identity on any host.
- Agent tests use deterministic mocks. No live Claude, Codex, or other provider connection
  was configured or attempted.
- Native Windows, WSL, and macOS were unavailable and remain unvalidated. Do not infer
  support from a plugin manifest platform field or an OS-specific code branch.

Expand the supported-host claim only after the relevant host-specific core, CLI, toolchain,
USB, and provider checks run on that host. Record which parts used real external tools or
devices and which used fixtures.
