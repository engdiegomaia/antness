# Engineering cases and reports

A case organizes one technical investigation: a camera that gives no frames, or a link
that drops. It is not a ticketing system and holds no customer records. Name cases by
the problem, not the customer.

## Create

```bash
antness --project ~/cases case create cam-no-frames --title "Camera gives no frames" \
  --expected "1080p30 from the sensor" --observed "v4l2src times out" --target verdin-1
```

This creates `~/cases/cam-no-frames/` with `docs/`, `hardware/`, `logs/`, `reproducer/`,
`scripts/`, `AGENTS.md`, `hypotheses.md`, `findings.md`, `report.md`, a minimal
`.antness/project.json` and the record `.antness/case.json`. Files that already exist
are kept untouched. No firmware repository is needed.

## Record what you see

```bash
cd ~/cases/cam-no-frames
antness case observe --result logs/diag/report.json    # evidence file, hashed
antness case observe --note "Sensor powered from bench supply"   # user-declared
antness case status
```

An Antness result file, such as a `diagnose` or `yocto build` report, also records the
diagnostic action that produced it. Evidence files stay where they are, and the case
stores only their path and SHA-256.

## Hypotheses and findings

```bash
antness case hypothesis add "CSI lane count wrong in the overlay"
antness case hypothesis update H-1 --state under_investigation
antness case hypothesis update H-1 --state supported --evidence O-1 --reviewer "Ana Lima"
antness case finding "Overlay declares 2 lanes; sensor wired for 4" --evidence O-1 --evidence O-3 --reviewer "Ana Lima"
antness case status --set resolved --summary "overlay fixed"
```

The states are `proposed`, `under_investigation`, `supported`, `rejected` and
`inconclusive`. There is no "confirmed". Moving to `supported` or `rejected`, or
recording a finding, requires observation IDs as evidence and a named reviewer. An agent
may propose hypotheses and attach evidence. The decision belongs to the person named in
`--reviewer`. A case is resolved only through a reviewed finding.

## Reports

```bash
antness case report                         # inside a case
antness report --engineering                # any project: from .antness/results
antness case report --sanitize --redact "Customer Name" --redact board-serial-123
```

Reports are written as Markdown and JSON under `.antness/results/reports/`. They are
built only from recorded files, never by re-running anything. Sections are kept
separate:

- observed facts: tool results;
- user-declared notes and configuration;
- conclusions: reviewed findings;
- unverified and reviewed hypotheses;
- missing evidence: failed or unrun diagnostics;
- evidence references, re-hashed: `intact`, `modified` or `missing`;
- known limitations and recommended next actions.

`--sanitize` writes a separate `*-shareable` copy. Private and public IPv4 addresses,
private IPv6 addresses, MAC addresses, e-mail addresses, home-directory user names and
every `--redact` term are masked. The case record and the evidence files are not
changed. Nothing is uploaded; sharing the copy is your decision. Review it before
sending: pattern masking cannot recognise every confidential detail.
