# Field feedback

How reports from real engineering use enter the Daily Engineering Experience roadmap.

Antness is built for daily embedded work, so the strongest signal is someone trying to do
their actual job with it and hitting friction. This document is the intake path for that
signal. It is a public log; it contains no customer identities, no confidential project
details, and no credentials.

## What to report

Most useful, in order:

1. **A command that did not do what its help text says.** Include the exact command, the
   output, and what you expected.
2. **A capability that looked available and was not.** This is a `DEX-03` / `DEX-04`
   defect: availability drifted from the implementation.
3. **An onboarding step that failed on a real existing project.** Especially a project
   with a pre-existing `AGENTS.md` or managed files.
4. **A diagnostic that was accurate but not actionable.** `antness doctor` is supposed to
   tell you what to do next, not only what is wrong.
5. **A safety surprise.** Anything that touched a target, a device, or persistent state
   when you did not expect it. These are triaged first, regardless of batch priority.

## What to include

- Antness version and installation mode.
- Host OS and Python version.
- Project track (MCU or Embedded Linux) and framework.
- The exact command and its exit code.
- Whether the result came from host, simulator, or real hardware.
- Redact: hostnames, serial numbers, keys, tokens, and customer-identifying paths.

## How a report becomes work

```text
Report
  -> reproduced on a development host (or marked not reproducible)
  -> classified: defect, missing capability, or inaccurate documentation
  -> attached to an existing DEX task, or filed as a new one
  -> fixed with a failing test first
  -> recorded in DEX_STATUS.md with the validation layer
```

A report that cannot be reproduced is not discarded. It is recorded here with what was
tried, because an unreproducible safety report is still a safety signal.

## Log

| Date | Source | Summary | Classification | Task |
|---|---|---|---|---|
| — | — | No field reports recorded yet. | — | — |

The roadmap has not yet been exercised by external field use. Entries will be added as
reports arrive.
