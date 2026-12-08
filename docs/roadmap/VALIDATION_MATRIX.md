# Validation matrix

| Validation | Baseline result | Environment | Evidence file |
|---|---|---|---|
| Unit suite | 42 passed | Host, Python 3.12.3 | `.antness-development/validation-matrix.json` |
| Offline evaluations | 17 passed | Host, Python 3.12.3 | `.antness-development/validation-matrix.json` |
| Repository validator | Baseline failed on branding test; rerun pending | Host | `.antness-development/validation-matrix.json` |
| CLI inspect | Passed; no embedded project detected | Host | `.antness-development/validation-matrix.json` |
| CLI doctor | Incomplete (missing west/idf.py/bitbake) | Host | `.antness-development/validation-matrix.json` |
| Simulation | Not run; no configured scenario | — | `.antness-development/validation-matrix.json` |
| Hardware | Not run; no authorized target | — | `.antness-development/validation-matrix.json` |
| Installer link/copy | Passed on Linux; Windows and WSL not run | Host | `.antness-development/validation-matrix.json` |
| EMB-11 SSH diagnostics and risk policy | 45 passed | Host, locked uv environment; synthetic SSH executor | `.antness-development/emb11-implementation-gate.json` |
