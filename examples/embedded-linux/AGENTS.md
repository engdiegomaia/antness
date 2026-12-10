# Embedded Linux reference application

Role: `bsp-engineer` for packaging; the shared application is a dependency-free
POSIX shell program. This example makes no assumptions about a board, peripherals,
device nodes, or a particular Linux distribution.

## Build and run

There is no compile step. From this directory, run the clean host validation command:

```sh
sh app/antness-reference.sh --check
```

Expected output is `antness-reference: ready`. The only runtime requirement is a
POSIX-compatible `/bin/sh`.

## Validation scope

Validated on host Linux using the host shell. It was not run on a target, simulator,
or hardware. The example does not open device nodes or perform I/O beyond stdout.
