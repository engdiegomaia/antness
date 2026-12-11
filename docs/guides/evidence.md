# Evidence: query, inspect, export

Antness keeps evidence where each tool writes it, and nothing is migrated or rewritten:

| Source | Produced by |
|---|---|
| `.antness/results/*.json` and `*.log` | `build`, `test`, `flash`, `workflow run` (configured commands) |
| `.antness/results/diagnostics/<stamp>-<target>/` | `diagnose linux/camera/containers` (SSH) |
| `.antness/results/yocto/<stamp>/result.json` | `yocto build` |
| `.antness/results/reports/` | `report --engineering`, `case report` |
| `.antness/runs/<run_id>/run.json` | `workflow run engineering` and custom definitions |
| `.antness/state/evidence.sqlite3` | runtime and MCP operations and validation records (read-only here) |

`antness evidence` reads all of these sources through one query service:

```bash
antness evidence list                                   # newest first, 50 per page
antness evidence list --kind operation --status failed --since 2026-12-01 --limit 20 --offset 20
antness evidence list --environment hardware            # observed, not declared
antness --target verdin-1 evidence list --kind diagnostics
antness evidence list --workflow RUN_ID
antness evidence inspect R-1a2b3c4d5e6f
antness evidence export R-1a2b3c4d5e6f --as markdown    # or json, junit
antness evidence export run:RUN_ID --bundle --redact "Customer"
antness evidence retention --older-than 90              # report only
```

## Declared versus observed

Every record carries four separate fields:

- `requested_environment`: what was asked for or declared, for example a `validated_on`
  set in `project.json`;
- `execution_environment`: where Antness actually ran something, `host` or `host->ssh`;
- `observed_validation_environment`: what a trusted adapter actually observed;
- `validation_status`: `passed`, `failed` or `not_verified`.

A host command configured with `"validated_on": "hardware"` stays
`observed: host, not_verified`. The configuration declares intent; it does not prove
anything happened on hardware. Today, only an SSH diagnostics run in which the target
answered is recorded as `origin: hardware_observation` with `observed: hardware`.

The origins are `actual_execution`, `operator_reported`, `mock`, `static_analysis`,
`simulation` and `hardware_observation`. Records from mock backends and operator-entered
validation records never satisfy physical qualification
(`satisfies_physical_qualification` in `inspect`).

## Bundles

`--bundle` writes `.antness/results/exports/<stamp>-<id>/` containing:

- `manifest.json`: the record, the source revision (git commit and whether the tree is
  dirty) and the tool versions, plus every included file with its original SHA-256 and
  size;
- `report.md`;
- `files/`: sanitized copies of the result, its log and related diagnostics outputs.
  Each copy keeps at most the last 64 KB.

`local.json`, `known_hosts`, keys and `.env` files are never included. The originals
are left unchanged; the manifest digests tie the bundle back to them. Nothing is
uploaded.

## Retention

`evidence retention --older-than DAYS` lists old records and their size. Antness never
deletes evidence; archiving or removing it is your decision.
