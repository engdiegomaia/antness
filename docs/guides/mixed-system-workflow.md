# Mixed-system workflow: Linux, MCU and simulator components

A product often spans several repositories: an Embedded Linux application, MCU firmware
on a coprocessor, a host simulator, an HMI. `antness workflow run system` builds, tests
and checks all of them in one run, and keeps every result attributable to the component
and repository that produced it.

Everything runs on the development host. Target results, link checks without a declared
command, and HIL are reported as **pending** until there is real evidence.

## Declare the system

Add a `system` section to `.antness/project.json`. Components live in their own folders,
and each can be its own git repository. Antness reads their commit and dirty state, but
it never commits to them, merges them, or changes their history.

```json
{
  "schema_version": 1,
  "project": {"name": "line-controller"},
  "tracks": {},
  "targets": [{"target_id": "verdin-imx95-01", "kind": "board"}],
  "system": {
    "components": {
      "plc-runtime": {
        "kind": "linux", "repository": "components/plc-runtime", "target": "verdin-imx95-01",
        "build": {"command": "make"},
        "test": {"command": "make check"},
        "artifacts": ["build/plc-runtime"]
      },
      "plant-sim": {
        "kind": "simulator", "repository": "components/plant-sim",
        "test": {"command": "python3 plant.py --cycles 500"}
      }
    },
    "links": [
      {"name": "runtime-plant", "endpoints": ["plc-runtime", "plant-sim"], "interface": "modbus-tcp",
       "check": {"command": "python3 tools/modbus_loopback.py"}}
    ]
  }
}
```

| Field | Meaning |
|---|---|
| `kind` | `linux`, `mcu`, `simulator`, `hmi` or `other`. |
| `repository` | Folder relative to the project. It cannot leave the project. |
| `target` | Optional; must be a target declared in `targets`. |
| `build`, `test` | Same settings as track commands: `command`, `working_directory` (relative to the repository), `timeout`, `environment`. |
| `artifacts` | Glob patterns, relative to the repository, that the build must produce. |
| `links[].check` | Optional host-side command that exercises the communication between two components. A link without one stays pending. |

## Plan and run

```bash
antness workflow plan system
antness workflow run system
antness workflow status RUN_ID
```

The workflow is generated from the declaration:

1. `workspace_inspection`: each repository exists, and its commit, dirty state and
   whether it is its own repository are recorded.
2. `<component>__build` and `<component>__test`: the declared commands, with evidence
   named after the component, for example `...-plc-runtime-build.json`.
3. `artifact_validation`: every declared pattern must match. Files are hashed.
4. `<link>__link`: the link checks that are declared.
5. `hil_execution`: only when a bench is declared (see below).
6. `system_report`: `.antness/results/system/RUN_ID/report.json` and `report.md`.

A failure blocks only the steps that depend on it. Cancel, resume and reconcile work as
for every other run (see [workflow runs](workflow-runs.md)).

## HIL: a declared bench and a human approval

HIL is never part of the run unless the project declares a bench:

```json
"hil": {
  "bench_id": "bench-a",
  "controlled_laboratory": true,
  "command": {"command": "./bench/run-sequence.sh", "timeout": 600},
  "abort_procedure": "Press the bench E-stop; outputs are held off by the safety relay.",
  "recovery_procedure": "Power-cycle the bench, reflash the last released images, rerun the self-test.",
  "actuators": "Valve driver on a dummy load"
}
```

- **Required fields:** the abort and recovery procedures, and `controlled_laboratory: true`. Antness refuses a bench without them.
- **Human approval:** the `hil_execution` step always stops in `awaiting_approval`. It runs only after
  `antness workflow resume RUN_ID --approve hil_execution --reviewer NAME`. A failed or
  interrupted bench run is never retried automatically.
- **Not validation:** a bench command that runs is reported as `executed_awaiting_review`, never as
  validated. Hardware validation needs a reviewed record of the bench evidence; see the
  [feature matrix](../reference/FEATURE_MATRIX.md).

Do not point a bench command at physical industrial actuators outside an authorized,
controlled laboratory setup.

## Try it

[`examples/mixed-system`](https://github.com/engdiegomaia/antness/tree/main/examples/mixed-system)
has three small components: a Linux runtime, an MCU firmware stand-in and a tank
simulator. It also has a UART protocol check over a host pipe and a Modbus link with no
check.

```bash
cp -r examples/mixed-system /tmp/mixed && cd /tmp/mixed
for c in components/*; do git -C "$c" init -q && git -C "$c" add -A && git -C "$c" commit -qm init; done
antness workflow run system
```

The report lists all three components with their own commits and evidence, and shows as
pending the two targets, the Modbus link and HIL.
