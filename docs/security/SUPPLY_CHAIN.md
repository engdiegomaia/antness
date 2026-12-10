# Supply-chain inventory and scan

## Reproduce the report

The dependency inventory is generated from the locked runtime and optional
dependencies in `uv.lock`. The committed SPDX 2.3 document is
[`antness-sdk-0.1.0.spdx.json`](antness-sdk-0.1.0.spdx.json). It contains 34
packages; Trivy excluded development and test dependencies. The project package
version is taken from `src/antness/__init__.py` because the package uses a
dynamic version.

Use Trivy 0.76.1 and uv with the repository lock file. Run from the repository
root:

```sh
uv lock --check
mkdir -p build/supply-chain
trivy fs --scanners license --format spdx-json \
  --output build/supply-chain/antness-sdk.spdx.json .
PYTHONPATH=src python3 - <<'PY'
import json
from pathlib import Path
from antness import __version__

path = Path("build/supply-chain/antness-sdk.spdx.json")
sbom = json.loads(path.read_text(encoding="utf-8"))
project = [package for package in sbom["packages"] if package["name"] == "antness-sdk"]
if len(project) != 1:
    raise SystemExit("expected exactly one antness-sdk package in the SBOM")
project[0]["versionInfo"] = __version__
path.write_text(json.dumps(sbom, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
trivy fs --scanners vuln,secret,license --format json \
  --output build/supply-chain/trivy-raw.json .
```

The second command may update Trivy's vulnerability database. Preserve its
database freshness metadata with the scan results. Do not publish or commit the
raw Trivy report: secret findings can include sensitive matched text. Share only
sanitized summaries with finding counts, IDs, package names, severity, and file
locations. A scan run with `--offline-scan --skip-db-update` is useful when the
host cannot reach the database, but must be labeled with the database's
`UpdatedAt` and `NextUpdate` values.

## Recorded host result

Generated on 2026-12-10 on host Linux / CPython 3.12 with Trivy 0.76.1. The
scanner analyzed `uv.lock`, suppressed development and testing dependencies,
and reported:

| Scanner | Reported findings |
| --- | ---: |
| Vulnerabilities | 0 |
| Secrets | 0 |
| License entries | 0 |

The scan used a freshly downloaded vulnerability database updated at
`2026-12-10T13:11:34Z`, with `NextUpdate` `2026-12-11T13:11:34Z`. This is a
current host scan for the locked runtime and optional Python dependencies, not
a complete security clearance. Trivy emitted no license entries, and the SPDX
inventory still records `NOASSERTION`; license compliance remains unresolved.
Native Windows, macOS, WSL, CI-hosted scans, built release artifacts, and target
images were not scanned. The raw scan report remains outside the repository
because secret results can contain matched text.

## Unresolved findings

- **License attribution:** the SPDX package records currently use `NOASSERTION`
  for declared and concluded licenses. Trivy produced no license entries from
  the lock file, which does not establish license compliance. Verify licenses
  from the upstream package metadata and record an approved policy before
  release.
- **Scope:** this report covers locked Python runtime and optional dependencies.
  It does not scan development tools, OS packages, built release artifacts,
  containers, Git history, or deployed firmware.

No dependency versions were changed for this audit. The scan did not use a
provider, simulator, target, or physical hardware.
