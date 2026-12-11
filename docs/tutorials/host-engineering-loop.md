# Tutorial: build, test, run a workflow, open a case and export evidence

Covers tutorials 5, 13, 14 and 15 of the [tutorial index](README.md).

## Objective

Take a small host C application from an empty Antness configuration to:

- a configured build and test;
- a completed engineering workflow run;
- an investigation case with a reviewed finding;
- an exported evidence bundle.

## Version and support status

Antness SDK 0.1.0 on the 0.2.0 candidate branch. **Executed on the host**: Linux, CPython
3.12, GNU make and cc. `tests/test_host_tutorial.py` replays these commands. No target or
hardware is involved.

## Prerequisites

- Antness installed ([getting started](../getting-started.md)).
- `make` and a C compiler on `PATH`.

## Starting fixture

```bash
mkdir -p ~/work/sensor-app && cd ~/work/sensor-app
```

`main.c`:

```c
#include <stdio.h>
int scale(int raw) { return raw * 2; }
#ifndef TEST
int main(void) { printf("reading=%d\n", scale(21)); return 0; }
#endif
```

`test_main.c`:

```c
#define TEST
#include "main.c"
int main(void) { return scale(21) == 42 ? 0 : 1; }
```

`Makefile` (recipe lines start with a tab):

```make
sensor: main.c
	cc -O2 -o sensor main.c
test: test_main.c main.c
	cc -o test_main test_main.c && ./test_main
```

## 1. Initialize and configure

```bash
antness --project . init            # preview: lists what would be written
antness --project . init --apply
```

Edit `.antness/project.json` and declare the commands Antness may run:

```json
{
  "schema_version": 1,
  "project": {"name": "sensor-app"},
  "tracks": {
    "linux": {
      "build": {"command": "make sensor", "timeout": 120},
      "test": {"command": "make test", "timeout": 120}
    }
  },
  "evidence": {"directory": ".antness/results"}
}
```

```bash
antness --project . project validate
```

Expected: `valid: project configuration — …/sensor-app`.

## 2. Build and test

```bash
antness --project . --track linux build
antness --project . --track linux test
```

Expected (timings vary):

```text
ok: linux build (host) in 97 ms
Evidence: .antness/results/<stamp>-linux-build.json
ok: linux test (host) in 93 ms
```

Antness runs only the configured command, with an argument vector, a timeout and bounded
output, and it writes a result JSON and a log.

## 3. Run the engineering workflow

```bash
antness --project . workflow run engineering
```

Expected:

```text
Run <run-id> (engineering): completed — validated on host
  completed  project_inspection
  completed  configuration_validation
  completed  toolchain_preflight
  completed  configured_build — linux build: ok (exit 0)
  completed  configured_test — linux test: ok (exit 0)
  completed  artifact_inspection
  completed  evidence_report — report .antness/results/reports/<stamp>-report.md
```

`antness --project . workflow status <run-id>` shows the run again. A run that stops
partway can be resumed with `workflow resume <run-id>`; see
[workflow runs](../guides/workflow-runs.md).

## 4. Query and export evidence

```bash
antness --project . evidence list
antness --project . evidence export run:<run-id> --as junit --bundle
```

The bundle in `.antness/results/exports/<stamp>-run-<run-id>/` holds `manifest.json`,
`report.md`, `junit.xml` and `files/`, which is a sanitized copy of the referenced
results. It never includes `local.json`, `known_hosts`, keys or `.env` files.

## 5. Investigate in a case

```bash
antness --project ~/work/cases case create slow-sensor --title "Sensor reading doubles unexpectedly" \
  --expected "reading=21" --observed "reading=42"
cd ~/work/cases/slow-sensor
cp ~/work/sensor-app/.antness/results/*-linux-test.json logs/
antness case observe --result logs/<stamp>-linux-test.json --summary "unit test result"
antness case observe --note "scale() multiplies by 2 by design"
antness case hypothesis add "The doubling is intended scaling, not a bug"
antness case hypothesis update H-1 --state supported --evidence O-2 --reviewer "Your Name"
antness case finding "scale() applies the documented x2 gain" --evidence O-1 --evidence O-2 --reviewer "Your Name"
antness case status --set resolved --summary "expected behavior"
antness case report --sanitize
```

Expected: `Recorded O-1`, `Recorded O-2`, `H-1 [supported]`, `Recorded F-1`, and
`Report: .antness/results/reports/<stamp>-report-shareable.md … (sanitized)`.

## Common failures

| Symptom | Cause | Recovery |
|---|---|---|
| `build` reports that no command is configured | `tracks.linux.build` is missing or `--track` was omitted | Add the command; pass `--track linux` |
| `failed (exit 2)` | `make` target or compiler error | Read the `.log` next to the result JSON and fix the source |
| Workflow step `failed` | Build or test failed | Fix it, then `workflow resume <run-id>`. Finished steps are not repeated |
| `case finding` refused | `--evidence` is missing, or names an unknown observation | Use the `O-n` IDs printed by `case observe` |

## Security considerations

- The commands in `project.json` are project-controlled code. Review them as you would a
  `Makefile`.
- `case report --sanitize` masks addresses, e-mails and home paths. Review the report
  before sharing it anyway. Antness never sends it anywhere.

## Limitations

This is a host-only loop. It does not cross-compile, flash, or validate on a target, and
every result records `validated_on: host`.

## Cleanup

Delete `~/work/sensor-app` and `~/work/cases`. Antness keeps no state outside them.
