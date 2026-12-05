# ADR 0010: Keep the compatibility CLI on the Python standard library

- Status: Accepted
- Date: 2026-12-04

## Decision

Use `argparse` and the small local renderer for the shared CLI until the Python 3.9
standalone compatibility entry point is retired. Keep parsing, output rendering,
application-service dispatch, and exit-code mapping in separate modules.

## Context

The packaged SDK targets Python 3.12+, while standalone legacy tools must continue to
work on Python 3.9. A single CLI implementation keeps argument placement, error codes,
and machine-readable output consistent across those environments. The current Typer
release requires Python 3.11+, so adopting it in the shared path would require an older
pin, a second parser, or dropping the legacy runtime. That compatibility question must be
resolved before making Typer a mandatory dependency.

Typer and Rich remain candidates for an optional presentation adapter after the legacy
entry point has been separated from the SDK CLI. The public command model does not depend
on this decision.

## Consequences

- The CLI and compatibility wrapper need no third-party runtime dependency.
- JSON output and exit codes are handled by Antness code and covered by local contract
  tests.
- Rich tables, progress bars, and Typer-generated completion remain deferred.
- Revisit this decision when FND-10 retires the Python 3.9 shared CLI path; verify package
  versions, supported Python versions, licenses, and offline installation before adding
  them.

## References

- [Typer package compatibility and license](https://pypi.org/project/typer/), checked
  2026-12-04.
- [Rich platform support and Python requirements](https://rich.readthedocs.io/en/stable/introduction.html),
  checked 2026-12-04.
