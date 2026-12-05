# ADR 0020: Select MCU build systems from workspace evidence

- Status: accepted
- Date: 2026-12-04
- Task: EMB-03

## Context

The legacy MCU build CLI detects common build systems by checking marker files in a
fixed order. That behavior can silently choose one framework when a workspace contains
both Zephyr and ESP-IDF, and a directory name alone is not reliable project evidence.
SDK backend selection must be deterministic and must report why a framework was chosen.

## Decision

The SDK inspects bounded, regular files and directories inside the selected workspace.
It recognizes Zephyr (`west.yml`, `.west/`, or `find_package(Zephyr)`), ESP-IDF
(`sdkconfig`, component manifests, or IDF CMake declarations), NuttX markers, and generic
CMake/Make entrypoints. External symlinked markers are ignored. Specific framework CMake
declarations do not create a duplicate generic CMake candidate.

If exactly one backend is supported by the evidence, it is selected. A mixed or
contradictory workspace is reported as ambiguous and no build is started until a caller
or project configuration selects one of the detected candidates. A configured backend
that has no matching project evidence is rejected. Aliases `zephyr` and `esp-idf` map to
the legacy CLI backend names `west` and `idf`.

Build and clean operations pass the selected backend and resolved app/build directories
to the existing legacy build CLI. The adapter confines both paths to the selected
workspace. Successful build artifacts continue through `ArtifactRegistry` hashing and
are accompanied by the detection evidence.

## Consequences

- Marker ordering no longer chooses a framework in mixed workspaces.
- The existing CLI remains the implementation for invoking West, `idf.py`, CMake, Make,
  and NuttX; this SDK layer does not install or change toolchains.
- Host fixtures validate marker classification and adapter routing. No Zephyr or
  ESP-IDF compilation was claimed unless the corresponding toolchain runs on a matching
  project.
- Project builds remain execution of project-controlled code and require an appropriate
  host execution environment.
