# ADR-0021: Separate MCU family evidence from build-system backends

- Status: Accepted
- Date: 2026-12-04
- Task: EMB-04

## Context

The guarded MCU adapter delegates builds to the existing `mcu/tools/build` CLI. That
CLI has executable backends for Zephyr (`west`), ESP-IDF (`idf.py`), generic CMake,
Make, and NuttX. STM32Cube and FreeRTOS describe project families or frameworks; neither
defines one universal build command. Treating either as an executable backend would
guess a toolchain and could bypass a project's pinned build configuration.

## Decision

Keep the executable backend set unchanged. Detection reports STM32Cube and FreeRTOS
family evidence separately from build-system candidates. A configured `stm32` or
`freertos` family alias resolves only when its marker is present and exactly one
compatible CMake or Make backend is detected. If both CMake and Make are present, the
configuration must select the concrete backend. NuttX remains a dedicated backend based
on NuttX workspace markers.

The detection pass is bounded: root `.ioc` discovery inspects at most 512 directory
entries, and known FreeRTOS configuration paths are checked individually. A symlink
whose resolved path escapes the workspace is not accepted as marker evidence. No
toolchain installation, version change, framework configuration, or generated-file
mutation is performed.

## Consequences

- Existing Zephyr, ESP-IDF, CMake, Make, and NuttX command construction remains in the
  legacy build CLI and is reached through `ProcessExecutor`.
- STM32Cube and FreeRTOS labels help resolve project intent but do not select compiler,
  board, target, build directory, or artifacts.
- Ambiguous or unsupported selections fail before starting a process.
- Host contract tests validate routing and marker behavior. A real firmware build still
  requires the project's own pinned toolchain and configuration.

## Validation

Validation is host-only. No `west` or `idf.py` toolchain was installed in this
environment, and no physical hardware was accessed.
