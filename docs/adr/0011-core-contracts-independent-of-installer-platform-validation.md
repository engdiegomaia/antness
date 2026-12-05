# ADR 0011: Core contracts do not wait for installer platform validation

- Status: Accepted
- Date: 2026-12-04

## Decision

Remove FND-06 from CORE-01's implementation dependencies. Keep native Windows and WSL
installer validation as an open Phase 01 and release-readiness requirement.

## Context

FND-06 has a reviewed Linux implementation with unit, integration, and security evidence.
The current host cannot execute native Windows or WSL tests. CORE-01 defines versioned
operation data contracts and JSON Schemas; it does not install files, create links, or
depend on installer behavior. Blocking the contract implementation on those external
operating-system environments would not improve its correctness.

## Consequences

- CORE-01 may proceed while FND-06 stays `REVIEWED` with pending platform-validation
  blockers.
- Phase 01 and the v0.2.0 acceptance gate remain incomplete until the required Windows/WSL
  evidence is available.
- This dependency change does not convert mocked or Linux-only checks into Windows/WSL
  validation.
